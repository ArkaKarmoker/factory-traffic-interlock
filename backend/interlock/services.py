"""Application Orchestration Layer enforcing ACID transactions & per-junction row locking.

Concurrency Strategy:
    Every mutating operation acquires a PostgreSQL pessimistic row lock (`SELECT ... FOR UPDATE`)
    on the target `Junction` row inside `transaction.atomic()`. Concurrent burst events arriving
    milliseconds apart serialize deterministically per junction without cross-junction contention.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from django.utils.text import slugify

from domain.entities import (
    AuditRecord,
    ControllerFeedbackInput,
    DomainRejectionError,
    OperatorCommandInput,
    TelemetryInput,
)
from domain.enums import ControllerSimMode, OperatingMode
from domain.state_machine import InterlockEngine

from .controller_adapter import SimulatedPlcAdapter
from .exceptions import JunctionNotFoundError
from .mappers import build_junction_payload, persist_domain_state, to_domain_state
from .models import AuditLog, Junction, ProcessedTelemetryEvent
from .pubsub import publish_junction_update


class InterlockApplicationService:
    @staticmethod
    def list_junctions(now: datetime | None = None) -> list[dict[str, Any]]:
        ts = now or timezone.now()
        junctions = Junction.objects.prefetch_related("vehicle_states").all()
        results: list[dict[str, Any]] = []
        for j in junctions:
            state = to_domain_state(j, list(j.vehicle_states.all()))
            results.append(build_junction_payload(j, state, ts))
        return results

    @staticmethod
    def get_junction_snapshot(junction_id: str, now: datetime | None = None) -> dict[str, Any]:
        ts = now or timezone.now()
        try:
            junction = Junction.objects.prefetch_related("vehicle_states").get(pk=junction_id)
        except Junction.DoesNotExist as exc:
            raise JunctionNotFoundError(junction_id) from exc
        state = to_domain_state(junction, list(junction.vehicle_states.all()))
        return build_junction_payload(junction, state, ts)

    @staticmethod
    def create_junction(
        *,
        name: str,
        junction_id: str | None = None,
        description: str = "",
        controller_sim_mode: str = "AUTO_ACK",
        yellow_seconds: float = 5.0,
        all_red_seconds: float = 2.0,
        min_green_seconds: float = 6.0,
        ack_timeout_seconds: float = 6.0,
        starvation_threshold_seconds: float = 30.0,
    ) -> dict[str, Any]:
        now = timezone.now()
        resolved_id = slugify(junction_id or name)[:64]
        if not resolved_id:
            raise DomainRejectionError(
                code="INVALID_JUNCTION_ID",
                message="Could not derive a valid slug identifier from junction name/id.",
                http_status=400,
            )

        with transaction.atomic():
            if Junction.objects.filter(pk=resolved_id).exists():
                raise DomainRejectionError(
                    code="JUNCTION_ALREADY_EXISTS",
                    message=f"Junction '{resolved_id}' already exists.",
                    http_status=409,
                )
            if Junction.objects.filter(name__iexact=name.strip()).exists():
                raise DomainRejectionError(
                    code="JUNCTION_NAME_EXISTS",
                    message=f"A junction named '{name.strip()}' already exists.",
                    http_status=409,
                )

            junction = Junction.objects.create(
                id=resolved_id,
                name=name.strip(),
                description=description.strip(),
                mode=OperatingMode.AUTOMATIC.value,
                controller_sim_mode=ControllerSimMode(controller_sim_mode).value,
                yellow_seconds=yellow_seconds,
                all_red_seconds=all_red_seconds,
                min_green_seconds=min_green_seconds,
                ack_timeout_seconds=ack_timeout_seconds,
                starvation_threshold_seconds=starvation_threshold_seconds,
                phase_started_at=now,
            )
            state = to_domain_state(junction, [])
            AuditLog.objects.create(
                junction=junction,
                event_type="JUNCTION_CREATED",
                mode=junction.mode,
                actor="OPERATOR",
                message=f"Created junction '{junction.name}' ({junction.id}) in SAFE_ALL_RED.",
                before_state={},
                after_state=state.snapshot_dict(),
                metadata={"controller_sim_mode": junction.controller_sim_mode},
            )
            payload = build_junction_payload(junction, state, now)
            transaction.on_commit(lambda: publish_junction_update(junction.id, payload))
            return payload

    @staticmethod
    def delete_junction(junction_id: str) -> dict[str, Any]:
        with transaction.atomic():
            try:
                junction = Junction.objects.select_for_update().get(pk=junction_id)
            except Junction.DoesNotExist as exc:
                raise JunctionNotFoundError(junction_id) from exc

            if Junction.objects.count() <= 1:
                raise DomainRejectionError(
                    code="CANNOT_DELETE_LAST_JUNCTION",
                    message="Cannot delete the only remaining junction.",
                    http_status=409,
                )

            if junction.mode == OperatingMode.EMERGENCY.value:
                raise DomainRejectionError(
                    code="CANNOT_DELETE_DURING_EMERGENCY",
                    message="Cannot delete a junction while emergency preemption is active.",
                    http_status=409,
                )

            name = junction.name
            junction.delete()
            return {"deleted": True, "id": junction_id, "name": name}

    @staticmethod
    def seed_default_junctions() -> None:
        """Idempotently seeds Junction A (and leaves B-D dynamically creatable via API/UI)."""
        if Junction.objects.filter(pk="junction-a").exists():
            return
        try:
            InterlockApplicationService.create_junction(
                junction_id="junction-a",
                name="Junction A — Main Bay Interlock",
                description="Primary 4-way corridor connecting North/South AGV Spine & East/West Loading Bays",
                controller_sim_mode="AUTO_ACK",
            )
        except DomainRejectionError:
            pass

    @staticmethod
    def ingest_telemetry(
        telemetry: TelemetryInput,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        ts = now or timezone.now()

        with transaction.atomic():
            try:
                junction = Junction.objects.select_for_update().get(pk=telemetry.junction_id)
            except Junction.DoesNotExist as exc:
                raise JunctionNotFoundError(telemetry.junction_id) from exc

            # 1. Idempotency check inside row lock
            existing_evt = ProcessedTelemetryEvent.objects.filter(event_id=telemetry.event_id).first()
            if existing_evt is not None:
                state = to_domain_state(junction)
                return {
                    "status": "DUPLICATE_IGNORED",
                    "deduplicated": True,
                    "event_id": telemetry.event_id,
                    "original_outcome": existing_evt.outcome,
                    "junction": build_junction_payload(junction, state, ts),
                }

            # 2. Run pure domain state machine
            domain_state = to_domain_state(junction)
            result = InterlockEngine.ingest_telemetry(domain_state, telemetry, ts)

            # 3. Dispatch PLC command through adapter (handles AUTO_ACK / MANUAL_ACK / OFFLINE)
            final_state, adapter_audits = SimulatedPlcAdapter.dispatch(
                result.state, result.controller_command, ts
            )
            all_audits = list(result.audit_records) + adapter_audits

            # 4. Record idempotency ledger entry (with savepoint guard against cross-junction dupes)
            try:
                with transaction.atomic():
                    ProcessedTelemetryEvent.objects.create(
                        event_id=telemetry.event_id,
                        junction=junction,
                        vehicle_id=telemetry.vehicle_id,
                        vehicle_type=telemetry.vehicle_type.value,
                        direction=telemetry.direction.value,
                        event_type=telemetry.event_type.value,
                        sequence_no=telemetry.sequence_no,
                        event_timestamp=telemetry.timestamp,
                        outcome=result.outcome,
                    )
            except IntegrityError:
                return {
                    "status": "DUPLICATE_IGNORED",
                    "deduplicated": True,
                    "event_id": telemetry.event_id,
                    "original_outcome": "CONCURRENT_DUPLICATE",
                    "junction": build_junction_payload(junction, domain_state, ts),
                }

            persist_domain_state(junction, final_state, all_audits)
            payload = build_junction_payload(junction, final_state, ts)
            transaction.on_commit(lambda jid=junction.id, p=payload: publish_junction_update(jid, p))

            return {
                "status": result.outcome,
                "deduplicated": False,
                "event_id": telemetry.event_id,
                "junction": payload,
            }

    @staticmethod
    def execute_operator_command(
        junction_id: str,
        cmd_input: OperatorCommandInput,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        ts = now or timezone.now()

        with transaction.atomic():
            try:
                junction = Junction.objects.select_for_update().get(pk=junction_id)
            except Junction.DoesNotExist as exc:
                raise JunctionNotFoundError(junction_id) from exc

            domain_state = to_domain_state(junction)
            result = InterlockEngine.handle_operator_command(domain_state, cmd_input, ts)
            final_state, adapter_audits = SimulatedPlcAdapter.dispatch(
                result.state, result.controller_command, ts
            )
            all_audits = list(result.audit_records) + adapter_audits

            persist_domain_state(junction, final_state, all_audits)
            payload = build_junction_payload(junction, final_state, ts)
            transaction.on_commit(lambda jid=junction.id, p=payload: publish_junction_update(jid, p))

            return {
                "status": result.outcome,
                "command_type": cmd_input.command_type.value,
                "junction": payload,
            }

    @staticmethod
    def process_controller_feedback(
        junction_id: str,
        feedback: ControllerFeedbackInput,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        ts = now or timezone.now()

        with transaction.atomic():
            try:
                junction = Junction.objects.select_for_update().get(pk=junction_id)
            except Junction.DoesNotExist as exc:
                raise JunctionNotFoundError(junction_id) from exc

            domain_state = to_domain_state(junction)
            result = InterlockEngine.handle_controller_feedback(domain_state, feedback, ts)
            final_state, adapter_audits = SimulatedPlcAdapter.dispatch(
                result.state, result.controller_command, ts
            )
            all_audits = list(result.audit_records) + adapter_audits

            persist_domain_state(junction, final_state, all_audits)
            payload = build_junction_payload(junction, final_state, ts)
            transaction.on_commit(lambda jid=junction.id, p=payload: publish_junction_update(jid, p))

            return {
                "status": result.outcome,
                "ack_type": feedback.ack_type.value,
                "junction": payload,
            }

    @staticmethod
    def tick_junction(junction_id: str, now: datetime | None = None) -> dict[str, Any] | None:
        """Evaluates non-blocking deadlines on a single junction under SKIP LOCKED / FOR UPDATE."""
        ts = now or timezone.now()
        supports_skip_locked = connection.features.has_select_for_update_skip_locked

        with transaction.atomic():
            qs = Junction.objects.select_for_update(skip_locked=supports_skip_locked)
            junction = qs.filter(pk=junction_id).first()
            if junction is None:
                return None

            domain_state = to_domain_state(junction)
            result = InterlockEngine.tick(domain_state, ts)
            if result.outcome == "NOOP" and not result.audit_records and result.controller_command is None:
                return None

            final_state, adapter_audits = SimulatedPlcAdapter.dispatch(
                result.state, result.controller_command, ts
            )
            all_audits = list(result.audit_records) + adapter_audits
            persist_domain_state(junction, final_state, all_audits)
            payload = build_junction_payload(junction, final_state, ts)
            transaction.on_commit(lambda jid=junction.id, p=payload: publish_junction_update(jid, p))
            return payload

    @classmethod
    def tick_all_junctions(cls, now: datetime | None = None) -> int:
        ts = now or timezone.now()
        ids = list(Junction.objects.values_list("id", flat=True))
        transitioned = 0
        for jid in ids:
            updated = cls.tick_junction(jid, ts)
            if updated is not None:
                transitioned += 1
        return transitioned

    @staticmethod
    def recover_after_crash(now: datetime | None = None) -> int:
        """Startup crash-recovery pass: inspects junctions persisted mid-transition and logs recovery."""
        ts = now or timezone.now()
        recovered = 0
        for jid in list(Junction.objects.values_list("id", flat=True)):
            with transaction.atomic():
                junction = Junction.objects.select_for_update().get(pk=jid)
                state = to_domain_state(junction)
                if state.is_state_diverged or state.phase_step.is_clearance:
                    AuditLog.objects.create(
                        junction=junction,
                        event_type="CRASH_RECOVERY_INSPECTED",
                        mode=state.mode.value,
                        actor="SYSTEM",
                        message=(
                            f"Worker restarted mid-state ({state.phase_step.value}, "
                            f"diverged={state.is_state_diverged}); resuming durable deadlines safely."
                        ),
                        before_state=state.snapshot_dict(),
                        after_state=state.snapshot_dict(),
                        metadata={"pending_command_id": state.pending_command_id},
                    )
                    recovered += 1
            InterlockApplicationService.tick_junction(jid, ts)
        return recovered

    @staticmethod
    def get_audit_history(
        junction_id: str,
        *,
        event_type: str | None = None,
        direction: str | None = None,
        mode: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if not Junction.objects.filter(pk=junction_id).exists():
            raise JunctionNotFoundError(junction_id)

        qs = AuditLog.objects.filter(junction_id=junction_id)
        if event_type:
            qs = qs.filter(event_type__iexact=event_type.strip())
        if direction:
            qs = qs.filter(direction__iexact=direction.strip())
        if mode:
            qs = qs.filter(mode__iexact=mode.strip())

        capped_limit = max(1, min(limit, 500))
        rows = qs[:capped_limit]
        return [
            {
                "id": row.id,
                "junction_id": row.junction_id,
                "event_type": row.event_type,
                "direction": row.direction,
                "mode": row.mode,
                "actor": row.actor,
                "message": row.message,
                "before_state": row.before_state,
                "after_state": row.after_state,
                "metadata": row.metadata,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]

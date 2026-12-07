"""Bi-directional mappers between Django ORM persistence models and pure Domain entities."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from domain.entities import (
    AuditRecord,
    JunctionState,
    SignalMap,
    TimingConfig,
    VehicleRecord,
    serialize_signals,
)
from domain.enums import (
    Axis,
    ControllerSimMode,
    ControllerStatus,
    Direction,
    OperatingMode,
    PhaseStep,
    SignalColor,
    VehicleQueueStatus,
    VehicleType,
)
from domain.scheduler import compute_scores

from .models import AuditLog, Junction, VehicleState


def _parse_signals(raw: dict[str, str]) -> SignalMap:
    return {Direction(d): SignalColor(raw.get(d, "RED")) for d in [e.value for e in Direction]}


def to_domain_state(junction: Junction, vehicle_rows: list[VehicleState] | None = None) -> JunctionState:
    rows = (
        vehicle_rows
        if vehicle_rows is not None
        else list(junction.vehicle_states.all())
    )
    vehicles: dict[str, VehicleRecord] = {}
    for row in rows:
        vehicles[row.vehicle_id] = VehicleRecord(
            vehicle_id=row.vehicle_id,
            vehicle_type=VehicleType(row.vehicle_type),
            direction=Direction(row.direction),
            last_sequence_no=row.last_sequence_no,
            status=VehicleQueueStatus(row.status),
            arrived_at=row.arrived_at,
            updated_at=row.updated_at,
        )

    config = TimingConfig(
        yellow_seconds=junction.yellow_seconds,
        all_red_seconds=junction.all_red_seconds,
        min_green_seconds=junction.min_green_seconds,
        ack_timeout_seconds=junction.ack_timeout_seconds,
        starvation_threshold_seconds=junction.starvation_threshold_seconds,
    )

    return JunctionState(
        junction_id=junction.id,
        name=junction.name,
        mode=OperatingMode(junction.mode),
        phase_step=PhaseStep(junction.phase_step),
        desired_signals=_parse_signals(junction.desired_signals),
        actual_signals=_parse_signals(junction.actual_signals),
        phase_started_at=junction.phase_started_at,
        phase_deadline_at=junction.phase_deadline_at,
        pending_command_id=junction.pending_command_id,
        ack_deadline_at=junction.ack_deadline_at,
        scheduled_ack_at=junction.scheduled_ack_at,
        scheduled_ack_command_id=junction.scheduled_ack_command_id,
        manual_target_axis=Axis(junction.manual_target_axis) if junction.manual_target_axis else None,
        manual_target_direction=(
            Direction(junction.manual_target_direction)
            if junction.manual_target_direction
            else None
        ),
        manual_override_expires_at=junction.manual_override_expires_at,
        emergency_target_axis=(
            Axis(junction.emergency_target_axis) if junction.emergency_target_axis else None
        ),
        degraded_reason=junction.degraded_reason,
        controller_status=ControllerStatus(junction.controller_status),
        controller_sim_mode=ControllerSimMode(junction.controller_sim_mode),
        last_served_axis=Axis(junction.last_served_axis) if junction.last_served_axis else None,
        vehicles=vehicles,
        config=config,
    )


def persist_domain_state(
    junction: Junction,
    state: JunctionState,
    audit_records: list[AuditRecord],
) -> list[AuditLog]:
    junction.mode = state.mode.value
    junction.phase_step = state.phase_step.value
    junction.desired_signals = serialize_signals(state.desired_signals)
    junction.actual_signals = serialize_signals(state.actual_signals)
    junction.phase_started_at = state.phase_started_at
    junction.phase_deadline_at = state.phase_deadline_at
    junction.pending_command_id = state.pending_command_id
    junction.ack_deadline_at = state.ack_deadline_at
    junction.scheduled_ack_at = state.scheduled_ack_at
    junction.scheduled_ack_command_id = state.scheduled_ack_command_id
    junction.manual_target_axis = (
        state.manual_target_axis.value if state.manual_target_axis else None
    )
    junction.manual_target_direction = (
        state.manual_target_direction.value if state.manual_target_direction else None
    )
    junction.manual_override_expires_at = state.manual_override_expires_at
    junction.emergency_target_axis = (
        state.emergency_target_axis.value if state.emergency_target_axis else None
    )
    junction.degraded_reason = state.degraded_reason
    junction.controller_status = state.controller_status.value
    junction.controller_sim_mode = state.controller_sim_mode.value
    junction.last_served_axis = state.last_served_axis.value if state.last_served_axis else None
    junction.version = (junction.version or 0) + 1
    junction.save()

    # Upsert vehicle records modified/present in domain state
    existing_map = {v.vehicle_id: v for v in junction.vehicle_states.all()}
    to_create: list[VehicleState] = []
    to_update: list[VehicleState] = []

    for vid, vrec in state.vehicles.items():
        orm_row = existing_map.get(vid)
        if orm_row is None:
            to_create.append(
                VehicleState(
                    junction=junction,
                    vehicle_id=vrec.vehicle_id,
                    vehicle_type=vrec.vehicle_type.value,
                    direction=vrec.direction.value,
                    last_sequence_no=vrec.last_sequence_no,
                    status=vrec.status.value,
                    arrived_at=vrec.arrived_at,
                    updated_at=vrec.updated_at,
                )
            )
        elif (
            orm_row.last_sequence_no != vrec.last_sequence_no
            or orm_row.status != vrec.status.value
            or orm_row.direction != vrec.direction.value
            or orm_row.vehicle_type != vrec.vehicle_type.value
        ):
            orm_row.vehicle_type = vrec.vehicle_type.value
            orm_row.direction = vrec.direction.value
            orm_row.last_sequence_no = vrec.last_sequence_no
            orm_row.status = vrec.status.value
            orm_row.arrived_at = vrec.arrived_at
            orm_row.updated_at = vrec.updated_at
            to_update.append(orm_row)

    if to_create:
        VehicleState.objects.bulk_create(to_create)
    if to_update:
        VehicleState.objects.bulk_update(
            to_update,
            ["vehicle_type", "direction", "last_sequence_no", "status", "arrived_at", "updated_at"],
        )

    created_logs: list[AuditLog] = []
    for record in audit_records:
        log = AuditLog.objects.create(
            junction=junction,
            event_type=record.event_type,
            direction=record.direction.value if record.direction else None,
            mode=record.mode.value,
            actor=record.actor,
            message=record.message,
            before_state=record.before_state,
            after_state=record.after_state,
            metadata=record.metadata,
        )
        created_logs.append(log)

    return created_logs


def build_junction_payload(junction: Junction, state: JunctionState, now: datetime) -> dict[str, Any]:
    scores = compute_scores(state, now)

    def remaining_sec(target: datetime | None) -> float | None:
        if target is None:
            return None
        return round(max(0.0, (target - now).total_seconds()), 2)

    queues_by_direction: dict[str, dict[str, Any]] = {}
    for d in Direction:
        waiting = state.waiting_vehicles_for(d)
        by_type = {vt.value: 0 for vt in VehicleType}
        for v in waiting:
            by_type[v.vehicle_type.value] += 1
        queues_by_direction[d.value] = {
            "total": len(waiting),
            "by_type": by_type,
            "vehicles": [
                {
                    "vehicle_id": v.vehicle_id,
                    "vehicle_type": v.vehicle_type.value,
                    "sequence_no": v.last_sequence_no,
                    "wait_seconds": round(max(0.0, (now - v.arrived_at).total_seconds()), 1),
                    "arrived_at": v.arrived_at.isoformat(),
                }
                for v in waiting[:25]
            ],
        }

    return {
        "id": junction.id,
        "name": junction.name,
        "description": junction.description,
        "version": junction.version,
        "mode": state.mode.value,
        "phase_step": state.phase_step.value,
        "desired_signals": serialize_signals(state.desired_signals),
        "actual_signals": serialize_signals(state.actual_signals),
        "is_state_diverged": state.is_state_diverged,
        "controller_status": state.controller_status.value,
        "controller_sim_mode": state.controller_sim_mode.value,
        "pending_command_id": state.pending_command_id,
        "degraded_reason": state.degraded_reason,
        "manual_target_axis": state.manual_target_axis.value if state.manual_target_axis else None,
        "manual_target_direction": (
            state.manual_target_direction.value if state.manual_target_direction else None
        ),
        "emergency_target_axis": (
            state.emergency_target_axis.value if state.emergency_target_axis else None
        ),
        "timers": {
            "phase_remaining_seconds": remaining_sec(state.phase_deadline_at),
            "ack_remaining_seconds": remaining_sec(state.ack_deadline_at),
            "scheduled_ack_remaining_seconds": remaining_sec(state.scheduled_ack_at),
            "manual_remaining_seconds": remaining_sec(state.manual_override_expires_at),
            "phase_deadline_at": state.phase_deadline_at.isoformat() if state.phase_deadline_at else None,
            "ack_deadline_at": state.ack_deadline_at.isoformat() if state.ack_deadline_at else None,
            "manual_override_expires_at": (
                state.manual_override_expires_at.isoformat()
                if state.manual_override_expires_at
                else None
            ),
        },
        "config": {
            "yellow_seconds": state.config.yellow_seconds,
            "all_red_seconds": state.config.all_red_seconds,
            "min_green_seconds": state.config.min_green_seconds,
            "ack_timeout_seconds": state.config.ack_timeout_seconds,
            "starvation_threshold_seconds": state.config.starvation_threshold_seconds,
        },
        "queues": {d.value: queues_by_direction[d.value]["total"] for d in Direction},
        "approach_details": queues_by_direction,
        "scores": scores.to_dict(),
        "server_timestamp": now.isoformat(),
        "updated_at": junction.updated_at.isoformat() if junction.updated_at else now.isoformat(),
    }

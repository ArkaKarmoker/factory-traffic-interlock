"""Framework-agnostic Interlock State Machine & Safety Arbitration Engine.

Handles:
1. Telemetry ingestion (out-of-order sequence handling, non-negative queues, emergency trigger)
2. Operator commands (MANUAL_GREEN_REQUEST, RETURN_TO_AUTOMATIC, RECOVER_DEGRADED, sim mode)
3. Physical/Simulated PLC feedback (ACK, NACK, OFFLINE, DELAYED_ACK, ONLINE)
4. Non-blocking deadline ticks (YELLOW 5s -> ALL_RED 2s -> GREEN, ACK timeouts, manual expiry)
"""

from __future__ import annotations

from datetime import datetime, timedelta
import uuid

from .entities import (
    AuditRecord,
    ControllerCommand,
    ControllerFeedbackInput,
    DomainRejectionError,
    JunctionState,
    OperatorCommandInput,
    StepResult,
    TelemetryInput,
    VehicleRecord,
    make_all_red_signals,
    serialize_signals,
    signals_for_phase_step,
)
from .enums import (
    Axis,
    CommandType,
    ControllerAckType,
    ControllerSimMode,
    ControllerStatus,
    OperatingMode,
    PhaseStep,
    TelemetryEventType,
    VehicleQueueStatus,
)
from .invariants import assert_safety_invariants, has_conflicting_non_red_signals
from .scheduler import compute_scores


class InterlockEngine:
    """Pure, deterministic state machine. All inputs/outputs are plain Python dataclasses."""

    @classmethod
    def ingest_telemetry(
        cls,
        prev_state: JunctionState,
        event: TelemetryInput,
        now: datetime,
    ) -> StepResult:
        state = prev_state.clone()
        before_snap = prev_state.snapshot_dict()
        audits: list[AuditRecord] = []

        existing = state.vehicles.get(event.vehicle_id)

        # Out-of-order / stale sequence protection
        if existing is not None and event.sequence_no <= existing.last_sequence_no:
            audits.append(
                AuditRecord(
                    event_type="STALE_SEQUENCE_IGNORED",
                    mode=state.mode,
                    actor="SENSOR",
                    direction=event.direction,
                    message=(
                        f"Ignored out-of-order {event.event_type.value} for {event.vehicle_id} "
                        f"(seq {event.sequence_no} <= last_seq {existing.last_sequence_no})."
                    ),
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                    metadata={
                        "event_id": event.event_id,
                        "vehicle_id": event.vehicle_id,
                        "sequence_no": event.sequence_no,
                        "last_sequence_no": existing.last_sequence_no,
                    },
                )
            )
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, audit_records=audits, outcome="STALE_SEQUENCE_IGNORED")

        if event.event_type == TelemetryEventType.VEHICLE_ARRIVED:
            arrived_at = min(event.timestamp, now)
            state.vehicles[event.vehicle_id] = VehicleRecord(
                vehicle_id=event.vehicle_id,
                vehicle_type=event.vehicle_type,
                direction=event.direction,
                last_sequence_no=event.sequence_no,
                status=VehicleQueueStatus.WAITING,
                arrived_at=arrived_at,
                updated_at=now,
            )
            audits.append(
                AuditRecord(
                    event_type="VEHICLE_ARRIVED",
                    mode=state.mode,
                    actor="SENSOR",
                    direction=event.direction,
                    message=(
                        f"{event.vehicle_type.value} '{event.vehicle_id}' arrived at "
                        f"{event.direction.value} (seq={event.sequence_no})."
                    ),
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                    metadata={
                        "event_id": event.event_id,
                        "vehicle_id": event.vehicle_id,
                        "vehicle_type": event.vehicle_type.value,
                        "sequence_no": event.sequence_no,
                    },
                )
            )
        elif event.event_type == TelemetryEventType.VEHICLE_CLEARED:
            was_waiting = existing is not None and existing.status == VehicleQueueStatus.WAITING
            arrived_ts = existing.arrived_at if existing is not None else event.timestamp
            state.vehicles[event.vehicle_id] = VehicleRecord(
                vehicle_id=event.vehicle_id,
                vehicle_type=event.vehicle_type,
                direction=event.direction,
                last_sequence_no=event.sequence_no,
                status=VehicleQueueStatus.CLEARED,
                arrived_at=arrived_ts,
                updated_at=now,
            )
            audits.append(
                AuditRecord(
                    event_type="VEHICLE_CLEARED" if was_waiting else "UNMATCHED_CLEAR_CLAMPED",
                    mode=state.mode,
                    actor="SENSOR",
                    direction=event.direction,
                    message=(
                        f"{event.vehicle_type.value} '{event.vehicle_id}' cleared "
                        f"{event.direction.value} (seq={event.sequence_no})."
                        if was_waiting
                        else f"Received VEHICLE_CLEARED for non-waiting vehicle '{event.vehicle_id}'; "
                        f"recorded seq={event.sequence_no} and clamped queue >= 0."
                    ),
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                    metadata={
                        "event_id": event.event_id,
                        "vehicle_id": event.vehicle_id,
                        "vehicle_type": event.vehicle_type.value,
                        "sequence_no": event.sequence_no,
                        "was_waiting": was_waiting,
                    },
                )
            )

        # Evaluate scheduling / preemption immediately upon telemetry change
        cmd = cls._reconcile_mode_and_schedule(state, now, audits)
        assert_safety_invariants(prev_state, state)
        return StepResult(
            state=state,
            controller_command=cmd,
            audit_records=audits,
            outcome="APPLIED",
        )

    @classmethod
    def handle_operator_command(
        cls,
        prev_state: JunctionState,
        cmd_input: OperatorCommandInput,
        now: datetime,
    ) -> StepResult:
        state = prev_state.clone()
        before_snap = prev_state.snapshot_dict()
        audits: list[AuditRecord] = []

        if cmd_input.command_type == CommandType.SET_CONTROLLER_SIM_MODE:
            if cmd_input.sim_mode is None:
                raise DomainRejectionError(
                    code="INVALID_SIM_MODE",
                    message="sim_mode is required for SET_CONTROLLER_SIM_MODE.",
                    http_status=400,
                )
            state.controller_sim_mode = cmd_input.sim_mode
            if cmd_input.sim_mode == ControllerSimMode.OFFLINE:
                cmd = cls._enter_degraded(
                    state=state,
                    now=now,
                    status=ControllerStatus.OFFLINE,
                    reason="Operator set PLC simulation mode to OFFLINE.",
                    actor=cmd_input.operator_id,
                    audits=audits,
                )
                assert_safety_invariants(prev_state, state)
                return StepResult(state=state, controller_command=cmd, audit_records=audits)

            audits.append(
                AuditRecord(
                    event_type="CONTROLLER_SIM_MODE_CHANGED",
                    mode=state.mode,
                    actor=cmd_input.operator_id,
                    message=f"PLC simulation mode set to {cmd_input.sim_mode.value}.",
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                    metadata={"sim_mode": cmd_input.sim_mode.value},
                )
            )
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, audit_records=audits)

        if cmd_input.command_type == CommandType.RECOVER_DEGRADED:
            if state.mode != OperatingMode.DEGRADED:
                raise DomainRejectionError(
                    code="NOT_IN_DEGRADED_MODE",
                    message="Junction is not currently in DEGRADED mode.",
                    http_status=409,
                )
            if state.controller_sim_mode == ControllerSimMode.OFFLINE:
                state.controller_sim_mode = ControllerSimMode.AUTO_ACK
            state.controller_status = ControllerStatus.ONLINE
            state.degraded_reason = None
            state.pending_command_id = None
            state.ack_deadline_at = None
            state.scheduled_ack_at = None
            state.scheduled_ack_command_id = None
            state.phase_step = PhaseStep.SAFE_ALL_RED
            state.desired_signals = make_all_red_signals()
            state.actual_signals = make_all_red_signals()
            state.phase_started_at = now
            state.phase_deadline_at = None
            state.mode = OperatingMode.AUTOMATIC

            audits.append(
                AuditRecord(
                    event_type="DEGRADED_RECOVERED",
                    mode=state.mode,
                    actor=cmd_input.operator_id,
                    message="Controller link verified ALL_RED and recovered from DEGRADED to AUTOMATIC.",
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                )
            )
            cmd = cls._reconcile_mode_and_schedule(state, now, audits)
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, controller_command=cmd, audit_records=audits)

        if cmd_input.command_type == CommandType.MANUAL_GREEN_REQUEST:
            target_axis = cmd_input.resolved_axis
            if target_axis is None:
                raise DomainRejectionError(
                    code="MISSING_DIRECTION",
                    message="MANUAL_GREEN_REQUEST requires a target direction or axis.",
                    http_status=400,
                )
            if state.mode == OperatingMode.DEGRADED:
                raise DomainRejectionError(
                    code="REJECTED_IN_DEGRADED_MODE",
                    message="Manual green requests are forbidden while junction is in DEGRADED / FAIL_SAFE mode.",
                    http_status=409,
                )
            if state.mode == OperatingMode.EMERGENCY:
                if state.emergency_target_axis != target_axis:
                    raise DomainRejectionError(
                        code="REJECTED_DURING_EMERGENCY",
                        message=(
                            f"Cannot override active EMERGENCY preemption on {state.emergency_target_axis.value} "
                            f"with conflicting manual request for {target_axis.value}."
                        ),
                        http_status=409,
                    )
                raise DomainRejectionError(
                    code="EMERGENCY_ACTIVE",
                    message="Junction is already serving active EMERGENCY traffic; manual override blocked.",
                    http_status=409,
                )

            duration = cmd_input.duration_seconds or state.config.default_manual_seconds
            duration = max(10.0, min(duration, state.config.max_manual_seconds))

            superseded = (
                state.mode == OperatingMode.MANUAL
                and state.manual_target_axis is not None
                and state.manual_target_axis != target_axis
            )
            state.mode = OperatingMode.MANUAL
            state.manual_target_axis = target_axis
            state.manual_target_direction = cmd_input.direction
            state.manual_override_expires_at = now + timedelta(seconds=duration)

            audits.append(
                AuditRecord(
                    event_type="MANUAL_OVERRIDE_SUPERSEDED" if superseded else "MANUAL_GREEN_REQUESTED",
                    mode=state.mode,
                    actor=cmd_input.operator_id,
                    direction=cmd_input.direction,
                    message=(
                        f"Operator requested MANUAL green for {target_axis.value} "
                        f"({cmd_input.direction.value if cmd_input.direction else target_axis.value}, "
                        f"expires in {int(duration)}s)."
                    ),
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                    metadata={
                        "target_axis": target_axis.value,
                        "duration_seconds": duration,
                        "superseded_previous_manual": superseded,
                        "reason": cmd_input.reason,
                    },
                )
            )
            cmd = cls._reconcile_mode_and_schedule(state, now, audits)
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, controller_command=cmd, audit_records=audits)

        if cmd_input.command_type == CommandType.RETURN_TO_AUTOMATIC:
            if state.mode == OperatingMode.DEGRADED:
                raise DomainRejectionError(
                    code="DEGRADED_REQUIRES_RECOVERY",
                    message="Use RECOVER_DEGRADED after restoring controller health to exit FAIL_SAFE.",
                    http_status=409,
                )
            if state.mode == OperatingMode.EMERGENCY:
                raise DomainRejectionError(
                    code="EMERGENCY_PREEMPTION_LOCKED",
                    message="Cannot force AUTOMATIC while EMERGENCY vehicles are still waiting in queue.",
                    http_status=409,
                )

            state.mode = OperatingMode.AUTOMATIC
            state.manual_target_axis = None
            state.manual_target_direction = None
            state.manual_override_expires_at = None

            audits.append(
                AuditRecord(
                    event_type="RETURNED_TO_AUTOMATIC",
                    mode=state.mode,
                    actor=cmd_input.operator_id,
                    message="Operator returned junction control to AUTOMATIC scheduling.",
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                )
            )
            cmd = cls._reconcile_mode_and_schedule(state, now, audits)
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, controller_command=cmd, audit_records=audits)

        raise DomainRejectionError(
            code="UNSUPPORTED_COMMAND",
            message=f"Unsupported command_type: {cmd_input.command_type}",
            http_status=400,
        )

    @classmethod
    def handle_controller_feedback(
        cls,
        prev_state: JunctionState,
        feedback: ControllerFeedbackInput,
        now: datetime,
    ) -> StepResult:
        state = prev_state.clone()
        before_snap = prev_state.snapshot_dict()
        audits: list[AuditRecord] = []

        # Safety check: if physical controller ever reports conflicting actual signals -> FAIL_SAFE
        if feedback.reported_signals is not None and has_conflicting_non_red_signals(
            feedback.reported_signals
        ):
            cmd = cls._enter_degraded(
                state=state,
                now=now,
                status=ControllerStatus.NACKED,
                reason="CRITICAL: Controller reported conflicting physical signals! Forcing FAIL_SAFE ALL_RED.",
                actor="CONTROLLER",
                audits=audits,
            )
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, controller_command=cmd, audit_records=audits)

        if feedback.ack_type == ControllerAckType.NACK:
            cmd = cls._enter_degraded(
                state=state,
                now=now,
                status=ControllerStatus.NACKED,
                reason=feedback.reason or "Controller rejected signal command (NACK).",
                actor="CONTROLLER",
                audits=audits,
            )
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, controller_command=cmd, audit_records=audits)

        if feedback.ack_type == ControllerAckType.OFFLINE:
            state.controller_sim_mode = ControllerSimMode.OFFLINE
            cmd = cls._enter_degraded(
                state=state,
                now=now,
                status=ControllerStatus.OFFLINE,
                reason=feedback.reason or "Controller reported OFFLINE / communication lost.",
                actor="CONTROLLER",
                audits=audits,
            )
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, controller_command=cmd, audit_records=audits)

        if feedback.ack_type == ControllerAckType.ONLINE:
            state.controller_status = ControllerStatus.ONLINE
            if state.controller_sim_mode == ControllerSimMode.OFFLINE:
                state.controller_sim_mode = ControllerSimMode.MANUAL_ACK
            audits.append(
                AuditRecord(
                    event_type="CONTROLLER_ONLINE",
                    mode=state.mode,
                    actor="CONTROLLER",
                    message="Controller communication link restored to ONLINE.",
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                )
            )
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, audit_records=audits)

        if feedback.ack_type == ControllerAckType.DELAYED_ACK:
            if state.pending_command_id is None and not state.is_state_diverged:
                audits.append(
                    AuditRecord(
                        event_type="CONTROLLER_ACK_NOOP",
                        mode=state.mode,
                        actor="CONTROLLER",
                        message="DELAYED_ACK requested when no pending command exists.",
                        before_state=before_snap,
                        after_state=state.snapshot_dict(),
                    )
                )
                assert_safety_invariants(prev_state, state)
                return StepResult(state=state, audit_records=audits, outcome="NO_PENDING_COMMAND")

            delay = feedback.delay_seconds or state.config.default_delayed_ack_seconds
            delay = max(0.2, min(delay, 30.0))
            state.scheduled_ack_at = now + timedelta(seconds=delay)
            state.scheduled_ack_command_id = state.pending_command_id
            audits.append(
                AuditRecord(
                    event_type="CONTROLLER_DELAYED_ACK_SCHEDULED",
                    mode=state.mode,
                    actor="CONTROLLER",
                    message=(
                        f"Scheduled non-blocking delayed ACK in {delay:.1f}s "
                        f"for command {state.pending_command_id}."
                    ),
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                    metadata={
                        "command_id": state.pending_command_id,
                        "delay_seconds": delay,
                        "scheduled_ack_at": state.scheduled_ack_at.isoformat(),
                    },
                )
            )
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, audit_records=audits, outcome="DELAYED_ACK_SCHEDULED")

        if feedback.ack_type == ControllerAckType.ACK:
            if feedback.command_id and state.pending_command_id and feedback.command_id != state.pending_command_id:
                raise DomainRejectionError(
                    code="STALE_COMMAND_ACK",
                    message=(
                        f"Command ID mismatch: received ACK for {feedback.command_id}, "
                        f"expected {state.pending_command_id}."
                    ),
                    http_status=409,
                )

            cls._apply_ack_confirmation(state, now, audits, before_snap)
            cmd = cls._reconcile_mode_and_schedule(state, now, audits)
            assert_safety_invariants(prev_state, state)
            return StepResult(state=state, controller_command=cmd, audit_records=audits)

        raise DomainRejectionError(
            code="INVALID_ACK_TYPE",
            message=f"Unsupported ack_type: {feedback.ack_type}",
            http_status=400,
        )

    @classmethod
    def tick(cls, prev_state: JunctionState, now: datetime) -> StepResult:
        """Non-blocking periodic deadline evaluator (safe to call every 100-500ms or after crash)."""
        state = prev_state.clone()
        audits: list[AuditRecord] = []

        # 1. Execute scheduled non-blocking delayed ACK if due (before ACK timeout check if earlier)
        if state.scheduled_ack_at is not None and now >= state.scheduled_ack_at:
            if (
                state.ack_deadline_at is None or state.scheduled_ack_at <= state.ack_deadline_at
            ) and state.scheduled_ack_command_id == state.pending_command_id:
                before_snap = state.snapshot_dict()
                cls._apply_ack_confirmation(
                    state,
                    now,
                    audits,
                    before_snap,
                    note="Delayed PLC ACK completed on schedule.",
                )
            else:
                state.scheduled_ack_at = None
                state.scheduled_ack_command_id = None

        # 2. Check controller ACK timeout (Invariant 4: Desired vs Actual divergence timeout -> DEGRADED)
        if state.ack_deadline_at is not None and now >= state.ack_deadline_at:
            if state.mode != OperatingMode.DEGRADED:
                cmd = cls._enter_degraded(
                    state=state,
                    now=now,
                    status=ControllerStatus.TIMEOUT,
                    reason=(
                        f"Controller ACK timed out after {state.config.ack_timeout_seconds:.1f}s "
                        f"for command {state.pending_command_id} (desired != actual)."
                    ),
                    actor="SYSTEM",
                    audits=audits,
                )
                assert_safety_invariants(prev_state, state)
                return StepResult(state=state, controller_command=cmd, audit_records=audits)
            else:
                state.ack_deadline_at = None

        # 3. Expire manual override if duration elapsed
        if (
            state.mode == OperatingMode.MANUAL
            and state.manual_override_expires_at is not None
            and now >= state.manual_override_expires_at
        ):
            before_snap = state.snapshot_dict()
            state.mode = OperatingMode.AUTOMATIC
            state.manual_target_axis = None
            state.manual_target_direction = None
            state.manual_override_expires_at = None
            audits.append(
                AuditRecord(
                    event_type="MANUAL_OVERRIDE_EXPIRED",
                    mode=state.mode,
                    actor="SYSTEM",
                    message="Manual green override expired; automatically resumed AUTOMATIC mode.",
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                )
            )

        # 4. Advance clearance / scheduling phases when confirmed deadlines expire
        cmd = cls._reconcile_mode_and_schedule(state, now, audits)
        assert_safety_invariants(prev_state, state)
        outcome = "APPLIED" if (audits or cmd is not None) else "NOOP"
        return StepResult(
            state=state,
            controller_command=cmd,
            audit_records=audits,
            outcome=outcome,
        )

    # -------------------------------------------------------------------------
    # Internal Pure Helpers
    # -------------------------------------------------------------------------

    @classmethod
    def _apply_ack_confirmation(
        cls,
        state: JunctionState,
        now: datetime,
        audits: list[AuditRecord],
        before_snap: dict,
        note: str | None = None,
    ) -> None:
        acked_cmd = state.pending_command_id
        state.actual_signals = dict(state.desired_signals)
        state.pending_command_id = None
        state.ack_deadline_at = None
        state.scheduled_ack_at = None
        state.scheduled_ack_command_id = None
        state.controller_status = ControllerStatus.ONLINE
        state.phase_started_at = now

        # Start clearance dwell timer ONLY once physical signals match desired signals!
        if state.phase_step in (PhaseStep.NS_YELLOW, PhaseStep.EW_YELLOW):
            state.phase_deadline_at = now + timedelta(seconds=state.config.yellow_seconds)
        elif state.phase_step in (PhaseStep.ALL_RED_TO_EW, PhaseStep.ALL_RED_TO_NS):
            state.phase_deadline_at = now + timedelta(seconds=state.config.all_red_seconds)
        elif state.phase_step in (PhaseStep.NS_GREEN, PhaseStep.EW_GREEN):
            state.last_served_axis = state.phase_step.active_green_axis
            state.phase_deadline_at = now + timedelta(seconds=state.config.min_green_seconds)
        else:
            state.phase_deadline_at = None

        audits.append(
            AuditRecord(
                event_type="CONTROLLER_ACKED",
                mode=state.mode,
                actor="CONTROLLER",
                message=note
                or f"Controller ACKed {state.phase_step.value} (cmd={acked_cmd or 'sync'}).",
                before_state=before_snap,
                after_state=state.snapshot_dict(),
                metadata={
                    "command_id": acked_cmd,
                    "phase_step": state.phase_step.value,
                    "actual_signals": serialize_signals(state.actual_signals),
                },
            )
        )

    @classmethod
    def _issue_phase_command(
        cls,
        state: JunctionState,
        target_step: PhaseStep,
        now: datetime,
        reason: str,
        audits: list[AuditRecord],
        actor: str = "SYSTEM",
    ) -> ControllerCommand:
        before_snap = state.snapshot_dict()
        cmd_id = f"cmd-{uuid.uuid4().hex[:10]}"
        desired = signals_for_phase_step(target_step)
        ack_deadline = now + timedelta(seconds=state.config.ack_timeout_seconds)

        state.phase_step = target_step
        state.desired_signals = desired
        state.pending_command_id = cmd_id
        state.ack_deadline_at = ack_deadline
        state.scheduled_ack_at = None
        state.scheduled_ack_command_id = None
        # Clearance timer waits until PLC confirms physical lights changed
        state.phase_started_at = now
        state.phase_deadline_at = None

        cmd = ControllerCommand(
            command_id=cmd_id,
            junction_id=state.junction_id,
            target_step=target_step,
            desired_signals=dict(desired),
            issued_at=now,
            ack_deadline_at=ack_deadline,
        )

        audits.append(
            AuditRecord(
                event_type="SIGNAL_COMMAND_ISSUED",
                mode=state.mode,
                actor=actor,
                message=f"Issued {target_step.value} command ({cmd_id}): {reason}",
                before_state=before_snap,
                after_state=state.snapshot_dict(),
                metadata={
                    "command_id": cmd_id,
                    "target_step": target_step.value,
                    "desired_signals": serialize_signals(desired),
                    "reason": reason,
                },
            )
        )
        return cmd

    @classmethod
    def _enter_degraded(
        cls,
        state: JunctionState,
        now: datetime,
        status: ControllerStatus,
        reason: str,
        actor: str,
        audits: list[AuditRecord],
    ) -> ControllerCommand:
        before_snap = state.snapshot_dict()
        state.mode = OperatingMode.DEGRADED
        state.controller_status = status
        state.degraded_reason = reason
        state.manual_target_axis = None
        state.manual_target_direction = None
        state.manual_override_expires_at = None
        state.emergency_target_axis = None
        state.scheduled_ack_at = None
        state.scheduled_ack_command_id = None

        cmd_id = f"failsafe-{uuid.uuid4().hex[:8]}"
        safe_signals = make_all_red_signals()
        state.phase_step = PhaseStep.SAFE_ALL_RED
        state.desired_signals = safe_signals
        state.pending_command_id = cmd_id
        state.ack_deadline_at = None
        state.phase_started_at = now
        state.phase_deadline_at = None

        audits.append(
            AuditRecord(
                event_type="ENTERED_DEGRADED_FAIL_SAFE",
                mode=OperatingMode.DEGRADED,
                actor=actor,
                message=f"FAIL_SAFE triggered ({status.value}): {reason}",
                before_state=before_snap,
                after_state=state.snapshot_dict(),
                metadata={
                    "controller_status": status.value,
                    "reason": reason,
                    "command_id": cmd_id,
                },
            )
        )
        return ControllerCommand(
            command_id=cmd_id,
            junction_id=state.junction_id,
            target_step=PhaseStep.SAFE_ALL_RED,
            desired_signals=dict(safe_signals),
            issued_at=now,
            ack_deadline_at=now + timedelta(seconds=state.config.ack_timeout_seconds),
        )

    @classmethod
    def _reconcile_mode_and_schedule(
        cls,
        state: JunctionState,
        now: datetime,
        audits: list[AuditRecord],
    ) -> ControllerCommand | None:
        if state.mode == OperatingMode.DEGRADED:
            return None

        if state.controller_sim_mode == ControllerSimMode.OFFLINE:
            return cls._enter_degraded(
                state=state,
                now=now,
                status=ControllerStatus.OFFLINE,
                reason="Controller link is OFFLINE during transition attempt.",
                actor="SYSTEM",
                audits=audits,
            )

        scores = compute_scores(state, now)

        # 1. Emergency Preemption Arbitration (Overrides AUTOMATIC and MANUAL!)
        if scores.emergency_axis is not None:
            if state.mode != OperatingMode.EMERGENCY or state.emergency_target_axis != scores.emergency_axis:
                before_snap = state.snapshot_dict()
                was_manual = state.mode == OperatingMode.MANUAL
                state.mode = OperatingMode.EMERGENCY
                state.emergency_target_axis = scores.emergency_axis
                state.manual_target_axis = None
                state.manual_target_direction = None
                state.manual_override_expires_at = None
                audits.append(
                    AuditRecord(
                        event_type=(
                            "EMERGENCY_PREEMPTED_MANUAL"
                            if was_manual
                            else "EMERGENCY_PREEMPTION_ACTIVATED"
                        ),
                        mode=OperatingMode.EMERGENCY,
                        actor="SYSTEM",
                        message=(
                            f"EMERGENCY preemption engaged for {scores.emergency_axis.value}"
                            + (" (cancelled active MANUAL override)." if was_manual else ".")
                        ),
                        before_state=before_snap,
                        after_state=state.snapshot_dict(),
                        metadata={"emergency_axis": scores.emergency_axis.value},
                    )
                )
        elif state.mode == OperatingMode.EMERGENCY:
            before_snap = state.snapshot_dict()
            state.mode = OperatingMode.AUTOMATIC
            state.emergency_target_axis = None
            audits.append(
                AuditRecord(
                    event_type="EMERGENCY_CLEARED_RETURN_AUTO",
                    mode=OperatingMode.AUTOMATIC,
                    actor="SYSTEM",
                    message="All emergency vehicles cleared; returned to AUTOMATIC scheduling.",
                    before_state=before_snap,
                    after_state=state.snapshot_dict(),
                )
            )

        # 2. Never advance state machine while waiting for PLC ACK on current desired_signals
        if state.pending_command_id is not None or state.is_state_diverged:
            return None

        # 3. Determine desired target axis from active operating mode
        desired_axis: Axis | None
        reason: str
        if state.mode == OperatingMode.EMERGENCY:
            desired_axis = state.emergency_target_axis
            reason = f"Emergency preemption for {desired_axis.value if desired_axis else 'NONE'}"
        elif state.mode == OperatingMode.MANUAL:
            desired_axis = state.manual_target_axis
            reason = f"Manual operator override for {desired_axis.value if desired_axis else 'NONE'}"
        else:
            desired_axis = scores.recommended_axis
            reason = (
                f"Scheduler selected {desired_axis.value} "
                f"(NS={scores.ns_score:.1f}, EW={scores.ew_score:.1f})"
                if desired_axis
                else "No waiting traffic"
            )

        # 4. Step through Mandatory Clearance Sequence deterministically
        step = state.phase_step

        if step == PhaseStep.NS_YELLOW:
            if state.phase_deadline_at is not None and now >= state.phase_deadline_at:
                # In AUTOMATIC mode, always finish clearing to the opposing corridor (ALL_RED_TO_EW)
                # unless EMERGENCY or MANUAL explicitly targets NS.
                if state.mode in (OperatingMode.EMERGENCY, OperatingMode.MANUAL) and desired_axis == Axis.NS:
                    next_all_red = PhaseStep.ALL_RED_TO_NS
                else:
                    next_all_red = PhaseStep.ALL_RED_TO_EW
                return cls._issue_phase_command(
                    state, next_all_red, now, "5s YELLOW clearance completed -> ALL_RED", audits
                )
            return None

        if step == PhaseStep.EW_YELLOW:
            if state.phase_deadline_at is not None and now >= state.phase_deadline_at:
                if state.mode in (OperatingMode.EMERGENCY, OperatingMode.MANUAL) and desired_axis == Axis.EW:
                    next_all_red = PhaseStep.ALL_RED_TO_EW
                else:
                    next_all_red = PhaseStep.ALL_RED_TO_NS
                return cls._issue_phase_command(
                    state, next_all_red, now, "5s YELLOW clearance completed -> ALL_RED", audits
                )
            return None

        if step in (PhaseStep.ALL_RED_TO_EW, PhaseStep.ALL_RED_TO_NS):
            if state.phase_deadline_at is not None and now >= state.phase_deadline_at:
                if state.mode in (OperatingMode.EMERGENCY, OperatingMode.MANUAL):
                    target_green = (
                        PhaseStep.NS_GREEN if desired_axis == Axis.NS else PhaseStep.EW_GREEN
                    )
                else:
                    target_green = (
                        PhaseStep.EW_GREEN
                        if step == PhaseStep.ALL_RED_TO_EW
                        else PhaseStep.NS_GREEN
                    )
                return cls._issue_phase_command(
                    state, target_green, now, f"2s ALL_RED clearance completed -> {reason}", audits
                )
            return None

        if step == PhaseStep.SAFE_ALL_RED:
            if desired_axis == Axis.NS:
                return cls._issue_phase_command(state, PhaseStep.NS_GREEN, now, reason, audits)
            if desired_axis == Axis.EW:
                return cls._issue_phase_command(state, PhaseStep.EW_GREEN, now, reason, audits)
            return None

        counts = state.queue_counts()
        ns_waiting = counts[Axis.NS.directions[0]] + counts[Axis.NS.directions[1]]
        ew_waiting = counts[Axis.EW.directions[0]] + counts[Axis.EW.directions[1]]

        if step == PhaseStep.NS_GREEN:
            max_green_exceeded = (
                state.mode == OperatingMode.AUTOMATIC
                and ew_waiting > 0
                and state.phase_started_at is not None
                and (now - state.phase_started_at).total_seconds() >= state.config.max_green_seconds
            )
            if (desired_axis == Axis.EW and cls._can_preempt_or_yield_green(state, Axis.NS, now, scores)) or max_green_exceeded:
                switch_reason = (
                    f"Max green ({state.config.max_green_seconds:.0f}s) reached with EW traffic waiting"
                    if max_green_exceeded and desired_axis != Axis.EW
                    else reason
                )
                return cls._issue_phase_command(
                    state,
                    PhaseStep.NS_YELLOW,
                    now,
                    f"Initiating clearance from NS_GREEN -> YELLOW ({switch_reason})",
                    audits,
                )
            return None

        if step == PhaseStep.EW_GREEN:
            max_green_exceeded = (
                state.mode == OperatingMode.AUTOMATIC
                and ns_waiting > 0
                and state.phase_started_at is not None
                and (now - state.phase_started_at).total_seconds() >= state.config.max_green_seconds
            )
            if (desired_axis == Axis.NS and cls._can_preempt_or_yield_green(state, Axis.EW, now, scores)) or max_green_exceeded:
                switch_reason = (
                    f"Max green ({state.config.max_green_seconds:.0f}s) reached with NS traffic waiting"
                    if max_green_exceeded and desired_axis != Axis.NS
                    else reason
                )
                return cls._issue_phase_command(
                    state,
                    PhaseStep.EW_YELLOW,
                    now,
                    f"Initiating clearance from EW_GREEN -> YELLOW ({switch_reason})",
                    audits,
                )
            return None

        return None

    @classmethod
    def _can_preempt_or_yield_green(
        cls,
        state: JunctionState,
        current_axis: Axis,
        now: datetime,
        scores,
    ) -> bool:
        # Emergency and Manual overrides initiate safe YELLOW -> ALL_RED clearance immediately!
        if state.mode in (OperatingMode.EMERGENCY, OperatingMode.MANUAL):
            return True

        # In AUTOMATIC mode, hold minimum green dwell to prevent thrashing, unless current axis is empty
        if state.phase_deadline_at is None or now >= state.phase_deadline_at:
            return True

        counts = state.queue_counts()
        current_queue = sum(counts[d] for d in current_axis.directions)
        if current_queue == 0 and state.phase_started_at is not None:
            elapsed = (now - state.phase_started_at).total_seconds()
            if elapsed >= state.config.early_switch_empty_green_seconds:
                return True

        return False

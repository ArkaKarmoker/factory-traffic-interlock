"""Simulated Physical PLC / Signal Controller Adapter.

Decouples the domain state machine from physical fieldbus/PLC transport (Modbus/MQTT/REST).
Supports three realistic simulation modes for operator verification:
1. AUTO_ACK: Healthy PLC executes commands automatically (instant or configurable ms actuation delay).
2. MANUAL_ACK: Holds commands unacknowledged until operator sends ACK / DELAYED_ACK / NACK / OFFLINE.
3. OFFLINE: Simulates severed fieldbus cable; commands fail/timeout into DEGRADED FAIL_SAFE.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings

from domain.entities import (
    AuditRecord,
    ControllerCommand,
    ControllerFeedbackInput,
    JunctionState,
)
from domain.enums import ControllerAckType, ControllerSimMode
from domain.state_machine import InterlockEngine


class SimulatedPlcAdapter:
    """Adapter simulating physical PLC signal controller actuation."""

    @staticmethod
    def dispatch(
        state: JunctionState,
        command: ControllerCommand | None,
        now: datetime,
    ) -> tuple[JunctionState, list[AuditRecord]]:
        if command is None:
            return state, []

        if state.controller_sim_mode != ControllerSimMode.AUTO_ACK:
            # In MANUAL_ACK or OFFLINE mode, desired_signals diverges from actual_signals
            # until explicit /api/controller/ack arrives or ack_deadline_at times out.
            return state, []

        delay_ms = getattr(settings, "PLC_AUTO_ACK_DELAY_MS", 0)
        if delay_ms > 0:
            # Schedule non-blocking hardware relay actuation delay (e.g., 350ms) so UI visibly
            # displays Desired != Actual before the simulated PLC hardware ACKs via the ticker.
            res = InterlockEngine.handle_controller_feedback(
                state,
                ControllerFeedbackInput(
                    ack_type=ControllerAckType.DELAYED_ACK,
                    command_id=command.command_id,
                    delay_seconds=max(0.2, delay_ms / 1000.0),
                ),
                now=now,
            )
            return res.state, res.audit_records

        # Synchronous local round-trip ACK when PLC_AUTO_ACK_DELAY_MS == 0
        res = InterlockEngine.handle_controller_feedback(
            state,
            ControllerFeedbackInput(
                ack_type=ControllerAckType.ACK,
                command_id=command.command_id,
            ),
            now=now + timedelta(milliseconds=1),
        )
        return res.state, res.audit_records

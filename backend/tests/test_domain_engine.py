"""Pure Python Unit Tests for the Framework-Agnostic Domain Engine.

Runs with zero HTTP, ORM, or Django setup (`python -m unittest` or `pytest`).
"""

from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

from domain.entities import (
    ControllerFeedbackInput,
    DomainRejectionError,
    JunctionState,
    OperatorCommandInput,
    TelemetryInput,
)
from domain.enums import (
    Axis,
    CommandType,
    ControllerAckType,
    ControllerSimMode,
    ControllerStatus,
    Direction,
    OperatingMode,
    PhaseStep,
    SignalColor,
    TelemetryEventType,
    VehicleType,
)
from domain.invariants import (
    SafetyInvariantViolation,
    assert_no_conflicting_signals,
    assert_safety_invariants,
)
from domain.scheduler import compute_scores
from domain.state_machine import InterlockEngine

T0 = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)


def ack_if_pending(state: JunctionState, now: datetime) -> JunctionState:
    """Helper simulating immediate healthy PLC ACK for domain transition steps."""
    if state.pending_command_id is not None:
        res = InterlockEngine.handle_controller_feedback(
            state,
            ControllerFeedbackInput(
                ack_type=ControllerAckType.ACK,
                command_id=state.pending_command_id,
            ),
            now,
        )
        return res.state
    return state


class TestDomainEngine(unittest.TestCase):
    def test_domain_package_has_zero_framework_imports(self) -> None:
        """Architectural Invariant: domain/ must remain 100% framework-agnostic."""
        forbidden = {"django", "rest_framework", "psycopg", "redis", "celery"}
        domain_dir = Path(__file__).resolve().parent.parent / "domain"
        for py_file in domain_dir.glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".")[0]
                        self.assertNotIn(root, forbidden, f"Forbidden import {root} in {py_file.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root = node.module.split(".")[0]
                    self.assertNotIn(root, forbidden, f"Forbidden import {root} in {py_file.name}")

    def test_invariant_rejects_conflicting_greens_and_direct_green_to_green(self) -> None:
        conflicting = {
            Direction.NORTH: SignalColor.GREEN,
            Direction.SOUTH: SignalColor.RED,
            Direction.EAST: SignalColor.GREEN,
            Direction.WEST: SignalColor.RED,
        }
        with self.assertRaises(SafetyInvariantViolation):
            assert_no_conflicting_signals(conflicting)

        prev_state = JunctionState(
            junction_id="j-a",
            name="Junction A",
            phase_step=PhaseStep.NS_GREEN,
            desired_signals={
                Direction.NORTH: SignalColor.GREEN,
                Direction.SOUTH: SignalColor.GREEN,
                Direction.EAST: SignalColor.RED,
                Direction.WEST: SignalColor.RED,
            },
            actual_signals={
                Direction.NORTH: SignalColor.GREEN,
                Direction.SOUTH: SignalColor.GREEN,
                Direction.EAST: SignalColor.RED,
                Direction.WEST: SignalColor.RED,
            },
        )
        illegal_next = prev_state.clone()
        illegal_next.phase_step = PhaseStep.EW_GREEN
        illegal_next.desired_signals = {
            Direction.NORTH: SignalColor.RED,
            Direction.SOUTH: SignalColor.RED,
            Direction.EAST: SignalColor.GREEN,
            Direction.WEST: SignalColor.GREEN,
        }
        with self.assertRaises(SafetyInvariantViolation):
            assert_safety_invariants(prev_state, illegal_next)

    def test_mandatory_clearance_sequence_5s_yellow_2s_all_red(self) -> None:
        state = JunctionState(junction_id="j-a", name="Junction A")

        # 1. Forklift arrives NORTH -> commands NS_GREEN from SAFE_ALL_RED
        res = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-1",
                junction_id="j-a",
                direction=Direction.NORTH,
                event_type=TelemetryEventType.VEHICLE_ARRIVED,
                vehicle_id="forklift-1",
                vehicle_type=VehicleType.FORKLIFT,
                sequence_no=1,
                timestamp=T0,
            ),
            now=T0,
        )
        state = res.state
        self.assertEqual(state.phase_step, PhaseStep.NS_GREEN)
        self.assertTrue(state.is_state_diverged)  # Desired is GREEN, Actual still RED until ACK!
        state = ack_if_pending(state, T0)
        self.assertFalse(state.is_state_diverged)

        # 2. High-priority Truck arrives EAST at t=7s (after min_green_seconds=6s)
        t_switch = T0 + timedelta(seconds=7.0)
        res = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-2",
                junction_id="j-a",
                direction=Direction.EAST,
                event_type=TelemetryEventType.VEHICLE_ARRIVED,
                vehicle_id="truck-1",
                vehicle_type=VehicleType.TRUCK,
                sequence_no=1,
                timestamp=t_switch,
            ),
            now=t_switch,
        )
        state = ack_if_pending(res.state, t_switch)
        self.assertEqual(state.phase_step, PhaseStep.NS_YELLOW)
        self.assertEqual(state.actual_signals[Direction.NORTH], SignalColor.YELLOW)
        self.assertEqual(state.actual_signals[Direction.EAST], SignalColor.RED)

        # 3. At +4.9s into YELLOW, must NOT switch yet
        res_early = InterlockEngine.tick(state, t_switch + timedelta(seconds=4.9))
        self.assertEqual(res_early.state.phase_step, PhaseStep.NS_YELLOW)

        # 4. At +5.0s into YELLOW -> transitions to ALL_RED_TO_EW
        t_yellow_done = t_switch + timedelta(seconds=5.0)
        res_all_red = InterlockEngine.tick(state, t_yellow_done)
        state = ack_if_pending(res_all_red.state, t_yellow_done)
        self.assertEqual(state.phase_step, PhaseStep.ALL_RED_TO_EW)
        for d in Direction:
            self.assertEqual(state.actual_signals[d], SignalColor.RED)

        # 5. At +1.9s into ALL_RED, must still hold ALL_RED
        res_ar_early = InterlockEngine.tick(state, t_yellow_done + timedelta(seconds=1.9))
        self.assertEqual(res_ar_early.state.phase_step, PhaseStep.ALL_RED_TO_EW)

        # 6. At +2.0s into ALL_RED -> transitions safely to EW_GREEN
        t_ar_done = t_yellow_done + timedelta(seconds=2.0)
        res_ew = InterlockEngine.tick(state, t_ar_done)
        state = ack_if_pending(res_ew.state, t_ar_done)
        self.assertEqual(state.phase_step, PhaseStep.EW_GREEN)
        self.assertEqual(state.actual_signals[Direction.EAST], SignalColor.GREEN)
        self.assertEqual(state.actual_signals[Direction.NORTH], SignalColor.RED)

    def test_out_of_order_sequence_and_non_negative_queue_clamping(self) -> None:
        state = JunctionState(junction_id="j-a", name="Junction A")

        # VEHICLE_CLEARED (seq=2) arrives BEFORE VEHICLE_ARRIVED (seq=1)!
        res1 = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-clear-first",
                junction_id="j-a",
                direction=Direction.WEST,
                event_type=TelemetryEventType.VEHICLE_CLEARED,
                vehicle_id="agv-99",
                vehicle_type=VehicleType.FORKLIFT,
                sequence_no=2,
                timestamp=T0 + timedelta(seconds=2),
            ),
            now=T0 + timedelta(seconds=2),
        )
        state = res1.state
        self.assertEqual(state.queue_counts()[Direction.WEST], 0)

        # Delayed stale VEHICLE_ARRIVED (seq=1) arrives later -> must NOT create ghost queue entry!
        res2 = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-arrive-late",
                junction_id="j-a",
                direction=Direction.WEST,
                event_type=TelemetryEventType.VEHICLE_ARRIVED,
                vehicle_id="agv-99",
                vehicle_type=VehicleType.FORKLIFT,
                sequence_no=1,
                timestamp=T0,
            ),
            now=T0 + timedelta(seconds=3),
        )
        state = res2.state
        self.assertEqual(res2.outcome, "STALE_SEQUENCE_IGNORED")
        self.assertEqual(state.queue_counts()[Direction.WEST], 0)

        # Same vehicle returns on next trip with higher sequence_no=3 -> properly queued!
        res3 = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-return-trip",
                junction_id="j-a",
                direction=Direction.WEST,
                event_type=TelemetryEventType.VEHICLE_ARRIVED,
                vehicle_id="agv-99",
                vehicle_type=VehicleType.FORKLIFT,
                sequence_no=3,
                timestamp=T0 + timedelta(seconds=5),
            ),
            now=T0 + timedelta(seconds=5),
        )
        self.assertEqual(res3.state.queue_counts()[Direction.WEST], 1)

    def test_starvation_protection_allows_employee_vehicle_to_beat_fresh_trucks(self) -> None:
        state = JunctionState(junction_id="j-a", name="Junction A")
        # Employee vehicle waiting on NORTH for 36s (>= 30s starvation threshold)
        res = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="e-emp",
                junction_id="j-a",
                direction=Direction.NORTH,
                event_type=TelemetryEventType.VEHICLE_ARRIVED,
                vehicle_id="emp-1",
                vehicle_type=VehicleType.EMPLOYEE_VEHICLE,
                sequence_no=1,
                timestamp=T0,
            ),
            now=T0,
        )
        state = res.state
        t_later = T0 + timedelta(seconds=36)

        # 3 fresh Trucks arrive on EAST at t=36s
        for idx in range(3):
            res = InterlockEngine.ingest_telemetry(
                state,
                TelemetryInput(
                    event_id=f"e-trk-{idx}",
                    junction_id="j-a",
                    direction=Direction.EAST,
                    event_type=TelemetryEventType.VEHICLE_ARRIVED,
                    vehicle_id=f"trk-{idx}",
                    vehicle_type=VehicleType.TRUCK,
                    sequence_no=1,
                    timestamp=t_later,
                ),
                now=t_later,
            )
            state = res.state

        scores = compute_scores(state, t_later)
        self.assertGreater(scores.direction_scores[Direction.NORTH].starvation_bonus, 50.0)
        self.assertGreater(scores.ns_score, scores.ew_score)
        self.assertEqual(scores.recommended_axis, Axis.NS)

    def test_emergency_preempts_manual_override_safely_and_blocks_conflicting_manual(self) -> None:
        state = JunctionState(junction_id="j-a", name="Junction A")

        # Operator puts NORTH (NS) in MANUAL green
        res = InterlockEngine.handle_operator_command(
            state,
            OperatorCommandInput(
                command_type=CommandType.MANUAL_GREEN_REQUEST,
                direction=Direction.NORTH,
                duration_seconds=60,
            ),
            now=T0,
        )
        state = ack_if_pending(res.state, T0)
        self.assertEqual(state.mode, OperatingMode.MANUAL)
        self.assertEqual(state.phase_step, PhaseStep.NS_GREEN)

        # 1s later, EMERGENCY vehicle arrives on WEST -> must immediately preempt MANUAL via NS_YELLOW!
        t1 = T0 + timedelta(seconds=1)
        res_emg = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-emg-1",
                junction_id="j-a",
                direction=Direction.WEST,
                event_type=TelemetryEventType.VEHICLE_ARRIVED,
                vehicle_id="fire-1",
                vehicle_type=VehicleType.EMERGENCY,
                sequence_no=1,
                timestamp=t1,
            ),
            now=t1,
        )
        state = ack_if_pending(res_emg.state, t1)
        self.assertEqual(state.mode, OperatingMode.EMERGENCY)
        self.assertEqual(state.phase_step, PhaseStep.NS_YELLOW)
        self.assertIsNone(state.manual_target_axis)
        self.assertTrue(
            any(a.event_type == "EMERGENCY_PREEMPTED_MANUAL" for a in res_emg.audit_records)
        )

        # Operator attempting MANUAL_GREEN_REQUEST during active EMERGENCY is rejected (409)
        with self.assertRaises(DomainRejectionError) as ctx:
            InterlockEngine.handle_operator_command(
                state,
                OperatorCommandInput(
                    command_type=CommandType.MANUAL_GREEN_REQUEST,
                    direction=Direction.NORTH,
                ),
                now=t1 + timedelta(seconds=1),
            )
        self.assertEqual(ctx.exception.http_status, 409)

        # Complete YELLOW (5s) + ALL_RED (2s) -> EW_GREEN
        t_y = t1 + timedelta(seconds=5)
        state = ack_if_pending(InterlockEngine.tick(state, t_y).state, t_y)
        self.assertEqual(state.phase_step, PhaseStep.ALL_RED_TO_EW)

        t_ar = t_y + timedelta(seconds=2)
        state = ack_if_pending(InterlockEngine.tick(state, t_ar).state, t_ar)
        self.assertEqual(state.phase_step, PhaseStep.EW_GREEN)

        # Emergency clears -> automatically returns to AUTOMATIC
        t_clear = t_ar + timedelta(seconds=3)
        res_clr = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-emg-clear",
                junction_id="j-a",
                direction=Direction.WEST,
                event_type=TelemetryEventType.VEHICLE_CLEARED,
                vehicle_id="fire-1",
                vehicle_type=VehicleType.EMERGENCY,
                sequence_no=2,
                timestamp=t_clear,
            ),
            now=t_clear,
        )
        self.assertEqual(res_clr.state.mode, OperatingMode.AUTOMATIC)

    def test_desired_vs_actual_timeout_and_nack_enter_degraded_failsafe(self) -> None:
        state = JunctionState(
            junction_id="j-a",
            name="Junction A",
            controller_sim_mode=ControllerSimMode.MANUAL_ACK,
        )
        res = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-10",
                junction_id="j-a",
                direction=Direction.NORTH,
                event_type=TelemetryEventType.VEHICLE_ARRIVED,
                vehicle_id="trk-10",
                vehicle_type=VehicleType.TRUCK,
                sequence_no=1,
                timestamp=T0,
            ),
            now=T0,
        )
        state = res.state
        self.assertTrue(state.is_state_diverged)
        self.assertIsNotNone(state.pending_command_id)

        # Controller does not ACK within 6.0s -> tick() transitions to DEGRADED / SAFE_ALL_RED
        res_timeout = InterlockEngine.tick(state, T0 + timedelta(seconds=6.1))
        degraded = res_timeout.state
        self.assertEqual(degraded.mode, OperatingMode.DEGRADED)
        self.assertEqual(degraded.controller_status, ControllerStatus.TIMEOUT)
        self.assertEqual(degraded.phase_step, PhaseStep.SAFE_ALL_RED)
        for d in Direction:
            self.assertEqual(degraded.desired_signals[d], SignalColor.RED)

        # Manual green request is blocked while DEGRADED
        with self.assertRaises(DomainRejectionError):
            InterlockEngine.handle_operator_command(
                degraded,
                OperatorCommandInput(
                    command_type=CommandType.MANUAL_GREEN_REQUEST,
                    direction=Direction.SOUTH,
                ),
                now=T0 + timedelta(seconds=7),
            )

        # Operator recovers from DEGRADED -> returns to AUTOMATIC and resumes safely
        res_rec = InterlockEngine.handle_operator_command(
            degraded,
            OperatorCommandInput(command_type=CommandType.RECOVER_DEGRADED),
            now=T0 + timedelta(seconds=8),
        )
        self.assertEqual(res_rec.state.mode, OperatingMode.AUTOMATIC)
        self.assertEqual(res_rec.state.controller_status, ControllerStatus.ONLINE)

    def test_delayed_ack_and_manual_override_expiration(self) -> None:
        state = JunctionState(
            junction_id="j-a",
            name="Junction A",
            controller_sim_mode=ControllerSimMode.MANUAL_ACK,
        )
        res = InterlockEngine.handle_operator_command(
            state,
            OperatorCommandInput(
                command_type=CommandType.MANUAL_GREEN_REQUEST,
                direction=Direction.EAST,
                duration_seconds=15.0,
            ),
            now=T0,
        )
        state = res.state
        self.assertTrue(state.is_state_diverged)

        # Schedule a 2.0s non-blocking DELAYED_ACK
        res_delay = InterlockEngine.handle_controller_feedback(
            state,
            ControllerFeedbackInput(ack_type=ControllerAckType.DELAYED_ACK, delay_seconds=2.0),
            now=T0 + timedelta(seconds=0.5),
        )
        state = res_delay.state
        self.assertTrue(state.is_state_diverged)

        # Tick at +2.6s -> delayed ACK fires automatically, syncing actual_signals = desired_signals
        res_synced = InterlockEngine.tick(state, T0 + timedelta(seconds=2.6))
        state = res_synced.state
        self.assertFalse(state.is_state_diverged)
        self.assertEqual(state.actual_signals[Direction.EAST], SignalColor.GREEN)

        # Tick at +15.1s -> manual override expires back to AUTOMATIC
        res_expired = InterlockEngine.tick(state, T0 + timedelta(seconds=15.1))
        self.assertEqual(res_expired.state.mode, OperatingMode.AUTOMATIC)

    def test_mid_yellow_emergency_reverses_safely_via_all_red_never_yellow_to_green(self) -> None:
        """If NS is mid-YELLOW transitioning to EW and an EMERGENCY arrives on NORTH,
        it MUST finish YELLOW -> ALL_RED (2s) before re-granting NS_GREEN (never YELLOW -> GREEN!)."""
        state = JunctionState(junction_id="j-a", name="Junction A")
        res = InterlockEngine.handle_operator_command(
            state,
            OperatorCommandInput(
                command_type=CommandType.MANUAL_GREEN_REQUEST,
                direction=Direction.NORTH,
            ),
            now=T0,
        )
        state = ack_if_pending(res.state, T0)
        self.assertEqual(state.phase_step, PhaseStep.NS_GREEN)

        # Operator requests EAST -> enters NS_YELLOW
        t1 = T0 + timedelta(seconds=1)
        res_ew = InterlockEngine.handle_operator_command(
            state,
            OperatorCommandInput(
                command_type=CommandType.MANUAL_GREEN_REQUEST,
                direction=Direction.EAST,
            ),
            now=t1,
        )
        state = ack_if_pending(res_ew.state, t1)
        self.assertEqual(state.phase_step, PhaseStep.NS_YELLOW)

        # 2s into NS_YELLOW, an EMERGENCY arrives on SOUTH (NS axis)!
        t_emg = t1 + timedelta(seconds=2)
        res_emg = InterlockEngine.ingest_telemetry(
            state,
            TelemetryInput(
                event_id="evt-mid-yellow-emg",
                junction_id="j-a",
                direction=Direction.SOUTH,
                event_type=TelemetryEventType.VEHICLE_ARRIVED,
                vehicle_id="amb-99",
                vehicle_type=VehicleType.EMERGENCY,
                sequence_no=1,
                timestamp=t_emg,
            ),
            now=t_emg,
        )
        state = res_emg.state
        # Must NOT jump NS_YELLOW -> NS_GREEN directly!
        self.assertEqual(state.phase_step, PhaseStep.NS_YELLOW)

        # Finish 5s YELLOW -> enters ALL_RED_TO_NS
        t_y_end = t1 + timedelta(seconds=5)
        state = ack_if_pending(InterlockEngine.tick(state, t_y_end).state, t_y_end)
        self.assertEqual(state.phase_step, PhaseStep.ALL_RED_TO_NS)

        # Finish 2s ALL_RED -> enters NS_GREEN safely
        t_ar_end = t_y_end + timedelta(seconds=2)
        state = ack_if_pending(InterlockEngine.tick(state, t_ar_end).state, t_ar_end)
        self.assertEqual(state.phase_step, PhaseStep.NS_GREEN)

    def test_corrupted_conflicting_controller_feedback_forces_failsafe(self) -> None:
        state = JunctionState(junction_id="j-a", name="Junction A")
        corrupted_signals = {
            Direction.NORTH: SignalColor.GREEN,
            Direction.SOUTH: SignalColor.GREEN,
            Direction.EAST: SignalColor.GREEN,
            Direction.WEST: SignalColor.RED,
        }
        res = InterlockEngine.handle_controller_feedback(
            state,
            ControllerFeedbackInput(
                ack_type=ControllerAckType.ACK,
                reported_signals=corrupted_signals,
            ),
            now=T0,
        )
        self.assertEqual(res.state.mode, OperatingMode.DEGRADED)
        self.assertEqual(res.state.phase_step, PhaseStep.SAFE_ALL_RED)

    def test_automatic_mode_cycles_after_max_green_when_opposing_traffic_waits(self) -> None:
        """When both corridors have equal traffic, AUTOMATIC mode cycles safely after max_green_seconds."""
        state = JunctionState(junction_id="j-a", name="Junction A")
        # 1 Truck on NORTH at t=0 -> NS_GREEN
        state = ack_if_pending(
            InterlockEngine.ingest_telemetry(
                state,
                TelemetryInput(
                    event_id="cyc-n1",
                    junction_id="j-a",
                    direction=Direction.NORTH,
                    event_type=TelemetryEventType.VEHICLE_ARRIVED,
                    vehicle_id="trk-n",
                    vehicle_type=VehicleType.TRUCK,
                    sequence_no=1,
                    timestamp=T0,
                ),
                now=T0,
            ).state,
            T0,
        )
        self.assertEqual(state.phase_step, PhaseStep.NS_GREEN)

        # 1 Truck on EAST at t=1s (lower score than NORTH because NORTH arrived earlier)
        t1 = T0 + timedelta(seconds=1)
        state = ack_if_pending(
            InterlockEngine.ingest_telemetry(
                state,
                TelemetryInput(
                    event_id="cyc-e1",
                    junction_id="j-a",
                    direction=Direction.EAST,
                    event_type=TelemetryEventType.VEHICLE_ARRIVED,
                    vehicle_id="trk-e",
                    vehicle_type=VehicleType.TRUCK,
                    sequence_no=1,
                    timestamp=t1,
                ),
                now=t1,
            ).state,
            t1,
        )
        # Before max_green (12s), NS stays GREEN
        state = ack_if_pending(InterlockEngine.tick(state, T0 + timedelta(seconds=11)).state, T0 + timedelta(seconds=11))
        self.assertEqual(state.phase_step, PhaseStep.NS_GREEN)

        # At t=12s (max_green_seconds elapsed with EW waiting), initiates NS_YELLOW -> ALL_RED -> EW_GREEN
        t12 = T0 + timedelta(seconds=12)
        state = ack_if_pending(InterlockEngine.tick(state, t12).state, t12)
        self.assertEqual(state.phase_step, PhaseStep.NS_YELLOW)

        t17 = t12 + timedelta(seconds=5)
        state = ack_if_pending(InterlockEngine.tick(state, t17).state, t17)
        self.assertEqual(state.phase_step, PhaseStep.ALL_RED_TO_EW)

        t19 = t17 + timedelta(seconds=2)
        state = ack_if_pending(InterlockEngine.tick(state, t19).state, t19)
        self.assertEqual(state.phase_step, PhaseStep.EW_GREEN)


if __name__ == "__main__":
    unittest.main()

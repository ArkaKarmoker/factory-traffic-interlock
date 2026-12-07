"""Integration, Audit Immutability, Crash Recovery, and Multi-Threaded Concurrency API Tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import time

from django.core.exceptions import PermissionDenied
from django.db import connections, connection
from django.utils import timezone
import pytest
from rest_framework.test import APIClient

from domain.enums import Direction, SignalColor
from domain.invariants import has_conflicting_non_red_signals
from interlock.models import AuditLog
from interlock.services import InterlockApplicationService


@pytest.mark.django_db
class TestInterlockRestApi:
    @pytest.fixture(autouse=True)
    def _configure_test_env(self, settings) -> None:
        # Ensure deterministic synchronous round-trip PLC ACK in unit tests regardless
        # of container env var; non-zero actuation delay is tested explicitly below.
        settings.PLC_AUTO_ACK_DELAY_MS = 0
        self.client = APIClient()
        InterlockApplicationService.seed_default_junctions()

    def test_health_and_dynamic_multi_junction_creation(self) -> None:
        health = self.client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["database"] == "connected"

        listed = self.client.get("/api/junctions")
        assert listed.status_code == 200
        ids = [j["id"] for j in listed.json()["junctions"]]
        assert "junction-a" in ids

        # Create Junction B dynamically without trailing slash
        created = self.client.post(
            "/api/junctions",
            {
                "name": "Junction B — West Assembly Bay",
                "description": "Secondary corridor near battery assembly",
                "yellow_seconds": 5.0,
                "all_red_seconds": 2.0,
            },
            format="json",
        )
        assert created.status_code == 201
        jb = created.json()
        assert jb["id"] == "junction-b-west-assembly-bay"
        assert jb["mode"] == "AUTOMATIC"

        # Duplicate name rejected with 409 Conflict
        dup = self.client.post(
            "/api/junctions",
            {"name": "Junction B — West Assembly Bay"},
            format="json",
        )
        assert dup.status_code == 409

        # Delete Junction B cleanly
        deleted = self.client.delete(f"/api/junctions/{jb['id']}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True

        # Cannot delete the last remaining junction (junction-a)
        last_del = self.client.delete("/api/junctions/junction-a")
        assert last_del.status_code == 409

    def test_idempotent_telemetry_and_malformed_payload_rejection(self) -> None:
        # Malformed payload -> 400
        bad = self.client.post(
            "/api/telemetry/events",
            {
                "event_id": "",
                "direction": "NORTH_EAST",
                "event_type": "VEHICLE_ARRIVED",
                "vehicle_id": "v-1",
                "vehicle_type": "TRUCK",
                "sequence_no": 0,
            },
            format="json",
        )
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "VALIDATION_ERROR"

        payload = {
            "event_id": "evt-idem-001",
            "junction_id": "junction-a",
            "direction": "NORTH",
            "event_type": "VEHICLE_ARRIVED",
            "vehicle_id": "truck-101",
            "vehicle_type": "TRUCK",
            "sequence_no": 1,
            "timestamp": timezone.now().isoformat(),
        }
        first = self.client.post("/api/telemetry/events", payload, format="json")
        assert first.status_code == 200
        assert first.json()["deduplicated"] is False
        assert first.json()["junction"]["queues"]["NORTH"] == 1

        # Exact duplicate event_id -> idempotent 200 OK, queue unchanged!
        second = self.client.post("/api/telemetry/events/", payload, format="json")
        assert second.status_code == 200
        assert second.json()["deduplicated"] is True
        assert second.json()["status"] == "DUPLICATE_IGNORED"
        assert second.json()["junction"]["queues"]["NORTH"] == 1

    def test_out_of_order_telemetry_and_non_negative_queue_via_api(self) -> None:
        now = timezone.now()
        # Clear seq=5 arrives BEFORE arrive seq=4
        r1 = self.client.post(
            "/api/telemetry/events",
            {
                "event_id": "ooo-clear-5",
                "junction_id": "junction-a",
                "direction": "EAST",
                "event_type": "VEHICLE_CLEARED",
                "vehicle_id": "fork-55",
                "vehicle_type": "FORKLIFT",
                "sequence_no": 5,
                "timestamp": now.isoformat(),
            },
            format="json",
        )
        assert r1.status_code == 200
        assert r1.json()["junction"]["queues"]["EAST"] == 0

        r2 = self.client.post(
            "/api/telemetry/events",
            {
                "event_id": "ooo-arrive-4",
                "junction_id": "junction-a",
                "direction": "EAST",
                "event_type": "VEHICLE_ARRIVED",
                "vehicle_id": "fork-55",
                "vehicle_type": "FORKLIFT",
                "sequence_no": 4,
                "timestamp": (now - timedelta(seconds=2)).isoformat(),
            },
            format="json",
        )
        assert r2.status_code == 200
        assert r2.json()["status"] == "STALE_SEQUENCE_IGNORED"
        assert r2.json()["junction"]["queues"]["EAST"] == 0

    def test_controller_manual_ack_delayed_ack_nack_and_recovery(self) -> None:
        # 1. Switch controller sim mode to MANUAL_ACK
        r_mode = self.client.post(
            "/api/junctions/junction-a/commands",
            {
                "command_type": "SET_CONTROLLER_SIM_MODE",
                "sim_mode": "MANUAL_ACK",
            },
            format="json",
        )
        assert r_mode.status_code == 200

        # 2. Request MANUAL_GREEN for NORTH -> desired=GREEN, actual=RED (diverged!)
        r_cmd = self.client.post(
            "/api/junctions/junction-a/commands",
            {
                "command_type": "MANUAL_GREEN_REQUEST",
                "direction": "NORTH",
                "duration_seconds": 45,
            },
            format="json",
        )
        assert r_cmd.status_code == 200
        j_state = r_cmd.json()["junction"]
        assert j_state["is_state_diverged"] is True
        assert j_state["desired_signals"]["NORTH"] == "GREEN"
        assert j_state["actual_signals"]["NORTH"] == "RED"

        # 3. Non-blocking DELAYED_ACK returns 202 immediately without sleep()
        t_start = time.perf_counter()
        r_delay = self.client.post(
            "/api/controller/ack",
            {
                "junction_id": "junction-a",
                "ack_type": "DELAYED_ACK",
                "delay_seconds": 1.5,
            },
            format="json",
        )
        elapsed_ms = (time.perf_counter() - t_start) * 1000.0
        assert r_delay.status_code == 202
        assert elapsed_ms < 500.0  # Proves zero blocking sleep() in HTTP handler!
        assert r_delay.json()["junction"]["is_state_diverged"] is True

        # Advance virtual clock by 1.6s via tick_junction -> syncs actual_signals = desired_signals
        ticked = InterlockApplicationService.tick_junction(
            "junction-a", now=timezone.now() + timedelta(seconds=1.6)
        )
        assert ticked is not None
        assert ticked["is_state_diverged"] is False
        assert ticked["actual_signals"]["NORTH"] == "GREEN"

        # 4. Simulate PLC NACK -> enters DEGRADED FAIL_SAFE (desired = ALL_RED)
        r_nack = self.client.post(
            "/api/controller/ack",
            {
                "junction_id": "junction-a",
                "ack_type": "NACK",
                "reason": "Simulated relay contactor fault on Bay North",
            },
            format="json",
        )
        assert r_nack.status_code == 200
        deg = r_nack.json()["junction"]
        assert deg["mode"] == "DEGRADED"
        assert deg["controller_status"] == "NACKED"
        assert all(v == "RED" for v in deg["desired_signals"].values())

        # Manual green must be rejected in DEGRADED mode
        r_blocked = self.client.post(
            "/api/junctions/junction-a/commands",
            {"command_type": "MANUAL_GREEN_REQUEST", "direction": "EAST"},
            format="json",
        )
        assert r_blocked.status_code == 409

        # Recover from DEGRADED -> back to AUTOMATIC
        r_rec = self.client.post(
            "/api/junctions/junction-a/commands",
            {"command_type": "RECOVER_DEGRADED"},
            format="json",
        )
        assert r_rec.status_code == 200
        assert r_rec.json()["junction"]["mode"] == "AUTOMATIC"

    def test_filterable_and_immutable_audit_history(self) -> None:
        self.client.post(
            "/api/telemetry/events",
            {
                "event_id": "audit-evt-1",
                "junction_id": "junction-a",
                "direction": "SOUTH",
                "event_type": "VEHICLE_ARRIVED",
                "vehicle_id": "emp-77",
                "vehicle_type": "EMPLOYEE_VEHICLE",
                "sequence_no": 1,
                "timestamp": timezone.now().isoformat(),
            },
            format="json",
        )
        hist = self.client.get(
            "/api/junctions/junction-a/history?event_type=VEHICLE_ARRIVED&direction=SOUTH"
        )
        assert hist.status_code == 200
        results = hist.json()["results"]
        assert len(results) >= 1
        assert all(r["event_type"] == "VEHICLE_ARRIVED" and r["direction"] == "SOUTH" for r in results)

        # Verify immutability: updating or deleting an AuditLog row is strictly forbidden
        log_row = AuditLog.objects.first()
        assert log_row is not None
        log_row.message = "Tampered message"
        with pytest.raises(PermissionDenied):
            log_row.save()
        with pytest.raises(PermissionDenied):
            log_row.delete()

    def test_crash_recovery_mid_transition(self) -> None:
        t0 = timezone.now()
        # Start NS_GREEN via North arrival
        self.client.post(
            "/api/telemetry/events",
            {
                "event_id": "crash-1",
                "junction_id": "junction-a",
                "direction": "NORTH",
                "event_type": "VEHICLE_ARRIVED",
                "vehicle_id": "fork-1",
                "vehicle_type": "FORKLIFT",
                "sequence_no": 1,
                "timestamp": t0.isoformat(),
            },
            format="json",
        )
        # Emergency arrives EAST -> transitions junction into NS_YELLOW clearance
        self.client.post(
            "/api/telemetry/events",
            {
                "event_id": "crash-emg-2",
                "junction_id": "junction-a",
                "direction": "EAST",
                "event_type": "VEHICLE_ARRIVED",
                "vehicle_id": "emg-2",
                "vehicle_type": "EMERGENCY",
                "sequence_no": 1,
                "timestamp": (t0 + timedelta(seconds=1)).isoformat(),
            },
            format="json",
        )
        snap_mid = InterlockApplicationService.get_junction_snapshot("junction-a")
        assert snap_mid["phase_step"] == "NS_YELLOW"

        # Simulate container restart mid-NS_YELLOW: recover_after_crash inspects & logs recovery
        recovered_count = InterlockApplicationService.recover_after_crash(
            now=t0 + timedelta(seconds=2)
        )
        assert recovered_count >= 1

        # Advance past 5s YELLOW deadline -> advances cleanly to ALL_RED_TO_EW
        after_yellow = InterlockApplicationService.tick_junction(
            "junction-a", now=t0 + timedelta(seconds=6.5)
        )
        assert after_yellow is not None
        assert after_yellow["phase_step"] == "ALL_RED_TO_EW"

    def test_auto_ack_actuation_latency_mode(self, settings) -> None:
        """Verifies PLC_AUTO_ACK_DELAY_MS=350 schedules non-blocking hardware relay lag."""
        settings.PLC_AUTO_ACK_DELAY_MS = 350
        t0 = timezone.now()
        resp = self.client.post(
            "/api/telemetry/events",
            {
                "event_id": "relay-lag-1",
                "junction_id": "junction-a",
                "direction": "NORTH",
                "event_type": "VEHICLE_ARRIVED",
                "vehicle_id": "trk-lag-1",
                "vehicle_type": "TRUCK",
                "sequence_no": 1,
                "timestamp": t0.isoformat(),
            },
            format="json",
        )
        assert resp.status_code == 200
        # Immediately after command, desired=GREEN while actual=RED (350ms physical relay lag)
        assert resp.json()["junction"]["is_state_diverged"] is True

        # After 400ms tick, simulated PLC hardware confirms actual_signals == desired_signals
        synced = InterlockApplicationService.tick_junction(
            "junction-a", now=t0 + timedelta(milliseconds=400)
        )
        assert synced is not None
        assert synced["is_state_diverged"] is False
        assert synced["actual_signals"]["NORTH"] == "GREEN"


@pytest.mark.django_db(transaction=True)
def test_concurrent_burst_race_condition_safety() -> None:
    """Fires 8 simultaneous conflicting requests across threads against PostgreSQL SELECT FOR UPDATE."""
    if connection.vendor == "sqlite":
        pytest.skip("Multi-threaded SELECT ... FOR UPDATE stress test runs on PostgreSQL.")

    InterlockApplicationService.seed_default_junctions()
    now_iso = timezone.now().isoformat()

    burst_tasks = [
        ("POST", "/api/telemetry/events", {
            "event_id": "stress-dup-id",
            "junction_id": "junction-a",
            "direction": "NORTH",
            "event_type": "VEHICLE_ARRIVED",
            "vehicle_id": "stress-truck-n1",
            "vehicle_type": "TRUCK",
            "sequence_no": 1,
            "timestamp": now_iso,
        }),
        # Exact duplicate of stress-dup-id fired at the same millisecond!
        ("POST", "/api/telemetry/events", {
            "event_id": "stress-dup-id",
            "junction_id": "junction-a",
            "direction": "NORTH",
            "event_type": "VEHICLE_ARRIVED",
            "vehicle_id": "stress-truck-n1",
            "vehicle_type": "TRUCK",
            "sequence_no": 1,
            "timestamp": now_iso,
        }),
        ("POST", "/api/telemetry/events", {
            "event_id": "stress-south-1",
            "junction_id": "junction-a",
            "direction": "SOUTH",
            "event_type": "VEHICLE_ARRIVED",
            "vehicle_id": "stress-fork-s1",
            "vehicle_type": "FORKLIFT",
            "sequence_no": 1,
            "timestamp": now_iso,
        }),
        ("POST", "/api/telemetry/events", {
            "event_id": "stress-east-1",
            "junction_id": "junction-a",
            "direction": "EAST",
            "event_type": "VEHICLE_ARRIVED",
            "vehicle_id": "stress-emp-e1",
            "vehicle_type": "EMPLOYEE_VEHICLE",
            "sequence_no": 1,
            "timestamp": now_iso,
        }),
        ("POST", "/api/telemetry/events", {
            "event_id": "stress-west-emg",
            "junction_id": "junction-a",
            "direction": "WEST",
            "event_type": "VEHICLE_ARRIVED",
            "vehicle_id": "stress-ambulance-w1",
            "vehicle_type": "EMERGENCY",
            "sequence_no": 1,
            "timestamp": now_iso,
        }),
        ("POST", "/api/telemetry/events", {
            "event_id": "stress-ghost-clear",
            "junction_id": "junction-a",
            "direction": "EAST",
            "event_type": "VEHICLE_CLEARED",
            "vehicle_id": "unknown-ghost-vehicle",
            "vehicle_type": "TRUCK",
            "sequence_no": 1,
            "timestamp": now_iso,
        }),
        ("POST", "/api/junctions/junction-a/commands", {
            "command_type": "MANUAL_GREEN_REQUEST",
            "direction": "NORTH",
            "duration_seconds": 30,
        }),
    ]

    def fire(item):
        method, url, body = item
        connections.close_all()
        c = APIClient()
        try:
            resp = c.post(url, body, format="json")
            return resp.status_code, resp.json()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(burst_tasks)) as pool:
        outcomes = list(pool.map(fire, burst_tasks))

    # Zero 500 Internal Server Errors! (Manual request returns either 200 if before emergency or 409 if after)
    for code, data in outcomes:
        assert code in (200, 409), f"Unexpected status {code}: {data}"

    snap = InterlockApplicationService.get_junction_snapshot("junction-a")
    assert snap["queues"] == {"NORTH": 1, "SOUTH": 1, "EAST": 1, "WEST": 1}
    assert snap["mode"] == "EMERGENCY"
    assert snap["emergency_target_axis"] == "EW"

    # Verify every single recorded AuditLog snapshot obeys Safety Invariant #1 (No Conflicting Greens)
    for log in AuditLog.objects.filter(junction_id="junction-a"):
        for field_name in ("desired_signals", "actual_signals"):
            raw = log.after_state.get(field_name)
            if raw:
                sig_map = {Direction(d): SignalColor(c) for d, c in raw.items()}
                assert not has_conflicting_non_red_signals(sig_map), (
                    f"Safety Invariant violated in AuditLog #{log.id} ({field_name}): {raw}"
                )

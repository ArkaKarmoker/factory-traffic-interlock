"""Pure domain entities, value objects, and command/event contracts."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .enums import (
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
    VehicleQueueStatus,
    VehicleType,
)

SignalMap = dict[Direction, SignalColor]


def make_all_red_signals() -> SignalMap:
    return {
        Direction.NORTH: SignalColor.RED,
        Direction.SOUTH: SignalColor.RED,
        Direction.EAST: SignalColor.RED,
        Direction.WEST: SignalColor.RED,
    }


def signals_for_phase_step(step: PhaseStep) -> SignalMap:
    signals = make_all_red_signals()
    if step == PhaseStep.NS_GREEN:
        signals[Direction.NORTH] = SignalColor.GREEN
        signals[Direction.SOUTH] = SignalColor.GREEN
    elif step == PhaseStep.NS_YELLOW:
        signals[Direction.NORTH] = SignalColor.YELLOW
        signals[Direction.SOUTH] = SignalColor.YELLOW
    elif step == PhaseStep.EW_GREEN:
        signals[Direction.EAST] = SignalColor.GREEN
        signals[Direction.WEST] = SignalColor.GREEN
    elif step == PhaseStep.EW_YELLOW:
        signals[Direction.EAST] = SignalColor.YELLOW
        signals[Direction.WEST] = SignalColor.YELLOW
    # ALL_RED_TO_EW, ALL_RED_TO_NS, and SAFE_ALL_RED remain ALL_RED.
    return signals


def serialize_signals(signals: SignalMap) -> dict[str, str]:
    return {direction.value: color.value for direction, color in signals.items()}


@dataclass(frozen=True)
class TimingConfig:
    yellow_seconds: float = 5.0
    all_red_seconds: float = 2.0
    min_green_seconds: float = 6.0
    max_green_seconds: float = 12.0
    early_switch_empty_green_seconds: float = 3.0
    ack_timeout_seconds: float = 6.0
    default_manual_seconds: float = 60.0
    max_manual_seconds: float = 180.0
    starvation_threshold_seconds: float = 30.0
    default_delayed_ack_seconds: float = 2.5


@dataclass
class VehicleRecord:
    """Tracks per-vehicle monotonic sequence state to handle out-of-order telemetry safely."""

    vehicle_id: str
    vehicle_type: VehicleType
    direction: Direction
    last_sequence_no: int
    status: VehicleQueueStatus
    arrived_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class TelemetryInput:
    event_id: str
    junction_id: str
    direction: Direction
    event_type: TelemetryEventType
    vehicle_id: str
    vehicle_type: VehicleType
    sequence_no: int
    timestamp: datetime


@dataclass(frozen=True)
class OperatorCommandInput:
    command_type: CommandType
    direction: Direction | None = None
    axis: Axis | None = None
    duration_seconds: float | None = None
    sim_mode: ControllerSimMode | None = None
    operator_id: str = "operator-console"
    reason: str = ""

    @property
    def resolved_axis(self) -> Axis | None:
        if self.axis is not None:
            return self.axis
        if self.direction is not None:
            return self.direction.axis
        return None


@dataclass(frozen=True)
class ControllerFeedbackInput:
    ack_type: ControllerAckType
    command_id: str | None = None
    delay_seconds: float | None = None
    reported_signals: SignalMap | None = None
    reason: str = ""


@dataclass(frozen=True)
class ControllerCommand:
    command_id: str
    junction_id: str
    target_step: PhaseStep
    desired_signals: SignalMap
    issued_at: datetime
    ack_deadline_at: datetime


@dataclass(frozen=True)
class AuditRecord:
    event_type: str
    mode: OperatingMode
    actor: str
    message: str
    direction: Direction | None = None
    before_state: dict[str, Any] = field(default_factory=dict)
    after_state: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DirectionScore:
    direction: Direction
    queue_size: int
    priority_sum: float
    oldest_wait_seconds: float
    starvation_bonus: float
    emergency_count: int
    total_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "direction": self.direction.value,
            "queue_size": self.queue_size,
            "priority_sum": round(self.priority_sum, 2),
            "oldest_wait_seconds": round(self.oldest_wait_seconds, 2),
            "starvation_bonus": round(self.starvation_bonus, 2),
            "emergency_count": self.emergency_count,
            "total_score": round(self.total_score, 2),
        }


@dataclass(frozen=True)
class ScoreReport:
    direction_scores: dict[Direction, DirectionScore]
    ns_score: float
    ew_score: float
    ns_emergency_count: int
    ew_emergency_count: int
    recommended_axis: Axis | None
    emergency_axis: Axis | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "directions": {d.value: s.to_dict() for d, s in self.direction_scores.items()},
            "ns_score": round(self.ns_score, 2),
            "ew_score": round(self.ew_score, 2),
            "ns_emergency_count": self.ns_emergency_count,
            "ew_emergency_count": self.ew_emergency_count,
            "recommended_axis": self.recommended_axis.value if self.recommended_axis else None,
            "emergency_axis": self.emergency_axis.value if self.emergency_axis else None,
        }


@dataclass
class JunctionState:
    junction_id: str
    name: str
    mode: OperatingMode = OperatingMode.AUTOMATIC
    phase_step: PhaseStep = PhaseStep.SAFE_ALL_RED
    desired_signals: SignalMap = field(default_factory=make_all_red_signals)
    actual_signals: SignalMap = field(default_factory=make_all_red_signals)
    phase_started_at: datetime | None = None
    phase_deadline_at: datetime | None = None
    pending_command_id: str | None = None
    ack_deadline_at: datetime | None = None
    scheduled_ack_at: datetime | None = None
    scheduled_ack_command_id: str | None = None
    manual_target_axis: Axis | None = None
    manual_target_direction: Direction | None = None
    manual_override_expires_at: datetime | None = None
    emergency_target_axis: Axis | None = None
    degraded_reason: str | None = None
    controller_status: ControllerStatus = ControllerStatus.ONLINE
    controller_sim_mode: ControllerSimMode = ControllerSimMode.AUTO_ACK
    last_served_axis: Axis | None = None
    vehicles: dict[str, VehicleRecord] = field(default_factory=dict)
    config: TimingConfig = field(default_factory=TimingConfig)

    def clone(self) -> JunctionState:
        return deepcopy(self)

    @property
    def is_state_diverged(self) -> bool:
        return self.desired_signals != self.actual_signals

    def waiting_vehicles_for(self, direction: Direction) -> list[VehicleRecord]:
        items = [
            v
            for v in self.vehicles.values()
            if v.status == VehicleQueueStatus.WAITING and v.direction == direction
        ]
        items.sort(key=lambda v: (v.arrived_at, v.vehicle_id))
        return items

    def queue_counts(self) -> dict[Direction, int]:
        return {d: len(self.waiting_vehicles_for(d)) for d in Direction}

    def snapshot_dict(self) -> dict[str, Any]:
        counts = self.queue_counts()
        return {
            "mode": self.mode.value,
            "phase_step": self.phase_step.value,
            "desired_signals": serialize_signals(self.desired_signals),
            "actual_signals": serialize_signals(self.actual_signals),
            "is_state_diverged": self.is_state_diverged,
            "controller_status": self.controller_status.value,
            "controller_sim_mode": self.controller_sim_mode.value,
            "pending_command_id": self.pending_command_id,
            "degraded_reason": self.degraded_reason,
            "queues": {d.value: c for d, c in counts.items()},
        }


@dataclass(frozen=True)
class DomainRejectionError(Exception):
    """Domain rule rejection (e.g., invalid operator command in EMERGENCY/DEGRADED mode)."""

    code: str
    message: str
    http_status: int = 409


@dataclass(frozen=True)
class StepResult:
    state: JunctionState
    controller_command: ControllerCommand | None = None
    audit_records: list[AuditRecord] = field(default_factory=list)
    outcome: str = "APPLIED"

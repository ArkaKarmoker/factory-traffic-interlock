"""Core domain enumerations for the Factory Floor Traffic & Bay Interlock System."""

from __future__ import annotations

from enum import Enum


class Axis(str, Enum):
    NS = "NS"
    EW = "EW"

    @property
    def opposing(self) -> Axis:
        return Axis.EW if self == Axis.NS else Axis.NS

    @property
    def directions(self) -> tuple[Direction, Direction]:
        if self == Axis.NS:
            return (Direction.NORTH, Direction.SOUTH)
        return (Direction.EAST, Direction.WEST)


class Direction(str, Enum):
    NORTH = "NORTH"
    SOUTH = "SOUTH"
    EAST = "EAST"
    WEST = "WEST"

    @property
    def axis(self) -> Axis:
        if self in (Direction.NORTH, Direction.SOUTH):
            return Axis.NS
        return Axis.EW


class SignalColor(str, Enum):
    RED = "RED"
    YELLOW = "YELLOW"
    GREEN = "GREEN"


class OperatingMode(str, Enum):
    AUTOMATIC = "AUTOMATIC"
    MANUAL = "MANUAL"
    EMERGENCY = "EMERGENCY"
    DEGRADED = "DEGRADED"


class PhaseStep(str, Enum):
    """Explicit state-machine steps enforcing GREEN -> YELLOW (5s) -> ALL_RED (2s) -> GREEN."""

    NS_GREEN = "NS_GREEN"
    NS_YELLOW = "NS_YELLOW"
    ALL_RED_TO_EW = "ALL_RED_TO_EW"
    EW_GREEN = "EW_GREEN"
    EW_YELLOW = "EW_YELLOW"
    ALL_RED_TO_NS = "ALL_RED_TO_NS"
    SAFE_ALL_RED = "SAFE_ALL_RED"

    @property
    def active_green_axis(self) -> Axis | None:
        if self == PhaseStep.NS_GREEN:
            return Axis.NS
        if self == PhaseStep.EW_GREEN:
            return Axis.EW
        return None

    @property
    def is_clearance(self) -> bool:
        return self in (
            PhaseStep.NS_YELLOW,
            PhaseStep.ALL_RED_TO_EW,
            PhaseStep.EW_YELLOW,
            PhaseStep.ALL_RED_TO_NS,
        )


class VehicleType(str, Enum):
    EMERGENCY = "EMERGENCY"
    TRUCK = "TRUCK"
    FORKLIFT = "FORKLIFT"
    EMPLOYEE_VEHICLE = "EMPLOYEE_VEHICLE"

    @property
    def priority_weight(self) -> float:
        weights = {
            VehicleType.EMERGENCY: 1000.0,
            VehicleType.TRUCK: 10.0,
            VehicleType.FORKLIFT: 5.0,
            VehicleType.EMPLOYEE_VEHICLE: 2.0,
        }
        return weights[self]


class TelemetryEventType(str, Enum):
    VEHICLE_ARRIVED = "VEHICLE_ARRIVED"
    VEHICLE_CLEARED = "VEHICLE_CLEARED"


class VehicleQueueStatus(str, Enum):
    WAITING = "WAITING"
    CLEARED = "CLEARED"


class CommandType(str, Enum):
    MANUAL_GREEN_REQUEST = "MANUAL_GREEN_REQUEST"
    RETURN_TO_AUTOMATIC = "RETURN_TO_AUTOMATIC"
    RECOVER_DEGRADED = "RECOVER_DEGRADED"
    SET_CONTROLLER_SIM_MODE = "SET_CONTROLLER_SIM_MODE"


class ControllerStatus(str, Enum):
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    NACKED = "NACKED"
    TIMEOUT = "TIMEOUT"


class ControllerSimMode(str, Enum):
    AUTO_ACK = "AUTO_ACK"
    MANUAL_ACK = "MANUAL_ACK"
    OFFLINE = "OFFLINE"


class ControllerAckType(str, Enum):
    ACK = "ACK"
    NACK = "NACK"
    OFFLINE = "OFFLINE"
    DELAYED_ACK = "DELAYED_ACK"
    ONLINE = "ONLINE"

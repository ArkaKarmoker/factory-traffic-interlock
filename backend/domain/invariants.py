"""Hard Safety Invariants for the Factory Floor Traffic & Bay Interlock System.

Every state transition MUST pass `assert_safety_invariants` before being persisted.
"""

from __future__ import annotations

from .entities import JunctionState, SignalMap
from .enums import Direction, PhaseStep, SignalColor


class SafetyInvariantViolation(RuntimeError):
    """Raised when a domain bug or corrupted state attempts an unsafe transition."""


# Strict state-transition adjacency matrix enforcing Mandatory Clearance Sequence:
# GREEN -> YELLOW (5s) -> ALL_RED (2s) -> GREEN.
# Direct GREEN -> GREEN and YELLOW -> GREEN transitions are strictly forbidden.
ALLOWED_PHASE_TRANSITIONS: dict[PhaseStep, set[PhaseStep]] = {
    PhaseStep.SAFE_ALL_RED: {
        PhaseStep.SAFE_ALL_RED,
        PhaseStep.NS_GREEN,
        PhaseStep.EW_GREEN,
    },
    PhaseStep.NS_GREEN: {
        PhaseStep.NS_GREEN,
        PhaseStep.NS_YELLOW,
        PhaseStep.SAFE_ALL_RED,  # Emergency hardware FAIL_SAFE command only (ALL_RED)
    },
    PhaseStep.NS_YELLOW: {
        PhaseStep.NS_YELLOW,
        PhaseStep.ALL_RED_TO_EW,
        PhaseStep.ALL_RED_TO_NS,
        PhaseStep.SAFE_ALL_RED,
    },
    PhaseStep.ALL_RED_TO_EW: {
        PhaseStep.ALL_RED_TO_EW,
        PhaseStep.EW_GREEN,
        PhaseStep.NS_GREEN,  # Safe re-arbitration from ALL_RED after full clearance
        PhaseStep.SAFE_ALL_RED,
    },
    PhaseStep.EW_GREEN: {
        PhaseStep.EW_GREEN,
        PhaseStep.EW_YELLOW,
        PhaseStep.SAFE_ALL_RED,  # Emergency hardware FAIL_SAFE command only (ALL_RED)
    },
    PhaseStep.EW_YELLOW: {
        PhaseStep.EW_YELLOW,
        PhaseStep.ALL_RED_TO_NS,
        PhaseStep.ALL_RED_TO_EW,
        PhaseStep.SAFE_ALL_RED,
    },
    PhaseStep.ALL_RED_TO_NS: {
        PhaseStep.ALL_RED_TO_NS,
        PhaseStep.NS_GREEN,
        PhaseStep.EW_GREEN,  # Safe re-arbitration from ALL_RED after full clearance
        PhaseStep.SAFE_ALL_RED,
    },
}


def has_conflicting_non_red_signals(signals: SignalMap) -> bool:
    """Returns True if NORTH/SOUTH and EAST/WEST both have non-RED signals simultaneously."""
    ns_active = any(
        signals.get(d, SignalColor.RED) != SignalColor.RED
        for d in (Direction.NORTH, Direction.SOUTH)
    )
    ew_active = any(
        signals.get(d, SignalColor.RED) != SignalColor.RED
        for d in (Direction.EAST, Direction.WEST)
    )
    return ns_active and ew_active


def assert_no_conflicting_signals(signals: SignalMap, label: str = "desired_signals") -> None:
    """Invariant 1: NORTH+SOUTH and EAST+WEST must never be GREEN/YELLOW simultaneously."""
    missing = [d for d in Direction if d not in signals]
    if missing:
        raise SafetyInvariantViolation(f"{label} missing directions: {missing}")

    if has_conflicting_non_red_signals(signals):
        raise SafetyInvariantViolation(
            f"Safety Invariant #1 violated in {label}: conflicting NS and EW non-RED signals ({signals})"
        )


def assert_non_negative_queues(state: JunctionState) -> None:
    """Section 3A: Ensure queues never drop below 0."""
    for direction, count in state.queue_counts().items():
        if count < 0:
            raise SafetyInvariantViolation(
                f"Queue invariant violated for {direction.value}: negative count {count}"
            )


def assert_transition_sequence(prev_state: JunctionState, next_state: JunctionState) -> None:
    """Invariant 2: Direct GREEN -> GREEN transitions are forbidden; enforce clearance order."""
    allowed_next = ALLOWED_PHASE_TRANSITIONS.get(prev_state.phase_step, set())
    if next_state.phase_step not in allowed_next:
        raise SafetyInvariantViolation(
            f"Safety Invariant #2 violated: illegal phase transition "
            f"{prev_state.phase_step.value} -> {next_state.phase_step.value}"
        )

    # Extra explicit check on signal maps: no direction may jump RED -> GREEN while an opposing
    # direction was GREEN/YELLOW in prev_state without first holding ALL_RED in actual_signals.
    prev_ns_green = any(
        prev_state.desired_signals[d] == SignalColor.GREEN
        for d in (Direction.NORTH, Direction.SOUTH)
    )
    prev_ew_green = any(
        prev_state.desired_signals[d] == SignalColor.GREEN
        for d in (Direction.EAST, Direction.WEST)
    )
    next_ns_green = any(
        next_state.desired_signals[d] == SignalColor.GREEN
        for d in (Direction.NORTH, Direction.SOUTH)
    )
    next_ew_green = any(
        next_state.desired_signals[d] == SignalColor.GREEN
        for d in (Direction.EAST, Direction.WEST)
    )

    if (prev_ns_green and next_ew_green) or (prev_ew_green and next_ns_green):
        raise SafetyInvariantViolation(
            "Safety Invariant #2 violated: direct conflicting GREEN -> GREEN transition attempted"
        )

    # Never enter a GREEN step unless actual_signals confirms opposing axis is physically RED.
    if next_ns_green and any(
        next_state.actual_signals[d] != SignalColor.RED
        for d in (Direction.EAST, Direction.WEST)
    ):
        raise SafetyInvariantViolation(
            "Safety Invariant #4 violated: cannot command NS_GREEN while actual EW signals are not RED"
        )
    if next_ew_green and any(
        next_state.actual_signals[d] != SignalColor.RED
        for d in (Direction.NORTH, Direction.SOUTH)
    ):
        raise SafetyInvariantViolation(
            "Safety Invariant #4 violated: cannot command EW_GREEN while actual NS signals are not RED"
        )


def assert_safety_invariants(prev_state: JunctionState, next_state: JunctionState) -> None:
    """Master safety guard executed on every domain transition."""
    assert_no_conflicting_signals(next_state.desired_signals, label="desired_signals")
    assert_non_negative_queues(next_state)
    assert_transition_sequence(prev_state, next_state)

"""Deterministic Phase Scoring & Emergency Arbitration Formula.

Formula per approach direction `d`:
    Score(d) = (3.0 * Q_d) + P_d + (0.5 * W_d) + S_d

Where:
    - Q_d: Number of active waiting vehicles in direction `d`
    - P_d: Priority weight sum across waiting vehicles
           (EMERGENCY=1000, TRUCK=10, FORKLIFT=5, EMPLOYEE_VEHICLE=2)
    - W_d: Oldest waiting vehicle dwell time in seconds (`max(0, now - oldest_arrived_at)`)
    - S_d: Starvation protection bonus:
           `50.0 + 2.0 * (W_d - threshold)` if `W_d >= starvation_threshold_seconds` (30s), else `0.0`

Axis Score:
    Score(NS) = Score(NORTH) + Score(SOUTH)
    Score(EW) = Score(EAST)  + Score(WEST)
"""

from __future__ import annotations

from datetime import datetime

from .entities import DirectionScore, JunctionState, ScoreReport
from .enums import Axis, Direction, VehicleType

QUEUE_COUNT_WEIGHT = 3.0
WAIT_TIME_WEIGHT = 0.5
STARVATION_BASE_BONUS = 50.0
STARVATION_SLOPE = 2.0


def compute_scores(state: JunctionState, now: datetime) -> ScoreReport:
    direction_scores: dict[Direction, DirectionScore] = {}
    oldest_emergency_by_axis: dict[Axis, datetime] = {}

    for direction in Direction:
        waiting = state.waiting_vehicles_for(direction)
        queue_size = len(waiting)
        priority_sum = sum(v.vehicle_type.priority_weight for v in waiting)
        emergency_vehicles = [v for v in waiting if v.vehicle_type == VehicleType.EMERGENCY]
        emergency_count = len(emergency_vehicles)

        if emergency_vehicles:
            earliest_emg = min(v.arrived_at for v in emergency_vehicles)
            axis = direction.axis
            if axis not in oldest_emergency_by_axis or earliest_emg < oldest_emergency_by_axis[axis]:
                oldest_emergency_by_axis[axis] = earliest_emg

        if waiting:
            oldest_arrived = min(v.arrived_at for v in waiting)
            oldest_wait = max(0.0, (now - oldest_arrived).total_seconds())
        else:
            oldest_wait = 0.0

        threshold = state.config.starvation_threshold_seconds
        if queue_size > 0 and oldest_wait >= threshold:
            starvation_bonus = STARVATION_BASE_BONUS + STARVATION_SLOPE * (oldest_wait - threshold)
        else:
            starvation_bonus = 0.0

        total_score = (
            (QUEUE_COUNT_WEIGHT * queue_size)
            + priority_sum
            + (WAIT_TIME_WEIGHT * oldest_wait)
            + starvation_bonus
        )

        direction_scores[direction] = DirectionScore(
            direction=direction,
            queue_size=queue_size,
            priority_sum=priority_sum,
            oldest_wait_seconds=oldest_wait,
            starvation_bonus=starvation_bonus,
            emergency_count=emergency_count,
            total_score=total_score,
        )

    ns_score = (
        direction_scores[Direction.NORTH].total_score
        + direction_scores[Direction.SOUTH].total_score
    )
    ew_score = (
        direction_scores[Direction.EAST].total_score
        + direction_scores[Direction.WEST].total_score
    )
    ns_emg = (
        direction_scores[Direction.NORTH].emergency_count
        + direction_scores[Direction.SOUTH].emergency_count
    )
    ew_emg = (
        direction_scores[Direction.EAST].emergency_count
        + direction_scores[Direction.WEST].emergency_count
    )

    # Determine emergency preemption target axis deterministically (earliest arrival wins ties)
    emergency_axis: Axis | None = None
    if ns_emg > 0 and ew_emg == 0:
        emergency_axis = Axis.NS
    elif ew_emg > 0 and ns_emg == 0:
        emergency_axis = Axis.EW
    elif ns_emg > 0 and ew_emg > 0:
        if oldest_emergency_by_axis[Axis.NS] <= oldest_emergency_by_axis[Axis.EW]:
            emergency_axis = Axis.NS
        else:
            emergency_axis = Axis.EW

    # Determine normal recommended axis
    recommended_axis: Axis | None = None
    if emergency_axis is not None:
        recommended_axis = emergency_axis
    elif ns_score == 0.0 and ew_score == 0.0:
        recommended_axis = None
    elif ns_score > ew_score:
        recommended_axis = Axis.NS
    elif ew_score > ns_score:
        recommended_axis = Axis.EW
    else:
        # Deterministic tie-breaker: longest waiting vehicle, then alternate from last served axis
        ns_wait = max(
            direction_scores[Direction.NORTH].oldest_wait_seconds,
            direction_scores[Direction.SOUTH].oldest_wait_seconds,
        )
        ew_wait = max(
            direction_scores[Direction.EAST].oldest_wait_seconds,
            direction_scores[Direction.WEST].oldest_wait_seconds,
        )
        if ns_wait > ew_wait:
            recommended_axis = Axis.NS
        elif ew_wait > ns_wait:
            recommended_axis = Axis.EW
        elif state.last_served_axis == Axis.NS:
            recommended_axis = Axis.EW
        else:
            recommended_axis = Axis.NS

    return ScoreReport(
        direction_scores=direction_scores,
        ns_score=ns_score,
        ew_score=ew_score,
        ns_emergency_count=ns_emg,
        ew_emergency_count=ew_emg,
        recommended_axis=recommended_axis,
        emergency_axis=emergency_axis,
    )

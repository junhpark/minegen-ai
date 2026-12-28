"""E2 (rule 234) — the per-task and per-object detail of a capacity result:
the rows the reproduction script writes and the tests read.

State boundaries and release days are RE-DERIVED from the task windows — a
constrained result never carries the baseline's transitions or its
``releaseDay``. The binding of a state to a task boundary is the one below;
it is checked against the verified baseline first (``state_boundary_problem``),
so a schedule whose persisted transitions it does not reproduce is refused
instead of being re-timed on a guess.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from minegen.analysis.capacity.projection import CapacityProblem, Windows
from minegen.analysis.capacity.queue import Assigned, CapacityInputError
from minegen.scheduling.integrity import same_day

__all__ = [
    "STATE_BOUNDARY",
    "cycle_releases",
    "state_boundaries",
    "state_boundary_problem",
    "task_rows",
]

#: object state → (the production task type, 0 = its start / 1 = its end)
#: that enters it. One binding for every registered method: each method uses
#: the subset of states its objects have (rule 84).
STATE_BOUNDARY: Final[Mapping[str, tuple[str, int]]] = {
    "DEVELOPING": ("STOPE_PREPARATION", 0),
    "ACTIVE": ("STOPING", 0),
    "MINED": ("STOPING", 1),
    "VOID": ("MUCKING", 1),
    "BACKFILLED": ("BACKFILL", 1),
    "CLOSED": ("CURE_BACKFILL", 1),
}


def state_boundaries(
    problem: CapacityProblem, windows: Windows
) -> dict[str, tuple[tuple[str, float], ...]]:
    """Production object id → its (state, day) transitions under ``windows``,
    in the order of the object's own state machine."""
    out: dict[str, tuple[tuple[str, float], ...]] = {}
    for unit, persisted in problem.baseline_transitions.items():
        own = problem.unit_tasks.get(unit, {})
        rows: list[tuple[str, float]] = []
        for state, _day in persisted:
            binding = STATE_BOUNDARY.get(state)
            if binding is None or binding[0] not in own:
                raise CapacityInputError(
                    f"{unit} enters {state}: no task boundary is registered for that state"
                )
            rows.append((state, windows[own[binding[0]]][binding[1]]))
        out[unit] = tuple(rows)
    return out


def cycle_releases(problem: CapacityProblem, windows: Windows) -> dict[str, float]:
    """PANEL_LIFT_V2 cycle id → ``releaseDay`` = the end of the cycle's CURE."""
    return {c.cycle_id: windows[c.cure_task_id][1] for c in problem.cycles}


def state_boundary_problem(problem: CapacityProblem) -> str | None:
    """Why the binding above does NOT reproduce the verified baseline (its
    persisted transitions and release days); ``None`` when it does."""
    try:
        derived = state_boundaries(problem, problem.baseline)
    except CapacityInputError as err:
        return str(err)
    if set(derived) != set(problem.unit_tasks):
        return "the state timelines do not cover the production objects exactly"
    for unit, rows in derived.items():
        for (state, day), (_state, persisted) in zip(
            rows, problem.baseline_transitions[unit], strict=True
        ):
            if not same_day(day, persisted):
                return (
                    f"{unit} enters {state} on day {persisted!r}; its task boundary is "
                    f"on day {day!r}"
                )
    for cycle_id, day in cycle_releases(problem, problem.baseline).items():
        if not same_day(day, problem.baseline_release[cycle_id]):
            return (
                f"{cycle_id} is released on day {problem.baseline_release[cycle_id]!r}, not {day!r}"
            )
    return None


def task_rows(problem: CapacityProblem, assigned: Mapping[str, Assigned]) -> list[dict[str, Any]]:
    """One row per task, by id: both windows, the slot and what it waited
    for. ``shiftDays`` is against the baseline start; ``directWaitDays`` is
    the wait for a slot only."""
    rows: list[dict[str, Any]] = []
    for task in sorted(problem.tasks, key=lambda t: t.id):
        a = assigned[task.id]
        rows.append(
            {
                "taskId": task.id,
                "taskType": task.task_type,
                "development": task.development,
                "durationDays": task.duration_days,
                "baselineStartDay": task.baseline_start,
                "baselineEndDay": task.baseline_end,
                "readyDay": a.ready_day,
                "startDay": a.start_day,
                "endDay": a.end_day,
                "group": a.group,
                "slot": a.slot,
                "slotPredecessor": a.slot_predecessor,
                "slotPredecessorEndDay": a.slot_predecessor_end,
                "latestDependency": a.latest_dependency,
                "directWaitDays": a.direct_wait_days,
                "shiftDays": a.start_day - task.baseline_start,
                "continues": a.continues,
            }
        )
    return rows

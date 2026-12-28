"""E2 (rule 234) — what a set of task windows says: milestones, use of the limits,
the unfilled backlog, the binding path and the quantities per year.

Every function takes the problem and ONE set of windows (the verified
baseline or the constrained result) and is applied to both, so a figure and
its counterpart are always computed the same way. Windows are half-open
``[startDay, endDay)``; at one instant an end is processed before a start.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from minegen.analysis.capacity.projection import CapacityProblem, Windows
from minegen.analysis.capacity.queue import GROUP_OF_TASK_TYPE, GROUPS, Assigned
from minegen.scheduling.integrity import DAY_ABS_TOLERANCE

__all__ = [
    "YEAR_DAYS",
    "backlog",
    "binding_path",
    "group_use",
    "max_concurrent",
    "milestones",
    "yearly_quantities",
]

#: the reporting year of the schedule tables (the discounting year of the
#: cashflow is the existing 365.25-day rule and is not this constant)
YEAR_DAYS: Final = 365.0
_PREP, _STOPING, _MUCKING = "STOPE_PREPARATION", "STOPING", "MUCKING"
_BACKFILL, _CURE = "BACKFILL", "CURE_BACKFILL"
#: report categories of the binding path, in order
PATH_CATEGORIES: Final = ("development", "preparation", "stoping", "mucking", "backfill", "cure")
_CATEGORY_OF_TYPE: Final = {
    _PREP: "preparation",
    _STOPING: "stoping",
    _MUCKING: "mucking",
    _BACKFILL: "backfill",
    _CURE: "cure",
}


def max_concurrent(
    windows: Iterable[tuple[float, float]], weights: Iterable[float] | None = None
) -> tuple[float, float | None]:
    """The largest total weight (default: the count) open at once on
    half-open windows, and the first day it is reached."""
    events: list[tuple[float, int, float]] = []
    weight_list = None if weights is None else list(weights)
    for index, (start, end) in enumerate(windows):
        if end > start:
            weight = 1.0 if weight_list is None else weight_list[index]
            events.append((start, 1, weight))
            events.append((end, 0, -weight))
    events.sort(key=lambda e: (e[0], e[1]))  # at one instant: ends (0) before starts (1)
    running = best = 0.0
    at: float | None = None
    for day, _order, change in events:
        running += change
        if running > best + 1e-12:
            best, at = running, day
    return best, at


def _of_type(problem: CapacityProblem, task_type: str) -> list[str]:
    return [t.id for t in problem.tasks if t.task_type == task_type and not t.development]


def milestones(problem: CapacityProblem, windows: Windows) -> dict[str, float | None]:
    """``None`` where the schedule has no such task (Room & Pillar has no
    BACKFILL / CURE)."""

    def starts(task_type: str) -> list[float]:
        return [windows[i][0] for i in _of_type(problem, task_type)]

    def ends(task_type: str) -> list[float]:
        return [windows[i][1] for i in _of_type(problem, task_type)]

    end_day = max((w[1] for w in windows.values()), default=0.0)
    last_mucking = max(ends(_MUCKING), default=None)
    return {
        "firstStopingStart": min(starts(_STOPING), default=None),
        "firstMuckingEnd": min(ends(_MUCKING), default=None),
        "lastMuckingEnd": last_mucking,
        "lastBackfillEnd": max(ends(_BACKFILL), default=None),
        "lastCureEnd": max(ends(_CURE), default=None),
        "endDay": end_day,
        "daysAfterLastMucking": None if last_mucking is None else end_day - last_mucking,
    }


@dataclass(frozen=True)
class GroupUse:
    group: str
    task_count: int
    baseline_max_concurrent: int
    constrained_max_concurrent: int
    #: the largest summed effective rate at once (t/day, m³/day); ``None``
    #: for preparation, which has no rate
    constrained_max_rate: float | None
    busy_slot_days: float
    slots_used: int
    waited_task_count: int
    direct_wait_days_total: float
    direct_wait_days_max: float
    longest_wait_task_id: str | None
    #: busy slot-days ÷ (limit × days from the first production PREP to the
    #: schedule end); ``None`` without tasks or without that period
    occupancy: float | None
    occupancy_period_days: float | None


def group_use(
    problem: CapacityProblem,
    limits: Mapping[str, int],
    assigned: Mapping[str, Assigned],
    rates: Mapping[str, float],
) -> list[GroupUse]:
    """``rates``: task id → the task's own effective rate (its basis rate)."""
    constrained = {tid: (a.start_day, a.end_day) for tid, a in assigned.items()}
    prep_starts = [constrained[i][0] for i in _of_type(problem, _PREP)]
    end_day = max((w[1] for w in constrained.values()), default=0.0)
    period = end_day - min(prep_starts) if prep_starts else None
    out: list[GroupUse] = []
    for group in GROUPS:
        ids = [
            t.id
            for t in problem.tasks
            if not t.development and GROUP_OF_TASK_TYPE.get(t.task_type) == group
        ]
        busy = math.fsum(constrained[i][1] - constrained[i][0] for i in ids)
        waits = [(assigned[i].direct_wait_days, i) for i in ids]
        waited = [(w, i) for w, i in waits if w > DAY_ABS_TOLERANCE]
        longest = min(waited, key=lambda x: (-x[0], x[1]), default=None)
        rate: float | None = None
        if group != "preparation" and ids:
            rate = max_concurrent((constrained[i] for i in ids), (rates[i] for i in ids))[0]
        occupancy: float | None = None
        if ids and period is not None and period > 0.0:
            occupancy = busy / (limits[group] * period)
        out.append(
            GroupUse(
                group=group,
                task_count=len(ids),
                baseline_max_concurrent=round(max_concurrent(problem.baseline[i] for i in ids)[0]),
                constrained_max_concurrent=round(max_concurrent(constrained[i] for i in ids)[0]),
                constrained_max_rate=rate,
                busy_slot_days=busy,
                slots_used=len({assigned[i].slot for i in ids}),
                waited_task_count=len(waited),
                direct_wait_days_total=math.fsum(w for w, _ in waited),
                direct_wait_days_max=longest[0] if longest else 0.0,
                longest_wait_task_id=longest[1] if longest else None,
                occupancy=occupancy,
                occupancy_period_days=period if ids else None,
            )
        )
    return out


def backlog(problem: CapacityProblem, windows: Windows) -> dict[str, Any] | None:
    """The unfilled backlog of ONE set of windows; ``None`` when the method
    schedules no BACKFILL (Room & Pillar).

    Objects: every production object is unfilled on
    ``[MUCKING.endDay, BACKFILL.endDay)`` — an object being filled counts.
    Volume: an object's backfill volume is added when its MUCKING ends and
    drawn down linearly over its own BACKFILL window; the maximum of that
    piecewise-linear curve is at a breakpoint. A PLANNED-backlog estimate: no
    threshold stops mining here and no opening, interference or stability
    limit is applied."""
    objects: list[tuple[str, float, float, float, float]] = []
    for unit, by_type in problem.unit_tasks.items():
        if _MUCKING in by_type and _BACKFILL in by_type and unit in problem.backfill_m3:
            muck_end = windows[by_type[_MUCKING]][1]
            fill_start, fill_end = windows[by_type[_BACKFILL]]
            objects.append((unit, muck_end, fill_start, fill_end, problem.backfill_m3[unit]))
    if not objects:
        return None
    count, count_day = max_concurrent((o[1], o[3]) for o in objects)
    wait, waited_unit = min(((o[2] - o[1], o[0]) for o in objects), key=lambda x: (-x[0], x[1]))
    # volume: +V at the MUCKING end, −V/duration per day over the BACKFILL
    jumps: dict[float, float] = {}
    slope_changes: dict[float, float] = {}
    for _unit, muck_end, fill_start, fill_end, volume in objects:
        jumps[muck_end] = jumps.get(muck_end, 0.0) + volume
        if fill_end > fill_start:
            rate = volume / (fill_end - fill_start)
            slope_changes[fill_start] = slope_changes.get(fill_start, 0.0) + rate
            slope_changes[fill_end] = slope_changes.get(fill_end, 0.0) - rate
        else:  # pragma: no cover - a verified BACKFILL has a positive duration
            jumps[fill_end] = jumps.get(fill_end, 0.0) - volume
    level = drain = peak = 0.0
    peak_day: float | None = None
    previous: float | None = None
    for day in sorted(set(jumps) | set(slope_changes)):
        if previous is not None:
            level -= drain * (day - previous)
        level += jumps.get(day, 0.0)
        drain += slope_changes.get(day, 0.0)
        if level > peak:
            peak, peak_day = level, day
        previous = day
    result: dict[str, Any] = {
        "objectCount": len(objects),
        "maxUnfilledObjects": round(count),
        "maxUnfilledObjectsDay": count_day,
        "maxWaitBeforeFillDays": wait,
        "maxWaitBeforeFillObjectId": waited_unit,
        "maxUnfilledVolumeM3": peak,
        "maxUnfilledVolumeDay": peak_day,
        "totalVolumeM3": math.fsum(o[4] for o in objects),
        "residualVolumeM3": level,
        "maxUnfilledCycles": None,
        "maxUnfilledCyclesDay": None,
    }
    if problem.cycles:
        by_unit = {o[0]: o for o in objects}
        spans = [
            (min(by_unit[c][1] for c in cycle.cut_ids), max(by_unit[c][3] for c in cycle.cut_ids))
            for cycle in problem.cycles
        ]
        cycles, cycles_day = max_concurrent(spans)
        result.update(maxUnfilledCycles=round(cycles), maxUnfilledCyclesDay=cycles_day)
    return result


def binding_path(problem: CapacityProblem, assigned: Mapping[str, Assigned]) -> dict[str, Any]:
    """Why the constrained schedule ends when it does: from the last-ending
    task, walk back through the predecessor that ended last — an ORIGINAL
    dependency or the task that held the slot before. Ties prefer the
    original dependency, then the smallest id. Each task starts exactly when
    the chosen predecessor ends, so the durations on the path add up to the
    end day: a slot predecessor's duration IS the wait behind it and is
    never added a second time."""
    by_id = {t.id: t for t in problem.tasks}
    if not assigned:
        return {"endDay": 0.0, "taskCount": 0, "daysByCategory": {}, "unitLinks": {}}
    current: str | None = min(assigned, key=lambda i: (-assigned[i].end_day, i))
    days = dict.fromkeys(PATH_CATEGORIES, 0.0)
    links = dict.fromkeys(GROUPS, 0)
    count = 0
    target = current
    end_day = assigned[current].end_day if current else 0.0
    first_start = 0.0
    while current is not None:
        task, a = by_id[current], assigned[current]
        category = "development" if task.development else _CATEGORY_OF_TYPE[task.task_type]
        days[category] += a.end_day - a.start_day
        count += 1
        first_start = a.start_day
        candidates: list[tuple[float, int, str]] = [
            (assigned[d].end_day, 0, d) for d in task.dependencies
        ]
        if a.slot_predecessor is not None:
            candidates.append((assigned[a.slot_predecessor].end_day, 1, a.slot_predecessor))
        if not candidates:
            break
        # the latest end; then the original dependency; then the smallest id
        best = min(candidates, key=lambda c: (-c[0], c[1], c[2]))
        if best[1] == 1 and a.group is not None and best[2] not in task.dependencies:
            links[a.group] += 1
        current = best[2]
    total = math.fsum(days.values())
    return {
        "targetTaskId": target,
        "endDay": end_day,
        "taskCount": count,
        "daysByCategory": days,
        "sumOfCategories": total,
        "startDayOfFirstTask": first_start,
        "unitLinks": links,
        "reconciles": math.isclose(total + first_start, end_day, rel_tol=1e-9, abs_tol=1e-6),
    }


def yearly_quantities(
    problem: CapacityProblem, windows: Windows, end_day: float
) -> list[dict[str, Any]]:
    """Stoped and mucked tonnes and backfilled m³ per 365-day year from day
    0, each task's quantity spread linearly over its own window. The last
    year is flagged when it is partial."""
    years = max(1, math.ceil(end_day / YEAR_DAYS - 1e-12))
    rows: list[dict[str, Any]] = [
        {
            "year": index + 1,
            "startDay": index * YEAR_DAYS,
            "endDay": min((index + 1) * YEAR_DAYS, end_day),
            "partial": (index + 1) * YEAR_DAYS > end_day + 1e-9,
            "stopedTonnes": 0.0,
            "muckedTonnes": 0.0,
            "backfilledM3": 0.0,
        }
        for index in range(years)
    ]
    sources: Sequence[tuple[str, str, Mapping[str, float]]] = (
        ("stopedTonnes", _STOPING, problem.tonnes),
        ("muckedTonnes", _MUCKING, problem.tonnes),
        ("backfilledM3", _BACKFILL, problem.backfill_m3),
    )
    for key, task_type, quantities in sources:
        for unit, by_type in problem.unit_tasks.items():
            if task_type not in by_type or unit not in quantities:
                continue
            start, end = windows[by_type[task_type]]
            if end <= start:
                continue
            first = int(start // YEAR_DAYS)
            last = min(years - 1, int((end - 1e-12) // YEAR_DAYS))
            for index in range(first, last + 1):
                low, high = max(start, index * YEAR_DAYS), min(end, (index + 1) * YEAR_DAYS)
                if high > low:
                    rows[index][key] += quantities[unit] * (high - low) / (end - start)
    return rows

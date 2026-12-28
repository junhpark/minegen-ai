"""Self-consistency of a persisted ``timeline.json`` (PR #65 review B2).

The timeline builder derives the document's summary from its own solved task
list::

    startDay            = 0
    endDay              = metrics.endDay = max(tasks[].endDay)
    metrics.taskCount   = len(tasks)
    metrics.developmentTaskCount = tasks with targetKind DEVELOPMENT
    metrics.stopeTaskCount       = the other tasks   (Longhole — no production block)
    metrics.productionTaskCount  = the other tasks   (every other method)
    metrics.firstStopingDay      = the earliest STOPING start (None without one)

A stored document is READ, not trusted: every consumer that turns the summary
into a number — the fixed operating cost of ``endDay − startDay`` days, the
bucket count of a cashflow, the exported schedule extent — must not be handed
a summary that its tasks do not carry. ``timeline_summary_failure`` re-derives
the summary from the task list ALONE and compares; it never substitutes a
value (the last MUCKING or CURE is not "the end day" — the latest task end
is) and it repairs nothing.

It is a pure function of the raw camelCase document, applied where a timeline
is re-read (``services/artifact_reader.py`` — every route that reads
``timeline.json``) and analysed (``analysis/integrity.verify_timeline``).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from minegen.scheduling.models import TimelinePayload

__all__ = [
    "DAY_ABS_TOLERANCE",
    "DAY_REL_TOLERANCE",
    "same_day",
    "timeline_summary_failure",
    "timeline_summary_failure_of",
]

#: agreement of two schedule days (the ONE day tolerance of the schedule
#: contracts — ``mining/methods/fill_cycle_contract.py`` uses these values)
DAY_ABS_TOLERANCE: Final = 1e-9
DAY_REL_TOLERANCE: Final = 1e-12

_TAG: Final = "timeline summary"


def same_day(a: float, b: float) -> bool:
    return (
        math.isfinite(a)
        and math.isfinite(b)
        and math.isclose(a, b, rel_tol=DAY_REL_TOLERANCE, abs_tol=DAY_ABS_TOLERANCE)
    )


def _number(value: Any) -> float | None:
    """A finite JSON number as a float; ``None`` for anything else (a bool is
    not a day)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def timeline_summary_failure(timeline: Mapping[str, Any]) -> str | None:
    """``None`` when the summary of a SUCCESS timeline is the summary of its
    own tasks (a FAILED timeline carries no schedule and is not judged);
    otherwise the first disagreement, naming the declared and the re-derived
    value."""
    if timeline.get("status") != "SUCCESS":
        return None
    tasks = timeline.get("tasks")
    if not isinstance(tasks, Sequence) or isinstance(tasks, str | bytes):
        return f"{_TAG}: a SUCCESS timeline carries no task list"
    latest = 0.0
    development = 0
    stoping_starts: list[float] = []
    for task in tasks:
        if not isinstance(task, Mapping):
            return f"{_TAG}: a task is not an object"
        start, end = _number(task.get("startDay")), _number(task.get("endDay"))
        if start is None or end is None or start < 0.0 or end < start:
            return (
                f"{_TAG}: task {task.get('id')!r} has startDay {task.get('startDay')!r} / "
                f"endDay {task.get('endDay')!r} (finite, 0 ≤ start ≤ end)"
            )
        latest = max(latest, end)
        if task.get("targetKind") == "DEVELOPMENT":
            development += 1
        if task.get("taskType") == "STOPING":
            stoping_starts.append(start)
    start_day = _number(timeline.get("startDay"))
    if start_day is None or not same_day(start_day, 0.0):
        return f"{_TAG}: startDay {timeline.get('startDay')!r} is not day 0"
    end_day = _number(timeline.get("endDay"))
    if end_day is None or not same_day(end_day, latest):
        return (
            f"{_TAG}: endDay {timeline.get('endDay')!r} is not the latest task end "
            f"{latest!r} (max of tasks[].endDay)"
        )
    metrics = timeline.get("metrics")
    if not isinstance(metrics, Mapping):
        return f"{_TAG}: a SUCCESS timeline carries no metrics"
    metrics_end = _number(metrics.get("endDay"))
    if metrics_end is None or not same_day(metrics_end, latest):
        return (
            f"{_TAG}: metrics.endDay {metrics.get('endDay')!r} is not the latest task end "
            f"{latest!r} (max of tasks[].endDay)"
        )
    if _count(metrics.get("taskCount")) != len(tasks):
        return f"{_TAG}: metrics.taskCount {metrics.get('taskCount')!r} ≠ {len(tasks)} tasks"
    if _count(metrics.get("developmentTaskCount")) != development:
        return (
            f"{_TAG}: metrics.developmentTaskCount {metrics.get('developmentTaskCount')!r} ≠ "
            f"{development} development tasks"
        )
    produced = len(tasks) - development
    if timeline.get("production") is None:
        # Longhole: the ``stopes`` block and ``stopeTaskCount`` — no generic
        # production block and no productionTaskCount (rule 196)
        if _count(metrics.get("stopeTaskCount")) != produced:
            return (
                f"{_TAG}: metrics.stopeTaskCount {metrics.get('stopeTaskCount')!r} ≠ "
                f"{produced} stope tasks"
            )
        if metrics.get("productionTaskCount") is not None:
            return (
                f"{_TAG}: metrics.productionTaskCount "
                f"{metrics.get('productionTaskCount')!r} without a production block"
            )
    elif _count(metrics.get("productionTaskCount")) != produced:
        return (
            f"{_TAG}: metrics.productionTaskCount {metrics.get('productionTaskCount')!r} ≠ "
            f"{produced} production tasks"
        )
    elif _count(metrics.get("stopeTaskCount")) != 0:
        return (
            f"{_TAG}: metrics.stopeTaskCount {metrics.get('stopeTaskCount')!r} beside a "
            "production block (expected 0)"
        )
    declared_first = metrics.get("firstStopingDay")
    if not stoping_starts:
        if declared_first is not None:
            return (
                f"{_TAG}: metrics.firstStopingDay {declared_first!r} but the timeline has no "
                "STOPING task"
            )
    else:
        first = _number(declared_first)
        earliest = min(stoping_starts)
        if first is None or not same_day(first, earliest):
            return (
                f"{_TAG}: metrics.firstStopingDay {declared_first!r} is not the earliest "
                f"STOPING start {earliest!r}"
            )
    return None


def timeline_summary_failure_of(timeline: TimelinePayload) -> str | None:
    """:func:`timeline_summary_failure` for a typed payload (an in-memory
    schedule, or a re-read one whose raw document is not at hand) — the same
    comparison over the fields it reads, without serializing the payload."""
    metrics = timeline.metrics
    return timeline_summary_failure(
        {
            "status": timeline.status,
            "startDay": timeline.start_day,
            "endDay": timeline.end_day,
            "tasks": [
                {
                    "id": t.id,
                    "startDay": t.start_day,
                    "endDay": t.end_day,
                    "targetKind": t.target_kind,
                    "taskType": t.task_type.value,
                }
                for t in timeline.tasks
            ],
            "metrics": None
            if metrics is None
            else {
                "endDay": metrics.end_day,
                "taskCount": metrics.task_count,
                "developmentTaskCount": metrics.development_task_count,
                "stopeTaskCount": metrics.stope_task_count,
                "productionTaskCount": metrics.production_task_count,
                "firstStopingDay": metrics.first_stoping_day,
            },
            "production": None if timeline.production is None else {},
        }
    )

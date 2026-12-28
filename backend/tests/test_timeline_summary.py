"""PR #65 review B2 — the summary of a ``timeline.json`` is the summary of
its own tasks (``scheduling/integrity.py``).

Hand-built documents (no world, no schedule): what the check accepts, and
each thing it refuses with the declared and the re-derived value. The stored
files of the three methods are checked through the API in
``tests/test_analysis_api.py`` and ``tests/test_fill_cycle_e2e.py``.
"""

from __future__ import annotations

import copy
import math
from typing import Any

import pytest

from minegen.mining.methods import fill_cycle_contract
from minegen.scheduling import integrity
from minegen.scheduling.integrity import (
    DAY_ABS_TOLERANCE,
    DAY_REL_TOLERANCE,
    same_day,
    timeline_summary_failure,
    timeline_summary_failure_of,
)
from minegen.scheduling.models import TimelinePayload


def _task(
    task_id: str, task_type: str, kind: str, target: str, start: float, end: float
) -> dict[str, Any]:
    return {
        "id": task_id,
        "taskType": task_type,
        "targetKind": kind,
        "targetId": target,
        "durationDays": end - start,
        "startDay": start,
        "endDay": end,
        "dependencies": [],
        "basis": {
            "quantity": end - start,
            "quantityUnit": "day",
            "rate": 1.0,
            "rateUnit": "day/day",
        },
    }


def _document(kind: str = "CUT") -> dict[str, Any]:
    """Two development tasks and one production unit whose LAST task is the
    cure (day 31) — later than its last mucking (day 22)."""
    tasks = [
        _task("TASK:DEVELOP:RAMP", "DEVELOP_RAMP", "DEVELOPMENT", "EDGE:RAMP", 0.0, 10.0),
        _task("TASK:DEVELOP:XC", "DEVELOP_CROSSCUT", "DEVELOPMENT", "EDGE:XC", 10.0, 14.0),
        _task("TASK:PREP:U", "STOPE_PREPARATION", kind, "U", 14.0, 19.0),
        _task("TASK:STOPING:U", "STOPING", kind, "U", 19.0, 21.0),
        _task("TASK:MUCKING:U", "MUCKING", kind, "U", 21.0, 22.0),
        _task("TASK:BACKFILL:U", "BACKFILL", kind, "U", 22.0, 24.0),
        _task("TASK:CURE:U", "CURE_BACKFILL", kind, "U", 24.0, 31.0),
    ]
    longhole = kind == "STOPE"
    metrics: dict[str, Any] = {
        "taskCount": 7,
        "developmentTaskCount": 2,
        "stopeTaskCount": 5 if longhole else 0,
        "developmentObjectCount": 2,
        "stopeObjectCount": 1 if longhole else 0,
        "totalDevelopmentLength3d": 56.0,
        "totalScheduledTonnes": 2000.0,
        "rampCompletionDay": 10.0,
        "firstStopingDay": 19.0,
        "endDay": 31.0,
    }
    document: dict[str, Any] = {
        "status": "SUCCESS",
        "failureReason": None,
        "sourceRevision": "rev",
        "startDay": 0.0,
        "endDay": 31.0,
        "tasks": tasks,
        "developments": [],
        "stopes": [],
        "metrics": metrics,
    }
    if not longhole:
        metrics.update(productionTaskCount=5, productionObjectCount=1, productionTargetKind=kind)
        document["production"] = {"method": "CUT_AND_FILL", "targetKind": kind, "units": []}
    return document


@pytest.mark.parametrize("kind", ["STOPE", "CUT", "EXTRACTION_UNIT"])
def test_the_summary_of_its_own_tasks_is_accepted(kind: str) -> None:
    """Longhole (``stopeTaskCount``, no production block) and the two methods
    with a production block (``productionTaskCount``) follow their own
    omission rule."""
    assert timeline_summary_failure(_document(kind)) is None


def test_a_failed_timeline_is_not_judged() -> None:
    document = _document()
    document.update(status="FAILED", failureReason="no schedule", endDay=0.0, tasks=[])
    document["metrics"] = None
    assert timeline_summary_failure(document) is None


def _set(path: str, value: Any) -> Any:
    def mutate(document: dict[str, Any]) -> None:
        node = document
        *parents, leaf = path.split(".")
        for key in parents:
            node = node[key]
        node[leaf] = value

    return mutate


def _drop(path: str) -> Any:
    def mutate(document: dict[str, Any]) -> None:
        node = document
        *parents, leaf = path.split(".")
        for key in parents:
            node = node[key]
        del node[leaf]

    return mutate


def _last_task(key: str, value: Any) -> Any:
    def mutate(document: dict[str, Any]) -> None:
        document["tasks"][-1][key] = value

    return mutate


REFUSALS = [
    # the review's reproduction: ONLY the top-level end day moved
    (_set("endDay", 41.0), "endDay 41.0 is not the latest task end 31.0"),
    # the last MUCKING is not the end of a schedule whose cure ends later
    (_set("endDay", 22.0), "endDay 22.0 is not the latest task end 31.0"),
    (_set("metrics.endDay", 41.0), "metrics.endDay 41.0 is not the latest task end 31.0"),
    (_set("metrics.endDay", 22.0), "metrics.endDay 22.0 is not the latest task end 31.0"),
    (_set("startDay", 1.0), "startDay 1.0 is not day 0"),
    (_set("startDay", None), "startDay None is not day 0"),
    (_set("endDay", True), "endDay True is not the latest task end"),
    (_set("endDay", "31.0"), "endDay '31.0' is not the latest task end"),
    (_set("metrics", None), "carries no metrics"),
    (_set("tasks", None), "carries no task list"),
    (_set("metrics.taskCount", 8), "metrics.taskCount 8 ≠ 7 tasks"),
    (_set("metrics.taskCount", 7.0), "metrics.taskCount 7.0 ≠ 7 tasks"),
    (_set("metrics.developmentTaskCount", 3), "metrics.developmentTaskCount 3 ≠ 2"),
    (_set("metrics.productionTaskCount", 4), "metrics.productionTaskCount 4 ≠ 5 production"),
    (_drop("metrics.productionTaskCount"), "metrics.productionTaskCount None ≠ 5 production"),
    (_set("metrics.stopeTaskCount", 5), "metrics.stopeTaskCount 5 beside a production block"),
    (_set("metrics.firstStopingDay", 18.0), "metrics.firstStopingDay 18.0 is not the earliest"),
    (_set("metrics.firstStopingDay", None), "metrics.firstStopingDay None is not the earliest"),
    (_last_task("endDay", float("nan")), "task 'TASK:CURE:U' has startDay 24.0 / endDay nan"),
    (_last_task("endDay", float("inf")), "task 'TASK:CURE:U' has startDay 24.0 / endDay inf"),
    (_last_task("endDay", 23.0), "task 'TASK:CURE:U' has startDay 24.0 / endDay 23.0"),
    (_last_task("startDay", -1.0), "task 'TASK:CURE:U' has startDay -1.0"),
    (_last_task("endDay", None), "task 'TASK:CURE:U' has startDay 24.0 / endDay None"),
]


@pytest.mark.parametrize(("mutate", "fragment"), REFUSALS)
def test_a_summary_its_tasks_do_not_carry_is_refused(mutate: Any, fragment: str) -> None:
    document = _document()
    mutate(document)
    failure = timeline_summary_failure(document)
    assert failure is not None and failure.startswith("timeline summary: ")
    assert fragment in failure


def test_longhole_counts_its_production_tasks_as_stope_tasks() -> None:
    document = _document("STOPE")
    document["metrics"]["stopeTaskCount"] = 4
    assert "metrics.stopeTaskCount 4 ≠ 5 stope tasks" in str(timeline_summary_failure(document))
    document = _document("STOPE")
    document["metrics"]["productionTaskCount"] = 5
    assert "without a production block" in str(timeline_summary_failure(document))


def test_a_timeline_without_stoping_declares_no_first_stoping_day() -> None:
    document = _document()
    document["tasks"] = document["tasks"][:2]
    document.update(endDay=14.0)
    document["metrics"].update(
        taskCount=2, productionTaskCount=0, endDay=14.0, firstStopingDay=None
    )
    assert timeline_summary_failure(document) is None
    document["metrics"]["firstStopingDay"] = 19.0
    assert "has no STOPING task" in str(timeline_summary_failure(document))


def test_the_day_tolerance_absorbs_a_round_trip_and_nothing_else() -> None:
    """ONE day tolerance for every schedule contract: the fill-cycle contract
    re-exports these values."""
    assert (DAY_ABS_TOLERANCE, DAY_REL_TOLERANCE) == (1e-9, 1e-12)
    assert fill_cycle_contract.DAY_ABS_TOLERANCE is integrity.DAY_ABS_TOLERANCE
    assert fill_cycle_contract.DAY_REL_TOLERANCE is integrity.DAY_REL_TOLERANCE
    assert same_day(31.0, math.nextafter(31.0, 32.0))
    assert not same_day(31.0, 31.0 + 1e-6)
    assert not same_day(float("nan"), float("nan"))
    document = _document()
    document["endDay"] = math.nextafter(31.0, 32.0)
    assert timeline_summary_failure(document) is None
    document["endDay"] = 31.0 + 1e-6
    assert timeline_summary_failure(document) is not None


@pytest.mark.parametrize("kind", ["STOPE", "CUT"])
def test_the_typed_entry_is_the_same_comparison(kind: str) -> None:
    document = _document(kind)
    payload = TimelinePayload.model_validate(document)
    assert timeline_summary_failure_of(payload) is None
    for mutate, fragment in (
        (_set("endDay", 41.0), "endDay 41.0 is not the latest task end 31.0"),
        (_set("metrics.taskCount", 8), "metrics.taskCount 8 ≠ 7 tasks"),
        (_set("metrics.firstStopingDay", 18.0), "is not the earliest STOPING start 19.0"),
    ):
        broken = copy.deepcopy(document)
        mutate(broken)
        failure = timeline_summary_failure_of(TimelinePayload.model_validate(broken))
        assert failure is not None and fragment in failure

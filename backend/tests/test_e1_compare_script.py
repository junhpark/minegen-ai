"""E1 — the INDEPENDENT recheck of ``scripts/e1_compare_cut_fill_cycles.py``.

The comparison script recomputes a schedule from the task list and its
dependencies alone and walks the critical path back from the last-ending
task. These tests pin that routine on the hand calculation of the directive
(T1) and on deliberately broken task lists — it must agree with the real
scheduler on a real schedule and must refuse what is not a schedule, without
ever calling the scheduler itself.
"""

from __future__ import annotations

import copy
import importlib.util
import inspect
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.fill_cycle_support import (
    T1_SCHEDULE,
    cf_scenario,
    fill_cycle,
    schedule_synthetic,
    synthetic_cut_fill,
)

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "e1_compare_cut_fill_cycles.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("e1_compare", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _documents(fill: dict[str, Any] | None, **kw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """A synthetic production document and the raw task list of its real
    schedule (``timeline.json`` task form)."""
    production = synthetic_cut_fill(fill=fill, **kw)
    scheduled = schedule_synthetic(production, cf_scenario(fill=fill, schedule=T1_SCHEDULE))
    assert not isinstance(scheduled, str), scheduled
    tasks = [
        t.model_dump(mode="json", by_alias=True)
        for t in sorted(scheduled.tasks.values(), key=lambda t: t.id)
    ]
    cycles = (
        [
            {
                "cycleId": c.cycle_id,
                "cemented": c.cemented,
                "cureTaskId": c.cure_task_id,
                "prepTaskId": c.prep_task_id,
                "cutIds": list(c.unit_ids),
            }
            for c in scheduled.spec.cycles
        ]
        if scheduled.spec.cycles is not None
        else None
    )
    block: dict[str, Any] = {"method": "CUT_AND_FILL", "targetKind": "CUT", "units": []}
    if cycles is not None:
        block.update(fillCycleMode="PANEL_LIFT_V2", fillCycles=cycles)
    end = max(t["endDay"] for t in tasks)
    timeline = {
        "tasks": tasks,
        "production": block,
        "endDay": end,
        "metrics": {"rampCompletionDay": 0.0},
    }
    return production, timeline


def test_the_recheck_reads_only_the_task_list(script: ModuleType) -> None:
    """No scheduler, no plan: the two routines import nothing from minegen."""
    for fn in (script.recheck_schedule, script.critical_path):
        source = inspect.getsource(fn)
        assert "minegen" not in source and "solve_earliest_start" not in source


@pytest.mark.parametrize(
    ("fill", "levels", "end", "by_category"),
    [
        # directive T1, V1 plain: two cuts × (5 + 1 + 1 + 0.5 + 7) = 29 days
        (
            None,
            ("L01", "L02"),
            29.0,
            {
                "preparation": 10.0,
                "stoping": 2.0,
                "mucking": 2.0,
                "backfill": 1.0,
                "curePlain": 14.0,
                "cureCemented": 0.0,
            },
        ),
        # directive T1, V2 plain: 5 + 2 + 2 + 1 + 7 = 17 days
        (
            fill_cycle(5.0),
            ("L01", "L02"),
            17.0,
            {
                "preparation": 5.0,
                "stoping": 2.0,
                "mucking": 2.0,
                "backfill": 1.0,
                "curePlain": 7.0,
                "cureCemented": 0.0,
            },
        ),
    ],
)
def test_t1_recheck_and_critical_path_decomposition(
    script: ModuleType,
    fill: dict[str, Any] | None,
    levels: tuple[str, ...],
    end: float,
    by_category: dict[str, float],
) -> None:
    production, timeline = _documents(fill, level_ids=levels)
    summary = script.schedule_summary({"stopes": production, "timeline": timeline})
    assert summary["recheck"]["agrees"] and summary["recheck"]["maxAbsDayDifference"] == 0.0
    assert summary["recheck"]["recomputedEndDay"] == pytest.approx(end, abs=1e-12)
    path = summary["criticalPathToEnd"]
    assert path["endDay"] == pytest.approx(end, abs=1e-12)
    assert path["reconciles"] and path["unexplainedGapDays"] == 0.0
    assert path["sumOfCategories"] == pytest.approx(end, abs=1e-12)
    assert path["daysByCategory"]["development"] == 0.0
    for key, days in by_category.items():
        assert path["daysByCategory"][key] == pytest.approx(days, abs=1e-12), key
    # the path to the last MUCKING end stops before the fill and the cure
    to_muck = summary["criticalPathToLastMucking"]
    assert to_muck["daysByCategory"]["curePlain"] == (0.0 if fill else 7.0)
    assert to_muck["endDay"] == pytest.approx(9.0 if fill else 21.5, abs=1e-12)
    assert summary["milestones"]["firstStopingStart"] == pytest.approx(5.0)
    assert summary["milestones"]["lastCureEnd"] == pytest.approx(end)
    assert summary["fillCycleCount"] == (1 if fill else 2)
    assert summary["fillCycleMode"] == ("PANEL_LIFT_V2" if fill else "PER_CUT_V1")
    # task-days (a sum over tasks) and elapsed days are different quantities;
    # on ONE serial chain they coincide
    assert summary["productionTaskDays"] == pytest.approx(end)
    assert summary["elapsedDays"] == pytest.approx(end)


def test_cemented_cures_are_classified_from_the_production_artifact(script: ModuleType) -> None:
    for fill in (None, fill_cycle(5.0)):
        production, timeline = _documents(fill, level_ids=("L01", "L02", "L03"))
        summary = script.schedule_summary({"stopes": production, "timeline": timeline})
        days = summary["taskDays"]
        # upper block: a cemented sill mat (28 d per cure); lower block: plain (7 d)
        cures = 2 if fill is None else 1
        assert days["cureCemented"] == pytest.approx(28.0 * cures)
        assert days["curePlain"] == pytest.approx(7.0 * cures)
        assert summary["cementedCureCount"] == cures
        path = summary["criticalPathToEnd"]
        assert path["reconciles"]
        # the lower block's only lift waits for the sill mat above: a vertical gate
        assert path["gatesOnPath"].get("VERTICAL_GATE") == 1


def test_panel_slots_and_concurrency_are_read_from_the_schedule(script: ModuleType) -> None:
    production, timeline = _documents(fill_cycle(5.0), panels=4, lifts=2, max_concurrent=2)
    # the scenario default is two concurrent panels
    summary = script.schedule_summary({"stopes": production, "timeline": timeline})
    assert summary["concurrency"]["maxOpenPanels"] == 2
    assert summary["concurrency"]["maxBackfillTasksAtOnce"] == 2
    assert summary["concurrency"]["maxBackfillRateAtOnce"] == pytest.approx(200.0)
    gates = summary["criticalPathToEnd"]["gatesOnPath"]
    assert gates.get("PANEL_SLOT", 0) >= 1 and gates.get("PANEL_SERIAL", 0) >= 1
    assert summary["criticalPathToEnd"]["reconciles"]
    # four panels in two slots: twice the elapsed days of one panel pair
    assert summary["productionTaskDays"] == pytest.approx(2.0 * summary["elapsedDays"])


def _break_missing(tasks: list[dict[str, Any]]) -> None:
    tasks[-1]["dependencies"].append("TASK:NOWHERE")


def _break_duplicate(tasks: list[dict[str, Any]]) -> None:
    tasks.append(copy.deepcopy(tasks[0]))


def _break_cycle(tasks: list[dict[str, Any]]) -> None:
    first = next(t for t in tasks if t["taskType"] == "STOPE_PREPARATION")
    last = next(t for t in tasks if t["taskType"] == "CURE_BACKFILL")
    first["dependencies"].append(last["id"])


def _break_nan(tasks: list[dict[str, Any]]) -> None:
    tasks[0]["durationDays"] = float("nan")


def _break_negative(tasks: list[dict[str, Any]]) -> None:
    tasks[0]["durationDays"] = -1.0


def _break_twice(tasks: list[dict[str, Any]]) -> None:
    task = next(t for t in tasks if t["dependencies"])
    task["dependencies"].append(task["dependencies"][0])


@pytest.mark.parametrize(
    ("corrupt", "fragment"),
    [
        (_break_missing, "missing task"),
        (_break_duplicate, "duplicate task id"),
        (_break_cycle, "cycle"),
        (_break_nan, "not finite"),
        (_break_negative, "negative"),
        (_break_twice, "twice"),
    ],
)
def test_the_recheck_refuses_what_is_not_a_schedule(
    script: ModuleType, corrupt: Any, fragment: str
) -> None:
    _, timeline = _documents(fill_cycle(5.0))
    corrupt(timeline["tasks"])
    with pytest.raises(script.ScheduleRecheckError) as caught:
        script.recheck_schedule(timeline["tasks"])
    assert fragment in str(caught.value)


def test_the_recheck_reports_a_stored_day_that_is_not_the_recomputed_one(
    script: ModuleType,
) -> None:
    _, timeline = _documents(fill_cycle(5.0))
    cure = next(t for t in timeline["tasks"] if t["taskType"] == "CURE_BACKFILL")
    cure["startDay"] -= 0.5
    cure["endDay"] -= 0.5
    check = script.recheck_schedule(timeline["tasks"])
    assert check["agrees"] is False and check["worstTaskId"] == cure["id"]
    assert check["maxAbsDayDifference"] == pytest.approx(0.5)


def test_yearly_tonnes_are_linear_over_the_task_window(script: ModuleType) -> None:
    task = {"startDay": 300.0, "endDay": 430.0, "basis": {"quantity": 1300.0}}
    years = script.yearly_tonnes([task], [task], 500.0)
    assert [y["year"] for y in years] == [1, 2]
    assert years[0]["stopedTonnes"] == pytest.approx(650.0)  # days 300–365
    assert years[1]["stopedTonnes"] == pytest.approx(650.0)  # days 365–430
    assert years[0]["partial"] is False and years[1]["partial"] is True
    assert sum(y["muckedTonnes"] for y in years) == pytest.approx(1300.0)


def test_the_output_directory_is_never_overwritten(script: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "kept.txt").write_text("existing result", encoding="utf-8")
    with pytest.raises(SystemExit):
        script.main(["--output-dir", str(tmp_path), "--rows", "C1"])
    assert (tmp_path / "kept.txt").read_text(encoding="utf-8") == "existing result"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["kept.txt"]

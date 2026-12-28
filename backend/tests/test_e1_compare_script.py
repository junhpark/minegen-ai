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
import json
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


# --------------------------------------------------------------------------- #
# PR #65 review B3 — a run that verified nothing is never a success
# --------------------------------------------------------------------------- #


def test_b3_a_failure_code_is_the_typed_prefix_of_a_reason(script: ModuleType) -> None:
    code = script.failure_code
    assert code("FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: 84 of 84 fill cycles") == (
        script.NOT_APPLICABLE_CODE
    )
    assert code("FILL_CYCLE_PLAN_INVALID: a cycle is empty") == "FILL_CYCLE_PLAN_INVALID"
    assert code("UNSUPPORTED_STOPING_DIRECTION: UNDERHAND") == "UNSUPPORTED_STOPING_DIRECTION"
    for not_a_code in (
        None,
        "",
        42,
        "the layout has no feasible winner",
        "1 validation error for ScenarioCreate: Input should be greater than 0",
        "POST …/design/production → status FAILED: FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: …",
    ):
        assert code(not_a_code) != script.NOT_APPLICABLE_CODE, not_a_code


def _store_production(store: Path, scenario_id: str, document: Any) -> None:
    derived = store / scenario_id / "derived"
    derived.mkdir(parents=True, exist_ok=True)
    text = document if isinstance(document, str) else json.dumps(document)
    (derived / "stopes.json").write_text(text, encoding="utf-8")


def test_b3_only_the_persisted_typed_strike_limit_failure_is_not_applicable(
    script: ModuleType, tmp_path: Path
) -> None:
    """Which row failed decides nothing, and neither does an exception's
    text: the PERSISTED production result must be a FAILED Cut & Fill
    production whose reason carries the typed code."""
    reason = "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: 84 of 84 fill cycles exceed 30.0 m"
    failed = {"method": "CUT_AND_FILL", "status": "FAILED", "failureReason": reason}
    _store_production(tmp_path, "hit", failed)
    assert script.not_applicable_reason(tmp_path, "hit") == reason
    for sid, document in (
        ("other-code", {**failed, "failureReason": "FILL_CYCLE_PLAN_INVALID: empty cycle"}),
        ("success", {**failed, "status": "SUCCESS"}),
        ("longhole", {**failed, "method": "LONGHOLE_OPEN_STOPING"}),
        ("no-reason", {**failed, "failureReason": None}),
        ("quoted", {**failed, "failureReason": f"production FAILED: {reason}"}),
        ("not-an-object", [failed]),
        ("not-json", "{"),
    ):
        _store_production(tmp_path, sid, document)
        assert script.not_applicable_reason(tmp_path, sid) is None, sid
    assert script.not_applicable_reason(tmp_path, "never-generated") is None


USAGE_ERRORS = [
    # the review's reproduction: C2 with a negative preparation used to be
    # "NOT_APPLICABLE" with exit code 0
    (["--rows", "C2", "--fill-prep-days", "-1"], "preparationDaysPerCycle"),
    (["--rows", "C2", "--fill-prep-days", "0"], "preparationDaysPerCycle"),
    (["--rows", "C2", "--fill-prep-days", "nan"], "preparationDaysPerCycle"),
    (["--rows", "C2", "--fill-prep-days", "inf"], "preparationDaysPerCycle"),
    (["--rows", "C2", "--fill-strike-limit-m", "-60"], "maxCycleStrikeM"),
    (["--rows", "C2", "--fill-strike-limit-m", "inf"], "maxCycleStrikeM"),
    (["--rows", "L,C1", "--fill-prep-days", "-1"], "preparationDaysPerCycle"),
    (["--rows", "L,XX"], "unknown rows"),
    (["--rows", ","], "selects no row"),
    (["--rows", "L", "--sensitivity"], "neither is in --rows"),
    (["--rows", "C1", "--stored-demos", "{missing}"], "is not a directory"),
]


@pytest.mark.parametrize(("arguments", "fragment"), USAGE_ERRORS)
def test_b3_an_invalid_input_is_a_usage_error_before_anything_is_generated(
    script: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    fragment: str,
) -> None:
    def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("nothing may be generated for an invalid input")

    monkeypatch.setattr(script, "generate_rows", never)
    out = tmp_path / "out"
    arguments = [a.replace("{missing}", str(tmp_path / "no-such-dir")) for a in arguments]
    with pytest.raises(SystemExit) as stopped:
        script.main(["--output-dir", str(out), *arguments])
    assert stopped.value.code == script.EXIT_USAGE == 2
    assert fragment in capsys.readouterr().err
    assert not out.exists()  # not even the directory


def _row(agrees: bool = True, mode: str | None = None) -> dict[str, Any]:
    return {
        "schedule": {
            "recheck": {"agrees": agrees},
            "criticalPathToEnd": {"reconciles": True},
            "fillCycleMode": mode,
        }
    }


def _judge(script: ModuleType, **kw: Any) -> tuple[str, list[str], list[str]]:
    defaults: dict[str, Any] = {
        "sensitivity_requested": False,
        "sensitivity": [],
        "failed_checks": [],
        "hashes_identical": None,
        "stored_unchanged": None,
    }
    verdict: tuple[str, list[str], list[str]] = script.judge_run(**{**defaults, **kw})
    return verdict


def test_b3_the_verdict_of_a_run(script: ModuleType) -> None:
    na = {
        "status": "NOT_APPLICABLE",
        "failureCode": script.NOT_APPLICABLE_CODE,
        "reason": "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: …",
    }
    failed = {"status": "FAILED", "reason": "RuntimeError: boom"}
    ok = _row()
    assert _judge(script, labels=["L", "C1"], report={"L": ok, "C1": ok}) == ("PASS", [], [])
    # a requested row that is not in the report
    verdict, problems, _ = _judge(script, labels=["L", "C1"], report={"L": ok})
    assert verdict == "FAILED" and "row C1 was requested and is missing" in problems[0]
    # some rows failed / every row failed (no schedule at all)
    verdict, problems, _ = _judge(script, labels=["L", "C1"], report={"L": failed, "C1": ok})
    assert verdict == "FAILED" and problems == ["row L FAILED: RuntimeError: boom"]
    verdict, problems, _ = _judge(script, labels=["L", "C1"], report={"L": failed, "C1": failed})
    assert verdict == "FAILED" and "no schedule was generated and verified" in problems
    # a not-applicable row is never a pass — with other rows verified, or alone
    verdict, problems, skipped = _judge(script, labels=["C1", "C2"], report={"C1": ok, "C2": na})
    assert (verdict, problems) == ("NOT_APPLICABLE", []) and skipped[0].startswith("row C2")
    verdict, problems, skipped = _judge(script, labels=["C2"], report={"C2": na})
    assert (verdict, problems) == ("NOT_APPLICABLE", [])
    assert "no schedule was generated and verified" in skipped
    # … and it never hides a failure beside it
    verdict, problems, _ = _judge(script, labels=["L", "C2"], report={"L": failed, "C2": na})
    assert verdict == "FAILED" and "no schedule was generated and verified" in problems
    # NOT_APPLICABLE without the typed code is a failure (the pre-review
    # classification "C2 failed → not applicable")
    untyped = {"status": "NOT_APPLICABLE", "reason": "1 validation error for ScenarioCreate"}
    verdict, problems, _ = _judge(script, labels=["C1", "C2"], report={"C1": ok, "C2": untyped})
    assert verdict == "FAILED" and problems[0].startswith("row C2 NOT_APPLICABLE")
    # a schedule that does not agree with the independent recheck
    verdict, problems, _ = _judge(script, labels=["L"], report={"L": _row(agrees=False)})
    assert verdict == "FAILED" and "independent recheck" in problems[0]
    # files that changed
    assert _judge(script, labels=["L"], report={"L": ok}, stored_unchanged=False)[0] == "FAILED"
    assert _judge(script, labels=["L"], report={"L": ok}, stored_missing=["D-longhole"])[0] == (
        "FAILED"
    )


def test_b3_requested_experiments_must_all_have_run(script: ModuleType) -> None:
    report = {"C1": _row(mode="PER_CUT_V1"), "C2": _row(mode="PANEL_LIFT_V2")}

    def cases(label: str, mode: str) -> list[dict[str, Any]]:
        return [
            {
                "row": label,
                "variable": variable,
                "level": level,
                "status": "OK",
                "recheckAgrees": True,
                "criticalPathReconciles": True,
            }
            for variable, level, _ in script.sensitivity_cases(mode)
        ]

    everything = cases("C1", "PER_CUT_V1") + cases("C2", "PANEL_LIFT_V2")
    common: dict[str, Any] = {
        "labels": ["C1", "C2"],
        "report": report,
        "sensitivity_requested": True,
        "hashes_identical": True,
    }
    assert _judge(script, sensitivity=everything, **common) == ("PASS", [], [])
    # one experiment missing; none at all
    verdict, problems, _ = _judge(script, sensitivity=everything[:-1], **common)
    assert verdict == "FAILED" and problems == [
        "experiment C2 methodParameters.cutLengthM x2 was not run"
    ]
    verdict, problems, _ = _judge(script, sensitivity=[], **common)
    assert verdict == "FAILED" and len(problems) == len(everything)
    # a failed experiment, a not-applicable one, a failed check, a changed store
    broken = copy.deepcopy(everything)
    broken[3].update(status="FAILED", reason="schedule FAILED: cycle")
    assert _judge(script, sensitivity=broken, **common)[0] == "FAILED"
    skipped = copy.deepcopy(everything)
    skipped[3].update(
        status="NOT_APPLICABLE",
        failureCode=script.NOT_APPLICABLE_CODE,
        reason="FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: …",
    )
    verdict, problems, not_applicable = _judge(script, sensitivity=skipped, **common)
    assert (verdict, problems) == ("NOT_APPLICABLE", []) and len(not_applicable) == 1
    disagreeing = copy.deepcopy(everything)
    disagreeing[0]["recheckAgrees"] = False
    assert _judge(script, sensitivity=disagreeing, **common)[0] == "FAILED"
    check = [{"check": "C1 maxConcurrentPanels 1", "holds": False}]
    assert _judge(script, sensitivity=everything, failed_checks=check, **common)[0] == "FAILED"
    assert (
        _judge(script, sensitivity=everything, **{**common, "hashes_identical": False})[0]
        == "FAILED"
    )


def _run_with(
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    out: Path,
    rows: str,
    bake: Any,
) -> tuple[int, dict[str, Any], dict[str, Any]]:
    """``main`` with the demo baker's ``bake`` replaced (the application and
    its store are real; nothing is generated)."""
    from minegen.demos.bake import DemoBaker

    monkeypatch.setattr(DemoBaker, "bake", bake)
    code = script.main(["--output-dir", str(out), "--rows", rows])
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))["rows"]
    return code, run, report


def test_b3_an_internal_exception_in_every_row_is_a_failed_run(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The review's second reproduction: ``DemoBaker.bake`` raising for every
    row left zero schedules, "no recheck failure" and exit code 0 — with C2
    reported as not applicable."""

    def boom(self: Any, recipe: Any, **_kw: Any) -> Any:
        raise RuntimeError(f"cannot bake {recipe.id}")

    code, run, report = _run_with(script, monkeypatch, tmp_path / "out", "L,C1,C2", boom)
    assert code == script.EXIT_FAILED == 1
    assert (run["verdict"], run["exitCode"]) == ("FAILED", 1)
    assert {label: row["status"] for label, row in report.items()} == {
        "L": "FAILED",
        "C1": "FAILED",
        "C2": "FAILED",
    }
    assert report["C2"]["reason"] == "RuntimeError: cannot bake e1-c2-cut-fill-panel-lift"
    assert "no schedule was generated and verified" in run["problems"]
    assert run["notApplicable"] == []
    rows = tmp_path / "out" / "rows.csv"  # no verified row: nothing to tabulate
    assert not rows.exists() or not rows.read_text(encoding="utf-8").strip()


def test_b3_another_production_failure_of_c2_is_a_failure_not_a_result(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "out"

    def invalid_plan(self: Any, recipe: Any, **_kw: Any) -> Any:
        _store_production(
            out / "store",
            recipe.id,
            {
                "method": "CUT_AND_FILL",
                "status": "FAILED",
                "failureReason": "FILL_CYCLE_PLAN_INVALID: a cycle is not contiguous",
            },
        )
        raise RuntimeError("POST …/design/production → status FAILED")

    code, run, report = _run_with(script, monkeypatch, out, "C2", invalid_plan)
    assert code == 1 and run["verdict"] == "FAILED"
    assert report["C2"]["status"] == "FAILED" and "failureCode" not in report["C2"]


def test_b3_the_typed_strike_limit_failure_is_not_applicable_and_never_a_pass(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    reason = "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: 84 of 84 fill cycles exceed maxCycleStrikeM"

    def over_the_limit(self: Any, recipe: Any, **_kw: Any) -> Any:
        _store_production(
            out / "store",
            recipe.id,
            {"method": "CUT_AND_FILL", "status": "FAILED", "failureReason": reason},
        )
        raise RuntimeError("POST …/design/production → status FAILED")

    code, run, report = _run_with(script, monkeypatch, out, "C2", over_the_limit)
    assert code == script.EXIT_NOT_APPLICABLE == 3
    assert (run["verdict"], run["exitCode"], run["problems"]) == ("NOT_APPLICABLE", 3, [])
    assert report["C2"]["status"] == "NOT_APPLICABLE"
    assert report["C2"]["failureCode"] == script.NOT_APPLICABLE_CODE
    assert report["C2"]["reason"] == reason
    assert run["notApplicable"][0] == f"row C2: {reason}"

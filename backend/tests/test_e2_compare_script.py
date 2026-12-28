"""E2 (rule 234) — the INDEPENDENT recheck of ``scripts/e2_compare_capacity.py``.

The script holds every comparison against the stored documents with its own
code: an event sweep, a recomputation over the dependencies plus the unit
predecessors, and its own time-event simulation of the declared policy. These
tests pin that code on the hand calculations of the directive (E2-01 … E2-03)
and on deliberately wrong results — it must accept the application's real
answer for the hand mine and refuse every tampered one, without ever calling
the application's queue — and they pin what the script exits with.

FAST: no generation (the real command line is ``test_e2_compare_cli.py``)."""

from __future__ import annotations

import copy
import importlib.util
import inspect
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from minegen.analysis.capacity.builder import evaluate_capacity
from minegen.analysis.capacity.detail import task_rows
from tests import analysis_support as fx
from tests.capacity_support import hand_inputs, hand_timeline, request

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "e2_compare_capacity.py"
GROUPS = ("preparation", "stoping", "mucking", "backfill")


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("e2_compare", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _task(tid: str, task_type: str, duration: float, deps: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "id": tid,
        "taskType": task_type,
        "targetKind": "DEVELOPMENT" if task_type.startswith("DEVELOP") else "STOPE",
        "targetId": tid,
        "durationDays": duration,
        "dependencies": list(deps),
    }


def _limits(**over: int) -> dict[str, int]:
    return {**dict.fromkeys(GROUPS, 1), **over}


# --------------------------------------------------------------------------- #
# the script's own simulation, on the directive's hand calculations
# --------------------------------------------------------------------------- #


def test_the_script_does_not_use_the_application_queue(script: ModuleType) -> None:
    source = inspect.getsource(script)
    for name in ("solve_fifo", "verify_assignment", "capacity.queue", "capacity.verify"):
        assert name not in source, name
    # the recheck functions import nothing of the application at all
    for function in (script.simulate, script.recheck_case, script.backlog_of, script.sweep):
        assert "minegen" not in inspect.getsource(function), function.__name__


def test_e2_01_by_the_scripts_simulation(script: ModuleType) -> None:
    tasks = [_task("A", "STOPING", 3.0), _task("B", "STOPING", 2.0), _task("C", "STOPING", 1.0)]
    assert script.simulate(tasks, _limits(), []) == {
        "A": (0.0, 3.0, 0),
        "B": (3.0, 5.0, 0),
        "C": (5.0, 6.0, 0),
    }
    assert script.simulate(tasks[::-1], _limits(stoping=2), []) == {
        "A": (0.0, 3.0, 0),
        "B": (0.0, 2.0, 1),
        "C": (2.0, 3.0, 1),
    }


def test_e2_02_by_the_scripts_simulation(script: ModuleType) -> None:
    tasks = [
        _task("STOPING:A", "STOPING", 2.0),
        _task("STOPING:B", "STOPING", 2.0),
        _task("MUCKING:A", "MUCKING", 3.0, ("STOPING:A",)),
        _task("MUCKING:B", "MUCKING", 3.0, ("STOPING:B",)),
    ]
    one = script.simulate(tasks, _limits(stoping=2), [])
    assert (one["MUCKING:A"][:2], one["MUCKING:B"][:2]) == ((2.0, 5.0), (5.0, 8.0))
    two = script.simulate(tasks, _limits(stoping=2, mucking=2), [])
    assert two["MUCKING:A"][1] == two["MUCKING:B"][1] == 5.0


def test_e2_03_by_the_scripts_simulation(script: ModuleType) -> None:
    tasks = [
        _task("BACKFILL:A1", "BACKFILL", 1.0),
        _task("BACKFILL:A2", "BACKFILL", 2.0, ("BACKFILL:A1",)),
        _task("BACKFILL:B1", "BACKFILL", 1.0),
        _task("CURE:A", "CURE_BACKFILL", 7.0, ("BACKFILL:A2",)),
        _task("CURE:B", "CURE_BACKFILL", 7.0, ("BACKFILL:B1",)),
    ]
    got = script.simulate(tasks, _limits(), [("BACKFILL:A1", "BACKFILL:A2"), ("BACKFILL:B1",)])
    assert got == {
        "BACKFILL:A1": (0.0, 1.0, 0),
        "BACKFILL:A2": (1.0, 3.0, 0),
        "BACKFILL:B1": (3.0, 4.0, 0),
        "CURE:A": (3.0, 10.0, None),
        "CURE:B": (4.0, 11.0, None),
    }


def test_the_sweep_is_half_open(script: ModuleType) -> None:
    assert script.sweep([(0.0, 2.0), (2.0, 4.0)]) == 1
    assert script.sweep([(0.0, 2.0), (1.0, 3.0), (1.5, 1.75)]) == 3
    assert script.sweep([(1.0, 1.0)]) == 0 and script.sweep([]) == 0


def test_cases_cover_the_table_and_one_limit_at_a_time(script: ModuleType) -> None:
    cases = script.cases_for([4, 11, 8, 9])
    assert cases["baseline-concurrency"] == (4, 11, 8, 9)
    assert [cases[n] for n in ("1-1-1-1", "2-2-2-1", "2-2-2-2", "4-4-4-4")] == [
        (1, 1, 1, 1),
        (2, 2, 2, 1),
        (2, 2, 2, 2),
        (4, 4, 4, 4),
    ]
    assert cases["only-backfill-1"] == (2, 2, 2, 1) and cases["only-stoping-4"] == (2, 4, 2, 2)
    assert len(cases) == 13
    # a group the method does not schedule still gets a positive limit
    assert script.cases_for([1, 1, 1, 0])["baseline-concurrency"] == (1, 1, 1, 1)
    # the reference table is the directive's, to the printed 1e-6 days
    assert script.REFERENCE_END_DAYS["2-2-2-1"] == {
        "L": 4349.415813,
        "C1": 32833.274434,
        "C2": 14252.379120,
    }
    assert script.REFERENCE_L_UNFILLED_STOPES == {"2-2-2-1": 63, "2-2-2-2": 2}


# --------------------------------------------------------------------------- #
# the recheck on the hand mine: the real answer holds, a wrong one does not
# --------------------------------------------------------------------------- #


def _case(
    *limits: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, int], list[dict[str, Any]], dict[str, Any]]:
    evaluation = evaluate_capacity(hand_inputs(), request(*limits))
    assert evaluation.problem is not None and evaluation.assigned is not None
    rows = task_rows(evaluation.problem, evaluation.assigned)
    payload = evaluation.payload.model_dump(mode="json", by_alias=True)
    stopes = fx.stopes_doc()
    for stope in stopes["stopes"]:
        stope.setdefault("geometricVolumeM3", stope.get("volumeM3"))
    return hand_timeline(), stopes, dict(zip(GROUPS, limits, strict=True)), rows, payload


def test_the_recheck_accepts_the_real_comparison_of_the_hand_mine(script: ModuleType) -> None:
    for limits in ((1, 1, 1, 1), (2, 2, 2, 1), (4, 4, 4, 4)):
        timeline, production, limit, rows, payload = _case(*limits)
        check = script.recheck_case(timeline, production, limit, rows, payload)
        assert check.problems == [], limits
        assert len(check.results) == 17
        assert all(r["holds"] for r in check.results)
    timeline, _production, _limit, rows, payload = _case(2, 2, 2, 1)
    assert script.identity_problems(timeline, rows, payload) == []
    timeline, _production, _limit, rows, payload = _case(1, 1, 1, 1)
    assert script.identity_problems(timeline, rows, payload)  # B moved


def _row(rows: list[dict[str, Any]], task_id: str) -> dict[str, Any]:
    return next(r for r in rows if r["taskId"] == task_id)


def _shift(rows: list[dict[str, Any]], task_id: str, days: float) -> None:
    row = _row(rows, task_id)
    row["startDay"] += days
    row["endDay"] += days


TAMPERED: dict[str, tuple[Any, str]] = {
    "a task is missing": (lambda rows, payload: rows.pop(), "every task once"),
    "a duration changed": (
        lambda rows, payload: _row(rows, "TASK:MUCKING:STOPE:B").update(endDay=86.0),
        "stored durations kept",
    ),
    "a task starts before its predecessor ends": (
        lambda rows, payload: _shift(rows, "TASK:MUCKING:STOPE:B", -1.0),
        "no task before a predecessor ends",
    ),
    "a task starts earlier than in the baseline": (
        lambda rows, payload: _shift(rows, "TASK:PREP:STOPE:A", -1.0),
        "no task earlier than in the baseline",
    ),
    "a development task moved": (
        lambda rows, payload: _shift(rows, "TASK:DEVELOP:RAMP:2", 1.0),
        "no development task moved",
    ),
    "two stopings at once under a limit of one": (
        lambda rows, payload: _shift(rows, "TASK:STOPING:STOPE:B", -5.0),
        "no group above its limit",
    ),
    "a unit beyond the limit": (
        lambda rows, payload: _row(rows, "TASK:STOPING:STOPE:B").update(slot=3),
        "no two tasks on one unit at once",
    ),
    "a cure given a unit": (
        lambda rows, payload: _row(rows, "TASK:CURE:STOPE:B").update(slot=0, group="backfill"),
        "development and cure hold no unit",
    ),
    "a task later than its dependencies and its unit allow": (
        lambda rows, payload: _shift(rows, "TASK:CURE:STOPE:B", 2.0),
        "every window follows from its dependencies and its unit predecessor",
    ),
    "a served order the policy does not give": (
        lambda rows, payload: _shift(rows, "TASK:CURE:STOPE:A", 1.0),
        "the time-event simulation gives the same starts, ends and units",
    ),
    "an end day the rows do not have": (
        lambda rows, payload: payload["constrained"]["milestones"].update(endDay=104.0),
        "the milestones are the rows' own",
    ),
    "a baseline side that is not the stored schedule": (
        lambda rows, payload: payload["baseline"]["milestones"].update(endDay=94.0),
        "the baseline side is the stored schedule",
    ),
    "a backlog the rows do not have": (
        lambda rows, payload: payload["constrained"]["backlog"].update(maxUnfilledVolumeM3=1.0),
        "the unfilled backlog",
    ),
    "tonnes that are not the stored tasks'": (
        lambda rows, payload: payload["quantities"].update(muckedTonnes=4001.0),
        "the quantities are the stored tasks' and the years add up to them",
    ),
    "a fixed cost that is not the added days": (
        lambda rows, payload: payload["constrained"]["economics"].update(fixedOperatingCost=1049.0),
        "the money reconciles",
    ),
    "a revenue that moved with the days": (
        lambda rows, payload: payload["constrained"]["economics"].update(totalRevenue=19999.0),
        "the money reconciles",
    ),
    "a flag of the application that says it does not hold": (
        lambda rows, payload: payload["verification"].update(holds=False, problems=["x"]),
        "the application's own check holds",
    ),
}


@pytest.mark.parametrize("name", sorted(TAMPERED))
def test_the_recheck_refuses_a_tampered_comparison(script: ModuleType, name: str) -> None:
    timeline, production, limit, rows, payload = _case(1, 1, 1, 1)
    rows, payload = copy.deepcopy(rows), copy.deepcopy(payload)
    tamper, expected = TAMPERED[name]
    tamper(rows, payload)
    check = script.recheck_case(timeline, production, limit, rows, payload)
    failed = [r["check"] for r in check.results if not r["holds"]]
    assert expected in failed, (name, failed)


def test_the_recheck_does_not_trust_the_applications_flag_alone(script: ModuleType) -> None:
    """Rows that break the limit are refused although ``verification.holds``
    still says True — the flag is one check of seventeen, never the verdict."""
    timeline, production, limit, rows, payload = _case(1, 1, 1, 1)
    rows = copy.deepcopy(rows)
    _shift(rows, "TASK:STOPING:STOPE:B", -5.0)
    assert payload["verification"]["holds"] is True
    assert script.recheck_case(timeline, production, limit, rows, payload).problems


def test_the_backlog_recomputed_by_the_script(script: ModuleType) -> None:
    timeline, production, _limit, rows, _payload = _case(1, 1, 1, 1)
    windows = {r["taskId"]: (r["startDay"], r["endDay"]) for r in rows}
    got = script.backlog_of(timeline, script.fill_volumes(production), windows)
    # A is filled 70–75 (400 m³), B is mucked on day 85 and filled 85–95 (1 200 m³)
    assert got == {
        "maxUnfilledObjects": 1,
        "maxUnfilledVolumeM3": 1200.0,
        "residualVolumeM3": 0.0,
        "totalVolumeM3": 1600.0,
    }
    assert script.backlog_of(timeline, {}, windows) is None  # no fill quantity: not applicable


# --------------------------------------------------------------------------- #
# the verdict and the exit code
# --------------------------------------------------------------------------- #


def _report(holds: bool = True, problems: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"cases": {"1-1-1-1": {"holds": holds}}, "problems": list(problems)}


def test_the_verdict_is_pass_only_when_every_requested_row_is_verified(script: ModuleType) -> None:
    judge = script.judge_run
    done = {"status": "GENERATED"}
    ok = judge(
        ["L", "C1"],
        {"L": done, "C1": done},
        {"L": _report(), "C1": _report()},
        store_unchanged=True,
        reused_unchanged=None,
    )
    assert ok == ("PASS", 0, [])
    read = judge(
        ["L"],
        {"L": {"status": "READ"}},
        {"L": _report()},
        store_unchanged=True,
        reused_unchanged=True,
    )
    assert read[:2] == ("PASS", 0)
    cases: dict[str, tuple[Any, ...]] = {
        "a row failed to generate": (
            ["L", "C1"],
            {"L": done, "C1": {"status": "FAILED", "reason": "boom"}},
            {"L": _report()},
            True,
            None,
        ),
        "a requested row is missing": (["L", "C1"], {"L": done}, {"L": _report()}, True, None),
        "a row was generated but not compared": (["L"], {"L": done}, {}, True, None),
        "a comparison raised": (
            ["L"],
            {"L": done},
            {"L": {"problems": ["ValueError: x"]}},
            True,
            None,
        ),
        "a check does not hold": (
            ["L"],
            {"L": done},
            {"L": _report(False, ("1-1-1-1: x",))},
            True,
            None,
        ),
        "a case has no result": (
            ["L"],
            {"L": done},
            {"L": _report(True, ("cases without a result: ['2-2-2-1']",))},
            True,
            None,
        ),
        "no case at all": (["L"], {"L": done}, {"L": {"cases": {}, "problems": []}}, True, None),
        "a stored file changed": (["L"], {"L": done}, {"L": _report()}, False, None),
        "a reused file changed": (["L"], {"L": {"status": "READ"}}, {"L": _report()}, True, False),
    }
    for name, (labels, generation, report, unchanged, reused) in cases.items():
        verdict, code, problems = judge(
            labels, generation, report, store_unchanged=unchanged, reused_unchanged=reused
        )
        assert (verdict, code) == ("FAILED", 1), name
        assert problems, name


@pytest.mark.parametrize(
    "arguments",
    [
        ["--rows", "L,X"],
        ["--rows", ","],
        ["--reuse-store", "/nonexistent/e2-store"],
        ["--unknown-option"],
        [],
    ],
)
def test_a_usage_error_exits_two_before_anything_is_generated(
    script: ModuleType, tmp_path: Path, arguments: list[str]
) -> None:
    out = tmp_path / "out"
    argv = arguments if not arguments else ["--output-dir", str(out), *arguments]
    with pytest.raises(SystemExit) as exit_info:
        script.main(argv)
    assert exit_info.value.code == script.EXIT_USAGE == 2
    assert not out.exists()


def test_a_non_empty_output_directory_is_refused(script: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "kept.txt").write_text("mine")
    with pytest.raises(SystemExit) as exit_info:
        script.main(["--output-dir", str(tmp_path)])
    assert exit_info.value.code == 2
    assert [p.name for p in tmp_path.iterdir()] == ["kept.txt"]


def test_reading_a_store_without_the_rows_is_a_failure_not_a_pass(
    script: ModuleType, tmp_path: Path
) -> None:
    """Nothing to verify is never exit 0."""
    store = tmp_path / "store"
    store.mkdir()
    code = script.main(
        ["--output-dir", str(tmp_path / "out"), "--rows", "L", "--reuse-store", str(store)]
    )
    assert code == script.EXIT_FAILED == 1
    import json

    run = json.loads((tmp_path / "out" / "run.json").read_text(encoding="utf-8"))
    assert (run["verdict"], run["exitCode"]) == ("FAILED", 1)
    assert any("no row was verified" in p for p in run["problems"])
    assert not (tmp_path / "out" / "rows.csv").exists()
    assert list(store.iterdir()) == []  # the reused directory was only read

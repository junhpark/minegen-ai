"""Acceptance A·B·C — ``scripts/acceptance_abc_collect.py``: the parts that
need no mine.

The collector reads the application's answers and runs the FRONTEND's lookup;
it must not compute a figure of its own and must not know an expected value.
Here: the twelve days come from the timeline alone, the card's number format
is restated exactly (the rendering check compares text), a difference between
the card and the lookup is named, the usage errors read and write nothing, and
the source carries no number that could be a reference value.

The run against real mines — the frontend lookup under Node equal to the
backend's ``value_at``, the card rendered for representative days — is in the
browser gate (``tests/test_shell_e2e.py``), where the frontend is built.
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "acceptance_abc_collect.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("acceptance_abc_collect", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _task(tid: str, kind: str, start: float, end: float) -> dict[str, Any]:
    return {"id": tid, "taskType": kind, "startDay": start, "endDay": end}


def _timeline(end: float = 1000.25) -> dict[str, Any]:
    return {
        "startDay": 0.0,
        "endDay": end,
        "tasks": [
            _task("T:RAMP", "DEVELOP_RAMP", 0.0, 300.0),
            # two STOPING tasks start on the same day: the smaller id is the first
            _task("T:STOPING:B", "STOPING", 400.0, 420.0),
            _task("T:STOPING:A", "STOPING", 400.0, 410.0),
            _task("T:STOPING:C", "STOPING", 395.5, 399.5),
            _task("T:MUCKING:A", "MUCKING", 410.0, 416.0),
            _task("T:BACKFILL:A", "BACKFILL", 416.0, 431.0),
            _task("T:CURE:A", "CURE_BACKFILL", 431.0, end),
        ],
    }


def test_the_twelve_days_are_read_from_the_timeline(script: ModuleType) -> None:
    days = script.sample_days(_timeline(), 395.5)
    assert [key for key, _ in days] == [
        "start",
        "before30",
        "day30",
        "after30",
        "beforeFirst",
        "first",
        "midFirstSTOPING",
        "midFirstMUCKING",
        "midFirstBACKFILL",
        "lastComplete",
        "lastHalfDay",
        "end",
    ]
    by_key = dict(days)
    assert by_key["start"] == 0.0 and by_key["end"] == 1000.25
    assert (by_key["before30"], by_key["day30"], by_key["after30"]) == (29.9, 30.0, 30.1)
    assert by_key["beforeFirst"] == 395.5 - 0.01 and by_key["first"] == 395.5
    # the middle of the task that starts first (395.5 → 399.5), not of the longest
    assert by_key["midFirstSTOPING"] == 397.5
    assert by_key["midFirstMUCKING"] == 413.0
    assert by_key["midFirstBACKFILL"] == 423.5
    # the last whole 30-day boundary at or before the end, and half a day before it
    assert by_key["lastComplete"] == 990.0
    assert by_key["lastHalfDay"] == 999.75


def test_equal_starts_take_the_smallest_task_id_and_a_boundary_end_is_itself(
    script: ModuleType,
) -> None:
    timeline = _timeline(end=1020.0)
    timeline["tasks"] = [t for t in timeline["tasks"] if t["id"] != "T:STOPING:C"]
    by_key = dict(script.sample_days(timeline, 400.0))
    # T:STOPING:A (400 → 410) before T:STOPING:B (400 → 420)
    assert by_key["midFirstSTOPING"] == 405.0
    assert by_key["lastComplete"] == 1020.0


def test_a_schedule_without_one_of_the_task_types_is_refused(script: ModuleType) -> None:
    timeline = _timeline()
    timeline["tasks"] = [t for t in timeline["tasks"] if t["taskType"] != "BACKFILL"]
    with pytest.raises(script.CollectError, match="no BACKFILL task"):
        script.sample_days(timeline, 395.5)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0, "0"),
        (0.0, "0"),
        (0.4, "0"),
        (0.5, "1"),
        (1.5, "2"),
        (2.5, "3"),
        (999.5, "1,000"),
        (1234567.49, "1,234,567"),
        (-615497493.7306663, "-615,497,494"),
        (-20000000, "-20,000,000"),
        # the card keeps the sign of a negative that rounds to zero
        (-0.4, "-0"),
        (-0.0, "-0"),
        (6436147.167934317, "6,436,147"),
    ],
)
def test_a_number_is_written_as_the_card_writes_it(
    script: ModuleType, value: float, text: str
) -> None:
    assert script.whole(value) == text


def _figures(**over: Any) -> dict[str, Any]:
    return {
        "developmentLengthM": 2655.4,
        "developmentExcavationM3": 59248.2,
        "developmentTonnes": None,
        "productionTonnes": 0.0,
        "backfillM3": 0.0,
        "cementedBackfillM3": 0.0,
        "cost": 42248562.87706712,
        "revenue": 0,
        "netCashflow": -42248562.87706712,
        **over,
    }


def _rows(**over: str) -> dict[str, str]:
    return {
        "Development": "2,655 m · 59,248 m³ excavated development rock",
        "Production": "0 t",
        "Cost": "USD 42,248,563",
        "Revenue": "USD 0",
        "Net cashflow (undiscounted)": "USD -42,248,563",
        **over,
    }


def test_a_card_that_shows_the_collected_figures_agrees(script: ModuleType) -> None:
    assert script.rendering_problems(_rows(), _figures(), "USD") == []


def test_a_card_that_shows_another_figure_is_named(script: ModuleType) -> None:
    problems = script.rendering_problems(_rows(Cost="USD 42,248,562"), _figures(), "USD")
    assert problems == ["Cost: the card shows 'USD 42,248,562', the lookup gives 'USD 42,248,563'"]
    missing = {k: v for k, v in _rows().items() if k != "Revenue"}
    assert script.rendering_problems(missing, _figures(), "USD") == [
        "Revenue: the card shows None, the lookup gives 'USD 0'"
    ]
    other = script.rendering_problems(_rows(Development="0 m"), _figures(), "USD")
    assert len(other) == 1 and other[0].startswith("Development: the card shows '0 m'")


def test_money_the_backend_did_not_send_must_not_be_on_the_card(script: ModuleType) -> None:
    figures = _figures(cost=None, revenue=None, netCashflow=None)
    quantities = {k: v for k, v in _rows().items() if k in ("Development", "Production")}
    assert script.rendering_problems(quantities, figures, None) == []
    # a card that shows a money row anyway disagrees with "absent"
    assert script.rendering_problems(_rows(), figures, None) == [
        "Cost: the card shows 'USD 42,248,563', the lookup gives None",
        "Revenue: the card shows 'USD 0', the lookup gives None",
        "Net cashflow (undiscounted): the card shows 'USD -42,248,563', the lookup gives None",
    ]


def test_a_changed_file_of_the_store_is_seen(script: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "mine" / "derived").mkdir(parents=True)
    file = tmp_path / "mine" / "derived" / "timeline.json"
    file.write_text("{}", encoding="utf-8")
    before = script.tree_state(tmp_path)
    assert list(before) == ["mine/derived/timeline.json"]
    assert script.tree_state(tmp_path) == before
    assert script.tree_digest(before) == script.tree_digest(script.tree_state(tmp_path))
    file.write_text("{ }", encoding="utf-8")
    after = script.tree_state(tmp_path)
    assert after != before and script.tree_digest(after) != script.tree_digest(before)


def _store(root: Path, script: ModuleType) -> Path:
    for sid in script.STORE_IDS.values():
        (root / sid / "derived").mkdir(parents=True)
        (root / sid / "derived" / "timeline.json").write_text("{}", encoding="utf-8")
    return root


def test_usage_errors_exit_2_and_touch_nothing(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = _store(tmp_path / "store", script)
    state = script.tree_state(store)
    out = tmp_path / "collected.json"

    # a store without the two reference mines
    empty = tmp_path / "empty"
    empty.mkdir()
    args = ["--store", str(empty), "--work", str(tmp_path / "w1"), "--output", str(out)]
    assert script.main(args) == 2
    assert "has no timeline.json" in capsys.readouterr().err
    # a work directory that is not empty
    used = tmp_path / "used"
    used.mkdir()
    (used / "keep.txt").write_text("mine", encoding="utf-8")
    assert script.main(["--store", str(store), "--work", str(used), "--output", str(out)]) == 2
    assert "must be new or empty" in capsys.readouterr().err
    assert (used / "keep.txt").read_text(encoding="utf-8") == "mine"
    # a work directory inside the store, or the store itself
    inside = store / "work"
    assert script.main(["--store", str(store), "--work", str(inside), "--output", str(out)]) == 2
    assert "outside --store" in capsys.readouterr().err
    # an output whose directory does not exist
    nowhere = tmp_path / "no" / "such" / "dir" / "collected.json"
    args = ["--store", str(store), "--work", str(tmp_path / "w2"), "--output", str(nowhere)]
    assert script.main(args) == 2
    assert "does not exist" in capsys.readouterr().err

    assert not out.exists() and not inside.exists()
    assert not (tmp_path / "w1").exists() and not (tmp_path / "w2").exists()
    assert script.tree_state(store) == state


def test_the_collector_knows_no_expected_value_and_reads_no_reference() -> None:
    """Every number in the source is one of the declared inputs of the
    collection (the days 29.9 / 30 / 30.1, 0.01 and 0.5, the 30-day boundary,
    seed 42, one fault, the PANEL_LIFT_V2 numbers 5 and 60) or a small
    structural constant — nothing that could be a schedule or money figure."""
    source = SCRIPT.read_text(encoding="utf-8")
    assert "Reference" not in source.replace("reference", "")  # no reference file is named
    assert "MineGen_AI_Acceptance" not in source
    numbers = {
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, int | float)
        and not isinstance(node.value, bool)
    }
    # 200 is the HTTP status of an answer; 300 / 600 / 800 cut error texts; 8
    # bounds a list of changed files
    allowed = {0, 1, 2, 8, 42, 200, 300, 600, 800}
    allowed |= {0.01, 0.5, 1.0, 5.0, 29.9, 30.0, 30.1, 60.0}
    assert numbers <= allowed, sorted(numbers - allowed)
    # the figures at a day come from the frontend's function, run as it is
    assert "frontend/src/timeline/playbackSeries.ts" in source
    assert 'FRONTEND / "src" / "timeline" / "playbackSeries.ts"' in source
    for forbidden in ("ratePerDay", "bisect", "cumulative["):
        assert forbidden not in source, forbidden

"""``scripts/phase24_reference.py`` — the comparison that says the 40 reference
evaluations are the same whichever way they were reached (directive §7, B01).

The script is run for real on the four reference mines (the existing single
route at the base commit against the experiment route at the final commit).
What is pinned here, on the small fixture that needs no attachment, is the
part a wrong answer would hide in: that a difference is an exit code, that a
case is found by its request and not by a label or a position, and what the
stated tolerance does and does not let through.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "phase24_reference.py"
FIXTURE = Path(__file__).parent / "fixtures" / "phase24" / "session_reference.json"
SESSION = {"L": "longhole", "C1": "cut_fill_v1", "C2": "cut_fill_v2", "R": "room_pillar"}


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("phase24_reference", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def collection(script: ModuleType) -> dict[str, Any]:
    """The fixture's 40 outcomes in the shape the script writes."""
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))["rows"]
    return {
        "format": script.FORMAT,
        "mode": "single",
        "source": {"gitSha": "0" * 40, "gitDirty": False},
        "versions": {},
        "rows": {label: copy.deepcopy(rows[name]) for label, name in SESSION.items()},
        "did": {},
        "storeUnchanged": True,
        "problems": [],
    }


def _written(path: Path, document: dict[str, Any]) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_the_grid_is_right_most_fastest_with_the_baseline_fifth(script: ModuleType) -> None:
    assert len(script.GRID) == 9
    assert script.GRID[4] == {} and script.GRID[7] == {"developmentRate": 1.2}
    assert script.GRID[0] == {"developmentRate": 0.8, "miningRate": 0.8}
    assert script.GRID[1] == {"developmentRate": 0.8}  # the second axis moved first
    assert [a["key"] for a in script.GRID_AXES] == ["developmentRate", "miningRate"]
    assert [script.label_of(q) for q in (script.GRID[4], script.GRID[7], script.CONTROL)] == [
        "BASE",
        "D120",
        "DC120",
    ]


def test_two_collections_are_compared_outcome_for_outcome_and_a_difference_is_exit_1(
    script: ModuleType, collection: dict[str, Any], tmp_path: Path, capsys: Any
) -> None:
    first = _written(tmp_path / "a.json", collection)
    assert script.main(["compare", str(first), str(first)]) == 0
    assert "compared: 40 evaluations on 4 mines (exactly)" in capsys.readouterr().out

    near = copy.deepcopy(collection)
    near["rows"]["L"]["cases"][7]["expected"]["endDay"] *= 1 + 1e-12
    second = _written(tmp_path / "b.json", near)
    assert script.main(["compare", str(first), str(second)]) == 1  # exactly means exactly
    assert script.main(["compare", "--tolerant", str(first), str(second)]) == 0

    for change in (
        lambda d: d["rows"]["L"]["cases"][7]["expected"].update(status="FAILED"),
        lambda d: d["rows"]["C2"]["cases"].pop(),
        lambda d: d["rows"]["R"]["cases"].insert(0, d["rows"]["R"]["cases"].pop(1)),
        lambda d: d["rows"]["C1"]["economicControl"]["request"].update(developmentCost=1.3),
        lambda d: d["rows"].pop("R"),
        lambda d: d["problems"].append("L: the mine's files changed: ['economics.json']"),
        lambda d: d.update(storeUnchanged=False),
    ):
        other = copy.deepcopy(collection)
        change(other)
        assert script.main(["compare", "--tolerant", str(first), str(_written(second, other))]) == 1
    capsys.readouterr()
    # a file that is not a collection is a refusal, never "equal"
    with pytest.raises(SystemExit, match="is not a phase24-reference-v1 collection"):
        script.main(["compare", str(first), str(FIXTURE)])


def test_a_reference_collected_elsewhere_is_matched_by_request_never_by_label(
    script: ModuleType, collection: dict[str, Any], tmp_path: Path, capsys: Any
) -> None:
    run = _written(tmp_path / "run.json", collection)
    # another machine: other labels, other stat revisions, numbers in the last bits
    elsewhere: dict[str, Any] = {"rows": {}}
    for label, row in collection["rows"].items():
        cases = copy.deepcopy(row["cases"])
        for number, case in enumerate(cases):
            case["label"] = f"case-{number}"
            case["expected"]["sources"] = {"scenarioRevision": "another-machine"}
            if case["expected"].get("endDay") is not None:
                case["expected"]["endDay"] *= 1 + 1e-12
        elsewhere["rows"][label] = {
            "cases": cases,
            "economicControl": copy.deepcopy(row["economicControl"]),
        }
    reference = tmp_path / "reference.json"
    assert script.main(["reference", str(run), str(_written(reference, elsewhere))]) == 0
    assert "compared 40 recorded outcomes" in capsys.readouterr().out

    for what, change in {
        "a value": lambda d: d["rows"]["L"]["cases"][4]["expected"].update(planningNpv=1.0),
        "a status": lambda d: d["rows"]["L"]["cases"][0]["expected"].update(status="FAILED"),
        "a request that was never evaluated": lambda d: d["rows"]["L"]["cases"][2][
            "request"
        ].update(miningRate=1.3),
        "another order": lambda d: d["rows"]["C1"]["cases"].reverse(),
        "a mine that is not there": lambda d: d["rows"].update(X=d["rows"]["R"]),
    }.items():
        other = copy.deepcopy(elsewhere)
        change(other)
        assert script.main(["reference", str(run), str(_written(reference, other))]) == 1, what
    capsys.readouterr()
    # a mine named by its scenario id is the same mine
    by_id = {
        script.ROWS[label]: {**row, "scenarioId": script.ROWS[label]}
        for label, row in elsewhere["rows"].items()
    }
    assert script.main(["reference", str(run), str(_written(reference, {"rows": by_id}))]) == 0


def test_the_comparison_fails_on_what_it_is_there_for_and_says_what_the_tolerance_admits(
    script: ModuleType, collection: dict[str, Any], tmp_path: Path, capsys: Any
) -> None:
    assert script.main(["selftest", str(_written(tmp_path / "run.json", collection))]) == 0
    out = capsys.readouterr().out
    assert "MISSED" not in out and out.count("noticed") == len(script._tamperings())
    assert "half the tolerance (5e-10): exact differs, tolerant equal" in out
    assert "twice the tolerance (2e-9): exact differs, tolerant differs" in out
    # a comparison that noticed nothing would be reported as a failure
    real = script.compare_rows
    try:
        script.compare_rows = lambda *a, **k: (0, [])
        assert script.main(["selftest", str(tmp_path / "run.json")]) == 1
    finally:
        script.compare_rows = real
    assert "MISSED" in capsys.readouterr().out


def test_the_directives_table_is_held_to_the_printed_digits(
    script: ModuleType, collection: dict[str, Any], tmp_path: Path, capsys: Any
) -> None:
    """The three evaluations of L the directive prints. The fixture's mines
    are the small session mines — other numbers — so here the table must
    DIFFER; the script run on the reference store is where it is equal."""
    run = _written(tmp_path / "run.json", collection)
    assert script.main(["table", str(run)]) == 1
    assert "!= directive" in capsys.readouterr().out
    as_printed = copy.deepcopy(collection)
    row = as_printed["rows"]["L"]
    have = {json.dumps(c["request"], sort_keys=True): c["expected"] for c in row["cases"]}
    have[json.dumps(script.CONTROL)] = row["economicControl"]["expected"]
    for _name, request, end_day, npv in script.DIRECTIVE_TABLE:
        have[json.dumps(request, sort_keys=True)].update(
            endDay=float(end_day) + 4e-7, planningNpv=float(npv) + 0.004
        )
    have["{}"]["planningIrr"] = {"status": "NOT_DEFINED", "reason": "MULTIPLE_SIGN_CHANGES"}
    have[json.dumps({"developmentRate": 0.8})]["planningIrr"] = {"status": "DEFINED"}
    assert script.main(["table", str(_written(run, as_printed))]) == 0
    have["{}"]["planningIrr"] = {"status": "DEFINED"}
    assert script.main(["table", str(_written(run, as_printed))]) == 1
    del as_printed["rows"]["L"]
    assert script.main(["table", str(_written(run, as_printed))]) == 2
    capsys.readouterr()


def test_a_collection_is_refused_before_anything_is_read_when_the_store_is_not_the_store(
    script: ModuleType, tmp_path: Path, capsys: Any
) -> None:
    out = tmp_path / "out" / "x.json"
    assert script.main(["single", "--store", str(tmp_path), "--output", str(out)]) == 2
    assert (
        script.main(["single", "--store", str(tmp_path), "--output", str(out), "--rows", "Q"]) == 2
    )
    assert not out.exists() and "holds no" in capsys.readouterr().err


def test_a_copy_of_a_mine_keeps_every_file_as_it_is(script: ModuleType, tmp_path: Path) -> None:
    mine = tmp_path / "store" / "mine"
    (mine / "derived").mkdir(parents=True)
    (mine / "scenario.json").write_text("{}", encoding="utf-8")
    (mine / "derived" / "timeline.json").write_text('{"tasks": []}', encoding="utf-8")
    before = script.tree_state(mine)
    assert script.copy_tree(mine, tmp_path / "copy") == before
    assert script.changed(before, script.tree_state(tmp_path / "copy")) == []
    (tmp_path / "copy" / "scenario.json").write_text("{}", encoding="utf-8")  # same bytes, new time
    assert script.changed(before, script.tree_state(tmp_path / "copy")) == ["scenario.json"]


# --------------------------------------------------------------------------- #
# the two design cases (Phase 24C): matched by candidate, in three runs
# --------------------------------------------------------------------------- #
def _design_pair(script: ModuleType) -> tuple[dict[str, Any], dict[str, Any]]:
    """A design collection and the reference it is held against, made of two
    real outcomes of the fixture (two cases that differ in every number the
    comparison looks at) — no attachment and no mine."""
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["rows"]["longhole"]["cases"]
    first, second = copy.deepcopy(cases[4]["expected"]), copy.deepcopy(cases[1]["expected"])
    assert all(first[key] != second[key] for key in script.DIFFERENCE_KEYS)
    pair = ["SPIRAL-n1-CCW-e+0-g0.120", "SPIRAL-n1-CCW-e+0-g0.100"]
    outcomes = dict(zip(pair, (first, second), strict=True))
    ranks = dict(zip(pair, (1, 3), strict=True))

    def difference(candidate: str, baseline: str) -> dict[str, Any]:
        return {
            key: outcomes[candidate][key] - outcomes[baseline][key]
            for key in script.DIFFERENCE_KEYS
        }

    runs: dict[str, Any] = {}
    for name, backwards, baseline in script.DESIGN_RUNS:
        order = pair[::-1] if backwards else pair
        runs[name] = {
            "status": "SUCCEEDED",
            "cases": [
                {
                    "candidateId": candidate,
                    "rank": ranks[candidate],
                    "ordinal": position,
                    "baseline": candidate == pair[baseline],
                    "caseId": f"case_{pair.index(candidate):016x}",
                    "execution": "COMPLETED",
                    "expected": copy.deepcopy(outcomes[candidate]),
                    "difference": difference(candidate, pair[baseline]),
                    "error": None,
                }
                for position, candidate in enumerate(order, start=1)
            ],
        }
    ranking = [pair[0], "SPIRAL-n1-CW-e+0-g0.120", pair[1]]
    collection = {
        "format": script.DESIGN_FORMAT,
        "mode": "design",
        "source": {"gitSha": "0" * 40, "gitDirty": False},
        "scenarioId": "e1-l-longhole",
        "candidates": list(pair),
        "catalogue": {"winnerId": pair[0], "ranking": list(ranking)},
        "runs": runs,
        "problems": [],
    }
    reference = {
        "designComparison": {
            "scenarioId": "e1-l-longhole",
            "rankOrder": list(ranking),
            "winnerId": pair[0],
            "cases": [
                {"candidateId": c, "rank": ranks[c], "expected": copy.deepcopy(outcomes[c])}
                for c in pair
            ],
        }
    }
    return collection, reference


def test_the_two_design_cases_are_found_by_candidate_in_each_of_the_three_runs(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    collection, reference = _design_pair(script)
    run = _written(tmp_path / "design.json", collection)
    ref = _written(tmp_path / "reference.json", reference)
    assert script.main(["design-reference", str(run), str(ref)]) == 0
    said = capsys.readouterr().out
    assert "compared 2 recorded design outcomes" in said and "verdict EQUAL" in said
    compared, found = script.design_differences(collection, reference["designComparison"])
    assert (compared, found) == (2, [])
    # the 40 what-if outcomes and the 2 design outcomes are two collections, never one count
    assert script.DESIGN_FORMAT != script.FORMAT
    with pytest.raises(SystemExit):
        script.main(["reference", str(run), str(ref)])  # a design collection is no 40
    # another machine's numbers within the tolerance are equal; a status is not
    near = copy.deepcopy(reference)
    near["designComparison"]["cases"][0]["expected"]["planningNpv"] *= 1 + 5e-10
    assert script.design_differences(collection, near["designComparison"])[1] == []
    changed = copy.deepcopy(reference)
    changed["designComparison"]["cases"][1]["expected"]["planningNpv"] += 1.0
    assert (
        script.main(
            ["design-reference", str(run), str(_written(tmp_path / "changed.json", changed))]
        )
        == 1
    )
    assert "DIFFERENT" in capsys.readouterr().out
    # a reference value that was changed is a difference, not a new truth to pass against
    assert script.design_differences(collection, changed["designComparison"])[1]


def test_the_design_comparison_fails_on_what_it_is_there_for(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    collection, reference = _design_pair(script)
    run = _written(tmp_path / "design.json", collection)
    ref = _written(tmp_path / "reference.json", reference)
    assert script.main(["design-selftest", str(run), str(ref)]) == 0
    said = capsys.readouterr().out
    assert "MISSED" not in said and "verdict PASS" in said
    for what in (
        "the outcomes of the two candidates exchanged",
        "one candidate taken for the other",
        "a candidate missing",
        "a status",
        "the baseline moved",
        "another order of the rows",
        "the exchanged baseline with the same sign",
        "a reference value changed",
        "the reference candidates exchanged",
    ):
        assert f"noticed {what}" in said, what
    assert said.count("noticed ") == len(script._design_tamperings()) + 4
    # a selftest on a collection that is NOT the reference says so instead of passing
    collection["runs"]["forward"]["cases"][0]["expected"]["status"] = "FAILED"
    assert (
        script.main(
            ["design-selftest", str(_written(tmp_path / "wrong.json", collection)), str(ref)]
        )
        == 1
    )
    assert "not equal to the reference to begin with" in capsys.readouterr().out


def test_a_design_collection_is_refused_before_anything_is_read(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out.json"
    assert script.main(["design", "--store", str(tmp_path), "--output", str(out)]) == 2
    assert "holds no e1-l-longhole" in capsys.readouterr().err
    (tmp_path / "e1-l-longhole").mkdir()
    (tmp_path / "e1-l-longhole" / "scenario.json").write_text("{}")
    assert (
        script.main(
            ["design", "--store", str(tmp_path), "--output", str(out), "--candidates", "ONE"]
        )
        == 2
    )
    assert "exactly two candidate ids" in capsys.readouterr().err
    assert not out.exists()

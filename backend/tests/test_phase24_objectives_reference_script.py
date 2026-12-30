"""``scripts/phase24_objectives_reference.py`` — the tool that holds the 54
reference comparisons of Phase 24E (rule 239) — on a SMALL INDEPENDENT CASE,
in the FAST tier and without the reference file (it is given from outside the
program and is never committed).

The real collection needs the four reference mines; what is held here is
everything the tool does to an answer: it asks every question of a run, holds
each answer against a decision written in the script, counts what was
computed and which file moved while asking, states a run as the reference
states one (labels by what a case IS), compares with fixed answers one to one
— and FAILS on what it is there for.

Three runs without a mine: a cost pair and a 3 × 3 of rates made by the real
runner on in-memory inputs, and the two candidates of a design run.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from minegen.experiments.objectives import METRICS, UNSUPPORTED_METRICS
from tests.experiment_support import GRID
from tests.test_experiment_objectives_api import _design_store, _grid_store

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "phase24_objectives_reference.py"
COST_PAIR = {
    "cases": [
        {"label": "BASE", "factors": {}},
        {"label": "COST120", "factors": {"developmentCost": 1.2}},
    ]
}
GROUPS = ("M-cost", "M-grid", "L-design")


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("phase24_objectives_reference", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def collected(
    script: ModuleType, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict[str, Any]]:
    """The tool's own collection of the three runs: the answers, the JSON of
    each run, and what was computed and moved while they were asked."""
    root = tmp_path_factory.mktemp("objectives-script")
    grid = _grid_store(
        root / "grid",
        {
            "cost": (COST_PAIR, "c0" * 8, "c1" * 8, "SUCCEEDED"),
            "rates": ({"axes": GRID}, "d0" * 8, "d1" * 8, "PARTIAL"),
        },
    )
    design = _design_store(root / "design")
    try:
        before = grid.stack.files(), design.stack.files()
        with script.watched() as calls:
            groups, problems = script.analyse(
                grid.stack.client, {"M-cost": grid.runs["cost"], "M-grid": grid.runs["rates"]}
            )
            more, design_problems = script.analyse(
                design.stack.client, {"L-design": (design.eid, design.rid)}
            )
            counted = {name: len(taken) for name, taken in calls.items() if taken}
            watched = sorted(calls)
        groups.update(more)
        runs = script._with_identity(
            {g: groups[g] for g in ("M-cost", "M-grid")}, grid.stack.client
        )
        runs.update(script._with_identity({"L-design": groups["L-design"]}, design.stack.client))
        after = grid.stack.files(), design.stack.files()
        yield {
            "document": {"format": script.FORMAT, "groups": groups},
            "runs": runs,
            "problems": [*problems, *design_problems],
            "counted": counted,
            "watched": watched,
            "files": (before, after),
        }
    finally:
        grid.stack.close()
        design.stack.close()


def _reference(script: ModuleType, collected: dict[str, Any]) -> dict[str, Any]:
    """The three runs as a reference file would state them: fixed answers in
    labels, and the stored outcomes they were made from under the requests
    and candidates that name the cases."""
    fixed = script.own_reference(collected["document"])
    runs = collected["runs"]

    def named(group: str) -> list[dict[str, Any]]:
        names = script.labels_of(group, runs[group])
        return [
            {
                "label": names[case["caseId"]],
                "request": {
                    key: value
                    for key, value in case["factors"].items()
                    if key in ("developmentRate", "miningRate")
                },
                "expected": case["outcome"] or _no_outcome(),
            }
            for case in runs[group]["cases"]
        ]

    control = next(c for c in runs["M-cost"]["cases"] if not c["baseline"])
    fixed["sourceReference"] = {
        "rows": {
            "M": {
                "cases": named("M-grid"),
                "economicControl": {
                    "label": "COST120",
                    "request": {"developmentCost": 1.2},
                    "expected": control["outcome"],
                },
            }
        },
        "designComparison": {
            "cases": [
                {"candidateId": case["candidateId"], "expected": case["outcome"]}
                for case in runs["L-design"]["cases"]
            ]
        },
    }
    return fixed  # type: ignore[no-any-return]


def _no_outcome() -> dict[str, Any]:
    return {
        "firstProductionDay": None,
        "planningNpv": None,
        "undiscountedNetCashflow": None,
        "mineDurationDays": None,
        "planningIrr": {"status": "NOT_CONFIGURED", "annualRate": None, "reason": None},
    }


# --------------------------------------------------------------------------- #
# what the tool states of its own
# --------------------------------------------------------------------------- #
def test_the_six_questions_and_the_directions_are_stated_in_the_tool(script: ModuleType) -> None:
    assert list(script.PROFILES) == [
        "EARLY_VALUE",
        "EARLY_VALUE_NONNEGATIVE",
        "EARLY_VALUE_BY_400",
        "SHORT_VALUE",
        "EARLY_CASH",
        "RETURN_VALUE",
    ]
    assert script.PROFILES["EARLY_VALUE_NONNEGATIVE"]["minPlanningNpv"] == 0
    assert script.PROFILES["EARLY_VALUE_BY_400"]["maxFirstProductionDay"] == 400
    assert all(p["x"] != p["y"] for p in script.PROFILES.values())
    # stated in the tool — and the application's own statement is the same
    assert {m.key: m.direction for m in METRICS} == script.BETTER
    assert not set(script.BETTER) & set(UNSUPPORTED_METRICS)
    assert (script.REL_TOL, script.ABS_TOL) == (1e-9, 1e-6)


def test_a_case_is_named_by_what_it_is_never_by_its_position(script: ModuleType) -> None:
    one = dict.fromkeys(script.FACTORS, 1.0)
    grid = [
        script.grid_label({**one, "developmentRate": d, "miningRate": m})
        for d in script.LEVELS
        for m in script.LEVELS
    ]
    assert grid == ["GRID1", "GRID2", "GRID3", "GRID4", "BASE", "GRID6", "GRID7", "D120", "GRID9"]
    case = {"factors": {**one, "developmentCost": 1.2}}
    assert script.case_label("X-cost", case) == "COST120"
    assert script.case_label("X-cost", {"factors": one}) == "BASE"
    assert script.case_label("X-design", {"candidateId": "SPIRAL-A", "factors": None}) == "SPIRAL-A"
    # a case that is none of the group's is not given a label of it
    with pytest.raises(SystemExit, match="not one of the cost pair"):
        script.case_label("X-cost", {"factors": {**one, "miningCost": 1.2}})
    with pytest.raises(SystemExit, match="not a case of the grid"):
        script.case_label("X-grid", case)
    twice = {"cases": [{"caseId": "a", "factors": one}, {"caseId": "b", "factors": one}]}
    with pytest.raises(SystemExit, match="the same label"):
        script.labels_of("X-grid", twice)


# --------------------------------------------------------------------------- #
# the small independent case
# --------------------------------------------------------------------------- #
def test_every_question_of_three_runs_is_answered_as_the_tool_decides_it(
    script: ModuleType, collected: dict[str, Any]
) -> None:
    assert collected["problems"] == []
    groups = collected["document"]["groups"]
    assert tuple(groups) == GROUPS
    assert all(list(found["checks"]) == list(script.PROFILES) for found in groups.values())
    assert sum(len(found["checks"]) for found in groups.values()) == 18
    cost, rates, design = (groups[g] for g in GROUPS)
    assert (cost["order"], cost["baseline"]) == (["BASE", "COST120"], "BASE")
    assert rates["order"] == [
        "GRID1",
        "GRID2",
        "GRID3",
        "GRID4",
        "BASE",
        "GRID6",
        "GRID7",
        "D120",
        "GRID9",
    ]
    assert (design["order"], design["baseline"]) == (["SPIRAL-A", "SPIRAL-C"], "SPIRAL-A")
    # a larger development cost on the same day is dominated by the baseline
    early = cost["checks"]["EARLY_VALUE"]["said"]
    assert early["front"] == ["BASE"] and early["dominatedBy"] == {"COST120": ["BASE"]}
    # eight outcomes are not available: nothing is judged, each says why
    alone = rates["checks"]["EARLY_VALUE"]["said"]
    assert alone["state"] == "INSUFFICIENT" and alone["eligible"] == ["BASE"]
    assert len(alone["unavailable"]) == 8 and alone["front"] == []
    # the candidate that starts production after day 400 is outside that condition
    by_400 = design["checks"]["EARLY_VALUE_BY_400"]["said"]
    assert by_400["outside"] == ["SPIRAL-C"] and by_400["state"] == "INSUFFICIENT"
    assert script._states(groups) == {"READY": 9, "INSUFFICIENT": 9}
    for found in groups.values():
        for check in found["checks"].values():
            assert check["seconds"] > 0 and check["bytes"] > 1000
    assert set(script.timing(groups)) == {"2", "9"}
    assert script.timing(groups)["9"]["answers"] == 6


def test_asking_computes_nothing_and_moves_no_file(
    script: ModuleType, collected: dict[str, Any]
) -> None:
    assert collected["counted"] == {}
    before, after = collected["files"]
    assert before == after
    # what WOULD have been counted: an evaluation, a schedule, a candidate, a generator
    watched = collected["watched"]
    assert "minegen.experiments.runner.evaluate_case" in watched
    assert "MineTimelineBuilder.build" in watched and "DesignWorkshop.design" in watched
    assert "WorldService.generate" in watched
    assert any(name.startswith("DesignService.generate_") for name in watched)
    assert any(name.startswith("AnalysisService.capture") for name in watched)


def test_the_counter_counts_what_it_is_there_for(script: ModuleType) -> None:
    """A watch that cannot count proves nothing."""
    import minegen.experiments.runner as runner

    with script.watched() as calls:
        with pytest.raises(TypeError):
            runner.evaluate_case()  # type: ignore[call-arg]
        assert len(calls["minegen.experiments.runner.evaluate_case"]) == 1


def test_the_decision_written_in_the_tool_is_one_of_its_own(script: ModuleType) -> None:
    """The directive's five cases, decided by the tool from the JSON of a run."""

    def case(name: str, day: float, npv: float) -> dict[str, Any]:
        return {
            "caseId": name,
            "execution": "COMPLETED",
            "outcome": {
                "status": "AVAILABLE",
                "reason": None,
                "firstProductionDay": day,
                "planningNpv": npv,
                "undiscountedNetCashflow": npv,
                "mineDurationDays": 1000.0,
                "planningIrr": {"status": "NOT_DEFINED", "annualRate": None, "reason": "X"},
            },
        }

    points = {"A": (10, 100), "B": (10, 100), "C": (11, 99), "D": (9, 90), "E": (12, 110)}
    run = {"cases": [case(name, day, npv) for name, (day, npv) in points.items()]}
    early = script.independent(run, script.PROFILES["EARLY_VALUE"])
    assert early["front"] == ["A", "B", "D", "E"] and early["dominatedBy"] == {"C": ["A", "B"]}
    both = {**script.PROFILES["EARLY_VALUE"], "minPlanningNpv": 100, "maxFirstProductionDay": 10}
    bounded = script.independent(run, both)
    assert bounded["eligible"] == ["A", "B"] and bounded["outside"] == ["C", "D", "E"]
    by_rate = script.independent(run, script.PROFILES["RETURN_VALUE"])
    assert by_rate["state"] == "INSUFFICIENT" and set(by_rate["unavailable"].values()) == {"X"}
    # a direction turned round is another answer — what the self-test relies on
    small_is_better = {**script.BETTER, "planningNpv": "MIN"}
    turned = script.independent(run, script.PROFILES["EARLY_VALUE"], better=small_is_better)
    assert turned["front"] == ["D"] and turned != early


# --------------------------------------------------------------------------- #
# against fixed answers
# --------------------------------------------------------------------------- #
def test_the_answers_hold_against_fixed_answers_case_for_case(
    script: ModuleType, collected: dict[str, Any]
) -> None:
    document, reference = collected["document"], _reference(script, collected)
    held, problems = script.compare_reference(document, reference)
    assert (held, problems) == (18, [])
    # an absent list of dominators is an empty one — and nothing else is
    spare = copy.deepcopy(reference)
    spare["groups"]["M-cost"]["checks"]["EARLY_VALUE"]["dominatedBy"]["BASE"] = []
    assert script.compare_reference(document, spare) == (18, [])
    # a file that is no reference, or one that asks other questions
    assert script.compare_reference(document, {**reference, "format": "other"})[0] == 0
    other = {**reference, "profiles": {**reference["profiles"], "EARLY_CASH": {"x": "a", "y": "b"}}}
    assert (
        "the reference asks other questions than this script"
        in script.compare_reference(document, other)[1]
    )


def test_a_reference_case_is_found_by_what_it_is_one_to_one(
    script: ModuleType, collected: dict[str, Any]
) -> None:
    document, reference = collected["document"], _reference(script, collected)
    cases = reference["sourceReference"]["rows"]["M"]["cases"]
    # two labels of the reference exchanged: each now names another case than the run's
    crossed = copy.deepcopy(reference)
    a, b = crossed["sourceReference"]["rows"]["M"]["cases"][:2]
    a["label"], b["label"] = b["label"], a["label"]
    said = script.compare_reference(document, crossed)[1]
    assert any("M-grid GRID1: the case's factors are" in p for p in said), said
    # a label the run has no case for, and a case the reference has no label for
    fewer = copy.deepcopy(reference)
    fewer["groups"]["M-grid"]["order"].remove("GRID9")
    assert any("one to one" in p for p in script.compare_reference(document, fewer)[1])
    assert len(cases) == 9
    # a candidate is found by its id
    renamed = copy.deepcopy(reference)
    renamed["sourceReference"]["designComparison"]["cases"][0]["candidateId"] = "SPIRAL-X"
    assert any("L-design" in p for p in script.compare_reference(document, renamed)[1])
    # a run the reference does not have, and a group no run was collected for
    extra = copy.deepcopy(document)
    extra["groups"]["Z-grid"] = extra["groups"]["M-grid"]
    assert (
        "Z-grid: a run the reference does not have" in script.compare_reference(extra, reference)[1]
    )
    missing = copy.deepcopy(document)
    del missing["groups"]["L-design"]
    assert (
        "L-design: no run was collected for it" in script.compare_reference(missing, reference)[1]
    )


def test_the_comparison_fails_on_what_it_is_there_for(
    script: ModuleType, collected: dict[str, Any]
) -> None:
    document, runs = collected["document"], collected["runs"]
    for reference in (None, _reference(script, collected)):
        before = json.dumps(document, sort_keys=True)
        noticed, problems = script.selftest(document, runs, reference)
        assert problems == [], problems
        assert json.dumps(document, sort_keys=True) == before  # copies only
        tolerated = "a stored number within the tolerance of a reproduction"
        assert [name for name, seen in noticed.items() if not seen] == (
            [] if reference is None else [tolerated]
        )
        assert len(noticed) == (13 if reference is None else 15)
        for name in (
            "the X direction turned round",
            "the Y direction turned round",
            "an answer is missing",
            "two cases are taken for each other",
            "a dominator is dropped",
            "one case alone is judged",
            "a case without data is counted as left out by a condition",
            "the baseline moved",
            "the order changed",
        ):
            assert noticed[name] is True, name


def test_a_comparison_that_cannot_fail_is_reported(
    script: ModuleType, collected: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The self-test itself: with a comparison that never finds a difference
    every tampering goes unnoticed — and that is what it says."""
    monkeypatch.setattr(script, "compare_own", lambda document, fixed: (18, []))
    noticed, problems = script.selftest(collected["document"], collected["runs"], None)
    assert not any(noticed.values())
    assert len(problems) == len(noticed) == 13
    assert all(p.startswith("the comparison did not notice: ") for p in problems)


def test_an_answer_file_is_checked_again_without_a_store(
    script: ModuleType,
    collected: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    answers, reference = tmp_path / "objectives.json", tmp_path / "reference.json"
    answers.write_text(json.dumps(collected["document"]), encoding="utf-8")
    reference.write_text(json.dumps(_reference(script, collected)), encoding="utf-8")
    assert script.main(["--check", str(answers), "--reference", str(reference)]) == 0
    assert "18 checks of the reference held" in capsys.readouterr().out
    # another answer: exit 1, and it says which
    wrong = copy.deepcopy(collected["document"])
    wrong["groups"]["M-cost"]["checks"]["EARLY_VALUE"]["said"]["front"] = ["COST120"]
    answers.write_text(json.dumps(wrong), encoding="utf-8")
    assert script.main(["--check", str(answers), "--reference", str(reference)]) == 1
    assert "PROBLEM M-cost EARLY_VALUE: front: wanted ['BASE'], got ['COST120']" in (
        capsys.readouterr().out
    )
    # a file that is not an answer file, and a call that is no call
    answers.write_text(json.dumps({"format": "other"}), encoding="utf-8")
    assert script.main(["--check", str(answers), "--reference", str(reference)]) == 2
    for arguments in ([], ["--store", str(tmp_path)], ["--check", str(answers)]):
        with pytest.raises(SystemExit) as refused:
            script.main(arguments)
        assert refused.value.code == 2


def test_a_collection_is_refused_before_anything_is_read_when_the_store_is_not_the_store(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "out" / "objectives.json"
    assert script.main(["--store", str(tmp_path), "--output", str(output)]) == 2
    assert "missing mines ['L', 'C1', 'C2', 'R']" in capsys.readouterr().err
    assert script.main(["--store", str(tmp_path), "--output", str(output), "--rows", "Q"]) == 2
    assert not output.exists() and not output.parent.exists()

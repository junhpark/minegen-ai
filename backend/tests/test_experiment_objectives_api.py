"""Phase 24E (rule 239) — the objectives of a STORED run, through the service
and the route, in the FAST tier and for BOTH kinds of experiment.

E05  how a run ended decides what is answered: the four ways a run ends are
     answered from what they have, a run that has not ended is refused, a
     damaged result is a row without a number (the others are still
     compared), a run record that is not the record it was registered as —
     its inputs, its parent, its place under another experiment — is refused
     like every read of it, and a run of a contract this build does not read
     (or of a capture that cannot be read) is refused for THIS question only
E06  the records of PR #69 as that code wrote them and the two candidates of
     a design run are answered from the store alone: with the mine gone or
     another one in its place, after a restart, and with design experiments
     switched off — nothing evaluated, nothing written, the same bytes

71-02 (independent review of PR #71)  a run registered on a capture WITHOUT
     economic assumptions stores no amount and has no currency: a question
     that names an amount — an objective in the currency, or the planning-NPV
     bound — is refused with the cause, one that names none is answered, and
     with a currency every one of them is answered (0 and a bound below zero
     are bounds)

Every answer is held against a decision WRITTEN HERE from the JSON a
``GET …/runs/{runId}`` answers (``_expected``): another reading of the same
stored numbers, not the module under test.

Three stores, none with a mine: the store PR #69's code wrote, copied; design
runs stored through the real store and runner with the in-memory workshop;
and two 3 × 3 what-if runs made by the real runner on in-memory inputs (one
whole, one of which eight cases have no outcome). The same on real mines:
``scripts/phase24_objectives_reference.py``.
"""

from __future__ import annotations

import builtins
import contextlib
import dataclasses
import hashlib
import io
import json
import math
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import minegen.experiments.runner as runner_module
from minegen.analysis.evaluation import EvaluationSnapshot, WhatIfFactors, evaluate_case
from minegen.experiments.design import CandidateCaseDefinition
from minegen.experiments.integrity import experiment_problems, snapshot_digest
from minegen.experiments.ports import CandidateEvaluation
from minegen.experiments.records import ExperimentRecord
from minegen.experiments.runner import RunExecution
from minegen.services.experiment_design import DesignWorkshop
from minegen.services.experiment_store import ExperimentStore
from minegen.services.scenario_service import ScenarioStore
from tests.experiment_support import (
    GRID,
    ExperimentStack,
    WrittenPaths,
    experiment_record,
    run_record,
)
from tests.test_evaluation_contract import _bare, _inputs, _snapshot
from tests.test_evaluation_snapshot import _counted
from tests.test_experiment_design import (
    OUTCOMES,
    Workshop,
    _capture,
    _defined,
    _design_experiment,
)
from tests.test_experiment_run_records import (
    _DESIGN_FILES,
    VIEWS,
    Stored,
    _design_store,
    _nothing_computed_or_written,
    _parent,
    _rewrite,
    _what_if_store,
)
from tests.test_experiment_runner import ECONOMIC_GRID
from tests.test_experiment_store import _snapshot_record

DAY, NPV = "firstProductionDay", "planningNpv"
CASH, IRR, LIFE = "undiscountedNetCashflow", "planningIrr", "mineDurationDays"
#: the six questions of the reference (``MineGen_AI_Phase24E_Reference.json``)
PROFILES: dict[str, dict[str, Any]] = {
    "EARLY_VALUE": {"x": DAY, "y": NPV},
    "EARLY_VALUE_NONNEGATIVE": {"x": DAY, "y": NPV, "minPlanningNpv": 0},
    "EARLY_VALUE_BY_400": {"x": DAY, "y": NPV, "maxFirstProductionDay": 400},
    "SHORT_VALUE": {"x": LIFE, "y": NPV},
    "EARLY_CASH": {"x": DAY, "y": CASH},
    "RETURN_VALUE": {"x": IRR, "y": NPV},
}
KINDS = ("WHAT_IF", "LAYOUT_CANDIDATE")
UNAVAILABLE = "EXPERIMENT_OBJECTIVES_UNAVAILABLE"


# --------------------------------------------------------------------------- #
# the stores
# --------------------------------------------------------------------------- #
@pytest.fixture(params=KINDS)
def stored(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Stored]:
    built = (_what_if_store if request.param == "WHAT_IF" else _design_store)(tmp_path)
    yield built
    built.stack.close()


@pytest.fixture
def what_if(tmp_path: Path) -> Iterator[Stored]:
    built = _what_if_store(tmp_path)
    yield built
    built.stack.close()


@pytest.fixture
def design(tmp_path: Path) -> Iterator[Stored]:
    built = _design_store(tmp_path)
    yield built
    built.stack.close()


#: name → (what is asked, experiment id, run id, how the run ends on the in-memory inputs)
GRID_RUNS: dict[str, tuple[dict[str, Any], str, str, str]] = {
    "costs": (ECONOMIC_GRID, "c0" * 8, "c1" * 8, "SUCCEEDED"),
    "rates": ({"axes": GRID}, "d0" * 8, "d1" * 8, "PARTIAL"),
}


@dataclass
class Grid:
    """What-if runs made by the real runner and the real store on in-memory
    inputs. By default two 3 × 3 runs: ``costs`` ended whole (every case on
    the same day, four of them with a rate), ``rates`` ended with eight
    outcomes that are not available."""

    stack: ExperimentStack
    runs: dict[str, tuple[str, str]]

    @property
    def costs(self) -> tuple[str, str]:
        return self.runs["costs"]

    @property
    def rates(self) -> tuple[str, str]:
        return self.runs["rates"]


def _grid_store(
    root: Path,
    wanted: dict[str, tuple[dict[str, Any], str, str, str]] | None = None,
    *,
    currency: str | None = "USD",
    restore: Callable[[], EvaluationSnapshot] = _snapshot,
) -> Grid:
    """``currency`` is what the capture names (in US dollars, as the
    in-memory assumptions are; ``None``: a capture without assumptions) and
    ``restore`` hands over the inputs the cases are evaluated on."""
    store = ExperimentStore(root / "experiments")
    made: dict[str, tuple[str, str]] = {}
    # ONE capture for all
    capture = _snapshot_record().model_copy(update={"currency_code": currency})
    store.publish_snapshot(capture)
    for name, (body, experiment_id, run_id, ends) in (wanted or GRID_RUNS).items():
        record = experiment_record(body)
        experiment = record.model_copy(
            update={
                "experiment_id": experiment_id,
                "snapshot_digest": snapshot_digest(capture),
                "content_id": capture.content_id,
                "scenario_id": capture.scenario_id,
                "units": record.units.model_copy(update={"currency": currency}),
            }
        )
        assert experiment_problems(experiment, capture) == []
        assert experiment.units.currency == capture.currency_code == currency
        store.publish_experiment(experiment)
        run = run_record(experiment, run_id)
        execution = RunExecution(run, store, owner="test")
        store.create_run(run, execution.progress())
        assert execution.execute(restore).status == ends, name
        made[name] = (experiment_id, run_id)
    stack = ExperimentStack(ScenarioStore(root / "scenarios"), root / "experiments")
    stack.service.start()
    return Grid(stack, made)


@pytest.fixture
def grid(tmp_path: Path) -> Iterator[Grid]:
    built = _grid_store(tmp_path)
    yield built
    built.stack.close()


# --------------------------------------------------------------------------- #
# asking, and the decision written here
# --------------------------------------------------------------------------- #
def _url(experiment_id: str, run_id: str) -> str:
    return f"/api/v1/experiments/{experiment_id}/runs/{run_id}/objectives"


def _ask(stack: ExperimentStack, experiment_id: str, run_id: str, **question: Any) -> Any:
    params = question or PROFILES["EARLY_VALUE"]
    return stack.client.get(_url(experiment_id, run_id), params=params)


def _answer(stack: ExperimentStack, experiment_id: str, run_id: str, **question: Any) -> Any:
    answer = _ask(stack, experiment_id, run_id, **question)
    assert answer.status_code == 200, answer.text
    document = json.loads(
        answer.text, parse_constant=lambda name: pytest.fail(f"{name} in an answer")
    )
    assert isinstance(document, dict)
    return document


def _refused(answer: Any, status: int, code: str) -> dict[str, Any]:
    assert answer.status_code == status, (answer.status_code, answer.text[:300])
    detail: dict[str, Any] = answer.json()["detail"]
    assert detail["code"] == code, detail
    # a refusal carries no part of an answer
    assert not {"rows", "frontCaseIds", "coverage", "state"} & set(detail)
    return detail


#: larger is better (+1) or smaller is (-1) — stated here, not read from the module
_BETTER = {DAY: -1, LIFE: -1, NPV: 1, CASH: 1, IRR: 1}


def _stored_number(case: dict[str, Any], key: str) -> float | None:
    """The number a stored outcome has of a metric, read from the JSON of a
    run — ``None`` when there is none to compare."""
    outcome = case["outcome"]
    if case["execution"] != "COMPLETED" or outcome is None or outcome["status"] != "AVAILABLE":
        return None
    if key == IRR:
        rate = outcome["planningIrr"]
        return rate["annualRate"] if rate["status"] == "DEFINED" else None
    value = outcome[key]
    return value if type(value) in (int, float) else None


def _expected(run: dict[str, Any], question: dict[str, Any]) -> dict[str, Any]:
    """The answer to a question, decided from the JSON of the run."""
    x, y = question["x"], question["y"]
    at_least, at_most = question.get("minPlanningNpv"), question.get("maxFirstProductionDay")
    needed = [x, y] + [NPV] * (at_least is not None) + [DAY] * (at_most is not None)
    unavailable, outside, eligible = [], [], []
    for case in run["cases"]:
        if any(_stored_number(case, key) is None for key in needed):
            unavailable.append(case["caseId"])
            continue
        npv, day = _stored_number(case, NPV), _stored_number(case, DAY)
        below = at_least is not None and npv is not None and npv < at_least
        late = at_most is not None and day is not None and day > at_most
        (outside if below or late else eligible).append(case["caseId"])
    by_id = {case["caseId"]: case for case in run["cases"]}
    score = {
        c: (_BETTER[x] * _stored_number(by_id[c], x), _BETTER[y] * _stored_number(by_id[c], y))  # type: ignore[operator]
        for c in eligible
    }
    dominated_by: dict[str, list[str]] = {}
    if len(eligible) >= 2:
        for mine in eligible:
            dominated_by[mine] = [
                other
                for other in eligible
                if other != mine
                and score[other][0] >= score[mine][0]
                and score[other][1] >= score[mine][1]
                and score[other] != score[mine]
            ]
    return {
        "state": "READY" if len(eligible) >= 2 else "INSUFFICIENT",
        "unavailable": unavailable,
        "outside": outside,
        "eligible": eligible,
        "front": [c for c in eligible if c in dominated_by and not dominated_by[c]],
        "dominatedBy": {c: by for c, by in dominated_by.items() if by},
    }


def _said(document: dict[str, Any]) -> dict[str, Any]:
    """An answer in the shape of ``_expected``."""
    rows = document["rows"]
    return {
        "state": document["state"],
        "unavailable": [r["caseId"] for r in rows if r["eligibility"] == "UNAVAILABLE"],
        "outside": [r["caseId"] for r in rows if r["eligibility"] == "OUTSIDE"],
        "eligible": [r["caseId"] for r in rows if r["eligibility"] == "ELIGIBLE"],
        "front": document["frontCaseIds"],
        "dominatedBy": {
            r["caseId"]: r["dominatedByCaseIds"] for r in rows if r["dominatedByCaseIds"]
        },
    }


def _held(stack: ExperimentStack, experiment_id: str, run_id: str) -> dict[str, dict[str, Any]]:
    """Every question of the reference asked of one run, each answer held
    against the decision written here and against the run it is of."""
    shown = stack.run(experiment_id, run_id)
    assert shown.status_code == 200, shown.text
    run = shown.json()
    answers = {}
    for name, question in PROFILES.items():
        document = _answer(stack, experiment_id, run_id, **question)
        assert _said(document) == _expected(run, question), name
        _consistent(document, run)
        answers[name] = document
    return answers


def _consistent(document: dict[str, Any], run: dict[str, Any]) -> None:
    """What every answer says, whatever the question: it is of this run, it
    has every case of it in its order with the numbers as they are stored,
    and its counts add up."""
    source = document["source"]
    for key in ("experimentId", "runId", "parentRunId", "scenarioId", "snapshotId", "contentId"):
        assert source[key] == run[key], key
    assert source["runStatus"] == run["status"] and source["runReasonCode"] == run["reasonCode"]
    assert source["runReason"] == run["reason"] and source["contracts"] == run["contracts"]
    assert source["baselineCaseId"] == run["baselineCaseId"]
    assert source["kind"] == run.get("kind", "WHAT_IF")
    assert document["warnings"] == run["warnings"]
    rows = document["rows"]
    assert [(r["caseId"], r["ordinal"]) for r in rows] == [
        (c["caseId"], c["ordinal"]) for c in run["cases"]
    ]
    for row, case in zip(rows, run["cases"], strict=True):
        assert (row["label"], row["baseline"], row["execution"]) == (
            case["label"],
            case["baseline"],
            case["execution"],
        )
        outcome = case["outcome"]
        assert row["outcomeStatus"] == (None if outcome is None else outcome["status"])
        for key in (DAY, NPV, CASH, LIFE):
            assert row["values"][key] == (None if outcome is None else outcome[key]), key
        assert row["endDay"] == (None if outcome is None else outcome["endDay"])
        rate = None if outcome is None else outcome["planningIrr"]
        defined = rate is not None and rate["status"] == "DEFINED"
        assert row["values"][IRR] == (rate["annualRate"] if rate and defined else None)
        if "candidateId" in case:
            assert row["factors"] is None and row["candidate"] == {
                "candidateId": case["candidateId"],
                "rank": case["rank"],
                "family": case["family"],
                "targetGradient": case["targetGradient"],
            }
        else:
            assert row["candidate"] is None and row["factors"] == case["factors"]
        judged = document["state"] == "READY" and row["eligibility"] == "ELIGIBLE"
        assert (row["dominance"] is not None) == judged
        assert (row["reasons"] == []) == (row["eligibility"] == "ELIGIBLE")
    coverage = document["coverage"]
    counted = {
        name: sum(1 for r in rows if r["eligibility"] == name.upper())
        for name in ("unavailable", "outside", "eligible")
    }
    assert coverage["total"] == len(rows) == sum(counted.values())
    assert {k: coverage[k] for k in counted} == counted
    assert coverage["partialRun"] == (run["status"] != "SUCCEEDED")
    if document["state"] == "READY":
        assert coverage["nonDominated"] == len(document["frontCaseIds"])
        assert coverage["nonDominated"] + coverage["dominated"] == coverage["eligible"]
    else:
        assert coverage["nonDominated"] is None and coverage["dominated"] is None
        assert document["frontCaseIds"] == [] and not any(r["dominatedByCaseIds"] for r in rows)


# --------------------------------------------------------------------------- #
# E06 — a stored run of either kind, from the store alone
# --------------------------------------------------------------------------- #
def test_e06_a_stored_run_of_either_kind_is_answered_from_its_records(stored: Stored) -> None:
    stack = stored.stack
    before = stack.files()
    written = WrittenPaths()
    with _nothing_computed_or_written(stored), written:
        answers = _held(stack, stored.eid, stored.rid)
        first = _ask(stack, stored.eid, stored.rid).content
        assert _ask(stack, stored.eid, stored.rid).content == first  # the same bytes again
    assert written.paths == [] and stack.files() == before
    document = answers["EARLY_VALUE"]
    assert document["format"] == "experiment-objectives-v1"
    assert document["source"]["kind"] == stored.kind
    assert document["source"]["currencyCode"] == "USD"
    assert (document["x"]["unit"], document["y"]["unit"]) == ("d", "USD")
    # the later case of the two is the one that is dominated
    one, two = document["rows"]
    if stored.kind == "WHAT_IF":
        assert document["source"]["design"] is None and document["varyingFactors"] == [
            {"key": "developmentRate", "minimum": 1.0, "maximum": 1.2, "values": [1.0, 1.2]}
        ]
        assert document["frontCaseIds"] == [two["caseId"]]
        assert one["dominatedByCaseIds"] == [two["caseId"]] and one["baseline"]
    else:
        assert document["varyingFactors"] is None
        assert document["source"]["design"]["procedure"]
        assert one["candidate"]["candidateId"] == "SPIRAL-A"
        assert (one["values"][NPV], one["values"][DAY]) == (
            OUTCOMES["SPIRAL-A"][0],
            OUTCOMES["SPIRAL-A"][2],
        )
        assert document["frontCaseIds"] == [one["caseId"]]
        assert two["dominatedByCaseIds"] == [one["caseId"]]
    # nothing of this machine, of a request or of an exception is in an answer
    text = first.decode("utf-8")
    for private in (str(stored.root), "keyDigest", "requestDigest", "Traceback", '"problem"'):
        assert private not in text
    # a new server process on the same files answers the same bytes
    again = stack.restart()
    stored.stack = again
    assert _ask(again, stored.eid, stored.rid).content == first
    assert again.files() == before


def test_e06_the_records_pr69_wrote_are_answered_with_the_numbers_they_hold(
    what_if: Stored,
) -> None:
    stack = what_if.stack
    with _nothing_computed_or_written(what_if):
        for name, (experiment_id, run_id) in VIEWS["order"].items():
            recorded = VIEWS["runs"][run_id]  # what the code of then answered for the run
            answers = _held(stack, experiment_id, run_id)
            document = answers["EARLY_VALUE"]
            for row, case in zip(document["rows"], recorded["cases"], strict=True):
                assert row["caseId"] == case["caseId"]
                if case["outcome"] is not None:
                    assert row["values"][NPV] == case["outcome"]["planningNpv"], name
                    assert row["values"][DAY] == case["outcome"]["firstProductionDay"], name
            assert document["source"]["runStatus"] == recorded["status"] == name.upper()
    partial = _answer(stack, *VIEWS["order"]["partial"])
    assert partial["state"] == "INSUFFICIENT" and partial["coverage"] == {
        "total": 2,
        "unavailable": 1,
        "outside": 0,
        "eligible": 1,
        "nonDominated": None,
        "dominated": None,
        "partialRun": True,
        "complete": False,
    }
    assert partial["rows"][1]["reasons"] == [
        {
            "code": "EXECUTION_NOT_COMPLETED",
            "metric": None,
            "constraint": None,
            "status": "ERROR",
            "reason": "EVALUATION_BUDGET_EXCEEDED",
            "stage": "BUDGET",
            "limit": None,
            "actual": None,
        }
    ]
    assert partial["rows"][0]["dominance"] is None  # one case alone is not the better one
    # cancelled after two of nine — the baseline among the cases never run:
    # the two that were are compared with each other, and no baseline is chosen
    cancelled = _answer(stack, *VIEWS["order"]["cancelled"])
    rows = cancelled["rows"]
    assert cancelled["state"] == "READY" and cancelled["coverage"]["eligible"] == 2
    assert cancelled["coverage"]["unavailable"] == 7 and cancelled["coverage"]["partialRun"]
    assert cancelled["source"]["runReasonCode"] == "CANCELLED_BY_REQUEST"
    assert [r["reasons"][0]["status"] for r in rows[2:]] == ["NOT_RUN"] * 7
    baseline = next(r for r in rows if r["baseline"])
    assert baseline["eligibility"] == "UNAVAILABLE"
    assert cancelled["source"]["baselineCaseId"] == baseline["caseId"]
    # the same day, another value: the second dominates the first
    assert rows[0]["values"][DAY] == rows[1]["values"][DAY] and cancelled["x"]["constant"] is True
    assert cancelled["frontCaseIds"] == [rows[1]["caseId"]]


def test_e06_a_run_of_nine_cases_and_every_question_of_the_reference(grid: Grid) -> None:
    stack = grid.stack
    before = stack.files()
    answers = _held(stack, *grid.costs)
    assert stack.files() == before
    early = answers["EARLY_VALUE"]
    ids = [row["caseId"] for row in early["rows"]]
    # every case starts production on the same day: the case that costs least is alone
    assert early["x"]["constant"] is True and early["frontCaseIds"] == [ids[0]]
    assert early["coverage"]["dominated"] == 8
    assert early["rows"][8]["dominatedByCaseIds"] == ids[:8]  # EVERY case that dominates
    assert early["planningNpv"] == {"eligible": 9, "known": 9, "negative": 0, "allNegative": False}
    assert [f["key"] for f in early["varyingFactors"]] == ["developmentCost", "miningCost"]
    assert early["source"]["currencyCode"] == "USD" and early["y"]["unit"] == "USD"
    # by the rate: four cases have one, and the five that have none say why
    by_rate = answers["RETURN_VALUE"]
    assert by_rate["state"] == "READY" and by_rate["coverage"]["eligible"] == 4
    assert by_rate["x"]["unit"] == "FRACTION_PER_YEAR"
    without = [r for r in by_rate["rows"] if r["eligibility"] == "UNAVAILABLE"]
    assert len(without) == 5
    assert {(r["reasons"][0]["status"], r["reasons"][0]["reason"]) for r in without} == {
        ("NOT_DEFINED", "NO_SIGN_CHANGE")
    }
    assert all(r["reasons"][0]["metric"] == IRR for r in without)
    # a bound between two stored values leaves the cases on its side — the bound included
    values = sorted(row["values"][NPV] for row in early["rows"])
    bounded = _answer(stack, *grid.costs, x=DAY, y=NPV, minPlanningNpv=repr(values[4]))
    assert bounded["coverage"]["eligible"] == 5 and bounded["coverage"]["outside"] == 4
    assert bounded["constraints"]["minPlanningNpv"]["value"] == values[4]
    assert all(r["reasons"][0]["limit"] == values[4] for r in bounded["rows"] if r["reasons"])
    # the run where eight outcomes are not available: nothing is judged, each says why
    rates = _held(stack, *grid.rates)["EARLY_VALUE"]
    assert rates["source"]["runStatus"] == "PARTIAL" and rates["state"] == "INSUFFICIENT"
    assert rates["coverage"]["unavailable"] == 8 and rates["coverage"]["eligible"] == 1
    refused = [r for r in rates["rows"] if r["eligibility"] == "UNAVAILABLE"]
    assert {r["reasons"][0]["code"] for r in refused} == {"OUTCOME_NOT_AVAILABLE"}
    assert {r["outcomeStatus"] for r in refused} == {"NOT_AVAILABLE"}
    assert all(r["reasons"][0]["reason"] for r in refused)  # the stored reason, kept


def test_e06_the_mine_gone_or_another_in_its_place_changes_nothing(stored: Stored) -> None:
    """These stores never had the mine (the source is DELETED). Then a mine
    of the same name appears: the answer is the same bytes and the mine is as
    it was put there."""
    stack = stored.stack
    scenario_id = stack.run(stored.eid, stored.rid).json()["scenarioId"]
    assert stack.experiment(stored.eid).json()["source"]["relation"] == "DELETED"
    first = _ask(stack, stored.eid, stored.rid).content
    planted = stored.root / "scenarios" / scenario_id
    planted.mkdir(parents=True)
    (planted / "scenario.json").write_text('{"another": "mine"}', encoding="utf-8")
    (planted / "economics.json").write_text('{"currencyCode": "EUR"}', encoding="utf-8")
    state = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in planted.iterdir()}
    with _nothing_computed_or_written(stored):
        assert _ask(stack, stored.eid, stored.rid).content == first
    assert {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in planted.iterdir()} == state
    assert json.loads(first)["source"]["currencyCode"] == "USD"  # the capture's, not a mine's


def test_e06_a_stored_design_run_is_answered_with_design_experiments_switched_off(
    design: Stored,
) -> None:
    first = _ask(design.stack, design.eid, design.rid).content
    off = design.stack.restart(design_enabled=False)
    design.stack = off
    assert off.experiment(design.eid).json()["newRuns"]["allowed"] is False
    assert _ask(off, design.eid, design.rid).content == first
    _held(off, design.eid, design.rid)


def test_e06_a_retry_answers_for_itself_and_leaves_the_run_it_retries_as_it_was(
    stored: Stored,
) -> None:
    before = _ask(stored.stack, stored.eid, stored.rid).content
    retry = stored.retry(stored.rid)
    document = _answer(stored.stack, stored.eid, retry)
    assert document["source"]["runId"] == retry and document["source"]["parentRunId"] == stored.rid
    assert len(document["rows"]) == 2  # its own cases: the parent's are not counted in
    _held(stored.stack, stored.eid, retry)
    assert _ask(stored.stack, stored.eid, stored.rid).content == before


# --------------------------------------------------------------------------- #
# E05 — how a run ended
# --------------------------------------------------------------------------- #
def _design_run_ending(stored: Stored, run_id: str, how: str) -> None:
    """A design run of the stored experiment that ends ``how`` — through the
    real store and the real runner."""
    store = stored.stack.store
    experiment: ExperimentRecord = store.read_experiment(stored.eid)
    run = run_record(experiment, run_id)
    execution = RunExecution(run, store, owner="test")
    store.create_run(run, execution.progress())
    workshop = Workshop()
    if how == "CANCELLED":
        final = execution.request_cancel()
        assert final is not None
    else:
        if how in ("PARTIAL", "FAILED"):
            workshop.fail["SPIRAL-C"] = ("LEVELS", "LEVELS_FAILED")
        if how == "FAILED":
            workshop.fail["SPIRAL-A"] = ("NETWORK", "NETWORK_FAILED")
        final = execution.execute(lambda: workshop)  # type: ignore[arg-type, return-value]
    assert final.status == how


@pytest.mark.parametrize(
    ("how", "reason", "eligible", "statuses"),
    [
        ("SUCCEEDED", None, 2, ["COMPLETED", "COMPLETED"]),
        ("PARTIAL", None, 1, ["COMPLETED", "ERROR"]),
        ("FAILED", "NO_VALID_RESULT", 0, ["ERROR", "ERROR"]),
        ("CANCELLED", "CANCELLED_BY_REQUEST", 0, ["NOT_RUN", "NOT_RUN"]),
    ],
)
def test_e05_each_way_a_run_ends_is_answered_from_what_it_has(
    design: Stored, how: str, reason: str | None, eligible: int, statuses: list[str]
) -> None:
    run_id = "ab" * 8
    _design_run_ending(design, run_id, how)
    with _nothing_computed_or_written(design):
        document = _held(design.stack, design.eid, run_id)["EARLY_VALUE"]
    assert document["source"]["runStatus"] == how and document["source"]["runReasonCode"] == reason
    assert [row["execution"] for row in document["rows"]] == statuses
    coverage = document["coverage"]
    assert (coverage["total"], coverage["eligible"]) == (2, eligible)
    assert coverage["partialRun"] == (how != "SUCCEEDED")
    assert coverage["complete"] == (how == "SUCCEEDED")
    assert document["state"] == ("READY" if eligible == 2 else "INSUFFICIENT")
    told = [row["reasons"][0] for row in document["rows"] if row["reasons"]]
    if how == "PARTIAL":
        assert [(r["status"], r["reason"], r["stage"]) for r in told] == [
            ("ERROR", "LEVELS_FAILED", "LEVELS")
        ]
    if how == "FAILED":
        assert [(r["reason"], r["stage"]) for r in told] == [
            ("NETWORK_FAILED", "NETWORK"),
            ("LEVELS_FAILED", "LEVELS"),
        ]


def test_e05_a_run_that_has_not_ended_is_not_compared(stored: Stored) -> None:
    store = stored.stack.store
    run = run_record(store.read_experiment(stored.eid), "9" * 16)
    store.create_run(run, RunExecution(run, store, owner="test").progress())
    assert stored.stack.run(stored.eid, run.run_id).json()["status"] == "QUEUED"
    with _nothing_computed_or_written(stored):
        detail = _refused(
            _ask(stored.stack, stored.eid, run.run_id), 409, "EXPERIMENT_RUN_NOT_FINISHED"
        )
        assert "has not ended" in detail["message"]
        # ... and the run beside it that has ended is answered
        assert _ask(stored.stack, stored.eid, stored.rid).status_code == 200


def _case_files(stored: Stored, run_id: str | None = None) -> list[Path]:
    return sorted((stored.run_file(run_id).parent / "cases").glob("*.json"))


def test_e05_a_damaged_result_is_a_row_without_a_number(stored: Stored) -> None:
    sound = _answer(stored.stack, stored.eid, stored.rid)
    baseline = _case_files(stored)[0]
    stored_value = json.loads(baseline.read_bytes())["outcome"]["planningNpv"]
    _rewrite(baseline, lambda d: d["outcome"].update(planningNpv=1e12))  # it would dominate
    with _nothing_computed_or_written(stored):
        document = _answer(stored.stack, stored.eid, stored.rid)
        _consistent(document, stored.stack.run(stored.eid, stored.rid).json())
    row, other = document["rows"]
    assert row["baseline"] and row["execution"] == "DAMAGED" and row["outcomeStatus"] is None
    assert set(row["values"].values()) == {None} and row["endDay"] is None
    assert row["negativePlanningNpv"] is None and row["dominance"] is None
    assert [(r["code"], r["status"]) for r in row["reasons"]] == [
        ("EXECUTION_NOT_COMPLETED", "DAMAGED")
    ]
    # neither the number it had nor the one put in its place is anywhere in the answer
    text = json.dumps(document)
    assert repr(stored_value) not in text and "1000000000000.0" not in text
    # one case is left: nothing is judged, and the baseline is not chosen again
    assert document["state"] == "INSUFFICIENT" and document["coverage"]["complete"] is False
    assert document["source"]["baselineCaseId"] == row["caseId"]
    assert other["values"] == sound["rows"][1]["values"] and other["dominance"] is None
    assert len(document["warnings"]) == 2  # the run's own, as it gives them


def _republish(case_file: Path, change: Any) -> None:
    """Edit a stored result AND make the final record name the edited bytes:
    the size and the SHA-256 agree again, so the check of what was published
    does not see the edit (no secret is needed for it)."""
    _rewrite(case_file, change)
    data = case_file.read_bytes()
    case_id = json.loads(data)["caseId"]

    def name_it(final: dict[str, Any]) -> None:
        for entry in final["cases"]:
            if entry["caseId"] == case_id:
                entry.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())

    _rewrite(case_file.parent.parent / "final.json", name_it)


NOT_STORED_AS_A_NUMBER = {
    "the same NPV, quoted": lambda o: o.update(planningNpv=str(o["planningNpv"])),
    "an NPV of true": lambda o: o.update(planningNpv=True),
    "a first production day of false": lambda o: o.update(firstProductionDay=False),
    "a day between blanks": lambda o: o.update(firstProductionDay=" 12 "),
    "a quoted mine life": lambda o: o.update(mineDurationDays=str(o["mineDurationDays"])),
    "a quoted cashflow": lambda o: o.update(undiscountedNetCashflow="1e12"),
    "a quoted rate": lambda o: o["planningIrr"].update(annualRate="0.25"),
}


@pytest.mark.parametrize("what", NOT_STORED_AS_A_NUMBER)
def test_e04_a_text_or_a_boolean_that_is_stored_is_never_read_as_a_number(
    stored: Stored, what: str
) -> None:
    """Independent review (24E) B1 — directive §4.2-2: a boolean and a number
    written as a text are not converted. Read leniently, ``"697172.98"`` was
    697172.98 and ``true`` was 1: the case was compared, exported and shown
    with a number its record does not hold. A stored result is read as it is
    WRITTEN; one that is not written as a result is a DAMAGED row — in the
    comparison, in the run and in both exports alike."""
    sound = _answer(stored.stack, stored.eid, stored.rid)
    first = _case_files(stored)[0]
    _republish(first, lambda d: NOT_STORED_AS_A_NUMBER[what](d["outcome"]))
    with _nothing_computed_or_written(stored):
        document = _answer(stored.stack, stored.eid, stored.rid)
        run = stored.stack.run(stored.eid, stored.rid).json()
        _consistent(document, run)
    row, other = document["rows"]
    assert row["execution"] == "DAMAGED" and set(row["values"].values()) == {None}, what
    assert row["eligibility"] == "UNAVAILABLE" and row["dominance"] is None
    assert document["state"] == "INSUFFICIENT"  # one case is left: nothing is judged
    assert other["values"] == sound["rows"][1]["values"]
    # the run and its exports say the same of that case: no number
    assert run["cases"][0]["execution"] == "DAMAGED" and run["cases"][0]["outcome"] is None
    exported = stored.export("json").json()["cases"][0]
    assert exported["execution"] == "DAMAGED" and exported["outcome"] is None
    line = stored.export("csv").text.splitlines()[1]
    assert ",DAMAGED," in line


def test_e04_a_number_written_as_a_whole_number_is_the_number(stored: Stored) -> None:
    """… and what IS a number stays one: ``10`` where ``10.0`` was written is
    the same stored value, and the case is read and compared as before."""
    sound = _answer(stored.stack, stored.eid, stored.rid)
    first = _case_files(stored)[0]
    whole: list[str] = []

    def as_whole_numbers(node: Any, at: str = "") -> Any:
        if isinstance(node, dict):
            return {k: as_whole_numbers(v, f"{at}.{k}") for k, v in node.items()}
        if isinstance(node, list):
            return [as_whole_numbers(v, f"{at}[]") for v in node]
        if isinstance(node, float) and node == int(node):
            whole.append(at)
            return int(node)
        return node

    _republish(first, lambda d: d.update(outcome=as_whole_numbers(d["outcome"])))
    assert whole, "the stored outcome holds no number that is a whole number"
    with _nothing_computed_or_written(stored):
        assert _answer(stored.stack, stored.eid, stored.rid) == sound


def test_e05_the_cases_beside_a_damaged_baseline_are_still_compared(grid: Grid) -> None:
    experiment_id, run_id = grid.costs
    sound = _answer(grid.stack, experiment_id, run_id)
    cases = grid.stack.root / "experiments" / experiment_id / "runs" / run_id / "cases"
    baseline = sorted(cases.glob("*.json"))[4]
    _rewrite(baseline, lambda d: d["outcome"].update(planningNpv=1e12))
    document = _answer(grid.stack, experiment_id, run_id)
    _consistent(document, grid.stack.run(experiment_id, run_id).json())
    damaged = document["rows"][4]
    assert damaged["baseline"] and damaged["execution"] == "DAMAGED"
    assert document["state"] == "READY" and document["coverage"]["eligible"] == 8
    # the comparison of the others is what it was without that row
    assert document["frontCaseIds"] == sound["frontCaseIds"]
    for row, was in zip(document["rows"], sound["rows"], strict=True):
        if row is not damaged:
            assert row["dominatedByCaseIds"] == [
                c for c in was["dominatedByCaseIds"] if c != damaged["caseId"]
            ]


def test_e05_a_run_record_that_is_not_the_record_it_was_registered_as(stored: Stored) -> None:
    run_file = stored.run_file()
    sound = run_file.read_bytes()
    edits = {
        "another scenario": lambda d: d.update(scenarioId="other"),
        "other content": lambda d: d.update(contentId="0" * 64),
        "its own parent": _parent(stored.rid, recomputed=True),
        "a parent the experiment does not have": _parent("0" * 16, recomputed=True),
        "a parent of another experiment": _parent(stored.other_rid, recomputed=True),
        "a parent without the request that names it": _parent("0" * 16, recomputed=False),
    }
    for what, edit in edits.items():
        _rewrite(run_file, edit)
        with _nothing_computed_or_written(stored):
            detail = _refused(
                _ask(stored.stack, stored.eid, stored.rid), 409, "EXPERIMENT_RECORD_DAMAGED"
            )
            assert detail["problems"], what
            # like every read of it: the run is not shown either
            assert stored.stack.run(stored.eid, stored.rid).status_code == 409, what
        run_file.write_bytes(sound)
    assert _ask(stored.stack, stored.eid, stored.rid).status_code == 200


def test_e05_a_final_record_that_is_not_the_end_of_the_run(stored: Stored) -> None:
    final = stored.run_file().parent / "final.json"
    _rewrite(final, lambda d: d.update(status="PARTIAL"))
    with _nothing_computed_or_written(stored):
        detail = _refused(
            _ask(stored.stack, stored.eid, stored.rid), 409, "EXPERIMENT_RECORD_DAMAGED"
        )
    assert "final record" in detail["message"]


def test_e05_a_run_is_asked_for_under_its_own_experiment_or_it_is_not_there(
    stored: Stored,
) -> None:
    with _nothing_computed_or_written(stored):
        # the run exists — under another experiment: no other experiment is searched
        _refused(_ask(stored.stack, stored.other_eid, stored.rid), 404, "EXPERIMENT_RUN_NOT_FOUND")
        _refused(_ask(stored.stack, stored.eid, "0" * 16), 404, "EXPERIMENT_RUN_NOT_FOUND")
        _refused(_ask(stored.stack, "0" * 16, stored.rid), 404, "EXPERIMENT_NOT_FOUND")
    for odd in ("..", "a/b", "A" * 16, "x" * 300):
        answer = stored.stack.client.get(_url(stored.eid, odd), params=PROFILES["EARLY_VALUE"])
        assert answer.status_code == 404, (odd, answer.status_code)


def test_e05_only_the_experiment_changed_the_run_answers_with_its_own_definition(
    stored: Stored,
) -> None:
    before = _answer(stored.stack, stored.eid, stored.rid)
    assert before["warnings"] == []
    _rewrite(stored.experiment_file(), lambda d: d["definition"].update(name="renamed since"))
    with _nothing_computed_or_written(stored):
        after = _answer(stored.stack, stored.eid, stored.rid)
    # what the experiment says today is a warning, kept — never mixed in
    assert len(after["warnings"]) == 1 and "this run's own" in after["warnings"][0]
    assert after["warnings"] == stored.stack.run(stored.eid, stored.rid).json()["warnings"]
    assert after["source"]["experimentName"] == before["source"]["experimentName"]
    assert {**after, "warnings": []} == before


def test_e05_a_contract_this_build_does_not_read_refuses_this_question_only(
    stored: Stored,
) -> None:
    run_file = stored.run_file()
    sound = run_file.read_bytes()
    for contracts, said in (
        ({"evaluationContract": "evaluation-v0"}, "evaluation contract 'evaluation-v0'"),
        ({"storeFormat": "experiment-store-v0"}, "store format 'experiment-store-v0'"),
    ):
        _rewrite(run_file, lambda d, contracts=contracts: d["contracts"].update(contracts))
        with _nothing_computed_or_written(stored):
            detail = _refused(_ask(stored.stack, stored.eid, stored.rid), 409, UNAVAILABLE)
            assert detail["reasonCode"] == "CONTRACT_UNSUPPORTED" and said in detail["message"]
            assert {"storeFormat", "evaluationContract"} <= set(detail)
            # the history of the run answers as it did
            shown = stored.stack.run(stored.eid, stored.rid)
            assert shown.status_code == 200 and len(shown.json()["cases"]) == 2
            assert stored.export("json").status_code == 200
        run_file.write_bytes(sound)
    # another COMMIT of the code under the same contract is the same evaluation
    _rewrite(run_file, lambda d: d["contracts"].update(engineSha="b" * 40))
    assert _answer(stored.stack, stored.eid, stored.rid)["source"]["contracts"]["engineSha"] == (
        "b" * 40
    )


def test_e05_a_capture_that_cannot_be_read_leaves_the_currency_unknown(stored: Stored) -> None:
    stored.capture_file().unlink()
    with _nothing_computed_or_written(stored):
        # (a question about days alone is refused as well: EVERY answer states
        # the planning NPV and the cashflow of each case, and says which are
        # negative — amounts whose currency would not be known)
        days_only = {"x": DAY, "y": "mineDurationDays"}
        rate_by_day = {"x": IRR, "y": "mineDurationDays", "maxFirstProductionDay": 400}
        for question in (*PROFILES.values(), days_only, rate_by_day):
            detail = _refused(
                _ask(stored.stack, stored.eid, stored.rid, **question), 409, UNAVAILABLE
            )
            assert detail["reasonCode"] == "CURRENCY_NOT_ESTABLISHED"
            assert detail["snapshotId"] == stored.snapshot_id
        shown = stored.stack.run(stored.eid, stored.rid)
        assert shown.status_code == 200 and shown.json()["cases"][0]["outcome"] is not None
        assert stored.export("json").status_code == 200


# --------------------------------------------------------------------------- #
# independent review 71-02 — a capture WITHOUT economic assumptions
# --------------------------------------------------------------------------- #
#: the two cases of the review: the base, and development 1.2 × as dear
TWO_CASES = {"cases": [{"factors": {}}, {"factors": {"developmentCost": 1.2}}]}
NOT_CONFIGURED = "ECONOMICS_NOT_CONFIGURED"
NO_ASSUMPTIONS = "Planning economics is not configured."
#: questions that name no amount: answered, whatever the capture holds
NO_AMOUNT: dict[str, dict[str, Any]] = {
    "days": {"x": DAY, "y": LIFE},
    "days-turned": {"x": LIFE, "y": DAY},
    "days-by-a-day": {"x": DAY, "y": LIFE, "maxFirstProductionDay": 400},
    "a-rate": {"x": DAY, "y": IRR},
    "a-rate-by-day-0": {"x": IRR, "y": LIFE, "maxFirstProductionDay": 0},
}
#: questions that name one, and the names a refusal gives — objectives first
AMOUNTS: list[tuple[dict[str, Any], list[str]]] = [
    ({"x": DAY, "y": NPV}, [NPV]),
    ({"x": NPV, "y": DAY}, [NPV]),
    ({"x": CASH, "y": LIFE}, [CASH]),
    ({"x": NPV, "y": CASH}, [NPV, CASH]),
    ({"x": CASH, "y": NPV}, [CASH, NPV]),
    ({"x": IRR, "y": NPV}, [NPV]),
    ({"x": DAY, "y": LIFE, "minPlanningNpv": "0"}, ["minPlanningNpv"]),
    ({"x": DAY, "y": LIFE, "minPlanningNpv": "-0"}, ["minPlanningNpv"]),
    ({"x": DAY, "y": LIFE, "minPlanningNpv": "-25.5"}, ["minPlanningNpv"]),
    (
        {"x": DAY, "y": IRR, "minPlanningNpv": "1e9", "maxFirstProductionDay": "400"},
        ["minPlanningNpv"],
    ),
    ({"x": DAY, "y": NPV, "minPlanningNpv": "0"}, [NPV, "minPlanningNpv"]),
]


def _numbers(question: dict[str, Any]) -> dict[str, Any]:
    """A question with its bounds as the numbers they are written as."""
    bounds = ("minPlanningNpv", "maxFirstProductionDay")
    return {k: float(v) if k in bounds else v for k, v in question.items()}


def _bare_snapshot() -> EvaluationSnapshot:
    """The in-memory mine, captured WITHOUT assumptions."""
    return _snapshot(_bare(_inputs()))


class _BareWorkshop(Workshop):
    """The two candidates designed on inputs without assumptions: each has
    the schedule it has in ``OUTCOMES``, and its outcome is what the real
    evaluation makes of a mine without assumptions — no amount, no rate."""

    def design(self, run_id: str, case: CandidateCaseDefinition, **how: Any) -> CandidateEvaluation:
        made = super().design(run_id, case, **how)
        _npv, days, first = OUTCOMES[case.candidate_id]
        outcome = evaluate_case(_bare_snapshot(), WhatIfFactors()).model_copy(
            update={"mine_duration_days": days, "end_day": days, "first_production_day": first}
        )
        return dataclasses.replace(made, outcome=outcome)


def _bare_design_store(root: Path) -> tuple[ExperimentStack, str, str, str]:
    """A design run stored by the real store and runner on a capture whose
    assumptions were NOT there: four files kept, ``economics.json`` absent,
    no currency."""
    store = ExperimentStore(root / "experiments")
    files: list[dict[str, Any]] = []
    for n, (kind, name) in enumerate(_DESIGN_FILES, start=1):
        data = f"kept bytes of {name}".encode()
        there = kind != "ECONOMICS"
        files.append(
            {
                "name": name,
                "kind": kind,
                "present": there,
                "revision": f"{n:016x}" if there else None,
                "mtimeNs": 1_700_000_000_000_000_000 + n if there else None,
                "size": len(data) if there else None,
                "sha256": store.put_blob(data)[0] if there else None,
            }
        )
    capture = _capture(
        files=files, totalBytes=sum(f["size"] or 0 for f in files), currencyCode=None
    )
    store.publish_snapshot(capture)
    base = _design_experiment(_defined(["SPIRAL-A", "SPIRAL-C"], "SPIRAL-A"))
    experiment = base.model_copy(
        update={
            "snapshot_digest": snapshot_digest(capture),
            "units": base.units.model_copy(update={"currency": None}),
            "limits": base.limits.model_copy(update={"input_bytes": capture.total_bytes}),
        }
    )
    assert experiment_problems(experiment, capture) == []
    store.publish_experiment(experiment)
    run = run_record(experiment, "ba" * 8)
    execution = RunExecution(run, store, owner="test")
    store.create_run(run, execution.progress())
    assert execution.execute(lambda: _BareWorkshop()).status == "SUCCEEDED"  # type: ignore[arg-type, return-value]
    stack = ExperimentStack(ScenarioStore(root / "scenarios"), root / "experiments")
    stack.service.start()
    return stack, experiment.experiment_id, run.run_id, capture.snapshot_id


@dataclass
class Bare:
    """An ended run of one kind, registered on a capture without assumptions."""

    kind: str
    stack: ExperimentStack
    eid: str
    rid: str
    snapshot_id: str


@pytest.fixture(params=KINDS)
def bare(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Bare]:
    if request.param == "WHAT_IF":
        made = _grid_store(
            tmp_path,
            {"bare": (TWO_CASES, "b0" * 8, "b1" * 8, "SUCCEEDED")},
            currency=None,
            restore=_bare_snapshot,
        )
        eid, rid = made.runs["bare"]
        built = Bare(
            "WHAT_IF", made.stack, eid, rid, made.stack.store.read_run(eid, rid).snapshot_id
        )
    else:
        built = Bare("LAYOUT_CANDIDATE", *_bare_design_store(tmp_path))
    yield built
    built.stack.close()


@contextlib.contextmanager
def _asked_only(stack: ExperimentStack) -> Iterator[None]:
    """While the block runs no case is evaluated, no candidate designed and
    no file of the store appears or changes."""
    before = stack.files()
    with (
        _counted(runner_module, "evaluate_case") as evaluated,
        _counted(DesignWorkshop, "design") as designed,
    ):
        yield
        assert evaluated == [] and designed == []
    assert stack.files() == before


def _shown(stack: ExperimentStack, eid: str, rid: str) -> dict[str, Any]:
    shown = stack.run(eid, rid)
    assert shown.status_code == 200, shown.text
    run: dict[str, Any] = shown.json()
    return run


def test_71_02_a_run_without_assumptions_stores_no_amount_and_the_reason(bare: Bare) -> None:
    """What the review started from, for both kinds: the run ended whole and
    each outcome is AVAILABLE — the schedule, no amount, a rate that is not
    configured, and the reason as the evaluation gave it."""
    run = _shown(bare.stack, bare.eid, bare.rid)
    assert run["status"] == "SUCCEEDED" and len(run["cases"]) == 2
    assert run.get("kind", "WHAT_IF") == bare.kind
    for case in run["cases"]:
        outcome = case["outcome"]
        assert (outcome["status"], outcome["reason"]) == ("AVAILABLE", NO_ASSUMPTIONS)
        assert outcome[NPV] is None and outcome[CASH] is None
        assert outcome["planningIrr"]["status"] == "NOT_CONFIGURED"
        assert type(outcome[DAY]) is float and type(outcome[LIFE]) is float
    experiment = bare.stack.experiment(bare.eid).json()
    assert experiment["units"]["currency"] is None
    assert experiment["snapshot"]["currencyCode"] is None


@pytest.mark.parametrize("name", sorted(NO_AMOUNT))
def test_71_02_a_question_that_names_no_amount_is_answered_without_a_currency(
    bare: Bare, name: str
) -> None:
    question = NO_AMOUNT[name]
    run = _shown(bare.stack, bare.eid, bare.rid)
    with _asked_only(bare.stack):
        document = _answer(bare.stack, bare.eid, bare.rid, **question)
    assert _said(document) == _expected(run, question)
    _consistent(document, run)
    # no amount, no unit of one and no bound on one is in the answer
    assert document["source"]["currencyCode"] is None
    assert document["constraints"]["minPlanningNpv"] is None
    for row in document["rows"]:
        assert row["values"][NPV] is None and row["values"][CASH] is None
        assert row["negativePlanningNpv"] is None
    assert document["planningNpv"]["known"] == 0 and not document["planningNpv"]["allNegative"]
    units = {m["key"]: m["unit"] for m in document["metrics"] if m["supported"]}
    assert units == {DAY: "d", LIFE: "d", NPV: None, CASH: None, IRR: "FRACTION_PER_YEAR"}
    assert {document["x"]["unit"], document["y"]["unit"]} <= {"d", "FRACTION_PER_YEAR"}
    day = document["constraints"]["maxFirstProductionDay"]
    assert (day is None) == ("maxFirstProductionDay" not in question)
    if day is not None:
        assert (day["value"], day["unit"]) == (question["maxFirstProductionDay"], "d")
    if IRR in (question["x"], question["y"]):
        # a rate is no amount: it is answered, row by row, as it was stored
        assert document["state"] == "INSUFFICIENT"
        for row in document["rows"]:
            assert row["eligibility"] == "UNAVAILABLE"
            assert [(r["code"], r["metric"], r["status"], r["reason"]) for r in row["reasons"]] == [
                ("METRIC_UNAVAILABLE", IRR, "NOT_CONFIGURED", None)
            ]
    elif day is None:
        assert document["state"] == "READY" and document["coverage"]["eligible"] == 2


def test_71_02_a_question_that_names_an_amount_is_refused_with_the_cause(bare: Bare) -> None:
    """Answered as cases that merely lack a value (``NO_VALUE``) under a
    bound without a unit, the cause — no assumptions were captured — was not
    said. The question is refused, with the cause and what in it is an
    amount; ONLY the question."""
    run = _shown(bare.stack, bare.eid, bare.rid)
    with _asked_only(bare.stack):
        for question, names in AMOUNTS:
            answer = _ask(bare.stack, bare.eid, bare.rid, **question)
            detail = _refused(answer, 409, UNAVAILABLE)
            assert detail["reasonCode"] == NOT_CONFIGURED, question
            assert detail["amounts"] == names, question
            assert detail["snapshotId"] == bare.snapshot_id
            assert "holds no economic assumptions" in detail["message"]
            assert f"names {', '.join(names)}." in detail["message"]
        # the run, its two exports and a question without an amount answer as before
        assert _shown(bare.stack, bare.eid, bare.rid) == run
        for fmt in ("json", "csv"):
            exported = bare.stack.client.get(
                f"/api/v1/experiments/{bare.eid}/runs/{bare.rid}/export", params={"format": fmt}
            )
            assert exported.status_code == 200, exported.text[:300]
        assert _answer(bare.stack, bare.eid, bare.rid, x=DAY, y=LIFE)["state"] == "READY"


def test_71_02_with_a_currency_every_one_of_those_questions_is_answered(grid: Grid) -> None:
    """The control: on a capture WITH assumptions an amount has its unit —
    and 0 and a bound below zero are bounds, never the absence of one."""
    run = _shown(grid.stack, *grid.costs)
    for question, names in AMOUNTS:
        document = _answer(grid.stack, *grid.costs, **question)
        assert _said(document) == _expected(run, _numbers(question)), question
        _consistent(document, run)
        assert document["source"]["currencyCode"] == "USD"
        for axis in (document["x"], document["y"]):
            assert axis["unit"] == ("USD" if axis["key"] in (NPV, CASH) else axis["unit"])
            assert axis["unit"] is not None
        bound = document["constraints"]["minPlanningNpv"]
        assert (bound is None) == ("minPlanningNpv" not in names)
        if bound is not None:
            assert bound == {
                "metric": NPV,
                "bound": "AT_LEAST",
                "value": float(question["minPlanningNpv"]) + 0.0,
                "unit": "USD",
            }
    # every stored NPV of this run is above 0: a bound of 0 leaves every case in
    zero = _answer(grid.stack, *grid.costs, x=DAY, y=LIFE, minPlanningNpv="0")
    assert zero["coverage"]["outside"] == 0 and zero["coverage"]["eligible"] == 9
    for question in NO_AMOUNT.values():
        document = _answer(grid.stack, *grid.costs, **question)
        assert _said(document) == _expected(run, question)
        assert document["source"]["currencyCode"] == "USD"


def test_71_02_amounts_under_a_capture_that_names_no_currency_are_not_compared(
    tmp_path: Path,
) -> None:
    """Not a state the product makes: results that hold amounts, registered
    on a capture that names no currency. Nothing establishes what currency
    those amounts are in, so NO question is answered — one about days
    neither, for every answer states each case's amounts."""
    odd = _grid_store(
        tmp_path, {"odd": (ECONOMIC_GRID, "0d" * 8, "1d" * 8, "SUCCEEDED")}, currency=None
    )
    try:
        eid, rid = odd.runs["odd"]
        run = _shown(odd.stack, eid, rid)
        assert all(type(case["outcome"][NPV]) is float for case in run["cases"])
        with _asked_only(odd.stack):
            for question in (*NO_AMOUNT.values(), *(q for q, _names in AMOUNTS)):
                detail = _refused(_ask(odd.stack, eid, rid, **question), 409, UNAVAILABLE)
                assert detail["reasonCode"] == "CURRENCY_NOT_ESTABLISHED", question
                assert (
                    "names no currency while results of the run hold amounts" in (detail["message"])
                )
                assert "amounts" not in detail
            assert _shown(odd.stack, eid, rid) == run
    finally:
        odd.stack.close()


# --------------------------------------------------------------------------- #
# the question
# --------------------------------------------------------------------------- #
_BASE = f"x={DAY}&y={NPV}"

NOT_A_QUESTION = [
    ("", ["x", "y"]),
    (f"x={DAY}", ["y"]),
    (f"y={NPV}", ["x"]),
    (f"x=endDay&y={NPV}", ["x"]),
    (f"x={DAY}&y=minedTonnes", ["y"]),
    (f"x={DAY}&y=PLANNINGNPV", ["y"]),
    (f"x={NPV}&y={NPV}", ["y"]),
    (f"{_BASE}&caseIds=case_1", ["caseIds"]),
    (f"{_BASE}&weights=0.5", ["weights"]),
    (f"{_BASE}&target=1", ["target"]),
    (f"{_BASE}&format=csv", ["format"]),
    (f"{_BASE}&minplanningnpv=0", ["minplanningnpv"]),
    (f"{_BASE}&x={LIFE}", ["x"]),
    (f"{_BASE}&y={NPV}", ["y"]),
    (f"{_BASE}&minPlanningNpv=1&minPlanningNpv=1", ["minPlanningNpv"]),
    (f"{_BASE}&maxFirstProductionDay=400&maxFirstProductionDay=300", ["maxFirstProductionDay"]),
    (f"{_BASE}&minPlanningNpv=", ["minPlanningNpv"]),
    (f"{_BASE}&maxFirstProductionDay=", ["maxFirstProductionDay"]),
    (f"{_BASE}&minPlanningNpv=nan", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=NaN", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=inf", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=-Infinity", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=1e999", ["minPlanningNpv"]),
    (f"{_BASE}&maxFirstProductionDay=1e999", ["maxFirstProductionDay"]),
    (f"{_BASE}&maxFirstProductionDay=-1", ["maxFirstProductionDay"]),
    (f"{_BASE}&maxFirstProductionDay=-0.000001", ["maxFirstProductionDay"]),
    (f"{_BASE}&minPlanningNpv=true", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=0x10", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=1,5", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=1_000", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=%20400", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=%2B4", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=.5", ["minPlanningNpv"]),
    (f"{_BASE}&maxFirstProductionDay=400.", ["maxFirstProductionDay"]),
    (f"{_BASE}&maxFirstProductionDay=four", ["maxFirstProductionDay"]),
    (f"{_BASE}&minPlanningNpv=&weights=1", ["minPlanningNpv"]),
    # independent review (24E) B2: written as a number that is not zero, and
    # zero once it is a double — a negative number of days was applied as day 0
    (f"{_BASE}&maxFirstProductionDay=-1e-400", ["maxFirstProductionDay"]),
    (f"{_BASE}&maxFirstProductionDay=-2e-324", ["maxFirstProductionDay"]),
    (f"{_BASE}&maxFirstProductionDay=1e-400", ["maxFirstProductionDay"]),
    (f"{_BASE}&minPlanningNpv=1e-400", ["minPlanningNpv"]),
    (f"{_BASE}&minPlanningNpv=-0.{'0' * 400}1", ["minPlanningNpv"]),
]


@pytest.mark.parametrize(("query", "named"), NOT_A_QUESTION)
def test_a_question_that_is_not_one_is_422_and_names_the_parameter(
    what_if: Stored, query: str, named: list[str]
) -> None:
    with _nothing_computed_or_written(what_if):
        answer = what_if.stack.client.get(f"{_url(what_if.eid, what_if.rid)}?{query}")
    assert answer.status_code == 422, (query, answer.status_code, answer.text[:200])
    detail = answer.json()["detail"]
    assert detail["code"] == "VALIDATION_ERROR"
    located = [error["loc"] for error in detail["errors"]]
    assert all(loc[0] == "query" for loc in located)
    assert [loc[1] for loc in located if loc[1] in named] == named, located
    assert "rows" not in answer.text


@pytest.mark.parametrize(
    ("bounds", "applied"),
    [
        ("minPlanningNpv=0", (0.0, None)),
        ("minPlanningNpv=-0", (0.0, None)),
        ("minPlanningNpv=-0.000e5", (0.0, None)),  # zero, however it is written
        ("maxFirstProductionDay=-0", (None, 0.0)),
        ("maxFirstProductionDay=0e-400", (None, 0.0)),
        ("minPlanningNpv=5e-324", (5e-324, None)),  # the smallest number there is
        ("minPlanningNpv=-5e6", (-5e6, None)),  # a bound below zero is a bound
        ("minPlanningNpv=697172.9880322252", (697172.9880322252, None)),
        ("maxFirstProductionDay=0", (None, 0.0)),
        ("maxFirstProductionDay=400.5", (None, 400.5)),
        ("maxFirstProductionDay=1E3", (None, 1000.0)),
        ("minPlanningNpv=1e-7&maxFirstProductionDay=296", (1e-7, 296.0)),
    ],
)
def test_a_bound_is_applied_as_it_was_written(
    what_if: Stored, bounds: str, applied: tuple[float | None, float | None]
) -> None:
    answer = what_if.stack.client.get(f"{_url(what_if.eid, what_if.rid)}?{_BASE}&{bounds}")
    assert answer.status_code == 200, answer.text
    document = answer.json()
    constraints = document["constraints"]
    said = tuple(
        None if constraints[name] is None else constraints[name]["value"]
        for name in ("minPlanningNpv", "maxFirstProductionDay")
    )
    assert said == applied and '"value": -0.0' not in json.dumps(constraints)
    run = what_if.stack.run(what_if.eid, what_if.rid).json()
    question = {"x": DAY, "y": NPV}
    if applied[0] is not None:
        question["minPlanningNpv"] = applied[0]  # type: ignore[assignment]
    if applied[1] is not None:
        question["maxFirstProductionDay"] = applied[1]  # type: ignore[assignment]
    assert _said(document) == _expected(run, question)


def test_a_bound_on_the_stored_value_itself_keeps_the_case(what_if: Stored) -> None:
    """The bound is included, to the last digit that is stored."""
    run = what_if.stack.run(what_if.eid, what_if.rid).json()
    npv = run["cases"][0]["outcome"]["planningNpv"]
    day = run["cases"][0]["outcome"]["firstProductionDay"]
    on = _answer(
        what_if.stack,
        what_if.eid,
        what_if.rid,
        x=DAY,
        y=NPV,
        minPlanningNpv=repr(npv),
        maxFirstProductionDay=repr(day),
    )
    assert on["rows"][0]["eligibility"] == "ELIGIBLE"
    assert on["rows"][1]["eligibility"] == "ELIGIBLE"  # worth more and earlier
    above = _answer(
        what_if.stack, what_if.eid, what_if.rid, x=DAY, y=NPV,
        minPlanningNpv=repr(math.nextafter(npv, math.inf)),
    )  # fmt: skip
    first = above["rows"][0]
    assert first["eligibility"] == "OUTSIDE"
    assert first["reasons"][0]["actual"] == npv < first["reasons"][0]["limit"]


def test_the_route_is_in_the_openapi_document(what_if: Stored) -> None:
    document = what_if.stack.client.get("/openapi.json").json()
    path = "/api/v1/experiments/{experiment_id}/runs/{run_id}/objectives"
    assert list(document["paths"][path]) == ["get"]  # a question: nothing is posted
    operation = document["paths"][path]["get"]
    parameters = {p["name"]: p for p in operation["parameters"]}
    assert sorted(parameters) == [
        "experiment_id",
        "maxFirstProductionDay",
        "minPlanningNpv",
        "run_id",
        "x",
        "y",
    ]
    assert parameters["x"]["required"] and parameters["y"]["required"]
    assert not parameters["minPlanningNpv"]["required"]
    assert not parameters["maxFirstProductionDay"]["required"]
    keys = [DAY, NPV, CASH, IRR, LIFE]
    for name in ("x", "y"):
        schema = parameters[name]["schema"]
        assert schema.get("enum", schema.get("$ref")) is not None
        if "$ref" in schema:
            schema = document["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
        assert schema["enum"] == keys
    answered = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert answered == {"$ref": "#/components/schemas/ObjectivesView"}
    view = document["components"]["schemas"]["ObjectivesView"]
    assert view["properties"]["format"]["const"] == "experiment-objectives-v1"
    assert {"source", "metrics", "x", "y", "constraints", "state", "coverage", "rows"} <= set(
        view["required"]
    )
    # the only routes of a run: what there was, and this one
    runs = sorted(p for p in document["paths"] if "/runs/{run_id}" in p)
    assert runs == [
        "/api/v1/experiments/{experiment_id}/runs/{run_id}",
        "/api/v1/experiments/{experiment_id}/runs/{run_id}/cancel",
        "/api/v1/experiments/{experiment_id}/runs/{run_id}/export",
        path,
    ]


def test_asking_opens_files_of_the_experiment_store_and_none_of_a_mine(
    stored: Stored, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is opened while a question is answered is inside the experiment
    store — the scenario store is not looked at, mine or no mine."""
    scenario_id = stored.stack.run(stored.eid, stored.rid).json()["scenarioId"]
    planted = stored.root / "scenarios" / scenario_id
    planted.mkdir(parents=True)
    (planted / "scenario.json").write_text('{"another": "mine"}', encoding="utf-8")
    opened: list[str] = []
    real = io.open

    def recording(file: Any, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(file, int):
            opened.append(os.path.realpath(os.fspath(file)))
        return real(file, *args, **kwargs)

    monkeypatch.setattr(io, "open", recording)
    monkeypatch.setattr(builtins, "open", recording)
    assert _ask(stored.stack, stored.eid, stored.rid).status_code == 200
    monkeypatch.undo()
    inside = os.path.realpath(stored.root / "experiments") + os.sep
    assert any(path.startswith(inside) for path in opened), "the run was not read from the store"
    scenarios = os.path.realpath(stored.root / "scenarios") + os.sep
    assert not [path for path in opened if path.startswith(scenarios)]


def test_the_frontend_fixture_is_what_the_backend_answers() -> None:
    """``frontend/src/experiments/objectives.fixture.json`` is what the
    objectives screens are tested with: every answer in it is one the backend
    gives NOW — which case is compared and which is dominated is never a
    decision written into a frontend test (regenerate:
    ``cd backend && python -m tests.objectives_fixture``)."""
    from tests.objectives_fixture import FRONTEND_FIXTURE, frontend_fixture

    stored = json.loads(FRONTEND_FIXTURE.read_text(encoding="utf-8"))
    assert stored == frontend_fixture()

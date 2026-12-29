"""Phase 24 (rule 237) — the PR #69 review, in the FAST tier: without a mine.

69-01  the first requests of a process build ONE experiment service
69-02  an experiment, the capture it names, a run and a result belong
       together or they do not — an identifier alone is not proof
69-03  a stored definition is verified again; a run keeps the definition it
       was registered with, and a result is held against it
69-04  an evaluation contract this build does not evaluate is read-only
budget an experiment run computes within a budget of cashflow buckets; the
       evaluation without one is what it always was

The same on real mines, through the API and real server processes:
``test_experiment_records_api.py`` and ``test_experiment_process.py``.
"""

from __future__ import annotations

import contextlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

import minegen.analysis.sensitivity as sensitivity_module
import minegen.experiments.runner as runner_module
from minegen.analysis.cashflow import bucket_count
from minegen.analysis.evaluation import (
    EVALUATION_CONTRACT,
    EvaluationBudget,
    EvaluationBudgetExceededError,
    WhatIfFactors,
    WhatIfOutcome,
    evaluate_case,
)
from minegen.api import deps
from minegen.config import Settings
from minegen.experiments.definitions import (
    FACTOR_KEYS,
    ExperimentDefinition,
    case_id,
    verify,
)
from minegen.experiments.integrity import (
    SUPPORTED_EVALUATION_CONTRACTS,
    capture_problems,
    contract_problem,
    definition_digest,
    definition_problems,
    experiment_problems,
    final_problems,
    result_problem,
    run_problems,
    run_record_problems,
    snapshot_digest,
)
from minegen.experiments.records import (
    STORE_FORMAT,
    CaseResult,
    Contracts,
    ExperimentRecord,
    RunBudget,
    RunRecord,
    SnapshotRecord,
)
from minegen.experiments.runner import BUDGET_EXCEEDED, RunExecution, build_final
from minegen.experiments.views import run_view
from minegen.services.analysis_service import AnalysisService
from minegen.services.experiment_store import ExperimentStore
from minegen.services.scenario_service import ScenarioStore
from tests.experiment_support import (
    GRID,
    MemoryRunStore,
    at,
    definition,
    experiment_record,
    run_record,
)
from tests.test_evaluation_contract import _inputs, _snapshot
from tests.test_evaluation_snapshot import _counted
from tests.test_experiment_runner import ECONOMIC_GRID, _execution, _file, _forced, _sum
from tests.test_experiment_store import _snapshot_record

BASE_AND_D120 = {
    "cases": [
        {"label": "BASE", "factors": {}},
        {"label": "D120", "factors": {"developmentRate": 1.2}},
    ]
}


def _raw(definition_: ExperimentDefinition) -> dict[str, Any]:
    out: dict[str, Any] = definition_.model_dump(mode="json", by_alias=True)
    return out


def _stored(raw: dict[str, Any]) -> ExperimentDefinition:
    """A definition as a record hands it back: it VALIDATES (the schema is
    satisfied) whatever was done to its values."""
    return ExperimentDefinition.model_validate(raw)


# --------------------------------------------------------------------------- #
# 69-03 — a stored definition is not taken at its word
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("body", [BASE_AND_D120, {"axes": GRID}, ECONOMIC_GRID])
def test_69_03_a_definition_as_it_was_normalized_verifies(body: dict[str, Any]) -> None:
    defined = definition(body)
    assert verify(defined) == []
    assert verify(_stored(_raw(defined))) == []  # … and after a round trip through a record


def test_69_03_a_factor_changed_under_an_unchanged_case_id_is_not_a_definition() -> None:
    """The reviewer's edit: ``developmentRate`` 1.2 → 1.4, everything else —
    the identifier included — left as it was."""
    raw = _raw(definition(BASE_AND_D120))
    recorded = raw["cases"][1]["caseId"]
    raw["cases"][1]["factors"]["developmentRate"] = 1.4
    changed = _stored(raw)
    assert changed.cases[1].case_id == recorded  # the schema has nothing to say
    made = case_id("WHAT_IF", changed.cases[1].factors)
    assert made != recorded
    assert verify(changed) == [f"case 2 is recorded as {recorded}; its nine factors make {made}"]
    # the identifier rewritten to match is another definition: seen by the digest
    raw["cases"][1]["caseId"] = made
    assert verify(_stored(raw)) == []
    assert definition_digest(_stored(raw)) != definition_digest(definition(BASE_AND_D120))


def _mutations() -> dict[str, Any]:
    def swap(raw: dict[str, Any]) -> None:
        raw["cases"][0], raw["cases"][1] = raw["cases"][1], raw["cases"][0]

    def reorder(raw: dict[str, Any]) -> None:
        swap(raw)
        for position, case in enumerate(raw["cases"], start=1):
            case["ordinal"] = position

    def duplicate(raw: dict[str, Any]) -> None:
        raw["cases"][2] = {**raw["cases"][1], "ordinal": 3}

    def no_baseline(raw: dict[str, Any]) -> None:
        del raw["cases"][4]
        for position, case in enumerate(raw["cases"], start=1):
            case["ordinal"] = position

    def second_baseline_flag(raw: dict[str, Any]) -> None:
        raw["cases"][0]["baseline"] = True

    def baseline_unflagged(raw: dict[str, Any]) -> None:
        raw["cases"][4]["baseline"] = False

    def other_baseline_named(raw: dict[str, Any]) -> None:
        raw["baselineCaseId"] = raw["cases"][0]["caseId"]

    def factor_missing(raw: dict[str, Any]) -> None:
        del raw["cases"][3]["factors"]["discountRate"]

    def factor_unknown(raw: dict[str, Any]) -> None:
        raw["cases"][3]["factors"]["stopeHeight"] = 1.0

    def factor_out_of_range(raw: dict[str, Any]) -> None:
        raw["cases"][3]["factors"]["miningCost"] = 11.0

    def axis_value_changed(raw: dict[str, Any]) -> None:
        raw["axes"][0]["values"][0] = 0.7

    def axis_removed(raw: dict[str, Any]) -> None:
        del raw["axes"][1]

    def axis_twice(raw: dict[str, Any]) -> None:
        raw["axes"][1]["key"] = raw["axes"][0]["key"]

    def case_removed(raw: dict[str, Any]) -> None:
        del raw["cases"][8]

    return {
        "two cases swapped": (swap, "case 1 is recorded at position 2"),
        "two cases swapped, renumbered": (reorder, "is not the case its axes make"),
        "a case twice": (duplicate, "case 3 is the same nine factors as case 2"),
        "no baseline": (no_baseline, "it holds 0 baselines"),
        "a second baseline flag": (second_baseline_flag, "case 1 is marked as the baseline"),
        "the baseline not flagged": (baseline_unflagged, "case 5 is not marked as the baseline"),
        "another baseline named": (other_baseline_named, "it names another baseline"),
        "a factor missing": (factor_missing, "case 4 does not hold exactly the nine factors"),
        "a tenth factor": (factor_unknown, "case 4 does not hold exactly the nine factors"),
        "a factor out of range": (factor_out_of_range, "case 4: miningCost is outside (0, 10]"),
        "an axis value changed": (axis_value_changed, "is not the case its axes make"),
        "an axis removed": (axis_removed, "its axes make 3 cases; it holds 9"),
        "an axis given twice": (axis_twice, "its axes are not distinct factors"),
        "a case removed": (case_removed, "its axes make 9 cases; it holds 8"),
    }


@pytest.mark.parametrize("what", sorted(_mutations()))
def test_69_03_what_a_schema_cannot_see_in_a_stored_definition(what: str) -> None:
    change, expected = _mutations()[what]
    raw = _raw(definition(ECONOMIC_GRID))
    change(raw)
    problems = verify(_stored(raw))  # it validates: the schema is satisfied
    assert any(expected in problem for problem in problems), (what, problems)


def test_69_03_axes_that_would_make_a_huge_product_are_decided_from_their_sizes() -> None:
    """A stored definition is never trusted with the amount of work it asks
    for: nine axes of a thousand values are 10^27 cases — compared with the
    number of cases that are there, not generated."""
    raw = _raw(definition(ECONOMIC_GRID))
    raw["axes"] = [
        {"key": key, "values": [0.001 * n for n in range(1, 1001)]} for key in FACTOR_KEYS
    ]
    started = time.perf_counter()
    problems = verify(_stored(raw))
    assert problems == [f"its axes make {1000**9} cases; it holds 9"]
    assert time.perf_counter() - started < 1.0


def test_69_03_the_digest_of_a_definition_is_every_field_of_it() -> None:
    one, two = definition(BASE_AND_D120), definition(BASE_AND_D120)
    assert definition_digest(one) == definition_digest(two)
    assert definition_digest(_stored(_raw(one))) == definition_digest(one)
    relabelled = _raw(one)
    relabelled["cases"][1]["label"] = "D12O"
    assert definition_digest(_stored(relabelled)) != definition_digest(one)
    named = _raw(one)
    named["name"] = "another"
    assert definition_digest(_stored(named)) != definition_digest(one)


# --------------------------------------------------------------------------- #
# 69-02 — an experiment and the capture it names
# --------------------------------------------------------------------------- #
def _pair(body: dict[str, Any] | None = None) -> tuple[ExperimentRecord, SnapshotRecord]:
    """An experiment and the record of ITS capture, as ``create`` makes them."""
    snapshot = _snapshot_record()
    experiment = experiment_record(body or BASE_AND_D120).model_copy(
        update={
            "snapshot_digest": snapshot_digest(snapshot),
            "content_id": snapshot.content_id,
            "scenario_id": snapshot.scenario_id,
        }
    )
    experiment = experiment.model_copy(
        update={"units": experiment.units.model_copy(update={"currency": snapshot.currency_code})}
    )
    return experiment, snapshot


def _capture(snapshot: SnapshotRecord, **over: Any) -> SnapshotRecord:
    raw = snapshot.model_dump(mode="json", by_alias=True)
    for key, value in over.items():
        target = raw
        *path, last = key.split(".")
        for part in path:
            target = target[part]
        target[last] = value
    return SnapshotRecord.model_validate(raw)


def test_69_02_an_experiment_and_its_own_capture_are_one_experiment() -> None:
    experiment, snapshot = _pair()
    assert experiment_problems(experiment, snapshot) == []
    assert definition_problems(experiment) == [] and capture_problems(experiment, snapshot) == []


def test_69_02_the_capture_of_another_mine_is_not_this_experiment_s() -> None:
    """The reviewer's edit: ``snapshotId`` points at a perfectly sound record
    — of another mine."""
    experiment, snapshot = _pair()
    other = _capture(
        snapshot,
        **{
            "snapshotId": "6" * 16,
            "scenarioId": "other-mine",
            "contentId": "e" * 64,
            "provenance.scenarioId": "other-mine",
            "currencyCode": "EUR",
            "totalBytes": 12345,
        },
    )
    linked = experiment.model_copy(update={"snapshot_id": other.snapshot_id})
    problems = capture_problems(linked, other)
    assert problems == [
        "capture: it is not the capture this experiment was defined on (the digest of the "
        "capture record differs — another mine's, or this mine's at another revision)",
        "capture: it was taken from scenario 'other-mine', the experiment is of scenario 'mine'",
        "capture: its content is not the content this experiment was defined on",
        "units: the capture is in 'EUR', the experiment in None",
        "capture: it keeps 12345 bytes, the experiment recorded 0",
    ]
    # the definition is untouched by it
    assert definition_problems(linked) == []


def test_69_02_the_same_mine_at_another_revision_is_not_this_experiment_s_capture() -> None:
    experiment, snapshot = _pair()
    later = _capture(
        snapshot,
        **{
            "snapshotId": "7" * 16,
            "contentId": "f" * 64,
            "provenance.scenarioRevision": "r2",
            "sources.scenarioRevision": "r2",
        },
    )
    assert later.scenario_id == snapshot.scenario_id  # the same mine
    problems = capture_problems(experiment.model_copy(update={"snapshot_id": "7" * 16}), later)
    assert len(problems) == 2 and "the digest of the capture record differs" in problems[0]
    assert problems[1] == "capture: its content is not the content this experiment was defined on"


def test_69_02_a_second_capture_of_the_same_content_is_another_capture() -> None:
    """Equal content is kept ONCE (the kept bytes are shared) and observed
    twice: two records. An experiment is defined on one of them."""
    experiment, snapshot = _pair()
    again = _capture(snapshot, snapshotId="8" * 16, capturedAt="2026-01-02T00:00:00.000Z")
    assert again.content_id == snapshot.content_id
    assert again.inputs_digest == snapshot.inputs_digest
    problems = capture_problems(experiment.model_copy(update={"snapshot_id": "8" * 16}), again)
    assert len(problems) == 1 and "the digest of the capture record differs" in problems[0]
    # … and each experiment on its own record is whole
    second = experiment.model_copy(
        update={
            "experiment_id": "f" * 16,
            "snapshot_id": "8" * 16,
            "snapshot_digest": snapshot_digest(again),
        }
    )
    assert experiment_problems(second, again) == [] == experiment_problems(experiment, snapshot)


def _capture_changes() -> dict[str, tuple[dict[str, Any], dict[str, Any], str]]:
    """(what is changed in the CAPTURE record, what in the EXPERIMENT record,
    what is said)."""
    return {
        "a revision in the capture's provenance": (
            {"provenance.arraysRevision": "other"},
            {},
            "the digest of the capture record differs",
        ),
        "a kept file of the capture": (
            {
                "files": [
                    {
                        "name": "x.json",
                        "kind": "DERIVED",
                        "present": False,
                        "revision": None,
                        "size": None,
                        "sha256": None,
                    }
                ]
            },
            {},
            "the digest of the capture record differs",
        ),
        "the scenario the experiment says it is of": (
            {},
            {"scenario_id": "other-mine"},
            "it was taken from scenario 'mine', the experiment is of scenario 'other-mine'",
        ),
        "the content the experiment says it is of": (
            {},
            {"content_id": "0" * 64},
            "its content is not the content this experiment was defined on",
        ),
        "the capture the experiment names (the record is its own)": (
            {},
            {"snapshot_id": "9" * 16},
            "the record names capture '5555555555555555', the experiment '9999999999999999'",
        ),
        "a provenance of another scenario inside the capture": (
            {"provenance.scenarioId": "other-mine"},
            {},
            "its provenance names scenario 'other-mine', the record 'mine'",
        ),
    }


@pytest.mark.parametrize("what", sorted(_capture_changes()))
def test_69_02_every_way_a_capture_is_not_the_capture(what: str) -> None:
    in_capture, in_experiment, said = _capture_changes()[what]
    experiment, snapshot = _pair()
    problems = capture_problems(
        experiment.model_copy(update=in_experiment), _capture(snapshot, **in_capture)
    )
    assert any(said in problem for problem in problems), (what, problems)


def test_69_02_a_capture_record_that_cannot_be_read_is_not_established() -> None:
    experiment, _capture_record = _pair()
    assert capture_problems(experiment, None) == [
        "capture: the record of the capture cannot be read"
    ]


def test_69_03_an_experiment_record_whose_definition_changed() -> None:
    experiment, snapshot = _pair()
    raw = _raw(experiment.definition)
    raw["cases"][1]["factors"]["developmentRate"] = 1.4
    changed = experiment.model_copy(update={"definition": _stored(raw)})
    problems = definition_problems(changed)
    assert len(problems) == 2
    assert problems[0].startswith("definition: case 2 is recorded as case_")
    assert problems[1] == (
        "definition: it is not the definition this experiment was recorded with "
        "(its digest differs)"
    )
    assert capture_problems(changed, snapshot) == []  # the capture is still its own
    # a case removed: the count the record holds says so too
    del raw["cases"][1]
    fewer = experiment.model_copy(update={"definition": _stored(raw)})
    assert "definition: 1 cases, 2 recorded" in definition_problems(fewer)


# --------------------------------------------------------------------------- #
# 69-02 / 69-03 — a run, the experiment it is of, and its results
# --------------------------------------------------------------------------- #
def test_69_03_a_run_keeps_a_copy_of_the_definition_it_was_registered_with() -> None:
    experiment, _capture_record = _pair(ECONOMIC_GRID)
    run = run_record(experiment)
    assert run.definition == experiment.definition
    assert run.definition is not experiment.definition  # a copy, never a reference
    assert run_record_problems(run) == [] and run_problems(experiment, run) == []
    assert (run.scenario_id, run.snapshot_id, run.content_id) == (
        experiment.scenario_id,
        experiment.snapshot_id,
        experiment.content_id,
    )
    # the copy changed: the run record is not the record it was registered as
    raw = _raw(run.definition)
    raw["cases"][0]["factors"]["developmentCost"] = 0.9
    changed = run.model_copy(update={"definition": _stored(raw)})
    assert len(run_record_problems(changed)) >= 2  # the case, and the digest
    assert all(p.startswith("definition of the run: ") for p in run_record_problems(changed))


def test_69_02_a_run_of_another_capture_content_or_definition_is_told_apart() -> None:
    experiment, _capture_record = _pair()
    run = run_record(experiment)
    cases = {
        "another experiment": ({"experiment_id": "b" * 16}, "the run is of experiment"),
        "another scenario": ({"scenario_id": "other"}, "was registered for scenario 'other'"),
        "another capture": ({"snapshot_id": "9" * 16}, "registered on another capture"),
        "another capture record": ({"snapshot_digest": "0" * 64}, "registered on another capture"),
        "other content": ({"content_id": "0" * 64}, "registered on other content"),
        "another definition": ({"definition_digest": "0" * 64}, "with another definition"),
    }
    for what, (update, said) in cases.items():
        problems = run_problems(experiment, run.model_copy(update=update))
        assert len(problems) == 1 and said in problems[0], (what, problems)


def _results(experiment: ExperimentRecord, run: RunRecord) -> dict[str, CaseResult]:
    store = MemoryRunStore()
    RunExecution(run, store, owner="test").execute(_snapshot)
    return dict(store.cases)


def test_69_03_a_stored_result_is_held_against_the_run_s_own_case() -> None:
    experiment, _capture_record = _pair(ECONOMIC_GRID)
    run = run_record(experiment)
    results = _results(experiment, run)
    assert all(result_problem(run, result) is None for result in results.values())
    first, second = (results[c.case_id] for c in run.definition.cases[:2])
    assert first.outcome is not None and second.outcome is not None
    other_factors = {**first.factors, "developmentCost": 0.9}
    cases: dict[str, tuple[CaseResult, str]] = {
        "a case the run does not have": (
            first.model_copy(update={"case_id": "case_" + "0" * 16}),
            "the stored result is of a case the run does not have",
        ),
        "another position": (
            first.model_copy(update={"ordinal": 2}),
            "the stored result is at another position than its case",
        ),
        "the baseline flag": (
            first.model_copy(update={"baseline": True}),
            "the stored result is at another position than its case",
        ),
        "other factors": (
            first.model_copy(update={"factors": other_factors}),
            "the stored result was computed with other factors than its case has",
        ),
        "the outcome of another case under this one": (
            first.model_copy(update={"outcome": second.outcome}),
            "the stored outcome says it was computed with other factors than its case has",
        ),
    }
    for what, (result, said) in cases.items():
        assert result_problem(run, result) == said, what
    # what a request shows of such a result: no number
    sound = {case_id_: r for case_id_, r in results.items() if case_id_ != first.case_id}
    final = build_final(
        run,
        {case_id_: (r, _file(r)) for case_id_, r in results.items()},
        started_at=None,
        finished_at="t",
        cancel_requested_at=None,
        interruption=None,
        evaluations=9,
    )
    view = run_view(run, None, final, sound, {first.case_id: cases["other factors"][1]}, [])
    assert view.cases[0].execution == "DAMAGED" and view.cases[0].outcome is None
    assert view.cases[0].problem == cases["other factors"][1]
    # every row that shows a number shows it beside the factors it was computed with
    for row in view.cases[1:]:
        assert row.outcome is not None
        assert row.outcome.factors.model_dump(by_alias=True) == row.factors
    assert final_problems(run, final) == []


def test_69_03_a_run_is_shown_from_its_own_definition_whatever_the_experiment_says() -> None:
    """The reviewer's finding: the row of an old run showed the factors of
    the CHANGED definition beside the outcome of the old ones."""
    experiment, _capture_record = _pair(ECONOMIC_GRID)
    run = run_record(experiment)
    results = _results(experiment, run)
    raw = _raw(experiment.definition)
    raw["cases"][0]["factors"]["developmentCost"] = 0.5  # the experiment changes afterwards
    changed = experiment.model_copy(update={"definition": _stored(raw)})
    assert definition_problems(changed)
    view = run_view(run, None, None, results, {}, [])  # the view takes no experiment at all
    assert view.cases[0].factors["developmentCost"] == 0.8
    assert all(
        row.outcome is not None and row.outcome.factors.model_dump(by_alias=True) == row.factors
        for row in view.cases
    )
    assert (view.scenario_id, view.snapshot_id, view.content_id) == (
        run.scenario_id,
        run.snapshot_id,
        run.content_id,
    )


def test_69_03_a_final_record_of_other_cases_is_not_the_end_of_this_run() -> None:
    experiment, _capture_record = _pair(ECONOMIC_GRID)
    run = run_record(experiment)
    final = build_final(
        run,
        {},
        started_at=None,
        finished_at="t",
        cancel_requested_at="t",
        interruption=None,
        evaluations=0,
    )
    assert final_problems(run, final) == []
    fewer = final.model_copy(update={"cases": final.cases[:-1]})
    assert "the final record lists other cases than the run has" in final_problems(run, fewer)
    other = run_record(_pair(BASE_AND_D120)[0])
    problems = final_problems(other, final)
    assert problems == [
        "the final record lists other cases than the run has",
        "the final record counts another number of cases than the run has",
    ]
    renamed = final.model_copy(update={"baseline_case_id": final.cases[0].case_id})
    assert final_problems(run, renamed) == [
        "the final record names another baseline than the run has"
    ]


# --------------------------------------------------------------------------- #
# 69-04 — the evaluation contract
# --------------------------------------------------------------------------- #
def _contracts(**over: Any) -> Contracts:
    base: dict[str, Any] = {
        "store_format": STORE_FORMAT,
        "evaluation_contract": EVALUATION_CONTRACT,
        "engine_sha": "a" * 40,
    }
    return Contracts(**{**base, **over})


def test_69_04_a_contract_this_build_does_not_evaluate_is_named() -> None:
    assert frozenset({EVALUATION_CONTRACT}) == SUPPORTED_EVALUATION_CONTRACTS
    assert contract_problem(_contracts()) is None
    assert contract_problem(_contracts(evaluation_contract="evaluation-v0")) == (
        "it was recorded under evaluation contract 'evaluation-v0'; this build evaluates "
        f"{EVALUATION_CONTRACT}"
    )
    assert contract_problem(_contracts(evaluation_contract="")) is not None
    assert contract_problem(_contracts(store_format="experiment-store-v0")) == (
        f"it was recorded in store format 'experiment-store-v0'; this build writes '{STORE_FORMAT}'"
    )


def test_69_04_another_commit_of_the_code_is_not_another_contract() -> None:
    """The same contract computed by another commit is the same evaluation:
    a commit moves with every change of the code, the contract only when the
    MEANING of a number changes."""
    for engine in ("b" * 40, None, "dirty"):
        assert contract_problem(_contracts(engine_sha=engine)) is None


# --------------------------------------------------------------------------- #
# budget — the evaluation
# --------------------------------------------------------------------------- #
def _needed() -> int:
    """The cashflow buckets one case of the in-memory mine needs."""
    budget = EvaluationBudget(limit=10**9)
    evaluate_case(_snapshot(), WhatIfFactors(), budget=budget)
    return budget.charged


def test_budget_a_case_within_its_budget_is_the_case_without_one() -> None:
    snapshot = _snapshot()
    costlier = WhatIfFactors(mining_cost=1.3, discount_rate=1.2)
    for factors in (WhatIfFactors(), costlier):
        free = evaluate_case(snapshot, factors)
        assert free.status == "AVAILABLE" and free.planning_npv is not None
        budget = EvaluationBudget(limit=10**9)
        assert evaluate_case(snapshot, factors, budget=budget) == free
        needed = budget.charged
        # what was charged IS the size of the ledger: the life of the mine in buckets
        economics = _inputs().analysis.economics
        assert economics is not None and free.end_day is not None
        assert needed == bucket_count(free.end_day, economics.cashflow_bucket_days) > 0
        # the limit is inclusive
        exact = EvaluationBudget(limit=needed)
        assert evaluate_case(snapshot, factors, budget=exact) == free and exact.charged == needed


def test_budget_a_case_over_its_budget_is_refused_before_the_ledger_exists() -> None:
    snapshot = _snapshot()
    needed = _needed()
    with (
        _counted(sensitivity_module, "economics_ledger") as ledgers,
        _counted(sensitivity_module, "build_buckets") as buckets,
        _counted(sensitivity_module, "planning_irr") as rates,
    ):
        budget = EvaluationBudget(limit=needed - 1)
        with pytest.raises(EvaluationBudgetExceededError) as refused:
            evaluate_case(snapshot, WhatIfFactors(), budget=budget)
        assert (refused.value.needed, refused.value.limit) == (needed, needed - 1)
        assert str(refused.value) == (
            f"this evaluation needs {needed} cashflow buckets; its budget is {needed - 1}"
        )
        # nothing of that size was allocated, discounted or searched
        assert (len(ledgers), len(buckets), len(rates)) == (0, 0, 0)
        assert budget.charged == needed  # what it needed is known all the same
        evaluate_case(snapshot, WhatIfFactors(), budget=EvaluationBudget(limit=needed))
        assert len(ledgers) == 1
    # the snapshot is what it was: the next evaluation is the usual one
    assert evaluate_case(snapshot, WhatIfFactors()).status == "AVAILABLE"


def test_budget_a_mine_without_assumptions_builds_no_ledger_and_needs_nothing() -> None:
    from tests.test_evaluation_contract import _bare

    budget = EvaluationBudget(limit=0)
    outcome = evaluate_case(_snapshot(_bare(_inputs())), WhatIfFactors(), budget=budget)
    assert outcome.planning_npv is None and budget.charged == 0


# --------------------------------------------------------------------------- #
# budget — the run
# --------------------------------------------------------------------------- #
def test_budget_every_case_within_the_budget_is_what_it_was_and_the_units_add_up() -> None:
    needed = _needed()
    execution, store, experiment = _execution(budget={"per_case": needed, "per_run": 9 * needed})
    final = execution.execute(_snapshot)
    assert final.status == "SUCCEEDED" and final.evaluations == 9
    assert final.work_units == 9 * needed
    snapshot = _snapshot()
    for case in experiment.definition.cases:
        stored = store.cases[case.case_id]
        assert stored.work_units == needed and stored.error is None
        assert stored.outcome == evaluate_case(snapshot, WhatIfFactors.model_validate(case.factors))


def test_budget_a_case_over_the_case_budget_is_an_error_with_the_reason_and_the_run_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On excess: the reason is recorded and the NEXT case is run."""
    needed = _needed()
    real = evaluate_case
    calls: list[int] = []

    def evaluating(snapshot: Any, factors: Any, *, budget: EvaluationBudget) -> WhatIfOutcome:
        calls.append(len(calls) + 1)
        if len(calls) in (2, 7):  # these two ask for a ledger ten times the size
            budget.charge(10 * needed)
        return real(snapshot, factors, budget=budget)

    monkeypatch.setattr(runner_module, "evaluate_case", evaluating)
    execution, store, experiment = _execution(budget={"per_case": needed, "per_run": 9 * needed})
    final = execution.execute(_snapshot)
    assert calls == list(range(1, 10)) and final.evaluations == 9  # every case was come to
    assert final.status == "PARTIAL" and final.reason_code is None
    assert (final.counts.available, final.counts.execution_errors, final.counts.not_run) == (
        7,
        2,
        0,
    )
    assert _sum(final.counts) == 9 and final.work_units == 7 * needed
    for number in (2, 7):
        refused = store.cases[experiment.definition.cases[number - 1].case_id]
        assert refused.execution == "ERROR" and refused.outcome is None
        assert refused.work_units == 0  # nothing of that size was computed
        assert refused.error is not None
        assert refused.error.model_dump() == {
            "code": BUDGET_EXCEEDED,
            "stage": "BUDGET",
            "needed": 10 * needed,
            "limit": needed,
            "scope": "CASE",
        }
    by_ordinal = {case.ordinal: case for case in final.cases}
    assert by_ordinal[2].execution == "ERROR" and by_ordinal[2].difference is None
    assert by_ordinal[3].execution == "COMPLETED" and by_ordinal[3].difference is not None
    view = run_view(execution.run, None, final, execution.published(), {}, [])
    assert view.budget == RunBudget(per_case=needed, per_run=9 * needed)
    assert view.work_units == 7 * needed and view.cases[1].work_units == 0
    assert view.cases[1].error is not None and view.cases[1].error.code == BUDGET_EXCEEDED


def test_budget_the_cases_of_a_run_share_the_run_budget() -> None:
    needed = _needed()
    # room for three whole cases and all but one bucket of a fourth
    execution, store, experiment = _execution(
        budget={"per_case": 10 * needed, "per_run": 4 * needed - 1}
    )
    final = execution.execute(_snapshot)
    assert final.evaluations == 9 and final.status == "PARTIAL"
    assert (final.counts.available, final.counts.execution_errors) == (3, 6)
    assert final.work_units == 3 * needed  # never more than the run was allowed
    ordered = [store.cases[case.case_id] for case in experiment.definition.cases]
    assert [r.execution for r in ordered] == ["COMPLETED"] * 3 + ["ERROR"] * 6
    for refused in ordered[3:]:
        assert refused.error is not None
        assert refused.error.model_dump() == {
            "code": BUDGET_EXCEEDED,
            "stage": "BUDGET",
            "needed": needed,
            "limit": needed - 1,  # what was left of the run's budget
            "scope": "RUN",
        }
    # the baseline (the fifth) was refused: no difference against it, with the reason
    assert final.cases[0].difference is not None
    assert final.cases[0].difference.reason == "the baseline has no result in this run"


def test_budget_a_run_with_no_case_within_its_budget_fails_and_evaluates_no_ledger() -> None:
    needed = _needed()
    with _counted(sensitivity_module, "economics_ledger") as ledgers:
        execution, _store, _experiment = _execution(budget={"per_case": needed - 1})
        final = execution.execute(_snapshot)
        assert len(ledgers) == 0
    assert (final.status, final.reason_code) == ("FAILED", "NO_VALID_RESULT")
    assert final.counts.execution_errors == 9 and final.work_units == 0
    assert execution.final_is_published  # the worker is back, the run is over


def test_budget_the_cancellation_point_is_where_it_was_and_a_refused_case_returns_at_once() -> None:
    """A cancellation is noticed BEFORE the next case, whether the case in
    hand was evaluated or refused; a refused case hands the worker back
    without building anything."""
    needed = _needed()
    holder: list[RunExecution] = []
    answers: list[Any] = []
    execution, store, _experiment = _execution(
        budget={"per_case": needed - 1},
        checkpoint=at("before_case", 3, lambda: answers.append(holder[0].request_cancel())),
    )
    holder.append(execution)
    with _counted(sensitivity_module, "economics_ledger") as ledgers:
        final = execution.execute(_snapshot)
        assert len(ledgers) == 0
    assert answers == [None]
    assert (final.status, final.reason_code) == ("CANCELLED", "CANCELLED_BY_REQUEST")
    # the case in hand (the third) is finished — refused — and kept; six are not come to
    assert final.evaluations == 3 and final.counts.execution_errors == 3
    assert final.counts.not_run == 6 and len(store.cases) == 3
    assert execution.final_is_published and execution.state()[0] is None


def test_budget_what_a_forced_refusal_looks_like_beside_other_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three things stay three: a case over its budget, a case the run could
    not evaluate, and an evaluation that answered FAILED."""

    def decide(call: int, outcome: WhatIfOutcome) -> WhatIfOutcome:
        if call == 2:
            raise EvaluationBudgetExceededError(123_456, 20_000)
        if call == 3:
            raise RuntimeError("not for a record")
        if call == 4:
            return outcome.model_copy(update={"status": "FAILED", "reason": "RESCHEDULE_FAILED"})
        return outcome

    _forced(monkeypatch, decide)
    execution, store, experiment = _execution()
    final = execution.execute(_snapshot)
    assert final.status == "PARTIAL"
    assert (final.counts.available, final.counts.evaluation_failed) == (6, 1)
    assert final.counts.execution_errors == 2
    errors = [store.cases[c.case_id].error for c in experiment.definition.cases[1:3]]
    assert [e and (e.code, e.stage, e.scope) for e in errors] == [
        (BUDGET_EXCEEDED, "BUDGET", "CASE"),
        ("RuntimeError", "EVALUATION", None),
    ]


# --------------------------------------------------------------------------- #
# 69-01 — one experiment service per process
# --------------------------------------------------------------------------- #
@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """``api/deps.py`` as the product has it, over a data directory of this
    test — and whatever it built is closed and forgotten afterwards."""
    settings = Settings(data_dir=tmp_path / "data")
    monkeypatch.setattr(deps, "get_settings", lambda: settings)
    analysis = AnalysisService(ScenarioStore(settings.scenarios_dir))
    monkeypatch.setattr(deps, "get_analysis_service", lambda: analysis)

    def forget() -> None:
        close = getattr(deps, "close_experiment_service", None)
        if close is not None:
            close()
        clear = getattr(deps.get_experiment_service, "cache_clear", None)
        if clear is not None:
            clear()

    forget()
    yield settings
    forget()


def test_69_01_the_first_requests_of_a_process_build_one_service(
    provider: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Eight first requests arrive together, and building the service takes a
    while (it asks git for the commit). Every one of them gets the SAME
    service, and it is built once."""
    callers = 8
    together = threading.Barrier(callers, timeout=2.0)
    built: list[int] = []

    def revision(*_args: Any, **_kwargs: Any) -> str | None:
        built.append(threading.get_ident())
        # every caller that gets in here is building a service; when only one
        # does, there is nobody to wait for
        with contextlib.suppress(threading.BrokenBarrierError):
            together.wait()
        return None

    monkeypatch.setattr(deps, "engine_revision", revision)
    with ThreadPoolExecutor(callers) as pool:
        services = list(pool.map(lambda _n: deps.get_experiment_service(), range(callers)))
    assert len({id(service) for service in services}) == 1
    assert len(built) == 1
    assert deps.get_experiment_service() is services[0] and len(built) == 1
    # building it made nothing: an application without experiments has no store
    assert not provider.experiments_dir.exists()


def test_69_01_the_service_that_owns_the_store_is_the_one_that_is_closed(
    provider: Settings,
) -> None:
    service = deps.get_experiment_service()
    assert service.start() is True and provider.experiments_dir.is_dir()
    other = ExperimentStore(provider.experiments_dir)
    assert other.acquire_ownership() is False  # held, by the service every request gets
    deps.close_experiment_service()
    assert service.store.owned is False
    assert other.acquire_ownership() is True  # the lock came back with the stop
    other.release_ownership()
    # closing again, or with nothing built, does nothing and builds nothing
    deps.close_experiment_service()
    assert deps._experiment_service is None
    # a later application of this process gets a service of its own
    again = deps.get_experiment_service()
    assert again is not service and again.start() is True
    deps.close_experiment_service()
    assert again.store.owned is False


def test_budget_the_settings_a_run_is_registered_with(provider: Settings) -> None:
    assert (provider.experiments_case_budget, provider.experiments_run_budget) == (
        20_000,
        500_000,
    )
    service = deps.get_experiment_service()
    assert service.budget == RunBudget(per_case=20_000, per_run=500_000)
    assert service.budget.unit == "CASHFLOW_BUCKETS"
    with pytest.raises(ValueError, match="greater than or equal to 1"):
        Settings(experiments_case_budget=0)

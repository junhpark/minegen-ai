"""Phase 24 (rule 237) — what a run does and in which order, on a snapshot
built in memory and a store in memory (FAST tier; the same on real mines and
real files is ``tests/test_experiments_api.py``).

B03 — a cancellation and the end of a run are ONE order; B04 — the status of
a run, the status of an evaluation and a case the run failed to evaluate are
three things, and the counts always add up; the publication order — a result
before it is counted, the final record last.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import pytest

import minegen.experiments.runner as runner_module
from minegen.analysis.evaluation import (
    EvaluationSnapshot,
    WhatIfFactors,
    WhatIfOutcome,
    evaluate_case,
)
from minegen.experiments.errors import ExperimentInputsDamagedError
from minegen.experiments.ports import PublishedFile
from minegen.experiments.records import CaseResult, Counts, ExperimentRecord, RunFinal
from minegen.experiments.runner import RunExecution, build_final, counts_of, difference
from minegen.experiments.views import run_view
from tests.experiment_support import (
    MemoryRunStore,
    at,
    experiment_record,
    run_record,
)
from tests.test_evaluation_contract import _snapshot

#: nine cases that are all AVAILABLE on the in-memory mine (a cost factor
#: recomputes the cashflow; the fixture has no ramp to reschedule on)
ECONOMIC_GRID = {
    "axes": [
        {"key": "developmentCost", "values": [0.8, 1.0, 1.2]},
        {"key": "miningCost", "values": [0.8, 1.0, 1.2]},
    ]
}


def _execution(
    body: dict[str, Any] | None = None, **kw: Any
) -> tuple[RunExecution, MemoryRunStore, ExperimentRecord]:
    experiment = experiment_record(body or ECONOMIC_GRID)
    store = MemoryRunStore()
    budget: dict[str, int] = kw.pop("budget", {})
    execution = RunExecution(run_record(experiment, **budget), store, owner="test", **kw)
    return execution, store, experiment


def _sum(counts: Counts) -> int:
    return (
        counts.available
        + counts.not_available
        + counts.evaluation_failed
        + counts.execution_errors
        + counts.not_run
    )


def _forced(
    monkeypatch: pytest.MonkeyPatch, decide: Callable[[int, WhatIfOutcome], Any]
) -> list[int]:
    """Replace what the runner calls to evaluate: ``decide(call number, real
    outcome)`` returns the outcome to hand over, or raises."""
    calls: list[int] = []

    def evaluating(
        snapshot: EvaluationSnapshot, factors: WhatIfFactors, *, budget: Any = None
    ) -> WhatIfOutcome:
        calls.append(len(calls) + 1)
        real = evaluate_case(snapshot, factors, budget=budget)
        decided: WhatIfOutcome = decide(len(calls), real)
        return decided

    monkeypatch.setattr(runner_module, "evaluate_case", evaluating)
    return calls


def _as(outcome: WhatIfOutcome, status: str, reason: str) -> WhatIfOutcome:
    return outcome.model_copy(
        update={"status": status, "reason": reason, "planning_npv": None, "end_day": None}
    )


# --------------------------------------------------------------------------- #
# the order of a run
# --------------------------------------------------------------------------- #
def test_a_result_is_published_before_it_is_counted_and_the_final_record_is_last() -> None:
    snapshot = _snapshot()
    execution, store, experiment = _execution()
    assert execution.progress().status == "QUEUED" and execution.final is None
    final = execution.execute(lambda: snapshot)
    assert final is execution.final and execution.final_is_published
    assert final.status == "SUCCEEDED" and final.reason_code is None and final.evaluations == 9
    assert store.calls[-1] == ("final", "SUCCEEDED") and store.final == final
    assert [call for call in store.calls if call[0] == "case"] == [
        ("case", n) for n in range(1, 10)
    ]
    for ordinal in range(1, 10):
        published = store.calls.index(("case", ordinal))
        counted = store.calls.index(("progress", "RUNNING", ordinal))
        assert published < counted, f"case {ordinal} was counted before it was published"
    # the first record of the worker says RUNNING, with nothing counted yet
    assert store.calls[0] == ("progress", "RUNNING", 0)
    # every stored outcome is what the evaluation answers for those factors
    for case in experiment.definition.cases:
        stored = store.cases[case.case_id]
        assert stored.execution == "COMPLETED" and stored.error is None
        assert stored.outcome == evaluate_case(snapshot, WhatIfFactors.model_validate(case.factors))
        assert (stored.ordinal, stored.label, stored.baseline) == (
            case.ordinal,
            case.label,
            case.baseline,
        )
        assert stored.factors == case.factors and stored.seconds >= 0.0
    assert final.counts == Counts(
        total=9, available=9, not_available=0, evaluation_failed=0, execution_errors=0, not_run=0
    )
    assert [c.execution for c in final.cases] == ["COMPLETED"] * 9
    assert [c.evaluation_status for c in final.cases] == ["AVAILABLE"] * 9
    # a second call of the worker changes nothing and evaluates nothing
    assert execution.execute(lambda: pytest.fail("restored again")) is final
    assert store.calls[-1] == ("final", "SUCCEEDED") and len(store.cases) == 9


def test_the_difference_is_the_plain_difference_against_the_baseline_of_the_run() -> None:
    snapshot = _snapshot()
    execution, store, experiment = _execution()
    final = execution.execute(lambda: snapshot)
    baseline = store.cases[experiment.definition.baseline_case_id].outcome
    assert baseline is not None and final.baseline_case_id == experiment.definition.baseline_case_id
    for entry in final.cases:
        outcome = store.cases[entry.case_id].outcome
        assert outcome is not None and entry.difference is not None
        d = entry.difference
        assert d.basis == "CASE_MINUS_BASELINE" and d.reason is None
        assert d.baseline_case_id == final.baseline_case_id
        assert d.planning_npv == outcome.planning_npv - baseline.planning_npv  # type: ignore[operator]
        assert d.end_day == outcome.end_day - baseline.end_day  # type: ignore[operator]
        assert d.mine_duration_days == (
            outcome.mine_duration_days - baseline.mine_duration_days  # type: ignore[operator]
        )
        # the outcome's own deltas are what the evaluation said: nothing
        assert outcome.npv_delta is None and outcome.mine_duration_delta_days is None
    own = next(c for c in final.cases if c.case_id == final.baseline_case_id).difference
    assert own is not None and (own.planning_npv, own.end_day) == (0.0, 0.0)
    # an IRR that is not defined on one side has no difference, and that is
    # not a reason to drop the others
    rates = {
        c.case_id: store.cases[c.case_id].outcome.planning_irr.annual_rate for c in final.cases
    }  # type: ignore[union-attr]
    assert None in rates.values() and any(rate is not None for rate in rates.values())
    for entry in final.cases:
        expected = (
            None
            if rates[entry.case_id] is None or rates[final.baseline_case_id] is None
            else rates[entry.case_id] - rates[final.baseline_case_id]  # type: ignore[operator]
        )
        assert entry.difference is not None
        assert entry.difference.planning_irr_annual_rate == expected


def test_a_difference_has_a_reason_when_a_side_has_no_number() -> None:
    snapshot = _snapshot()
    base = evaluate_case(snapshot, WhatIfFactors())
    other = evaluate_case(snapshot, WhatIfFactors(development_cost=1.2))
    assert difference("b", base, None) is None  # no outcome, no difference at all
    missing = difference("b", None, other)
    assert missing is not None and missing.reason == "the baseline has no result in this run"
    assert missing.planning_npv is None and missing.end_day is None
    failed = difference("b", _as(base, "FAILED", "x"), other)
    assert failed is not None and failed.reason == "the baseline is FAILED"
    unavailable = difference("b", base, _as(other, "NOT_AVAILABLE", "x"))
    assert unavailable is not None and unavailable.reason == "this case is NOT_AVAILABLE"
    assert unavailable.planning_npv is None


# --------------------------------------------------------------------------- #
# B04 — three kinds of status, and counts that add up
# --------------------------------------------------------------------------- #
def test_b04_an_evaluation_status_is_kept_as_it_came_and_decides_the_run() -> None:
    """A schedule factor cannot be evaluated on a mine without a ramp: the
    evaluation answers NOT_AVAILABLE, the case is COMPLETED (there IS an
    outcome), and the run that has some AVAILABLE results is PARTIAL."""
    snapshot = _snapshot()
    execution, store, experiment = _execution(
        {
            "cases": [
                {"label": "BASE", "factors": {}},
                {"label": "D120", "factors": {"developmentRate": 1.2}},
                {"label": "cheaper", "factors": {"miningCost": 0.9}},
            ]
        }
    )
    final = execution.execute(lambda: snapshot)
    assert final.status == "PARTIAL" and final.reason_code is None and final.reason is None
    assert [(c.execution, c.evaluation_status) for c in final.cases] == [
        ("COMPLETED", "AVAILABLE"),
        ("COMPLETED", "NOT_AVAILABLE"),
        ("COMPLETED", "AVAILABLE"),
    ]
    d120 = store.cases[experiment.definition.cases[1].case_id]
    assert d120.outcome is not None and d120.outcome.status == "NOT_AVAILABLE"
    assert d120.outcome.reason and d120.outcome.reason.startswith("SOURCE_NOT_AVAILABLE")
    assert d120.error is None
    assert final.cases[1].difference is not None
    assert final.cases[1].difference.reason == "this case is NOT_AVAILABLE"
    assert final.counts.available == 2 and final.counts.not_available == 1
    assert _sum(final.counts) == final.counts.total == 3


def test_b04_a_result_whose_irr_is_not_defined_is_a_valid_result() -> None:
    snapshot = _snapshot()
    execution, store, _experiment = _execution({"cases": [{"factors": {}}]})
    final = execution.execute(lambda: snapshot)
    outcome = next(iter(store.cases.values())).outcome
    assert outcome is not None and outcome.status == "AVAILABLE"
    assert outcome.planning_irr.status == "NOT_DEFINED" and outcome.planning_irr.annual_rate is None
    assert final.status == "SUCCEEDED" and final.counts.available == 1


def test_b04_a_case_the_run_could_not_evaluate_is_an_error_and_the_next_case_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def decide(call: int, outcome: WhatIfOutcome) -> WhatIfOutcome:
        if call == 2:
            raise RuntimeError("/secret/path/of/this/machine is not for a record")
        if call == 4:
            return _as(outcome, "FAILED", "RESCHEDULE_FAILED: the builder refused")
        return outcome

    calls = _forced(monkeypatch, decide)
    execution, store, experiment = _execution()
    final = execution.execute(_snapshot)
    assert calls == list(range(1, 10)) and final.evaluations == 9
    assert final.status == "PARTIAL"
    assert final.counts == Counts(
        total=9, available=7, not_available=0, evaluation_failed=1, execution_errors=1, not_run=0
    )
    assert _sum(final.counts) == 9
    second = store.cases[experiment.definition.cases[1].case_id]
    # a code and a stage: no outcome is made up, no message, no path
    assert second.execution == "ERROR" and second.outcome is None
    assert second.error is not None
    assert second.error.model_dump(exclude_none=True) == {
        "code": "RuntimeError",
        "stage": "EVALUATION",
    }
    assert "secret" not in second.model_dump_json()
    assert final.cases[1].execution == "ERROR" and final.cases[1].evaluation_status is None
    assert final.cases[1].difference is None and final.cases[1].file is not None
    fourth = store.cases[experiment.definition.cases[3].case_id]
    assert fourth.execution == "COMPLETED" and fourth.outcome is not None
    assert fourth.outcome.status == "FAILED" and fourth.outcome.reason.startswith("RESCHEDULE")  # type: ignore[union-attr]
    assert final.cases[3].evaluation_status == "FAILED"


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["AVAILABLE"] * 9, ("SUCCEEDED", None)),
        (["AVAILABLE"] + ["NOT_AVAILABLE"] * 8, ("PARTIAL", None)),
        (["FAILED"] * 8 + ["AVAILABLE"], ("PARTIAL", None)),
        (["NOT_AVAILABLE"] * 9, ("FAILED", "NO_VALID_RESULT")),
        (["FAILED"] * 9, ("FAILED", "NO_VALID_RESULT")),
        (["ERROR"] * 9, ("FAILED", "NO_VALID_RESULT")),
        (["ERROR", "FAILED", "NOT_AVAILABLE"] * 3, ("FAILED", "NO_VALID_RESULT")),
    ],
)
def test_b04_the_status_of_a_run_that_ran_every_case(
    monkeypatch: pytest.MonkeyPatch, statuses: list[str], expected: tuple[str, str | None]
) -> None:
    def decide(call: int, outcome: WhatIfOutcome) -> WhatIfOutcome:
        wanted = statuses[call - 1]
        if wanted == "ERROR":
            raise ValueError("no answer")
        return outcome if wanted == "AVAILABLE" else _as(outcome, wanted, "forced")

    _forced(monkeypatch, decide)
    execution, _store, _experiment = _execution()
    final = execution.execute(_snapshot)
    assert (final.status, final.reason_code) == expected
    assert final.counts.total == _sum(final.counts) == 9 and final.counts.not_run == 0
    assert final.counts.available == statuses.count("AVAILABLE")
    assert final.counts.not_available == statuses.count("NOT_AVAILABLE")
    assert final.counts.evaluation_failed == statuses.count("FAILED")
    assert final.counts.execution_errors == statuses.count("ERROR")
    if expected[1] == "NO_VALID_RESULT":
        assert final.reason == "no case produced an AVAILABLE result"
        # without a baseline result no difference has a number
        assert all(c.difference is None or c.difference.planning_npv is None for c in final.cases)


def test_b04_inputs_that_do_not_restore_fail_the_run_without_one_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _forced(monkeypatch, lambda _call, outcome: outcome)

    def damaged() -> EvaluationSnapshot:
        raise ExperimentInputsDamagedError("the kept bytes of timeline.json are missing")

    execution, store, _experiment = _execution()
    final = execution.execute(damaged)
    assert calls == [] and final.evaluations == 0
    assert (final.status, final.reason_code) == ("FAILED", "INPUTS_DAMAGED")
    assert final.reason == "the kept bytes of timeline.json are missing"
    assert final.counts.not_run == 9 == final.counts.total and store.cases == {}
    assert store.calls == [("progress", "RUNNING", 0), ("final", "FAILED")]

    def broken() -> EvaluationSnapshot:
        raise KeyError("/a/path/that/stays/out/of/the/record")

    other, _store, _experiment = _execution()
    reason = other.execute(broken).reason
    assert reason == "the kept inputs could not be restored (KeyError)"


# --------------------------------------------------------------------------- #
# B03 — a cancellation and the end of a run are one order
# --------------------------------------------------------------------------- #
def test_b03_a_waiting_run_is_cancelled_on_the_spot_without_an_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _forced(monkeypatch, lambda _call, outcome: outcome)
    execution, store, _experiment = _execution()
    final = execution.request_cancel()
    assert final is not None and execution.final is final
    assert (final.status, final.reason_code) == ("CANCELLED", "CANCELLED_BY_REQUEST")
    assert final.started_at is None and final.cancel_requested_at is not None
    assert final.evaluations == 0 and final.counts.not_run == 9 == final.counts.total
    assert [c.execution for c in final.cases] == ["NOT_RUN"] * 9
    assert store.calls == [("final", "CANCELLED")]
    # the worker that comes to it later finds it ended: nothing is evaluated
    assert execution.execute(lambda: pytest.fail("a cancelled run was restored")) is final
    # and a second cancellation gets the same record
    assert execution.request_cancel() is final
    assert calls == [] and store.calls == [("final", "CANCELLED")]


def test_b03_a_cancellation_after_three_results_keeps_three_and_runs_no_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _forced(monkeypatch, lambda _call, outcome: outcome)
    holder: list[RunExecution] = []
    seen: list[Any] = []
    execution, store, _experiment = _execution(
        checkpoint=at("case_published", 3, lambda: seen.append(holder[0].request_cancel()))
    )
    holder.append(execution)
    final = execution.execute(_snapshot)
    assert seen == [None]  # accepted while running: the run is not over yet
    assert (final.status, final.reason_code) == ("CANCELLED", "CANCELLED_BY_REQUEST")
    assert calls == [1, 2, 3] and final.evaluations == 3
    assert final.counts == Counts(
        total=9, available=3, not_available=0, evaluation_failed=0, execution_errors=0, not_run=6
    )
    assert [c.execution for c in final.cases] == ["COMPLETED"] * 3 + ["NOT_RUN"] * 6
    assert [c.file is not None for c in final.cases] == [True] * 3 + [False] * 6
    assert [call for call in store.calls if call[0] == "case"] == [("case", n) for n in (1, 2, 3)]
    assert store.calls[-1] == ("final", "CANCELLED")
    # the progress record of the cancellation is written before the run ends
    assert any(p.cancel_requested_at is not None for p in store.progress)
    # the baseline (the fifth) was never run: the three differences say so
    assert all(
        c.difference is not None and c.difference.reason == "the baseline has no result in this run"
        for c in final.cases[:3]
    )
    # repeated and late cancellations change nothing
    before = list(store.calls)
    assert execution.request_cancel() is final and execution.request_cancel() is final
    assert store.calls == before and calls == [1, 2, 3]


def test_b03_the_case_in_hand_is_finished_and_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _forced(monkeypatch, lambda _call, outcome: outcome)
    holder: list[RunExecution] = []
    execution, _store, _experiment = _execution(
        checkpoint=at("before_case", 4, lambda: holder[0].request_cancel())
    )
    holder.append(execution)
    final = execution.execute(_snapshot)
    assert final.status == "CANCELLED" and calls == [1, 2, 3, 4]
    assert final.counts.available == 4 and final.counts.not_run == 5


def test_b03_a_cancellation_that_finds_no_case_left_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forced(monkeypatch, lambda _call, outcome: outcome)
    holder: list[RunExecution] = []
    execution, _store, _experiment = _execution(
        checkpoint=at("case_published", 9, lambda: holder[0].request_cancel())
    )
    holder.append(execution)
    final = execution.execute(_snapshot)
    # every case was run: the run ends as its results say, and the record
    # still shows that a cancellation was asked for
    assert (final.status, final.reason_code) == ("SUCCEEDED", None)
    assert final.cancel_requested_at is not None and final.counts.not_run == 0


def test_b03_a_cancellation_that_races_the_final_record_gets_the_final_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cancellation is started while the worker holds the lock, at the
    point where the final record is about to be published: it waits, and what
    it gets is the record that was published — unchanged."""
    _forced(monkeypatch, lambda _call, outcome: outcome)
    holder: list[RunExecution] = []
    results: list[RunFinal | None] = []
    threads: list[threading.Thread] = []
    published_first: list[bool] = []

    def cancel() -> None:
        results.append(holder[0].request_cancel())

    def race() -> None:
        thread = threading.Thread(target=cancel)
        thread.start()
        threads.append(thread)
        thread.join(0.3)  # it cannot get in: the worker holds the run
        published_first.append(thread.is_alive())

    execution, store, _experiment = _execution(checkpoint=at("before_final", None, race))
    holder.append(execution)
    final = execution.execute(_snapshot)
    threads[0].join(5.0)
    assert published_first == [True], "the cancellation got in before the final record"
    assert (final.status, final.reason_code) == ("SUCCEEDED", None)
    assert final.cancel_requested_at is None  # it was not asked for before the end
    assert results == [final] and execution.final is final
    assert store.final == final and store.calls[-1] == ("final", "SUCCEEDED")
    assert store.calls.count(("final", "SUCCEEDED")) == 1


def test_b03_many_cancellations_at_once_end_a_run_once() -> None:
    execution, store, _experiment = _execution()
    barrier = threading.Barrier(8)
    seen: list[RunFinal | None] = []

    def cancel() -> None:
        barrier.wait()
        seen.append(execution.request_cancel())

    threads = [threading.Thread(target=cancel) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5.0)
    assert len(seen) == 8 and all(final is seen[0] and final is not None for final in seen)
    assert store.calls == [("final", "CANCELLED")]


# --------------------------------------------------------------------------- #
# the run cannot go on: the server stops, a record cannot be published
# --------------------------------------------------------------------------- #
def test_a_stop_ends_a_waiting_run_now_and_a_running_one_before_its_next_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _forced(monkeypatch, lambda _call, outcome: outcome)
    waiting, store, _experiment = _execution()
    final = waiting.request_stop()
    assert final is not None and (final.status, final.reason_code) == ("FAILED", "SERVER_STOPPED")
    assert final.counts.not_run == 9 and calls == [] and store.calls == [("final", "FAILED")]

    holder: list[RunExecution] = []
    running, _store, _experiment = _execution(
        checkpoint=at("case_published", 2, lambda: holder[0].request_stop())
    )
    holder.append(running)
    final = running.execute(_snapshot)
    assert (final.status, final.reason_code) == ("FAILED", "SERVER_STOPPED")
    assert final.counts.available == 2 and final.counts.not_run == 7 and calls == [1, 2]
    assert final.reason == "the server was stopped before every case was run"

    # a stop that finds every case run is no failure
    holder.clear()
    complete, _store, _experiment = _execution(
        checkpoint=at("case_published", 9, lambda: holder[0].request_stop())
    )
    holder.append(complete)
    assert complete.execute(_snapshot).status == "SUCCEEDED"


def test_b06_a_result_that_cannot_be_published_fails_the_run_and_keeps_what_was_published(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _forced(monkeypatch, lambda _call, outcome: outcome)
    execution, store, _experiment = _execution()
    store.fail.add(("case", 3))
    final = execution.execute(_snapshot)
    assert (final.status, final.reason_code) == ("FAILED", "STORAGE_FAILED")
    assert final.reason == "a record of the run could not be published"
    # the third case was evaluated and is NOT counted: it was never published
    assert calls == [1, 2, 3] and final.evaluations == 3
    assert final.counts.available == 2 and final.counts.not_run == 7 and _sum(final.counts) == 9
    assert sorted(r.ordinal for r in store.cases.values()) == [1, 2]
    assert store.calls[-1] == ("final", "FAILED") and execution.final_is_published


def test_b06_a_final_record_that_cannot_be_published_ends_the_run_here_and_says_so() -> None:
    """Review finding 2: a run has ended when its final record is PUBLISHED.
    One that cannot be is FAILED / STORAGE_FAILED for this process too — with
    every published case — and not a success that the next start of the
    server takes back. The record is offered again (``settle``)."""
    execution, store, _experiment = _execution({"cases": [{"factors": {}}]})
    store.fail.add(("final",))
    final = execution.execute(_snapshot)
    # over for this process — it never goes on — and not published
    assert (final.status, final.reason_code) == ("FAILED", "STORAGE_FAILED")
    assert final.reason == (
        "a record of the run could not be published: the final record (the run had ended SUCCEEDED)"
    )
    assert final.counts.available == 1 and final.counts.not_run == 0 and _sum(final.counts) == 1
    assert final.cases[0].execution == "COMPLETED" and final.evaluations == 1
    assert execution.final is final and not execution.final_is_published and store.final is None
    assert execution.request_cancel() is final and execution.execute(_snapshot) is final
    assert execution.state() == (None, final, execution.published(), False)
    assert not any(call[0] == "final" for call in store.calls)
    # still refused: nothing changes, and it stays what it is
    assert execution.settle(None) is False and execution.final is final
    # the store takes records again: THIS record is published, once
    store.fail.clear()
    assert execution.settle(None) is True and execution.final_is_published
    assert store.final is final and store.calls[-1] == ("final", "FAILED")
    assert execution.settle(None) is True and store.calls.count(("final", "FAILED")) == 1

    # a publication can fail AFTER the record was installed: what is on disk
    # is the final record, and it is adopted instead of being written again
    other, kept, _experiment = _execution({"cases": [{"factors": {}}]})
    kept.fail.add(("final",))
    refused = other.execute(_snapshot)
    on_disk = refused.model_copy(update={"status": "SUCCEEDED", "reason_code": None})
    assert other.settle(on_disk) is True and other.final is on_disk
    assert other.final_is_published and kept.final is None  # adopted, not published again
    assert other.state()[1:] == (on_disk, other.published(), True)

    # a waiting run that is cancelled while nothing can be written
    queued, full, _experiment = _execution()
    full.fail.add(("final",))
    cancelled = queued.request_cancel()
    assert cancelled is not None
    assert (cancelled.status, cancelled.reason_code) == ("FAILED", "STORAGE_FAILED")
    assert cancelled.cancel_requested_at is not None and cancelled.evaluations == 0
    assert cancelled.counts.not_run == 9 and "had ended CANCELLED" in (cancelled.reason or "")
    # a run that has not ended has nothing to settle
    fresh, _store, _experiment = _execution()
    assert fresh.settle(None) is False and fresh.final is None

    # a progress record that cannot be written stops the run before a case
    blocked, other, _experiment = _execution()
    other.fail.add(("progress", 1))
    final = blocked.execute(_snapshot)
    assert (final.status, final.reason_code) == ("FAILED", "STORAGE_FAILED")
    assert final.evaluations == 0 and final.counts.not_run == 9


def test_a_run_always_ends_also_on_an_error_of_the_runner_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review finding 9: whatever happens inside ``execute``, the run ends.
    A defect of the runner is FAILED / INTERNAL_ERROR with the published
    cases and a final record — not a run that stays RUNNING for ever."""
    real = RunExecution._evaluate
    seen: list[int] = []

    def broken(self: RunExecution, snapshot: EvaluationSnapshot, case: Any) -> CaseResult:
        seen.append(case.ordinal)
        if case.ordinal == 3:
            raise RuntimeError("a defect of the runner")
        return real(self, snapshot, case)

    monkeypatch.setattr(RunExecution, "_evaluate", broken)
    execution, store, _experiment = _execution()
    final = execution.execute(_snapshot)
    assert (final.status, final.reason_code) == ("FAILED", "INTERNAL_ERROR")
    assert final.reason == "the run stopped on an error of the runner itself (RuntimeError)"
    assert seen == [1, 2, 3] and final.counts.available == 2 and final.counts.not_run == 7
    assert _sum(final.counts) == 9 and execution.final_is_published
    assert store.calls[-1] == ("final", "FAILED") and store.final is final
    assert execution.state() == (None, final, execution.published(), True)


def test_a_difference_that_is_not_a_number_is_missing_and_stops_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review finding 9, the trigger that was found: two finite outcomes whose
    difference overflows. A record holds finite numbers only — the difference
    is absent, and the run ends as its cases say."""
    huge = 1.7e308
    _forced(
        monkeypatch,
        lambda call, outcome: outcome.model_copy(
            update={"planning_npv": -huge if call == 5 else huge}
        ),
    )
    execution, _store, _experiment = _execution()
    final = execution.execute(_snapshot)
    assert final.status == "SUCCEEDED" and execution.final_is_published
    by_ordinal = {case.ordinal: case for case in final.cases}
    assert by_ordinal[5].difference is not None and by_ordinal[5].difference.planning_npv == 0.0
    other = by_ordinal[1].difference
    assert other is not None and other.planning_npv is None  # 1.7e308 − (−1.7e308)
    assert other.end_day == 0.0 and other.reason is None  # every other difference is there
    # … and the view of it is built without an error
    view = run_view(execution.run, None, final, execution.published(), {}, [])
    assert view.cases[0].difference == other


def test_a_run_is_seen_in_one_look_waiting_running_or_ended_and_never_two_of_them() -> None:
    """Review finding 1: ``state()`` hands out the progress OR the final
    record under one lock. Two looks could fall on both sides of the end and
    show a finished run as QUEUED with every case counted."""
    looks: list[tuple[str, bool, bool]] = []
    holder: list[RunExecution] = []

    def look(name: str, _ordinal: int | None) -> None:
        if name in ("run_started", "before_case", "case_published"):  # outside the lock
            progress, final, _results, on_disk = holder[0].state()
            looks.append((name, progress is not None, final is not None))
            assert progress is not None and progress.status == "RUNNING" and not on_disk

    execution, _store, _experiment = _execution(checkpoint=look)
    holder.append(execution)
    waiting, none, results, on_disk = execution.state()
    assert waiting is not None and waiting.status == "QUEUED" and none is None
    assert results == {} and on_disk is False
    final = execution.execute(_snapshot)
    assert len(looks) == 1 + 9 + 9 and all(p and not f for _name, p, f in looks)
    # once it has ended there is no progress to mistake for a waiting run
    assert execution.state() == (None, final, execution.published(), True)
    for _ in range(3):
        assert execution.state()[0] is None


def test_b03_a_cancellation_is_accepted_even_when_its_progress_record_cannot_be_written() -> None:
    """Review finding 14: the worker reads the flag, not the record. A
    progress record that cannot be written at that moment does not turn an
    accepted cancellation into an error."""
    holder: list[RunExecution] = []
    answers: list[Any] = []
    execution, store, _experiment = _execution(
        checkpoint=at(
            "before_case",
            3,
            lambda: (
                store.fail.add(("progress", len(store.progress) + 1)),  # the next one, once
                answers.append(holder[0].request_cancel()),
                store.fail.clear(),
            ),
        )
    )
    holder.append(execution)
    final = execution.execute(_snapshot)
    assert answers == [None]  # accepted, the run is still to notice
    assert (final.status, final.reason_code) == ("CANCELLED", "CANCELLED_BY_REQUEST")
    assert final.cancel_requested_at is not None
    assert final.counts.available == 3 and final.counts.not_run == 6  # the case in hand is kept
    assert execution.final_is_published


# --------------------------------------------------------------------------- #
# the record of a run that was interrupted, and what a request shows
# --------------------------------------------------------------------------- #
def test_b05_the_final_record_of_an_interrupted_run_is_built_from_what_is_published() -> None:
    snapshot = _snapshot()
    execution, store, experiment = _execution()
    execution.execute(lambda: snapshot)
    run = run_record(experiment)
    published = {
        case_id: (result, _file(result)) for case_id, result in list(store.cases.items())[:3]
    }
    final = build_final(
        run,
        published,
        started_at="2026-01-01T00:00:02.000Z",
        finished_at="2026-01-01T00:01:00.000Z",
        cancel_requested_at=None,
        interruption="PROCESS_INTERRUPTED",
        evaluations=None,
    )
    assert (final.status, final.reason_code) == ("FAILED", "PROCESS_INTERRUPTED")
    assert final.reason == "the server process that held the run ended before the run did"
    assert final.evaluations is None  # the process that knew is gone
    assert final.counts.available == 3 and final.counts.not_run == 6 and _sum(final.counts) == 9
    assert [c.execution for c in final.cases] == ["COMPLETED"] * 3 + ["NOT_RUN"] * 6
    # every case published, and still no final record: interrupted all the same
    everything = {case_id: (result, _file(result)) for case_id, result in store.cases.items()}
    interrupted = build_final(
        run,
        everything,
        started_at=None,
        finished_at="t",
        cancel_requested_at="t",
        interruption="PROCESS_INTERRUPTED",
        evaluations=None,
    )
    assert (interrupted.status, interrupted.counts.not_run) == ("FAILED", 0)


def _file(result: CaseResult) -> PublishedFile:
    return PublishedFile(f"cases/{result.ordinal:04d}-{result.case_id}.json", 1, "0" * 64)


def test_a_run_that_is_looked_at_while_it_runs_and_after() -> None:
    snapshot = _snapshot()
    views: list[Any] = []
    holder: list[RunExecution] = []
    experiment = experiment_record(ECONOMIC_GRID)
    run = run_record(experiment)

    def look() -> None:
        execution = holder[0]
        views.append(run_view(run, execution.progress(), None, execution.published(), {}, []))

    store = MemoryRunStore()
    execution = RunExecution(run, store, owner="test", checkpoint=at("case_published", 6, look))
    holder.append(execution)
    queued = run_view(run, execution.progress(), None, {}, {}, [])
    assert queued.status == "QUEUED" and queued.counts.not_run == 9 and queued.evaluations is None
    assert [c.execution for c in queued.cases] == ["PENDING"] * 9
    final = execution.execute(lambda: snapshot)

    live = views[0]
    assert live.status == "RUNNING" and live.finished_at is None and not live.cancel_requested
    assert live.counts == Counts(
        total=9, available=6, not_available=0, evaluation_failed=0, execution_errors=0, not_run=3
    )
    assert live.counts == counts_of(9, dict(list(store.cases.items())[:6]))
    assert [c.execution for c in live.cases] == ["COMPLETED"] * 6 + ["PENDING"] * 3
    # the baseline (fifth) is published: the six differences have numbers
    assert all(c.difference is not None and c.difference.reason is None for c in live.cases[:6])
    assert all(c.outcome is None and c.difference is None for c in live.cases[6:])

    done = run_view(run, None, final, execution.published(), {}, [])
    assert done.status == "SUCCEEDED" and done.evaluations == 9 and done.warnings == []
    assert [c.difference for c in done.cases] == [c.difference for c in final.cases]
    assert [c.outcome for c in done.cases] == [
        store.cases[c.case_id].outcome for c in experiment.definition.cases
    ]
    # a stored result that cannot be read as published shows no number; when
    # it is the baseline's, no difference is shown for any case
    results = execution.published()
    lost = experiment.definition.cases[1].case_id
    del results[lost]
    damaged = run_view(run, None, final, results, {lost: "does not validate"}, [])
    assert damaged.cases[1].execution == "DAMAGED" and damaged.cases[1].outcome is None
    assert damaged.cases[1].difference is None and damaged.cases[1].problem == "does not validate"
    assert damaged.cases[0].difference is not None and len(damaged.warnings) == 1
    results = execution.published()
    del results[experiment.definition.baseline_case_id]
    blind = run_view(
        run, None, final, results, {experiment.definition.baseline_case_id: "gone"}, []
    )
    assert all(c.difference is None for c in blind.cases) and len(blind.warnings) == 2
    assert blind.counts == final.counts  # the record of the run is not rewritten

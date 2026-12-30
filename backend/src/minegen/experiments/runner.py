"""What a run does, and in which order (Phase 24, rule 237).

    QUEUED ──► RUNNING ──► SUCCEEDED   every case AVAILABLE
       │          │   ├──► PARTIAL     some case AVAILABLE, not all
       │          │   ├──► FAILED      no case AVAILABLE, or the run could not go on
       └──────────┴───┴──► CANCELLED   a cancellation left at least one case unrun

One case after another, in the order of the definition THE RUN WAS
REGISTERED WITH (its own copy — the record of the experiment is not looked at
again), each through ``evaluate_case`` on the ONE restored snapshot. For
every case:

    evaluate → publish its result → count it (progress)

and when no case is left, or the run stops: the FINAL record, last. A run is
over exactly when its final record is published; until then nothing that was
published is taken back, and what was not published does not count.

Three things are never mixed up. The status of the RUN is decided here. The
status of an EVALUATION is the outcome's own (AVAILABLE / NOT_AVAILABLE /
FAILED) and is stored as it came — an AVAILABLE outcome whose IRR is not
defined is a valid result. And when the run itself fails to obtain an outcome
(an exception that is not an evaluation answer), the case is an ERROR with a
code: no outcome is invented for it. ``total`` is always the sum of
available, not available, evaluation failed, execution errors and not run.

A DESIGN run (Phase 24C, rule 238) is the same run with another case: each
case is a CANDIDATE, designed again by a workshop the service hands over
(``ports.CandidateWorkshop``) and evaluated at every factor 1. What differs
is said here and nowhere else:

* the cancellation point of a design case is BETWEEN ITS STAGES. A candidate
  that was stopped there has no result at all — it is NOT_RUN, like the cases
  after it — while a what-if case in hand is always finished and kept;
* a stage that fails is the answer for THAT candidate (``execution: ERROR``,
  the stage and the code of the refusal) and the next candidate is designed;
* kept design inputs that are not the bytes that were kept are every
  candidate's: the run stops (FAILED / INPUTS_DAMAGED) with what it published;
* the stage in hand is told by the process that holds the run
  (``RunExecution.current``) and is never written to a record.

A run computes within a BUDGET (``RunRecord.budget``, in cashflow buckets):
each case may build a ledger of at most ``perCase`` buckets, and the cases of
a run together at most ``perRun``. The size is known before the ledger is
allocated, so a case that needs more is refused THERE — an ERROR with
``EVALUATION_BUDGET_EXCEEDED``, what it needed and what it was allowed — and
the run goes on with the next case. Nothing is timed and nothing is left
computing: the check is a comparison of two integers at one point of the
evaluation, the same on every machine. The cancellation point is unchanged
(before each case), and a refused case returns the worker at once.

A cancellation and the end of a run happen in ONE order, under one lock:

* a run that has not started is cancelled on the spot — no evaluation;
* a running one stops before its NEXT case; the case in hand is finished and
  kept;
* a cancellation that finds no case left to skip changes nothing: the run
  ends as its cases say (it was complete), and a cancellation after the final
  record gets that record back.

A run always ENDS. When its final record cannot be published, the run is
FAILED / STORAGE_FAILED for this process too — never a success that a
restart would take back — and the same record is offered again later
(``settle``). When the runner itself fails (a defect, not an answer of an
evaluation), the run is FAILED / INTERNAL_ERROR with what it published.
"""

from __future__ import annotations

import contextlib
import math
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from minegen.analysis.evaluation import (
    EvaluationBudget,
    EvaluationBudgetExceededError,
    EvaluationSnapshot,
    WhatIfFactors,
    WhatIfOutcome,
    evaluate_case,
)
from minegen.experiments.definitions import CaseDefinition
from minegen.experiments.design import (
    DESIGN_KIND,
    CandidateCaseDefinition,
    DesignDefinition,
    Stage,
)
from minegen.experiments.errors import ExperimentError, ExperimentInputsDamagedError
from minegen.experiments.ports import (
    CandidateEvaluation,
    CandidateWorkshop,
    PublishedFile,
    RunStore,
)
from minegen.experiments.records import (
    AnyCaseResult,
    BaselineDifference,
    CandidateCaseResult,
    CandidateError,
    CandidateProvenance,
    CaseError,
    CaseResult,
    Counts,
    FinalCase,
    ReasonCode,
    RunFinal,
    RunProgress,
    RunRecord,
)

__all__ = [
    "BUDGET_EXCEEDED",
    "Checkpoint",
    "Clock",
    "RunExecution",
    "build_final",
    "counts_of",
    "difference",
    "timestamp",
    "utc_now",
]

Clock = Callable[[], datetime]
#: a named point of a run, with the ordinal of the case where there is one —
#: for a test to wait at, or to stop the process at. A run never depends on it
Checkpoint = Callable[[str, int | None], None]

#: the code of a case that was not evaluated because of the run's budget
BUDGET_EXCEEDED = "EVALUATION_BUDGET_EXCEEDED"

REASONS: dict[str, str] = {
    "CANCELLED_BY_REQUEST": "cancelled on request before every case was run",
    "NO_VALID_RESULT": "no case produced an AVAILABLE result",
    "INPUTS_DAMAGED": "the kept inputs could not be restored",
    "PROCESS_INTERRUPTED": "the server process that held the run ended before the run did",
    "SERVER_STOPPED": "the server was stopped before every case was run",
    "STORAGE_FAILED": "a record of the run could not be published",
    "INTERNAL_ERROR": "the run stopped on an error of the runner itself",
}


def timestamp(clock: Clock) -> str:
    """UTC, ISO 8601, milliseconds, ``Z``."""
    return clock().astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_now() -> datetime:
    return datetime.now(UTC)


def _minus(a: float | None, b: float | None) -> float | None:
    """``a − b``, or ``None`` where a side has no number — and where the
    difference of two stored numbers is not one itself (it overflows): a
    record holds finite numbers only, and a missing difference never stops a
    run from ending."""
    if a is None or b is None:
        return None
    result = a - b
    return result if math.isfinite(result) else None


def difference(
    baseline_case_id: str, baseline: WhatIfOutcome | None, case: WhatIfOutcome | None
) -> BaselineDifference | None:
    """A case against the baseline of the same run: case − baseline of two
    stored numbers, ``None`` where either side has none. No outcome for the
    case → no difference at all."""
    if case is None:
        return None
    reason: str | None = None
    if baseline is None:
        reason = "the baseline has no result in this run"
    elif baseline.status != "AVAILABLE":
        reason = f"the baseline is {baseline.status}"
    elif case.status != "AVAILABLE":
        reason = f"this case is {case.status}"
    if reason is not None or baseline is None:
        return BaselineDifference(
            baseline_case_id=baseline_case_id,
            planning_npv=None,
            undiscounted_net_cashflow=None,
            mine_duration_days=None,
            first_production_day=None,
            end_day=None,
            planning_irr_annual_rate=None,
            reason=reason,
        )
    return BaselineDifference(
        baseline_case_id=baseline_case_id,
        planning_npv=_minus(case.planning_npv, baseline.planning_npv),
        undiscounted_net_cashflow=_minus(
            case.undiscounted_net_cashflow, baseline.undiscounted_net_cashflow
        ),
        mine_duration_days=_minus(case.mine_duration_days, baseline.mine_duration_days),
        first_production_day=_minus(case.first_production_day, baseline.first_production_day),
        end_day=_minus(case.end_day, baseline.end_day),
        planning_irr_annual_rate=_minus(
            case.planning_irr.annual_rate, baseline.planning_irr.annual_rate
        ),
        reason=None,
    )


def counts_of(total: int, results: Mapping[str, AnyCaseResult]) -> Counts:
    available = not_available = evaluation_failed = errors = 0
    for result in results.values():
        if result.outcome is None:
            errors += 1
        elif result.outcome.status == "AVAILABLE":
            available += 1
        elif result.outcome.status == "NOT_AVAILABLE":
            not_available += 1
        else:
            evaluation_failed += 1
    return Counts(
        total=total,
        available=available,
        not_available=not_available,
        evaluation_failed=evaluation_failed,
        execution_errors=errors,
        not_run=total - len(results),
    )


def build_final(
    run: RunRecord,
    published: Mapping[str, tuple[AnyCaseResult, PublishedFile]],
    *,
    started_at: str | None,
    finished_at: str,
    cancel_requested_at: str | None,
    interruption: ReasonCode | None,
    interruption_reason: str | None = None,
    evaluations: int | None,
) -> RunFinal:
    """How a run ended, from what it published and the definition the run
    was registered with. Pure.

    ``interruption`` is why the run could not go on (the process ended, the
    server stopped, a record could not be published, the inputs could not be
    restored): FAILED with that reason, whatever was published before stays.
    Otherwise a requested cancellation that left a case unrun is CANCELLED,
    and a run with every case executed ends as its results say."""
    cases = run.definition.cases
    results = {case_id: result for case_id, (result, _file) in published.items()}
    counts = counts_of(len(cases), results)
    baseline_id = run.definition.baseline_case_id
    baseline = results[baseline_id].outcome if baseline_id in results else None
    reason_code: ReasonCode | None
    status: str
    if interruption is not None:
        status, reason_code = "FAILED", interruption
    elif counts.not_run > 0:
        if cancel_requested_at is None:  # never reached by a run; a record is never guessed
            status, reason_code = "FAILED", "PROCESS_INTERRUPTED"
        else:
            status, reason_code = "CANCELLED", "CANCELLED_BY_REQUEST"
    elif counts.available == counts.total:
        status, reason_code = "SUCCEEDED", None
    elif counts.available > 0:
        status, reason_code = "PARTIAL", None
    else:
        status, reason_code = "FAILED", "NO_VALID_RESULT"
    reason = None if reason_code is None else (interruption_reason or REASONS[reason_code])
    table: list[FinalCase] = []
    for case in cases:
        entry = published.get(case.case_id)
        if entry is None:
            table.append(
                FinalCase(
                    case_id=case.case_id,
                    ordinal=case.ordinal,
                    execution="NOT_RUN",
                    evaluation_status=None,
                    file=None,
                    size=None,
                    sha256=None,
                    difference=None,
                )
            )
            continue
        result, file = entry
        table.append(
            FinalCase(
                case_id=case.case_id,
                ordinal=case.ordinal,
                execution=result.execution,
                evaluation_status=None if result.outcome is None else result.outcome.status,
                file=file.file,
                size=file.size,
                sha256=file.sha256,
                difference=difference(baseline_id, baseline, result.outcome),
            )
        )
    return RunFinal.model_validate(
        {
            "experimentId": run.experiment_id,
            "runId": run.run_id,
            "status": status,
            "reasonCode": reason_code,
            "reason": reason,
            "startedAt": started_at,
            "finishedAt": finished_at,
            "cancelRequestedAt": cancel_requested_at,
            "evaluations": evaluations,
            "workUnits": sum(result.work_units for result in results.values()),
            "counts": counts,
            "baselineCaseId": baseline_id,
            "cases": table,
        }
    )


class RunExecution:
    """ONE run, from its registration to its final record.

    The request side (``request_cancel``, ``request_stop``, the readers) and
    the worker (``execute``) meet in ``_lock``: every change of the run's
    state, every progress record and the final record are made under it, so
    "cancelled" and "finished" are one order and not two opinions."""

    def __init__(
        self,
        run: RunRecord,
        store: RunStore,
        *,
        owner: str,
        clock: Clock = utc_now,
        checkpoint: Checkpoint | None = None,
    ) -> None:
        #: everything the run is: its cases (the copy of the definition it
        #: was registered with), what it was registered on, and its budget
        self.run = run
        self._store = store
        self._owner = owner
        self._clock = clock
        self._checkpoint = checkpoint or (lambda _name, _ordinal: None)
        self._lock = threading.Lock()
        self._status: str = "QUEUED"
        self._started_at: str | None = None
        self._cancel_requested_at: str | None = None
        self._stop = False
        self._current: int | None = None
        #: the stage of the design case in hand (never stored: a reader is
        #: told it by the process that holds the run, or not at all)
        self._stage: Stage | None = None
        self._evaluations = 0
        #: what the cases of this run have computed, in the unit of its budget
        self._work_units = 0
        self._published: dict[str, tuple[AnyCaseResult, PublishedFile]] = {}
        self._final: RunFinal | None = None
        #: the final record exists in memory and could not be published
        self._unpublished: ExperimentError | Exception | None = None

    # -- read (any thread) ---------------------------------------------------- #

    @property
    def final(self) -> RunFinal | None:
        with self._lock:
            return self._final

    @property
    def final_is_published(self) -> bool:
        with self._lock:
            return self._final is not None and self._unpublished is None

    def progress(self) -> RunProgress:
        with self._lock:
            return self._progress_locked()

    def state(
        self,
    ) -> tuple[RunProgress | None, RunFinal | None, dict[str, AnyCaseResult], bool]:
        """Where the run is, in ONE look: its progress while it has not
        ended OR its final record once it has — never both and never
        neither — the results published so far, and whether the final
        record is on disk. Two looks (``final``, then ``progress``) could
        fall on both sides of the end and report a finished run as waiting."""
        with self._lock:
            published = {case_id: result for case_id, (result, _f) in self._published.items()}
            if self._final is not None:
                return None, self._final, published, self._unpublished is None
            return self._progress_locked(), None, published, False

    def published(self) -> dict[str, AnyCaseResult]:
        with self._lock:
            return {case_id: result for case_id, (result, _file) in self._published.items()}

    def current(self) -> tuple[int | None, Stage | None]:
        """The case in hand and, for a design case, the stage it is at — as
        this process knows it NOW. ``(None, None)`` between cases and after
        the end."""
        with self._lock:
            if self._final is not None:
                return None, None
            return self._current, self._stage

    def _progress_locked(self) -> RunProgress:
        return RunProgress(
            status="RUNNING" if self._status == "RUNNING" else "QUEUED",
            started_at=self._started_at,
            cancel_requested_at=self._cancel_requested_at,
            completed=len(self._published),
            current_ordinal=self._current,
            updated_at=timestamp(self._clock),
            owner=self._owner,
        )

    # -- the request side ----------------------------------------------------- #

    def request_cancel(self) -> RunFinal | None:
        """Ask the run to stop. Returns the final record when the run is (now)
        over, ``None`` while it is still to notice. Safe to repeat: a second
        request changes nothing, and a run that has ended stays as it ended."""
        with self._lock:
            if self._final is not None:
                return self._final
            if self._cancel_requested_at is None:
                self._cancel_requested_at = timestamp(self._clock)
            if self._status == "QUEUED":
                # not started: over on the spot, without one evaluation
                return self._finish_locked(None, None)
            # the request IS accepted (the worker reads the flag, not the
            # record): a progress record that cannot be written now does not
            # turn an accepted cancellation into an error
            with contextlib.suppress(Exception):
                self._store.write_progress(
                    self.run.experiment_id, self.run.run_id, self._progress_locked()
                )
            return None

    def request_stop(self) -> RunFinal | None:
        """The server is going down: a run that has not started ends now, a
        running one before its next case — FAILED, with what it published."""
        with self._lock:
            if self._final is not None:
                return self._final
            self._stop = True
            if self._status == "QUEUED":
                return self._finish_locked("SERVER_STOPPED", None)
            return None

    def settle(self, on_disk: RunFinal | None) -> bool:
        """A final record that could not be published: ``on_disk`` is what
        the store holds for this run NOW. A record that is there is THE final
        record (a publication can fail after the record was installed) and is
        adopted; otherwise the record of this process is offered again.
        Returns whether the final record is on disk. Changes nothing for a
        run that has not ended or whose final record is published."""
        with self._lock:
            if self._final is None:
                return False
            if self._unpublished is None:
                return True
            if on_disk is not None:
                self._final = on_disk
                self._status = on_disk.status
                self._unpublished = None
                return True
            try:
                self._store.publish_final(self._final)
            except Exception as err:
                self._unpublished = err
                return False
            self._unpublished = None
            return True

    # -- the worker ----------------------------------------------------------- #

    def execute(self, restore: Callable[[], EvaluationSnapshot | CandidateWorkshop]) -> RunFinal:
        """Run every case (worker thread). ``restore`` hands over what the
        cases are computed FROM — the snapshot of the kept inputs of a
        what-if, the workshop over the kept design inputs of a design run —
        or raises: then the run is FAILED and nothing is
        evaluated on anything else. Whatever happens in here, the run ENDS: an
        error of the runner itself is FAILED / INTERNAL_ERROR with what was
        published, not a run that stays RUNNING."""
        try:
            return self._execute(restore)
        except Exception as err:
            return self._finish(
                "INTERNAL_ERROR", f"{REASONS['INTERNAL_ERROR']} ({type(err).__name__})"
            )

    def _execute(self, restore: Callable[[], EvaluationSnapshot | CandidateWorkshop]) -> RunFinal:
        with self._lock:
            if self._final is not None:  # cancelled or stopped while queued
                return self._final
            self._status = "RUNNING"
            self._started_at = timestamp(self._clock)
            try:
                self._store.write_progress(
                    self.run.experiment_id, self.run.run_id, self._progress_locked()
                )
            except Exception:
                return self._finish_locked("STORAGE_FAILED", None)
        self._checkpoint("run_started", None)
        try:
            snapshot = restore()
        except ExperimentError as err:
            return self._finish("INPUTS_DAMAGED", err.message)
        except Exception as err:
            return self._finish(
                "INPUTS_DAMAGED", f"{REASONS['INPUTS_DAMAGED']} ({type(err).__name__})"
            )
        interruption: ReasonCode | None = None
        interruption_reason: str | None = None
        for case in self.run.definition.cases:
            with self._lock:
                if self._cancel_requested_at is not None or self._stop:
                    break
                self._current = case.ordinal
                try:
                    self._store.write_progress(
                        self.run.experiment_id, self.run.run_id, self._progress_locked()
                    )
                except Exception:
                    interruption = "STORAGE_FAILED"
                    break
            self._checkpoint("before_case", case.ordinal)
            try:
                result = self._case(snapshot, case)
            except ExperimentInputsDamagedError as err:
                # the kept inputs are every case's: none of them is computed
                # on something else, and the run does not go on
                interruption, interruption_reason = "INPUTS_DAMAGED", err.message
                with self._lock:
                    self._current = None
                    self._stage = None
                break
            if result is None:
                # a design case that was stopped between two of its stages:
                # nothing of it counts — it is NOT_RUN like the cases after it
                with self._lock:
                    self._current = None
                break
            try:
                file = self._store.publish_case(result)
            except Exception:
                interruption = "STORAGE_FAILED"
                break
            with self._lock:
                self._published[case.case_id] = (result, file)
                self._current = None
                try:
                    self._store.write_progress(
                        self.run.experiment_id, self.run.run_id, self._progress_locked()
                    )
                except Exception:
                    interruption = "STORAGE_FAILED"
                    break
            self._checkpoint("case_published", case.ordinal)
        if interruption is None and self._stop_left_a_case():
            interruption = "SERVER_STOPPED"
        return self._finish(interruption, interruption_reason)

    def _stop_left_a_case(self) -> bool:
        with self._lock:
            return self._stop and len(self._published) < len(self.run.definition.cases)

    def _case(
        self,
        source: EvaluationSnapshot | CandidateWorkshop,
        case: CaseDefinition | CandidateCaseDefinition,
    ) -> AnyCaseResult | None:
        """One case of the kind the run is of. ``None``: a design case that
        was stopped between two stages (nothing is published for it)."""
        if isinstance(case, CandidateCaseDefinition):
            assert not isinstance(source, EvaluationSnapshot)
            return self._design(source, case)
        assert isinstance(source, EvaluationSnapshot)
        return self._evaluate(source, case)

    def _stop_asked(self) -> bool:
        with self._lock:
            return self._cancel_requested_at is not None or self._stop

    def _at_stage(self, stage: Stage) -> None:
        with self._lock:
            self._stage = stage

    def _design(
        self, workshop: CandidateWorkshop, case: CandidateCaseDefinition
    ) -> CandidateCaseResult | None:
        """One candidate designed again and evaluated. The workshop answers
        for every stage; an exception out of it is a defect of the workshop
        and is recorded as that — the next candidate is still designed. The
        cancellation point of a design case is BETWEEN its stages: a
        candidate that was stopped there has no result."""
        definition = self.run.definition
        assert isinstance(definition, DesignDefinition)
        started_at = timestamp(self._clock)
        t0 = time.perf_counter()
        limits = self.run.budget
        with self._lock:
            left = max(limits.per_run - self._work_units, 0)
        budget = EvaluationBudget(limit=min(limits.per_case, left))
        try:
            evaluation = workshop.design(
                self.run.run_id,
                case,
                budget=budget,
                stop=self._stop_asked,
                stage=self._at_stage,
            )
        except ExperimentInputsDamagedError:
            with self._lock:
                self._stage = None
            raise
        except Exception as err:
            evaluation = CandidateEvaluation(
                outcome=None,
                error=CandidateError(code=type(err).__name__, stage="WORKSPACE"),
                stages=(),
                provenance=CandidateProvenance(
                    design_inputs_id=definition.design_inputs_id,
                    catalogue_sha256=definition.catalogue.sha256,
                    procedure=definition.procedure,
                    evaluation_content_id=None,
                    timeline_built_in_design=False,
                    artifacts=[],
                    work_bytes=None,
                    work_root_removed=True,
                ),
            )
        error = evaluation.error
        if error is not None and error.stage == "BUDGET":
            # decided before the ledger was allocated, as for a what-if case
            budget.charged = 0
            if error.scope is None and error.needed is not None:
                error = error.model_copy(
                    update={"scope": "CASE" if error.needed > limits.per_case else "RUN"}
                )
        evaluated = any(s.stage == "EVALUATE" for s in evaluation.stages)
        with self._lock:
            self._stage = None
            if evaluated or (error is not None and error.stage == "BUDGET"):
                self._evaluations += 1
            self._work_units += budget.charged
        if evaluation.stopped:
            return None
        return CandidateCaseResult(
            kind=DESIGN_KIND,
            experiment_id=self.run.experiment_id,
            run_id=self.run.run_id,
            case_id=case.case_id,
            ordinal=case.ordinal,
            label=case.label,
            candidate_id=case.candidate_id,
            baseline=case.baseline,
            execution="COMPLETED" if evaluation.outcome is not None else "ERROR",
            outcome=evaluation.outcome,
            error=error,
            work_units=budget.charged,
            stages=list(evaluation.stages),
            provenance=evaluation.provenance,
            started_at=started_at,
            finished_at=timestamp(self._clock),
            seconds=round(time.perf_counter() - t0, 6),
        )

    def _evaluate(self, snapshot: EvaluationSnapshot, case: CaseDefinition) -> CaseResult:
        started_at = timestamp(self._clock)
        t0 = time.perf_counter()
        outcome: WhatIfOutcome | None = None
        error: CaseError | None = None
        limits = self.run.budget
        with self._lock:
            left = max(limits.per_run - self._work_units, 0)
        budget = EvaluationBudget(limit=min(limits.per_case, left))
        try:
            outcome = evaluate_case(
                snapshot, WhatIfFactors.model_validate(case.factors), budget=budget
            )
        except EvaluationBudgetExceededError as err:
            # decided before the ledger was allocated: nothing of that size
            # was computed, the case has no outcome, and the next case is run
            budget.charged = 0
            error = CaseError(
                code=BUDGET_EXCEEDED,
                stage="BUDGET",
                needed=err.needed,
                limit=err.limit,
                scope="CASE" if err.needed > limits.per_case else "RUN",
            )
        except Exception as err:
            # the RUN failed to obtain an answer: a code and a stage — no
            # outcome is made up, and the next case is still run
            error = CaseError(code=type(err).__name__, stage="EVALUATION")
        finally:
            with self._lock:
                self._evaluations += 1
                self._work_units += budget.charged
        return CaseResult(
            experiment_id=self.run.experiment_id,
            run_id=self.run.run_id,
            case_id=case.case_id,
            ordinal=case.ordinal,
            label=case.label,
            factors=dict(case.factors),
            baseline=case.baseline,
            execution="COMPLETED" if outcome is not None else "ERROR",
            outcome=outcome,
            error=error,
            work_units=budget.charged,
            started_at=started_at,
            finished_at=timestamp(self._clock),
            seconds=round(time.perf_counter() - t0, 6),
        )

    def _finish(self, interruption: ReasonCode | None, reason: str | None) -> RunFinal:
        with self._lock:
            if self._final is not None:
                return self._final
            return self._finish_locked(interruption, reason)

    def _finish_locked(self, interruption: ReasonCode | None, reason: str | None) -> RunFinal:
        final = build_final(
            self.run,
            self._published,
            started_at=self._started_at,
            finished_at=timestamp(self._clock),
            cancel_requested_at=self._cancel_requested_at,
            interruption=interruption,
            interruption_reason=reason,
            evaluations=self._evaluations,
        )
        self._checkpoint("before_final", None)
        try:
            self._store.publish_final(final)
        except Exception as err:
            # the run IS over for this process (it never continues), and it
            # did not end as its cases say: a run has ended when its final
            # record is published, and this one is not. FAILED / STORAGE_FAILED
            # — what every other record that cannot be published means — with
            # the published cases; the service offers THIS record again
            # (``settle``), and a process that ends first leaves the run to be
            # ended as interrupted. Either way it is never a success here and
            # a failure after a restart.
            self._unpublished = err
            final = build_final(
                self.run,
                self._published,
                started_at=self._started_at,
                finished_at=final.finished_at,
                cancel_requested_at=self._cancel_requested_at,
                interruption="STORAGE_FAILED",
                interruption_reason=(
                    f"{REASONS['STORAGE_FAILED']}: the final record "
                    f"(the run had ended {final.status})"
                ),
                evaluations=self._evaluations,
            )
        self._final = final
        self._status = final.status
        self._checkpoint("final_published", None)
        return final

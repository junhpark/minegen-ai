"""What a request for a run answers, from the records that are kept (Phase
24). Pure: the caller read the records; nothing is read or computed anew —
no evaluation runs because a run is looked at.

A stored result that could not be read as what was published is a DAMAGED
case: it shows no number, and when it is the baseline no difference against
it is shown either."""

from __future__ import annotations

from collections.abc import Mapping

from minegen.experiments.records import (
    CaseResult,
    CaseView,
    Counts,
    ExperimentRecord,
    RunFinal,
    RunProgress,
    RunRecord,
    RunSummary,
    RunView,
)
from minegen.experiments.runner import counts_of, difference

__all__ = ["run_summary", "run_view"]

#: a case whose stored result is unreadable: what is wrong with it
Damaged = str


def _counts(
    experiment: ExperimentRecord, final: RunFinal | None, results: Mapping[str, CaseResult]
) -> Counts:
    if final is not None:
        return final.counts
    return counts_of(len(experiment.definition.cases), results)


def run_summary(
    experiment: ExperimentRecord,
    run: RunRecord,
    progress: RunProgress | None,
    final: RunFinal | None,
    results: Mapping[str, CaseResult],
) -> RunSummary:
    return RunSummary(
        run_id=run.run_id,
        status=final.status if final is not None else (progress.status if progress else "QUEUED"),
        reason_code=None if final is None else final.reason_code,
        created_at=run.created_at,
        started_at=final.started_at if final is not None else (progress and progress.started_at),
        finished_at=None if final is None else final.finished_at,
        parent_run_id=run.parent_run_id,
        counts=_counts(experiment, final, results),
    )


def run_view(
    experiment: ExperimentRecord,
    run: RunRecord,
    progress: RunProgress | None,
    final: RunFinal | None,
    results: Mapping[str, CaseResult],
    damaged: Mapping[str, Damaged],
    warnings: list[str],
) -> RunView:
    """``results``: the stored result of each case that has one and reads as
    published; ``damaged``: the cases whose stored result does not."""
    baseline_id = experiment.definition.baseline_case_id
    recorded = {case.case_id: case for case in final.cases} if final is not None else {}
    baseline_damaged = baseline_id in damaged
    baseline = results[baseline_id].outcome if baseline_id in results else None
    notes = list(warnings)
    if damaged:
        notes.append(
            f"{len(damaged)} stored case result(s) could not be read as published; "
            "no number of them is shown"
        )
    if baseline_damaged:
        notes.append("the stored result of the baseline is damaged; no difference is shown")
    cases: list[CaseView] = []
    for case in experiment.definition.cases:
        result = results.get(case.case_id)
        problem = damaged.get(case.case_id)
        entry = recorded.get(case.case_id)
        if problem is not None:
            execution = "DAMAGED"
        elif result is not None:
            execution = result.execution
        elif final is not None:
            execution = "NOT_RUN"
        else:
            execution = "PENDING"
        shown = None
        if result is not None and not baseline_damaged:
            # a finished run shows the differences it recorded; a run that is
            # still going shows them from what is published so far
            shown = (
                entry.difference
                if entry is not None
                else difference(baseline_id, baseline, result.outcome)
            )
        cases.append(
            CaseView.model_validate(
                {
                    "caseId": case.case_id,
                    "ordinal": case.ordinal,
                    "label": case.label,
                    "factors": dict(case.factors),
                    "baseline": case.baseline,
                    "execution": execution,
                    "outcome": None if result is None else result.outcome,
                    "error": None if result is None else result.error,
                    "difference": shown,
                    "startedAt": None if result is None else result.started_at,
                    "finishedAt": None if result is None else result.finished_at,
                    "problem": problem,
                }
            )
        )
    cancel_at = (
        final.cancel_requested_at
        if final is not None
        else (progress.cancel_requested_at if progress is not None else None)
    )
    return RunView(
        experiment_id=run.experiment_id,
        run_id=run.run_id,
        status=final.status if final is not None else (progress.status if progress else "QUEUED"),
        reason_code=None if final is None else final.reason_code,
        reason=None if final is None else final.reason,
        created_at=run.created_at,
        started_at=final.started_at if final is not None else (progress and progress.started_at),
        finished_at=None if final is None else final.finished_at,
        cancel_requested=cancel_at is not None,
        cancel_requested_at=cancel_at,
        parent_run_id=run.parent_run_id,
        counts=_counts(experiment, final, results),
        evaluations=None if final is None else final.evaluations,
        baseline_case_id=baseline_id,
        contracts=run.contracts,
        cases=cases,
        warnings=notes,
    )

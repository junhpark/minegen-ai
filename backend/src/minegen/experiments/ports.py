"""What a run needs from outside (Phase 24): somewhere to keep its records
and, for a design experiment, somebody who designs a candidate again.
Interfaces only — the service layer implements them
(``services/experiment_store.py``, ``services/experiment_design.py``);
nothing here touches a file or knows a design operation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from minegen.analysis.evaluation import EvaluationBudget, WhatIfOutcome
from minegen.experiments.design import CandidateCaseDefinition, Stage
from minegen.experiments.records import (
    AnyCaseResult,
    CandidateError,
    CandidateProvenance,
    RunFinal,
    RunProgress,
    StageRecord,
)

__all__ = ["CandidateEvaluation", "CandidateWorkshop", "PublishedFile", "RunStore"]


@dataclass(frozen=True)
class PublishedFile:
    """A record as it was published: its name inside the run, and the size
    and SHA-256 of the bytes that were written."""

    file: str
    size: int
    sha256: str


class RunStore(Protocol):
    """Each call publishes ONE record atomically or raises; a record that is
    not completely there is never visible."""

    def publish_case(self, result: AnyCaseResult) -> PublishedFile:
        """The result of one case, once. Refuses a second result for the same
        case of the same run."""
        ...

    def write_progress(self, experiment_id: str, run_id: str, progress: RunProgress) -> None:
        """Where a run that has not ended is; replaces the previous one."""
        ...

    def publish_final(self, final: RunFinal) -> None:
        """How the run ended, once — the LAST record of a run."""
        ...


@dataclass(frozen=True)
class CandidateEvaluation:
    """What designing ONE candidate again came to: an outcome, or the stage
    it stopped at with a code — and how it got there. ``stopped``: the run
    asked for a stop between two stages; nothing of this candidate counts and
    no result of it is published."""

    outcome: WhatIfOutcome | None
    error: CandidateError | None
    stages: tuple[StageRecord, ...]
    provenance: CandidateProvenance
    stopped: bool = False


class CandidateWorkshop(Protocol):
    """Designs a candidate again from the kept inputs of ONE design
    experiment, in a private place of its own, and evaluates what it
    designed. It never touches the mine the inputs were captured from."""

    def design(
        self,
        run_id: str,
        case: CandidateCaseDefinition,
        *,
        budget: EvaluationBudget,
        stop: Callable[[], bool],
        stage: Callable[[Stage], None],
    ) -> CandidateEvaluation:
        """One candidate, start to end. ``stop`` is asked BETWEEN stages;
        ``stage`` is told each stage as it begins. A failure of a stage is an
        answer (``error``), not an exception."""
        ...

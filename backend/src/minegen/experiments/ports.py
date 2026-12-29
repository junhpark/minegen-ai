"""What a run needs from outside (Phase 24): somewhere to keep its records.
Interfaces only — the experiment store of the service layer implements them
(``services/experiment_store.py``); nothing here touches a file."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from minegen.experiments.records import CaseResult, RunFinal, RunProgress

__all__ = ["PublishedFile", "RunStore"]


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

    def publish_case(self, result: CaseResult) -> PublishedFile:
        """The result of one case, once. Refuses a second result for the same
        case of the same run."""
        ...

    def write_progress(self, experiment_id: str, run_id: str, progress: RunProgress) -> None:
        """Where a run that has not ended is; replaces the previous one."""
        ...

    def publish_final(self, final: RunFinal) -> None:
        """How the run ended, once — the LAST record of a run."""
        ...

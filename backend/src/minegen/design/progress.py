"""Progress reporting contract for long-running design algorithms (rule 60).

Algorithms call a plain ``ProgressCallback`` with ``ProgressEvent`` values.
They never import job, thread or WebSocket machinery. Progress reporting
must not influence results; the default callback is a no-op.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any


class ProgressStage(StrEnum):
    LEVEL_STARTED = "LEVEL_STARTED"
    CANDIDATE_STARTED = "CANDIDATE_STARTED"
    CANDIDATE_COMPLETED = "CANDIDATE_COMPLETED"
    LEVEL_COMPLETED = "LEVEL_COMPLETED"
    DECLINE_COMPLETED = "DECLINE_COMPLETED"
    SEGMENT_STARTED = "SEGMENT_STARTED"
    SEGMENT_COMPLETED = "SEGMENT_COMPLETED"
    SMOOTHING_COMPLETED = "SMOOTHING_COMPLETED"
    MESH_COMPLETED = "MESH_COMPLETED"
    #: a phase made of named steps (see ``ProgressEvent.step``)
    STEP_STARTED = "STEP_STARTED"
    STEP_ADVANCED = "STEP_ADVANCED"


@dataclass(frozen=True)
class ProgressEvent:
    stage: ProgressStage
    phase: str  # e.g. "DECLINE_SEARCH"
    level: int  # 1-based index of the current level
    total_levels: int
    candidate: int  # 1-based index of the current candidate (0 when not in a candidate)
    total_candidates: int
    progress: float  # 0..1
    expanded_states: int  # cumulative
    message: str = ""
    level_id: str = ""
    candidate_id: str = ""
    candidate_status: str = ""
    #: A phase made of NAMED STEPS (the excavation meshes — acceptance A1):
    #: which step the work is in, its position among the phase's steps, and
    #: how many of the step's units are DONE out of how many. ``step_total``
    #: 0 is a step that cannot be counted: a consumer shows the step and
    #: the time, never a fraction. ``level_id`` names the unit in work.
    #: ``progress`` is the fraction of THIS step (never of the whole job —
    #: nothing here predicts the time the later steps take).
    step: str = ""
    step_index: int = 0
    step_count: int = 0
    step_done: int = 0
    step_total: int = 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["stage"] = self.stage.value
        return d


ProgressCallback = Callable[[ProgressEvent], None]


def mesh_completed_event(phase: str, steps: tuple[str, ...]) -> ProgressEvent:
    """The last event of a stepped mesh job: its files are published. The
    stage is the ``MESH_COMPLETED`` a mesh job has always ended with; the
    step is the last one, with nothing left in work."""
    return ProgressEvent(
        stage=ProgressStage.MESH_COMPLETED,
        phase=phase,
        level=0,
        total_levels=0,
        candidate=0,
        total_candidates=0,
        progress=1.0,
        expanded_states=0,
        step=steps[-1],
        step_index=len(steps),
        step_count=len(steps),
    )


#: what a stepped builder reports: (step, units done, units in the step —
#: 0 when it cannot be counted, the unit in work or "")
StepCallback = Callable[[str, int, int, str], None]


def step_event(
    phase: str, steps: tuple[str, ...], step: str, done: int, total: int, label: str
) -> ProgressEvent:
    """The event of one step report: ``done`` units of the step are finished
    and ``label`` is the unit in work. The fraction is the step's own; a
    step whose last unit is still in work reports ``total − 1`` done, so
    nothing reads complete before it is."""
    counted = total > 0
    fraction = min(done, total) / total if counted else 0.0
    return ProgressEvent(
        stage=ProgressStage.STEP_ADVANCED if done else ProgressStage.STEP_STARTED,
        phase=phase,
        level=min(done + 1, total) if counted else 0,
        total_levels=total,
        candidate=0,
        total_candidates=0,
        progress=fraction,
        expanded_states=0,
        level_id=label,
        step=step,
        step_index=steps.index(step) + 1,
        step_count=len(steps),
        step_done=min(done, total) if counted else 0,
        step_total=total,
    )


def no_progress(_: ProgressEvent) -> None:
    return None

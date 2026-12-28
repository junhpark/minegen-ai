"""E2 (rule 234) — the verified baseline as queue input.

``project`` reads a timeline and a production artifact that the analysis has
ALREADY verified (``analysis/integrity`` — ids, dependencies, quantities, the
fill-cycle contract, the summary of the tasks) and restates them for the
queue. It copies ids, durations, dependencies and quantities; it derives
nothing new and never writes back.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from minegen.analysis.capacity.queue import QueueTask
from minegen.analysis.integrity import ProductionUnit
from minegen.core.enums import TaskType
from minegen.mining.models import CutFillPayload, ProductionPayload
from minegen.scheduling.models import TimelinePayload, TimelineTask

__all__ = ["CapacityProblem", "CycleRef", "project"]

#: task id → (start day, end day)
Windows = Mapping[str, tuple[float, float]]


@dataclass(frozen=True)
class CycleRef:
    """One PANEL_LIFT_V2 fill cycle as the timeline records it."""

    cycle_id: str
    cut_ids: tuple[str, ...]
    backfill_task_ids: tuple[str, ...]
    prep_task_id: str
    cure_task_id: str


@dataclass(frozen=True)
class CapacityProblem:
    tasks: tuple[QueueTask, ...]
    #: ordered BACKFILL task ids of every PANEL_LIFT_V2 cycle (one slot,
    #: continuously); empty for every other schedule
    blocks: tuple[tuple[str, ...], ...]
    #: STOPE / CUT / ROOM_EXTRACTION — what a production object is called
    unit_kind: str
    #: production unit id → {task type → task id}
    unit_tasks: Mapping[str, Mapping[str, str]]
    #: production unit id → planned tonnes
    tonnes: Mapping[str, float]
    #: production unit id → backfill volume (m³); empty when the method
    #: schedules no BACKFILL
    backfill_m3: Mapping[str, float]
    cycles: tuple[CycleRef, ...]
    fill_cycle_mode: str | None
    #: the baseline windows, as verified
    baseline: Windows
    #: production unit id → its persisted (state, day) transitions
    baseline_transitions: Mapping[str, tuple[tuple[str, float], ...]]
    #: PANEL_LIFT_V2 cycle id → its persisted release day
    baseline_release: Mapping[str, float]


def project(
    timeline: TimelinePayload,
    payload: ProductionPayload,
    units: Sequence[ProductionUnit],
    per_unit: Mapping[str, Mapping[TaskType, TimelineTask]],
) -> CapacityProblem:
    tasks = tuple(
        QueueTask(
            id=t.id,
            task_type=t.task_type.value,
            development=t.target_kind == "DEVELOPMENT",
            duration_days=t.duration_days,
            dependencies=tuple(t.dependencies),
            baseline_start=t.start_day,
            baseline_end=t.end_day,
        )
        for t in timeline.tasks
    )
    unit_tasks = {
        unit_id: {task_type.value: task.id for task_type, task in by_type.items()}
        for unit_id, by_type in per_unit.items()
    }
    has_backfill = {u for u, by_type in unit_tasks.items() if TaskType.BACKFILL.value in by_type}
    if isinstance(payload, CutFillPayload):
        volume = {b.source_cut_id: b.volume_m3 for b in payload.backfills}
    else:
        # the BACKFILL basis of a Longhole stope is its own geometric volume
        volume = {u.id: u.volume_m3 for u in units}
    block = timeline.production
    cycles: tuple[CycleRef, ...] = ()
    if block is not None and block.fill_cycles is not None:
        cycles = tuple(
            CycleRef(
                cycle_id=c.cycle_id,
                cut_ids=tuple(c.cut_ids),
                backfill_task_ids=tuple(
                    unit_tasks[cut][TaskType.BACKFILL.value] for cut in c.cut_ids
                ),
                prep_task_id=c.prep_task_id,
                cure_task_id=c.cure_task_id,
            )
            for c in block.fill_cycles
        )
    transitions: dict[str, tuple[tuple[str, float], ...]] = {}
    if block is None:
        for stope in timeline.stopes:
            transitions[stope.stope_id] = tuple((t.state.value, t.day) for t in stope.transitions)
    else:
        for unit in block.units:
            transitions[unit.unit_id] = tuple((t.state.value, t.day) for t in unit.transitions)
    return CapacityProblem(
        tasks=tasks,
        blocks=tuple(c.backfill_task_ids for c in cycles),
        unit_kind="STOPE" if block is None else str(block.target_kind),
        unit_tasks=unit_tasks,
        tonnes={u.id: u.tonnes for u in units},
        backfill_m3={u: volume[u] for u in sorted(has_backfill)},
        cycles=cycles,
        fill_cycle_mode=None if block is None else block.fill_cycle_mode,
        baseline={t.id: (t.start_day, t.end_day) for t in timeline.tasks},
        baseline_transitions=transitions,
        baseline_release=(
            {}
            if block is None or block.fill_cycles is None
            else {c.cycle_id: c.release_day for c in block.fill_cycles}
        ),
    )

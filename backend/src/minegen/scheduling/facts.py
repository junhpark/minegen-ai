"""Schedule facts (acceptance B1) — what a verified baseline timeline SAYS
about itself, read back from its own tasks.

A Cut & Fill schedule of tens of thousands of days was one number ("ends
day 32,833") and a first-production day. Nothing said when DEVELOPMENT ended,
when the last cut was stoped, mucked, filled and cured, how many fill cycles
there are, or which chain of tasks the end day is the sum of. This module
answers those questions from the persisted timeline (and, for Cut & Fill, the
production artifact the timeline was built from). PURE: no I/O, nothing is
generated, rescheduled or relaxed.

Milestones
    ``firstProductionDay``   start of the first STOPING task
    ``lastDevelopmentDay``   the last end over every DEVELOPMENT-target task
    ``last…Day``             the last end of the STOPING / MUCKING / BACKFILL /
                             CURE_BACKFILL tasks
    A milestone of a task type the schedule does not have is ``None`` — not
    applicable, never 0. Development and production overlap in time: the
    first production day is usually EARLIER than the last development day.

Critical path
    The schedule is an earliest-start baseline over a precedence-only graph
    (rule 82): every task starts when its last dependency ends. The chain
    that ends the schedule is therefore found by walking back from the task
    that ends last through the dependency that ends last. Ties — at the end
    and at every step — are resolved by the smallest task id, and COUNTED
    (``tiedChoices``): with a tie, another chain of the same length exists
    and the one reported is not "the" bottleneck. Every step accounts for the
    task's own duration and, separately, for the gap between its start and
    the end of the chosen predecessor (``gapDays``; zero in an earliest-start
    schedule, reported so that a schedule with slack still adds up). The
    task days and the gaps together are the whole duration (``reconciles``).
    Durations of tasks that run in PARALLEL are never added to one another.

Fill cycles (Cut & Fill)
    Counts (blocks, panels, lifts, cuts, fill cycles), the preparation and
    cure durations the tasks actually carry — each with how many tasks carry
    it, the cemented sill-mat cures apart — and panel concurrency: the
    declared ``maxConcurrentPanels`` beside the peak number of panels that
    are OCCUPIED (any production task of the panel running: preparation,
    stoping, mucking, backfill or cure) and the peak number being STOPED.
    Intervals are half-open ``[start, end)``: a task ending on the day
    another starts does not overlap it, and a panel with several tasks
    running is one panel.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Final, Literal

from pydantic import Field

from minegen.core.enums import TaskType
from minegen.core.models import ApiModel
from minegen.mining.models import CutFillPayload, ProductionPayload
from minegen.scheduling.models import TimelinePayload, TimelineTask

__all__ = [
    "OCCUPYING_TASK_TYPES",
    "CriticalPath",
    "DurationGroup",
    "FillCycleFacts",
    "PanelConcurrency",
    "ScheduleFacts",
    "ScheduleMilestones",
    "critical_path",
    "peak_concurrent",
    "schedule_facts",
]

#: the production task types during which a panel is OCCUPIED
OCCUPYING_TASK_TYPES: Final[tuple[TaskType, ...]] = (
    TaskType.STOPE_PREPARATION,
    TaskType.STOPING,
    TaskType.MUCKING,
    TaskType.BACKFILL,
    TaskType.CURE_BACKFILL,
)


class ScheduleMilestones(ApiModel):
    start_day: float
    #: start of the first STOPING task; ``None`` when nothing is stoped
    first_production_day: float | None
    #: the last end over every task whose target is a DEVELOPMENT
    last_development_day: float | None
    last_stoping_day: float | None
    last_mucking_day: float | None
    last_backfill_day: float | None
    last_cure_day: float | None
    end_day: float
    #: ``endDay − startDay`` — what the chain of :class:`CriticalPath` adds up to
    duration_days: float


class CriticalPath(ApiModel):
    """The chain of tasks whose durations (and gaps) add up to the end day."""

    #: the task that ends the schedule (smallest id among those ending last)
    target_task_id: str | None
    task_count: int
    #: days on the chain per task type — every task type of the SCHEDULE is a
    #: key, 0.0 for a type the chain does not pass through
    days_by_task_type: dict[str, float]
    task_days: float
    #: waiting between the end of the chosen predecessor and a task's start
    gap_days: float
    #: steps at which another candidate ended on the same day: above zero,
    #: the chain reported is one of several of the same length
    tied_choices: int
    #: ``taskDays + gapDays`` is the schedule's whole duration
    reconciles: bool


class DurationGroup(ApiModel):
    """Tasks of one type that last the same number of days."""

    days: float
    count: int
    #: a cemented sill-mat cure (``None`` where the distinction does not apply)
    cemented: bool | None = None


class PanelConcurrency(ApiModel):
    #: ``maxConcurrentPanels`` as the production artifact was generated under
    declared_limit: int
    peak_occupied_panels: int
    peak_occupied_day: float | None
    peak_stoping_panels: int
    peak_stoping_day: float | None
    #: Σ over panels of the time at least one of its production tasks runs
    occupied_panel_days: float
    #: Σ over panels of the time a cut of the panel is being stoped
    stoping_panel_days: float
    occupied_counts: list[str]
    stoping_counts: list[str]
    interval_rule: Literal["HALF_OPEN_START_INCLUSIVE"] = "HALF_OPEN_START_INCLUSIVE"


class FillCycleFacts(ApiModel):
    #: absent ``fillCyclePlan`` is the retained per-cut cycle
    mode: Literal["PER_CUT_V1", "PANEL_LIFT_V2"]
    block_count: int
    panel_count: int
    lift_count: int
    cut_count: int
    #: the number of CURE_BACKFILL tasks: one per cut (PER_CUT_V1) or one per
    #: panel lift (PANEL_LIFT_V2)
    fill_cycle_count: int
    cemented_fill_cycle_count: int
    preparation: list[DurationGroup]
    cure: list[DurationGroup]
    #: PANEL_LIFT_V2 only: the declared inputs the cycles were accepted under
    preparation_days_per_cycle: float | None
    max_cycle_strike_m: float | None = Field(alias="maxCycleStrikeM")
    max_cycle_strike_length: float | None
    concurrency: PanelConcurrency


class ScheduleFacts(ApiModel):
    #: every task type of the schedule with its number of tasks
    task_counts: dict[str, int]
    milestones: ScheduleMilestones
    critical_path: CriticalPath
    #: Cut & Fill only
    fill_cycles: FillCycleFacts | None


def _last_end(tasks: Iterable[TimelineTask]) -> float | None:
    return max((t.end_day for t in tasks), default=None)


def _milestones(timeline: TimelinePayload) -> ScheduleMilestones:
    by_type: dict[TaskType, list[TimelineTask]] = {}
    for task in timeline.tasks:
        by_type.setdefault(task.task_type, []).append(task)
    stoping = by_type.get(TaskType.STOPING, [])
    return ScheduleMilestones(
        start_day=timeline.start_day,
        first_production_day=min((t.start_day for t in stoping), default=None),
        last_development_day=_last_end(t for t in timeline.tasks if t.target_kind == "DEVELOPMENT"),
        last_stoping_day=_last_end(stoping),
        last_mucking_day=_last_end(by_type.get(TaskType.MUCKING, [])),
        last_backfill_day=_last_end(by_type.get(TaskType.BACKFILL, [])),
        last_cure_day=_last_end(by_type.get(TaskType.CURE_BACKFILL, [])),
        end_day=timeline.end_day,
        duration_days=timeline.end_day - timeline.start_day,
    )


def critical_path(timeline: TimelinePayload) -> CriticalPath:
    """Walk back from the task that ends last through the dependency that
    ends last (ties: the smallest id). The timeline is a verified DAG
    (``scheduling.integrity``): every dependency names a task of it and no
    task is its own ancestor, so the walk ends at a task without
    dependencies."""
    tasks = {t.id: t for t in timeline.tasks}
    days = {t.task_type.value: 0.0 for t in timeline.tasks}
    days = {key: 0.0 for key in sorted(days)}
    if not tasks:
        return CriticalPath(
            target_task_id=None,
            task_count=0,
            days_by_task_type=days,
            task_days=0.0,
            gap_days=0.0,
            tied_choices=0,
            reconciles=timeline.end_day == timeline.start_day,
        )
    per_type: dict[str, list[float]] = {key: [] for key in days}
    gaps: list[float] = []
    ties = 0

    def latest(candidates: Iterable[TimelineTask]) -> tuple[TimelineTask, bool]:
        ordered = sorted(candidates, key=lambda t: (-t.end_day, t.id))
        return ordered[0], len(ordered) > 1 and ordered[1].end_day == ordered[0].end_day

    current, tied = latest(tasks.values())
    target = current.id
    ties += tied
    # the schedule ends where its last task ends; anything after it is a gap
    gaps.append(timeline.end_day - current.end_day)
    count = 0
    while True:
        per_type[current.task_type.value].append(current.end_day - current.start_day)
        count += 1
        if not current.dependencies:
            gaps.append(current.start_day - timeline.start_day)
            break
        previous, tied = latest(tasks[d] for d in current.dependencies)
        ties += tied
        gaps.append(current.start_day - previous.end_day)
        current = previous
    days = {key: math.fsum(values) for key, values in per_type.items()}
    task_days = math.fsum(v for values in per_type.values() for v in values)
    gap_days = math.fsum(gaps)
    duration = timeline.end_day - timeline.start_day
    return CriticalPath(
        target_task_id=target,
        task_count=count,
        days_by_task_type=days,
        task_days=task_days,
        gap_days=gap_days,
        tied_choices=ties,
        reconciles=math.isclose(task_days + gap_days, duration, rel_tol=1e-9, abs_tol=1e-6),
    )


def peak_concurrent(
    intervals: Mapping[str, Iterable[tuple[float, float]]],
) -> tuple[int, float | None, float]:
    """``(peak, first day of the peak, Σ busy time)`` over GROUPS of half-open
    intervals ``[start, end)``: a group counts once however many of its
    intervals overlap, an interval ending on the day another starts does not
    overlap it, and an empty interval (``end <= start``) is nothing."""
    events: list[tuple[float, int, str]] = []
    for group, spans in intervals.items():
        for start, end in spans:
            if end > start:
                events.append((start, 1, group))
                events.append((end, -1, group))
    # the same day: what ends is taken away before what starts is added
    events.sort(key=lambda e: (e[0], e[1], e[2]))
    running: dict[str, int] = {}
    busy_since: dict[str, float] = {}
    busy: list[float] = []
    peak, peak_day, open_groups = 0, None, 0
    for day, delta, group in events:
        before = running.get(group, 0)
        after = before + delta
        running[group] = after
        if before == 0 and after > 0:
            open_groups += 1
            busy_since[group] = day
            if open_groups > peak:
                peak, peak_day = open_groups, day
        elif before > 0 and after == 0:
            open_groups -= 1
            busy.append(day - busy_since.pop(group))
    return peak, peak_day, math.fsum(busy)


def _duration_groups(
    tasks: Iterable[TimelineTask], cemented: Mapping[str, bool] | None = None
) -> list[DurationGroup]:
    counts: dict[tuple[float, bool | None], int] = {}
    for task in tasks:
        flag = None if cemented is None else cemented[task.id]
        key = (task.end_day - task.start_day, flag)
        counts[key] = counts.get(key, 0) + 1
    # the schedule's own durations, not rounded: tasks of one assumption share
    # one stored duration; a cure is grouped with its cemented flag
    merged: dict[tuple[float, bool | None], int] = {}
    for (days, flag), count in counts.items():
        rounded = round(days, 9)
        merged[(rounded, flag)] = merged.get((rounded, flag), 0) + count
    return [
        DurationGroup(days=days, count=count, cemented=flag)
        for (days, flag), count in sorted(
            merged.items(), key=lambda item: (item[0][1] is True, item[0][0])
        )
    ]


def _fill_cycles(timeline: TimelinePayload, payload: CutFillPayload) -> FillCycleFacts:
    panel_of_cut = {cut.id: cut.panel_id for cut in payload.cuts}
    cemented_cut = {b.source_cut_id: b.cemented for b in payload.backfills}
    by_type: dict[TaskType, list[TimelineTask]] = {}
    for task in timeline.tasks:
        by_type.setdefault(task.task_type, []).append(task)
    cures = by_type.get(TaskType.CURE_BACKFILL, [])
    cycles = timeline.production.fill_cycles if timeline.production is not None else None
    if cycles:
        # PANEL_LIFT_V2: the cycle owns its cure task and says whether it is cemented
        cemented_cure = {c.cure_task_id: c.cemented for c in cycles}
    else:
        # PER_CUT_V1: the cure task of a cut follows that cut's own backfill
        cemented_cure = {t.id: cemented_cut[t.target_id] for t in cures}
    occupied: dict[str, list[tuple[float, float]]] = {}
    stoping: dict[str, list[tuple[float, float]]] = {}
    for task_type in OCCUPYING_TASK_TYPES:
        for task in by_type.get(task_type, []):
            panel = panel_of_cut[task.target_id]
            occupied.setdefault(panel, []).append((task.start_day, task.end_day))
            if task_type is TaskType.STOPING:
                stoping.setdefault(panel, []).append((task.start_day, task.end_day))
    peak_occupied, occupied_day, occupied_days = peak_concurrent(occupied)
    peak_stoping, stoping_day, stoping_days = peak_concurrent(stoping)
    plan = payload.fill_cycle_plan
    assert payload.sequencing is not None  # a SUCCESS Cut & Fill artifact carries it
    return FillCycleFacts(
        mode="PER_CUT_V1" if plan is None else "PANEL_LIFT_V2",
        block_count=len(payload.blocks),
        panel_count=len(payload.panels),
        lift_count=len(payload.lifts),
        cut_count=len(payload.cuts),
        fill_cycle_count=len(cures),
        cemented_fill_cycle_count=sum(1 for t in cures if cemented_cure[t.id]),
        preparation=_duration_groups(by_type.get(TaskType.STOPE_PREPARATION, [])),
        cure=_duration_groups(cures, cemented_cure),
        preparation_days_per_cycle=None if plan is None else plan.preparation_days_per_cycle,
        max_cycle_strike_m=None if plan is None else plan.max_cycle_strike_m,
        max_cycle_strike_length=None if plan is None else plan.max_cycle_strike_length,
        concurrency=PanelConcurrency(
            declared_limit=payload.sequencing.max_concurrent_panels,
            peak_occupied_panels=peak_occupied,
            peak_occupied_day=occupied_day,
            peak_stoping_panels=peak_stoping,
            peak_stoping_day=stoping_day,
            occupied_panel_days=occupied_days,
            stoping_panel_days=stoping_days,
            occupied_counts=[t.value for t in OCCUPYING_TASK_TYPES],
            stoping_counts=[TaskType.STOPING.value],
        ),
    )


def schedule_facts(
    timeline: TimelinePayload, production: ProductionPayload | None
) -> ScheduleFacts:
    """The facts of one SUCCESS timeline. ``production`` is the production
    artifact the timeline was built from (the Cut & Fill block needs its
    panels, cuts and backfills); ``None`` leaves that block out."""
    counts: dict[str, int] = {}
    for task in timeline.tasks:
        counts[task.task_type.value] = counts.get(task.task_type.value, 0) + 1
    fill = (
        _fill_cycles(timeline, production)
        if isinstance(production, CutFillPayload) and production.status == "SUCCESS"
        else None
    )
    return ScheduleFacts(
        task_counts={key: counts[key] for key in sorted(counts)},
        milestones=_milestones(timeline),
        critical_path=critical_path(timeline),
        fill_cycles=fill,
    )

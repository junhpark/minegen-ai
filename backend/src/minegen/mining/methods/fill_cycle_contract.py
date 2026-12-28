"""E1 (rule 232) — the ``PANEL_LIFT_V2`` schedule CONTRACT.

The Cut & Fill plan GENERATES the fill-cycle task graph procedurally
(``cut_fill.py``); this module states what that graph must be, DECLARATIVELY,
from the fill-cycle plan and the persisted production relations alone, and
checks a solved task list against it. It never reads the generator's task
list to learn what to expect and never counts on a total adding up:

    N cuts, G cycles  →  exactly 3·N + 2·G production tasks

    PREP      G   one per cycle, anchored on the cycle's FIRST cut
    STOPING   N   one per cut (first after the PREP, then after the previous
                  cut's MUCKING)
    MUCKING   N   one per cut, after its own STOPING
    BACKFILL  N   one per cut: the first after EVERY MUCKING of the cycle,
                  then serially — one fill operation, allocated cut by cut
    CURE      G   one per cycle, anchored on the LAST cut, after the last
                  BACKFILL; ``sillMatCureDays`` for a cemented cycle,
                  ``schedule.backfillCureDays`` otherwise

External precedence of a cycle's PREP: the panel's own production access
crosscut; the previous cycle's CURE in the same panel; with
``P = maxConcurrentPanels`` the last CURE of the panel ``P`` places earlier in
the start order (first cycle of a panel only); and the vertical gate of the
block order (SHALLOW_TO_DEEP: the top lift waits for the cemented sill-mat
cycle of the same panel index in the block above; DEEP_TO_SHALLOW: the bottom
lift waits for the last CURE of the same panel index in the block below).

The same contract is applied where a schedule is created (the timeline
builder), re-read (the artifact reader), analysed (``analysis/integrity``) and
exported (MineExchange): a dropped access dependency, an early fill, an early
cure, a plain cure on a cemented cycle, a PREP / CURE anchored on the wrong
cut, a link into another cycle, or one task removed and another duplicated so
that the count still adds up — each is a typed refusal at every one of them.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from minegen.core.enums import ObjectState, TaskType
from minegen.mining.methods.fill_cycles import (
    FILL_CYCLE_TAG,
    PANEL_LIFT_V2,
    FillCycle,
    FillCyclePlan,
    FillCyclePlanError,
    fill_cycle_plan_of,
)
from minegen.mining.methods.integrity import cut_fill_integrity
from minegen.scheduling.integrity import DAY_ABS_TOLERANCE, DAY_REL_TOLERANCE, same_day
from minegen.scheduling.models import TimelineTask

__all__ = [
    "DAY_ABS_TOLERANCE",
    "DAY_REL_TOLERANCE",
    "TASKS_PER_CUT",
    "TASKS_PER_CYCLE",
    "ExpectedTask",
    "TaskRow",
    "expected_panel_lift_tasks",
    "expected_production_task_count",
    "rows_of_models",
    "rows_of_raw",
    "verify_fill_cycle_timeline",
    "verify_panel_lift_tasks",
]

#: STOPING + MUCKING + BACKFILL — the tasks every cut owns under PANEL_LIFT_V2
TASKS_PER_CUT: Final = 3
#: PREP + CURE — the tasks every cycle owns
TASKS_PER_CYCLE: Final = 2
#: agreement of a solved day with its recomputed value (days) is the ONE day
#: tolerance of ``scheduling/integrity.py`` (``DAY_ABS_TOLERANCE`` 1e-9,
#: ``DAY_REL_TOLERANCE`` 1e-12, re-exported here). The solver assigns
#: ``start = max(dependency end)`` and ``end = start + duration`` exactly; the
#: tolerance only absorbs a JSON round trip of the last bit.
#: agreement of a task basis with its geometric / configured authority
BASIS_REL_TOLERANCE: Final = 1e-9

_PREP: Final = TaskType.STOPE_PREPARATION.value
_STOPING: Final = TaskType.STOPING.value
_MUCKING: Final = TaskType.MUCKING.value
_BACKFILL: Final = TaskType.BACKFILL.value
_CURE: Final = TaskType.CURE_BACKFILL.value


def expected_production_task_count(cut_count: int, cycle_count: int) -> int:
    return TASKS_PER_CUT * cut_count + TASKS_PER_CYCLE * cycle_count


@dataclass(frozen=True)
class TaskRow:
    """The fields of one solved task the contract reads (a ``TimelineTask``
    model or a raw ``timeline.json`` task — one form for both)."""

    id: str
    task_type: str
    target_kind: str
    target_id: str
    duration_days: float
    start_day: float
    end_day: float
    dependencies: tuple[str, ...]
    quantity: float
    quantity_unit: str
    rate: float
    rate_unit: str


def rows_of_models(tasks: Mapping[str, TimelineTask]) -> dict[str, TaskRow]:
    return {
        tid: TaskRow(
            id=t.id,
            task_type=t.task_type.value,
            target_kind=str(t.target_kind),
            target_id=t.target_id,
            duration_days=t.duration_days,
            start_day=t.start_day,
            end_day=t.end_day,
            dependencies=tuple(t.dependencies),
            quantity=t.basis.quantity,
            quantity_unit=t.basis.quantity_unit,
            rate=t.basis.rate,
            rate_unit=t.basis.rate_unit,
        )
        for tid, t in tasks.items()
    }


def rows_of_raw(tasks: Iterable[Mapping[str, Any]]) -> dict[str, TaskRow] | str:
    """Raw ``timeline.json`` tasks → rows, or the defect that prevents it (a
    duplicate id is never a silent dict overwrite)."""
    rows: dict[str, TaskRow] = {}
    try:
        for t in tasks:
            tid = str(t["id"])
            if tid in rows:
                return f"duplicate task id {tid}"
            basis = t["basis"]
            rows[tid] = TaskRow(
                id=tid,
                task_type=str(t["taskType"]),
                target_kind=str(t["targetKind"]),
                target_id=str(t["targetId"]),
                duration_days=float(t["durationDays"]),
                start_day=float(t["startDay"]),
                end_day=float(t["endDay"]),
                dependencies=tuple(str(d) for d in t["dependencies"]),
                quantity=float(basis["quantity"]),
                quantity_unit=str(basis["quantityUnit"]),
                rate=float(basis["rate"]),
                rate_unit=str(basis["rateUnit"]),
            )
    except (KeyError, TypeError, ValueError) as err:
        return f"a task cannot be read ({type(err).__name__}: {err})"
    return rows


@dataclass(frozen=True)
class ExpectedTask:
    id: str
    task_type: str
    #: the cut the task is attached to (a PREP: the cycle's first cut; a CURE:
    #: its last)
    target_id: str
    cycle_id: str
    dependencies: frozenset[str]
    quantity: float
    quantity_unit: str
    #: ``None`` = not fixed by the production artifact (a ``scenario.schedule``
    #: rate); the verifier then requires ONE rate per task type, and the
    #: configured one when the schedule is known
    rate: float | None
    rate_unit: str


def _stoping_id(cut_id: str) -> str:
    return f"TASK:STOPING:{cut_id}"


def _mucking_id(cut_id: str) -> str:
    return f"TASK:MUCKING:{cut_id}"


def _backfill_id(cut_id: str) -> str:
    return f"TASK:BACKFILL:{cut_id}"


def expected_panel_lift_tasks(
    production: Mapping[str, Any],
    plan: FillCyclePlan,
    development_task_by_edge: Mapping[str, str],
) -> dict[str, ExpectedTask] | str:
    """The production tasks a PANEL_LIFT_V2 schedule of this artifact must
    consist of — id, type, anchor cut, owning cycle, the exact dependency
    set and the basis quantity — or the reason none can be stated."""
    sequencing = production.get("sequencing")
    if not isinstance(sequencing, Mapping):
        return f"{FILL_CYCLE_TAG}: the production artifact carries no sequencing block"
    if str(sequencing["stopingDirection"]) != "OVERHAND":
        return (
            f"UNSUPPORTED_STOPING_DIRECTION: {sequencing['stopingDirection']} stoping has no "
            "fill-cycle schedule"
        )
    concurrent = int(sequencing["maxConcurrentPanels"])
    if concurrent < 1:
        return f"{FILL_CYCLE_TAG}: maxConcurrentPanels must be ≥ 1"
    shallow_first = str(sequencing["blockOrder"]) == "SHALLOW_TO_DEEP"
    sill_cure_days = float(sequencing["sillMatCureDays"])
    panel_order = [str(pid) for pid in sequencing["panelStartOrder"]]
    rank = {pid: i for i, pid in enumerate(panel_order)}
    cut_by_id = {str(c["id"]): c for c in production["cuts"]}
    volume_of = {str(b["sourceCutId"]): float(b["volumeM3"]) for b in production["backfills"]}
    block_by_id = {str(b["id"]): b for b in production["blocks"]}
    panel_at = {
        (str(p["blockId"]), int(p["panelIndex"])): str(p["id"]) for p in production["panels"]
    }
    above_of = {
        bid: other_id
        for bid, block in block_by_id.items()
        for other_id, other in block_by_id.items()
        if str(other["lowerLevelId"]) == str(block["upperLevelId"])
    }
    below_of = {above: below for below, above in above_of.items()}
    cycle_at: dict[tuple[str, int], FillCycle] = {}
    top_lift: dict[str, int] = {}
    for cycle in plan.cycles:
        cycle_at[(cycle.panel_id, cycle.lift_index_in_block)] = cycle
        top_lift[cycle.panel_id] = max(top_lift.get(cycle.panel_id, 0), cycle.lift_index_in_block)

    def gate_panel(block_id: str, panel_index: int) -> str | None:
        return panel_at.get((block_id, panel_index))

    expected: dict[str, ExpectedTask] = {}

    def add(task: ExpectedTask) -> str | None:
        if task.id in expected:
            return f"{FILL_CYCLE_TAG}: two expected tasks share the id {task.id}"
        expected[task.id] = task
        return None

    for cycle in plan.cycles:
        access = development_task_by_edge.get(cycle.access_development_id)
        if access is None:
            return (
                f"{FILL_CYCLE_TAG}: cycle {cycle.id} is mined from production access "
                f"{cycle.access_development_id}, which has no development task"
            )
        prep_deps = {access}
        lift = cycle.lift_index_in_block
        if lift > 0:
            prep_deps.add(cycle_at[(cycle.panel_id, lift - 1)].cure_task_id)
        elif rank[cycle.panel_id] >= concurrent:
            earlier = panel_order[rank[cycle.panel_id] - concurrent]
            prep_deps.add(cycle_at[(earlier, top_lift[earlier])].cure_task_id)
        if shallow_first and lift == top_lift[cycle.panel_id]:
            above = above_of.get(cycle.block_id)
            if above is not None and bool(block_by_id[above]["sillMatRequired"]):
                sill_panel = gate_panel(above, cycle.panel_index)
                if sill_panel is None:
                    return f"{FILL_CYCLE_TAG}: block {above} has no panel {cycle.panel_index}"
                prep_deps.add(cycle_at[(sill_panel, 0)].cure_task_id)
        if not shallow_first and lift == 0:
            below = below_of.get(cycle.block_id)
            if below is not None:
                below_panel = gate_panel(below, cycle.panel_index)
                if below_panel is None:
                    return f"{FILL_CYCLE_TAG}: block {below} has no panel {cycle.panel_index}"
                prep_deps.add(cycle_at[(below_panel, top_lift[below_panel])].cure_task_id)
        failure = add(
            ExpectedTask(
                id=cycle.prep_task_id,
                task_type=_PREP,
                target_id=cycle.cut_ids[0],
                cycle_id=cycle.id,
                dependencies=frozenset(prep_deps),
                quantity=plan.preparation_days_per_cycle,
                quantity_unit="day",
                rate=1.0,
                rate_unit="day/day",
            )
        )
        if failure is not None:
            return failure
        every_mucking = frozenset(_mucking_id(cid) for cid in cycle.cut_ids)
        for index, cid in enumerate(cycle.cut_ids):
            previous = cycle.cut_ids[index - 1] if index > 0 else None
            tonnes = float(cut_by_id[cid]["tonnes"])
            for task in (
                ExpectedTask(
                    id=_stoping_id(cid),
                    task_type=_STOPING,
                    target_id=cid,
                    cycle_id=cycle.id,
                    dependencies=frozenset(
                        {cycle.prep_task_id if previous is None else _mucking_id(previous)}
                    ),
                    quantity=tonnes,
                    quantity_unit="t",
                    rate=None,
                    rate_unit="t/day",
                ),
                ExpectedTask(
                    id=_mucking_id(cid),
                    task_type=_MUCKING,
                    target_id=cid,
                    cycle_id=cycle.id,
                    dependencies=frozenset({_stoping_id(cid)}),
                    quantity=tonnes,
                    quantity_unit="t",
                    rate=None,
                    rate_unit="t/day",
                ),
                ExpectedTask(
                    id=_backfill_id(cid),
                    task_type=_BACKFILL,
                    target_id=cid,
                    cycle_id=cycle.id,
                    dependencies=(
                        every_mucking if previous is None else frozenset({_backfill_id(previous)})
                    ),
                    quantity=volume_of[cid],
                    quantity_unit="m3",
                    rate=None,
                    rate_unit="m3/day",
                ),
            ):
                failure = add(task)
                if failure is not None:
                    return failure
        failure = add(
            ExpectedTask(
                id=cycle.cure_task_id,
                task_type=_CURE,
                target_id=cycle.cut_ids[-1],
                cycle_id=cycle.id,
                dependencies=frozenset({_backfill_id(cycle.cut_ids[-1])}),
                # a cemented sill-mat cycle cures for the artifact's own
                # sillMatCureDays; a plain cycle for schedule.backfillCureDays
                # (not an artifact value → checked against the schedule)
                quantity=sill_cure_days if cycle.cemented else math.nan,
                quantity_unit="day",
                rate=1.0,
                rate_unit="day/day",
            )
        )
        if failure is not None:
            return failure
    return expected


def _near(a: float, b: float, *, rel: float, abs_tol: float) -> bool:
    return (
        math.isfinite(a) and math.isfinite(b) and math.isclose(a, b, rel_tol=rel, abs_tol=abs_tol)
    )


def _same_day(a: float, b: float) -> bool:
    return same_day(a, b)


def _same_basis(a: float, b: float) -> bool:
    return _near(a, b, rel=BASIS_REL_TOLERANCE, abs_tol=0.0)


def verify_panel_lift_tasks(
    production: Mapping[str, Any],
    plan: FillCyclePlan,
    rows: Mapping[str, TaskRow],
    *,
    schedule: Any | None = None,
) -> str | None:
    """Check a SOLVED task list (development tasks included) against the
    PANEL_LIFT_V2 contract of ``production``. ``schedule`` is the scenario's
    ``ScheduleConfig`` when the caller has it: the stoping / mucking / fill
    rates and the plain cure must then be the configured ones; without it
    each task type must still use ONE positive rate and every plain cure the
    same duration. Returns the first violation, or ``None``."""
    tag = f"{FILL_CYCLE_TAG} schedule contract"
    development = {
        row.target_id: row.id for row in rows.values() if row.target_kind == "DEVELOPMENT"
    }
    try:
        expected = expected_panel_lift_tasks(production, plan, development)
    except (KeyError, TypeError, ValueError, IndexError) as err:
        return f"{tag}: the production artifact cannot be read ({type(err).__name__}: {err})"
    if isinstance(expected, str):
        return expected
    actual = {tid: row for tid, row in rows.items() if row.target_kind != "DEVELOPMENT"}
    cut_count = len(production["cuts"])
    want = expected_production_task_count(cut_count, len(plan.cycles))
    if len(expected) != want:  # pragma: no cover - the two derivations agree by construction
        return f"{tag}: {len(expected)} expected tasks for 3·{cut_count} + 2·{len(plan.cycles)}"
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    if missing or unexpected:
        return (
            f"{tag}: the production tasks are not the 3·{cut_count} + 2·{len(plan.cycles)} = "
            f"{want} tasks of the fill-cycle plan — {len(actual)} found, "
            f"missing {missing[:3]}{' …' if len(missing) > 3 else ''}, "
            f"unexpected {unexpected[:3]}{' …' if len(unexpected) > 3 else ''}"
        )
    configured: dict[str, float] = {}
    plain_cure: float | None = None
    if schedule is not None:
        configured = {
            _STOPING: float(schedule.stoping_tonnes_per_day),
            _MUCKING: float(schedule.mucking_tonnes_per_day),
            _BACKFILL: float(schedule.backfill_m3_per_day),
        }
        plain_cure = float(schedule.backfill_cure_days)
    common_rate: dict[str, float] = dict(configured)
    for tid in sorted(expected):
        want_task, row = expected[tid], actual[tid]
        if row.task_type != want_task.task_type:
            return f"{tag}: task {tid} is a {row.task_type}, expected {want_task.task_type}"
        if row.target_kind != "CUT":
            return f"{tag}: task {tid} targets a {row.target_kind}, expected CUT"
        if row.target_id != want_task.target_id:
            role = {
                _PREP: " (a cycle's PREP is anchored on its FIRST cut)",
                _CURE: " (a cycle's CURE is anchored on its LAST cut)",
            }.get(want_task.task_type, "")
            return (
                f"{tag}: task {tid} of cycle {want_task.cycle_id} is attached to "
                f"{row.target_id}, expected {want_task.target_id}{role}"
            )
        deps = set(row.dependencies)
        if len(deps) != len(row.dependencies):
            return f"{tag}: task {tid} lists a dependency twice"
        if deps != want_task.dependencies:
            lost = sorted(want_task.dependencies - deps)
            added = sorted(deps - want_task.dependencies)
            return (
                f"{tag}: task {tid} of cycle {want_task.cycle_id} has the wrong precedence — "
                f"missing {lost[:3]}{' …' if len(lost) > 3 else ''}, "
                f"unexpected {added[:3]}{' …' if len(added) > 3 else ''}"
            )
        if row.quantity_unit != want_task.quantity_unit or row.rate_unit != want_task.rate_unit:
            return (
                f"{tag}: task {tid} basis is in {row.quantity_unit} at {row.rate_unit}, "
                f"expected {want_task.quantity_unit} at {want_task.rate_unit}"
            )
        want_quantity = want_task.quantity
        if want_task.task_type == _CURE and math.isnan(want_quantity):
            # a plain cure: schedule.backfillCureDays, ONE value for every plain cycle
            if plain_cure is None:
                plain_cure = row.quantity
            want_quantity = plain_cure
        if not _same_basis(row.quantity, want_quantity):
            detail = (
                " (a cemented sill-mat cycle cures for sillMatCureDays)"
                if want_task.task_type == _CURE and not math.isnan(want_task.quantity)
                else ""
            )
            return (
                f"{tag}: task {tid} basis quantity {row.quantity!r} {row.quantity_unit} is not "
                f"{want_quantity!r}{detail}"
            )
        want_rate = want_task.rate
        if want_rate is None:
            want_rate = common_rate.setdefault(want_task.task_type, row.rate)
        if not (_same_basis(row.rate, want_rate) and row.rate > 0.0):
            return (
                f"{tag}: task {tid} basis rate {row.rate!r} {row.rate_unit} is not "
                f"{want_rate!r} (one rate per task type)"
            )
        if not (
            math.isfinite(row.duration_days)
            and row.duration_days > 0.0
            and _same_basis(row.duration_days, row.quantity / row.rate)
        ):
            return (
                f"{tag}: task {tid} lasts {row.duration_days!r} days, not quantity / rate = "
                f"{row.quantity / row.rate!r}"
            )
        ends: list[float] = []
        for dep in sorted(deps):
            dep_row = rows.get(dep)
            if dep_row is None:
                return f"{tag}: task {tid} depends on {dep}, which is not a task"
            ends.append(dep_row.end_day)
        earliest = max(ends, default=0.0)
        if not _same_day(row.start_day, earliest):
            return (
                f"{tag}: task {tid} starts on day {row.start_day!r}, not on day {earliest!r} — "
                "the latest end of its predecessors (earliest-start baseline)"
            )
        if not _same_day(row.end_day, row.start_day + row.duration_days):
            return (
                f"{tag}: task {tid} ends on day {row.end_day!r}, not on start + duration = "
                f"{row.start_day + row.duration_days!r}"
            )
    return None


_CUT_TRANSITIONS: Final = (
    (_stoping_id, "startDay", ObjectState.ACTIVE.value),
    (_stoping_id, "endDay", ObjectState.MINED.value),
    (_mucking_id, "endDay", ObjectState.VOID.value),
    (_backfill_id, "endDay", ObjectState.BACKFILLED.value),
)


def verify_fill_cycle_timeline(
    production: Mapping[str, Any],
    timeline: Mapping[str, Any],
    *,
    schedule: Any | None = None,
) -> str | None:
    """Cross-check a persisted (or in-memory) ``timeline.json`` document with
    the Cut & Fill production document it was scheduled from — both raw
    camelCase. ``None`` when both are PER_CUT_V1 (nothing to check here) or
    when the PANEL_LIFT_V2 contract holds: the artifact's own cycle plan
    (re-derived, READ ≠ TRUST), the task contract, every cut's state machine
    on its own task boundaries and the ``fillCycles`` block — membership,
    PREP / CURE ownership and ``releaseDay == CURE.endDay``. A fill-cycle
    input or result that exists on one side only is a refusal: a V2 result is
    never read as V1 and never dropped."""
    tag = f"{FILL_CYCLE_TAG} timeline"
    try:
        return _verify_timeline(production, timeline, schedule, tag)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as err:
        return f"{tag}: the documents cannot be read ({type(err).__name__}: {err})"


def _verify_timeline(
    production: Mapping[str, Any],
    timeline: Mapping[str, Any],
    schedule: Any | None,
    tag: str,
) -> str | None:
    plan_block = production.get("fillCyclePlan")
    block = timeline.get("production")
    block = block if isinstance(block, Mapping) else {}
    cycles_block = block.get("fillCycles")
    mode = block.get("fillCycleMode")
    metrics = timeline.get("metrics")
    declared_count = metrics.get("fillCycleCount") if isinstance(metrics, Mapping) else None
    timeline_has = cycles_block is not None or mode is not None or declared_count is not None
    if plan_block is None and not timeline_has:
        return None
    if plan_block is None:
        return (
            f"{tag}: the timeline carries fill cycles but the production artifact declares "
            "none (PER_CUT_V1) — the two were not generated together"
        )
    if cycles_block is None or mode != PANEL_LIFT_V2:
        return (
            f"{tag}: the production artifact declares {PANEL_LIFT_V2} fill cycles but the "
            "timeline carries no fill-cycle result — a PANEL_LIFT_V2 schedule is never read as "
            "PER_CUT_V1"
        )
    integrity = cut_fill_integrity(dict(production))
    if integrity is not None:
        return integrity
    try:
        plan = fill_cycle_plan_of(production)
    except FillCyclePlanError as err:
        return f"{FILL_CYCLE_TAG}: {err}"
    assert plan is not None
    rows = rows_of_raw(timeline["tasks"])
    if isinstance(rows, str):
        return f"{tag}: {rows}"
    failure = verify_panel_lift_tasks(production, plan, rows, schedule=schedule)
    if failure is not None:
        return failure
    # -- every cut's state machine sits on its OWN task boundaries ----------- #
    units = block.get("units")
    if not isinstance(units, Sequence):
        return f"{tag}: the production block carries no units"
    unit_by_id: dict[str, Mapping[str, Any]] = {}
    for unit in units:
        uid = str(unit["unitId"])
        if uid in unit_by_id:
            return f"{tag}: duplicate production unit {uid}"
        unit_by_id[uid] = unit
    cut_ids = [str(c["id"]) for c in production["cuts"]]
    if set(unit_by_id) != set(cut_ids):
        stray = sorted(set(unit_by_id) ^ set(cut_ids))[:3]
        return f"{tag}: the production units are not the cuts of the artifact ({stray})"
    for cid in cut_ids:
        unit = unit_by_id[cid]
        if str(unit.get("initialState")) != ObjectState.PLANNED.value:
            return f"{tag}: cut {cid} does not start PLANNED"
        transitions = list(unit["transitions"])
        if len(transitions) != len(_CUT_TRANSITIONS):
            return f"{tag}: cut {cid} has {len(transitions)} state transitions, expected 4"
        for found, (task_id_of, boundary, state) in zip(transitions, _CUT_TRANSITIONS, strict=True):
            row = rows[task_id_of(cid)]
            day = row.start_day if boundary == "startDay" else row.end_day
            if str(found["state"]) != state or not _same_day(float(found["day"]), day):
                return (
                    f"{tag}: cut {cid} enters {found['state']} on day {found['day']!r}, expected "
                    f"{state} on day {day!r} ({task_id_of(cid)} {boundary})"
                )
    # -- the fillCycles block IS the plan, with its release days ------------- #
    if not isinstance(cycles_block, Sequence) or len(cycles_block) != len(plan.cycles):
        size = len(cycles_block) if isinstance(cycles_block, Sequence) else "no"
        return f"{tag}: {size} fill cycles recorded, the plan has {len(plan.cycles)}"
    # the declared count is REQUIRED under PANEL_LIFT_V2 and is an integer:
    # declared == recorded cycles == the plan's cycles (PR #65 review B2 — a
    # missing count used to pass)
    if (
        isinstance(declared_count, bool)
        or not isinstance(declared_count, int)
        or declared_count != len(plan.cycles)
    ):
        return (
            f"{tag}: metrics.fillCycleCount {declared_count!r} is not the integer count of "
            f"the plan's {len(plan.cycles)} fill cycles (required under {PANEL_LIFT_V2})"
        )
    for found, cycle in zip(cycles_block, plan.cycles, strict=True):
        want: dict[str, Any] = {
            "cycleId": cycle.id,
            "blockId": cycle.block_id,
            "panelId": cycle.panel_id,
            "liftIndexInBlock": cycle.lift_index_in_block,
            "cemented": cycle.cemented,
            "cutIds": list(cycle.cut_ids),
            "prepTaskId": cycle.prep_task_id,
            "cureTaskId": cycle.cure_task_id,
        }
        for key, value in want.items():
            got = found.get(key)
            if type(got) is not type(value) or got != value:
                return (
                    f"{tag}: fill cycle {found.get('cycleId')!r} records {key} {got!r}, the "
                    f"plan's cycle {cycle.id} has {value!r}"
                )
        if set(found) != set(want) | {"releaseDay"}:
            return f"{tag}: fill cycle {cycle.id} carries unexpected keys {sorted(found)}"
        release = rows[cycle.cure_task_id].end_day
        got_release = found.get("releaseDay")
        if (
            isinstance(got_release, bool)
            or not isinstance(got_release, int | float)
            or not _same_day(float(got_release), release)
        ):
            return (
                f"{tag}: fill cycle {cycle.id} is released on day {got_release!r}, but its CURE "
                f"ends on day {release!r} (releaseDay == CURE.endDay)"
            )
    return None

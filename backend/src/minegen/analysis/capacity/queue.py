"""E2 (rule 234) — ``FIFO_NONPREEMPTIVE_V1``: the deterministic queue that
applies per-operation concurrency limits to a verified task list.

Pure calculation: no FastAPI, no file I/O, no orebody code. It never changes
a duration, a dependency or an identifier and never reads the baseline start
of a task to decide anything::

    readyDay = max(constrained end of every predecessor, default 0)
    queue    = (readyDay, taskId) ascending — taskId compared as the raw string
    slot     = the smallest (availableDay, slotIndex) of the task's group
               (every slot is available on day 0; slots are created only when
               used, so a limit far above the task count allocates nothing)
    startDay = max(readyDay, availableDay)
    endDay   = startDay + durationDays          half-open [startDay, endDay)

A task without an operation group starts on its ready day. A task enters the
queue only when EVERY predecessor has its constrained end, so the order is
never a one-off sort by baseline start. Tasks are never interrupted, split or
pre-empted, and no day is rounded before it is assigned.

A *block* is an ordered list of tasks that hold ONE slot continuously — the
BACKFILL tasks of one ``PANEL_LIFT_V2`` fill cycle: the block queues under its
first task, waits for the external predecessors of all its members, runs its
members back to back in the given order and returns the slot when the last
one ends (never at the end of the cure).
"""

from __future__ import annotations

import heapq
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

__all__ = [
    "FREE_PRODUCTION_TASK_TYPES",
    "GROUPS",
    "GROUP_OF_TASK_TYPE",
    "Assigned",
    "CapacityInputError",
    "QueueTask",
    "solve_fifo",
]

#: the four independent operation groups, in report order
GROUPS: Final = ("preparation", "stoping", "mucking", "backfill")
#: production task type → the ONE unit of the group it holds for its duration
GROUP_OF_TASK_TYPE: Final[Mapping[str, str]] = {
    "STOPE_PREPARATION": "preparation",
    "STOPING": "stoping",
    "MUCKING": "mucking",
    "BACKFILL": "backfill",
}
#: production task types that hold no unit (the cure is a wait)
FREE_PRODUCTION_TASK_TYPES: Final = frozenset({"CURE_BACKFILL"})


class CapacityInputError(ValueError):
    """The task list cannot be queued (a defect of the input, never of a
    limit): duplicate or unknown ids, a cycle, an unregistered production
    task type, a malformed block."""


@dataclass(frozen=True)
class QueueTask:
    """One task as the queue sees it. ``baseline_*`` are carried for the
    comparison only — the queue never reads them."""

    id: str
    task_type: str
    #: a development task: no unit, and its window must not move
    development: bool
    duration_days: float
    dependencies: tuple[str, ...]
    baseline_start: float
    baseline_end: float


@dataclass(frozen=True)
class Assigned:
    id: str
    ready_day: float
    start_day: float
    end_day: float
    #: the operation group and the slot it ran on (``None``: no unit)
    group: str | None
    slot: int | None
    #: the task that held the slot immediately before, and when it ended
    slot_predecessor: str | None
    slot_predecessor_end: float | None
    #: the original predecessor that ends last (ties: the smallest id)
    latest_dependency: str | None
    #: ``startDay − readyDay`` — the wait for a slot. A later member of a
    #: block has none: it follows its predecessor in the block
    direct_wait_days: float
    #: the first task of the block this task continues (``None``: not a
    #: later member of a block)
    continues: str | None = None


def solve_fifo(
    tasks: Sequence[QueueTask],
    limits: Mapping[str, int],
    blocks: Sequence[Sequence[str]] = (),
) -> dict[str, Assigned]:
    """The constrained window of every task. Independent of the order of
    ``tasks``, of each task's ``dependencies`` and of ``blocks``."""
    by_id: dict[str, QueueTask] = {}
    for task in tasks:
        if task.id in by_id:
            raise CapacityInputError(f"duplicate task {task.id}")
        by_id[task.id] = task
    for name in GROUPS:
        limit = limits.get(name)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise CapacityInputError(f"the {name} limit must be a positive integer, not {limit!r}")
    block_of: dict[str, tuple[str, ...]] = {}
    for block in blocks:
        members = tuple(block)
        if not members:
            raise CapacityInputError("an empty block")
        for member in members:
            if member not in by_id:
                raise CapacityInputError(f"block member {member} is not a task")
            if member in block_of:
                raise CapacityInputError(f"task {member} is in two blocks")
            block_of[member] = members
        kinds = {(by_id[m].task_type, by_id[m].development) for m in members}
        if len(kinds) != 1:
            raise CapacityInputError(f"block {members[0]} mixes task types")
    # a block is ONE queue item under its first member; its predecessors are
    # the predecessors of every member that are not members themselves
    item_of = {tid: block_of[tid][0] if tid in block_of else tid for tid in by_id}
    external: dict[str, set[str]] = {item: set() for item in set(item_of.values())}
    for tid, task in by_id.items():
        if len(set(task.dependencies)) != len(task.dependencies):
            raise CapacityInputError(f"task {tid} lists a dependency twice")
        item = item_of[tid]
        for dependency in task.dependencies:
            if dependency not in by_id:
                raise CapacityInputError(f"task {tid} depends on unknown task {dependency}")
            if item_of[dependency] != item:
                external[item].add(dependency)
    upstream = {item: {item_of[d] for d in deps} for item, deps in external.items()}
    pending = {item: len(items) for item, items in upstream.items()}
    downstream: dict[str, list[str]] = {item: [] for item in external}
    for item, items in upstream.items():
        for other in items:
            downstream[other].append(item)
    end: dict[str, float] = {}
    assigned: dict[str, Assigned] = {}
    queue: list[tuple[float, str]] = [(0.0, item) for item, n in pending.items() if n == 0]
    heapq.heapify(queue)
    free: dict[str, list[tuple[float, int]]] = {name: [] for name in GROUPS}
    created = dict.fromkeys(GROUPS, 0)
    last_on_slot: dict[tuple[str, int], tuple[str, float]] = {}
    solved = 0
    while queue:
        ready, item = heapq.heappop(queue)
        members = block_of.get(item, (item,))
        first = by_id[item]
        group = _group_of(first)
        # the original predecessor that ends last; ties by id
        latest: str | None = min(external[item], key=lambda d: (-end[d], d), default=None)
        slot: int | None = None
        previous: tuple[str, float] | None = None
        start = ready
        if group is not None:
            heap = free[group]
            if created[group] < limits[group] and not (heap and heap[0][0] <= 0.0):
                # an unused slot is available on day 0 — the smallest
                # (availableDay, slotIndex) there is
                available, slot = 0.0, created[group]
                created[group] += 1
            else:
                available, slot = heapq.heappop(heap)
            previous = last_on_slot.get((group, slot))
            start = max(ready, available)
        cursor = start
        for index, tid in enumerate(members):
            finish = cursor + by_id[tid].duration_days
            if index == 0:
                assigned[tid] = Assigned(
                    id=tid,
                    ready_day=ready,
                    start_day=cursor,
                    end_day=finish,
                    group=group,
                    slot=slot,
                    slot_predecessor=previous[0] if previous else None,
                    slot_predecessor_end=previous[1] if previous else None,
                    latest_dependency=latest,
                    direct_wait_days=start - ready,
                )
            else:
                assigned[tid] = Assigned(
                    id=tid,
                    ready_day=cursor,
                    start_day=cursor,
                    end_day=finish,
                    group=group,
                    slot=slot,
                    slot_predecessor=members[index - 1],
                    slot_predecessor_end=cursor,
                    latest_dependency=members[index - 1],
                    direct_wait_days=0.0,
                    continues=item,
                )
            end[tid] = finish
            cursor = finish
        if group is not None and slot is not None:
            heapq.heappush(free[group], (cursor, slot))
            last_on_slot[(group, slot)] = (members[-1], cursor)
        solved += 1
        for following in downstream[item]:
            pending[following] -= 1
            if pending[following] == 0:
                heapq.heappush(queue, (max(end[d] for d in external[following]), following))
    if solved != len(external):
        raise CapacityInputError("the task graph has a cycle")
    return assigned


def _group_of(task: QueueTask) -> str | None:
    if task.development:
        return None
    group = GROUP_OF_TASK_TYPE.get(task.task_type)
    if group is not None:
        return group
    if task.task_type in FREE_PRODUCTION_TASK_TYPES:
        return None
    raise CapacityInputError(
        f"production task {task.id} has the unregistered type {task.task_type}: it has no unit rule"
    )

"""E2 (rule 234) — the INDEPENDENT check of a queued result.

It reads the task list and the result only. It does not call the queue and
does not trust a flag the queue produced: every window is recomputed from the
original dependencies plus the recorded slot predecessor, and every operation
group is swept event by event for the limit and for overlaps on a slot.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from minegen.analysis.capacity.queue import (
    FREE_PRODUCTION_TASK_TYPES,
    GROUP_OF_TASK_TYPE,
    GROUPS,
    Assigned,
    QueueTask,
)
from minegen.scheduling.integrity import same_day

__all__ = ["baseline_problem", "verify_assignment"]

_MAX_REPORTED = 5


def baseline_problem(tasks: Sequence[QueueTask]) -> str | None:
    """Why ``tasks`` is NOT the precedence-only earliest-start baseline of
    its own dependencies (rule 82: ``startDay = max(dependency endDay)``,
    ``endDay = startDay + durationDays``); ``None`` when it is.

    A limit is applied to THAT schedule only: a task that waits for something
    the dependencies do not name would be moved earlier by the queue."""
    by_id: dict[str, QueueTask] = {}
    for task in tasks:
        if task.id in by_id:
            return f"duplicate task {task.id}"
        by_id[task.id] = task
    for task in sorted(tasks, key=lambda t: t.id):
        # a production task always takes time (the schedule builder refuses a
        # non-positive duration); a development task may be instantaneous
        positive = task.duration_days > 0.0 or (task.development and task.duration_days == 0.0)
        if not positive:
            return f"{task.id} has the duration {task.duration_days!r}"
        if not same_day(task.baseline_end, task.baseline_start + task.duration_days):
            return f"{task.id} ends on day {task.baseline_end!r}, not start + duration"
        if len(set(task.dependencies)) != len(task.dependencies):
            return f"{task.id} lists a dependency twice"
        ready = 0.0
        for dependency in task.dependencies:
            before = by_id.get(dependency)
            if before is None:
                return f"{task.id} depends on unknown task {dependency}"
            ready = max(ready, before.baseline_end)
        if not same_day(task.baseline_start, ready):
            return (
                f"{task.id} starts on day {task.baseline_start!r}; its predecessors end on "
                f"day {ready!r} (the baseline is not the earliest start of its dependencies)"
            )
    return None


def verify_assignment(
    tasks: Sequence[QueueTask],
    limits: Mapping[str, int],
    blocks: Sequence[Sequence[str]],
    assigned: Mapping[str, Assigned],
) -> list[str]:
    """Every way ``assigned`` is not a valid FIFO_NONPREEMPTIVE_V1 schedule of
    ``tasks`` under ``limits`` (empty: it is one)."""
    problems: list[str] = []

    def note(text: str) -> None:
        if len(problems) < _MAX_REPORTED:
            problems.append(text)

    by_id = {t.id: t for t in tasks}
    if set(assigned) != set(by_id):
        stray = sorted(set(assigned) ^ set(by_id))[:3]
        return [f"the result does not cover the task list exactly ({stray})"]
    member_of = {tid: tuple(block) for block in blocks for tid in block}
    per_slot: dict[tuple[str, int], list[Assigned]] = {}
    for tid, task in by_id.items():
        a = assigned[tid]
        expected_group = (
            None
            if task.development or task.task_type in FREE_PRODUCTION_TASK_TYPES
            else GROUP_OF_TASK_TYPE.get(task.task_type, "?")
        )
        if a.group != expected_group:
            note(f"{tid} ran on group {a.group!r}, expected {expected_group!r}")
            continue
        if not same_day(a.end_day, a.start_day + task.duration_days):
            note(f"{tid} ends on {a.end_day!r}, not start + duration")
        latest = max((assigned[d].end_day for d in task.dependencies), default=0.0)
        if a.start_day < latest and not same_day(a.start_day, latest):
            note(f"{tid} starts on {a.start_day!r} before a predecessor ends ({latest!r})")
        if a.start_day < task.baseline_start and not same_day(a.start_day, task.baseline_start):
            note(f"{tid} starts on {a.start_day!r}, earlier than its baseline start")
        if task.development and not (
            a.start_day == task.baseline_start and a.end_day == task.baseline_end
        ):
            note(f"development task {tid} moved from its baseline window")
        block = member_of.get(tid)
        first_of_block = block is None or block[0] == tid
        if a.group is None:
            if a.slot is not None or not same_day(a.start_day, latest):
                note(f"{tid} holds no unit but does not start when it is ready")
            continue
        if a.slot is None or not 0 <= a.slot < limits[a.group]:
            note(f"{tid} ran on slot {a.slot!r} of {a.group} (limit {limits[a.group]})")
            continue
        per_slot.setdefault((a.group, a.slot), []).append(a)
        # the window recomputed from the dependencies and the slot predecessor
        ready = latest
        if not first_of_block:
            assert block is not None
            before = assigned[block[block.index(tid) - 1]]
            if not same_day(a.start_day, before.end_day) or a.slot != before.slot:
                note(f"{tid} does not continue its block on the same slot")
            continue
        if block is not None:
            # the block waits for the predecessors of ALL its members
            outside = [
                assigned[d].end_day
                for member in block
                for d in by_id[member].dependencies
                if d not in block
            ]
            ready = max(outside, default=0.0)
        released = 0.0
        if a.slot_predecessor is not None:
            if a.slot_predecessor not in assigned:
                note(f"{tid} names an unknown slot predecessor {a.slot_predecessor}")
                continue
            released = assigned[a.slot_predecessor].end_day
        if not same_day(a.ready_day, ready):
            note(f"{tid} records readyDay {a.ready_day!r}, its predecessors give {ready!r}")
        if not same_day(a.start_day, max(ready, released)):
            note(
                f"{tid} starts on {a.start_day!r}; its predecessors and its slot give "
                f"{max(ready, released)!r}"
            )
        if not same_day(a.direct_wait_days, a.start_day - ready):
            note(f"{tid} records a direct wait of {a.direct_wait_days!r} days")
    # every slot is a chain without overlap whose links are the recorded
    # slot predecessors
    for (group, slot), items in per_slot.items():
        items.sort(key=lambda a: (a.start_day, a.end_day, a.id))
        previous: Assigned | None = None
        for a in items:
            if previous is not None:
                if a.start_day < previous.end_day and not same_day(a.start_day, previous.end_day):
                    note(f"{a.id} overlaps {previous.id} on slot {slot} of {group}")
                if a.slot_predecessor != previous.id:
                    note(f"{a.id} names {a.slot_predecessor!r}, slot {slot} holds {previous.id}")
            elif a.slot_predecessor is not None:
                note(f"{a.id} is first on slot {slot} of {group} but names a predecessor")
            previous = a
    # the limit, swept event by event on half-open windows (ends first)
    for group in GROUPS:
        events: list[tuple[float, int]] = []
        for a in assigned.values():
            if a.group == group and a.end_day > a.start_day:
                events += [(a.start_day, 1), (a.end_day, -1)]
        events.sort()
        running = 0
        for _day, change in events:
            running += change
            if running > limits[group]:
                note(f"{group}: {running} tasks at once exceed the limit {limits[group]}")
                break
    return problems

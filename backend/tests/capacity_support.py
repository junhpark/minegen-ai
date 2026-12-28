"""E2 (rule 234) — helpers shared by the capacity tests.

``simulate`` is a SECOND implementation of ``FIFO_NONPREEMPTIVE_V1``: a
time-event simulation that advances a clock from one end event to the next.
It shares no code and no data structure with ``analysis/capacity/queue.py``
(which processes one global ``(readyDay, taskId)`` heap and never advances a
clock), so agreement between the two is evidence about the rule, not about
one implementation called twice.
"""

from __future__ import annotations

import dataclasses
import heapq
import json
import random
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from minegen.analysis.builder import AnalysisInputs
from minegen.analysis.capacity.builder import build_capacity, build_capacity_baseline
from minegen.analysis.capacity.models import CapacityRequest
from minegen.analysis.capacity.queue import GROUP_OF_TASK_TYPE, QueueTask
from tests import analysis_support as fx

GROUPS = ("preparation", "stoping", "mucking", "backfill")
TYPE_OF_GROUP = {group: task_type for task_type, group in GROUP_OF_TASK_TYPE.items()}


def earliest_start(
    durations: Mapping[str, float], dependencies: Mapping[str, Sequence[str]]
) -> dict[str, tuple[float, float]]:
    """The precedence-only schedule (rule 82), by plain recursion."""
    windows: dict[str, tuple[float, float]] = {}

    def window(task_id: str) -> tuple[float, float]:
        if task_id not in windows:
            start = max((window(d)[1] for d in dependencies[task_id]), default=0.0)
            windows[task_id] = (start, start + durations[task_id])
        return windows[task_id]

    for task_id in durations:
        window(task_id)
    return windows


def tasks_of(
    rows: Iterable[tuple[str, str, float, Sequence[str]]],
) -> list[QueueTask]:
    """``(id, task type or "DEV", duration, dependencies)`` rows → queue
    tasks whose baseline is the earliest start of the rows themselves."""
    listed = list(rows)
    windows = earliest_start(
        {tid: duration for tid, _type, duration, _deps in listed},
        {tid: tuple(deps) for tid, _type, _duration, deps in listed},
    )
    return [
        QueueTask(
            id=tid,
            task_type="DEVELOP_LEVEL" if task_type == "DEV" else task_type,
            development=task_type == "DEV",
            duration_days=duration,
            dependencies=tuple(deps),
            baseline_start=windows[tid][0],
            baseline_end=windows[tid][1],
        )
        for tid, task_type, duration, deps in listed
    ]


def simulate(
    tasks: Sequence[QueueTask],
    limits: Mapping[str, int],
    blocks: Sequence[Sequence[str]] = (),
) -> dict[str, tuple[float, float, int | None]]:
    """Task id → ``(startDay, endDay, slot)`` by a time-event simulation.

    A clock moves from one end event to the next. At one instant every end
    is processed first (its unit is returned and the tasks it was the last
    predecessor of become ready), then each group hands its free units to
    its waiting items in ``(readyDay, id)`` order, each taking the unit with
    the smallest ``(day it became free, index)``. A task that holds a unit
    must take time; a development task may be instantaneous."""
    by_id = {t.id: t for t in tasks}
    assert all(t.duration_days > 0.0 or t.development for t in tasks), (
        "a task that holds a unit must have a positive duration"
    )
    members_of = {block[0]: tuple(block) for block in blocks}
    item_of = {member: block[0] for block in blocks for member in block}
    items = sorted({item_of.get(t.id, t.id) for t in tasks})

    def members(item: str) -> tuple[str, ...]:
        return members_of.get(item, (item,))

    def group_of(item: str) -> str | None:
        task = by_id[item]
        return None if task.development else GROUP_OF_TASK_TYPE.get(task.task_type)

    waits_for: dict[str, set[str]] = {
        item: {d for m in members(item) for d in by_id[m].dependencies if d not in members(item)}
        for item in items
    }
    unblocks: dict[str, list[str]] = {t.id: [] for t in tasks}
    for item, needs in waits_for.items():
        for dependency in needs:
            unblocks[dependency].append(item)
    open_count = {item: len(needs) for item, needs in waits_for.items()}

    out: dict[str, tuple[float, float, int | None]] = {}
    # per group: unit index → the day it became free (never more units than tasks)
    free: dict[str, dict[int, float]] = {
        g: dict.fromkeys(range(min(limits[g], len(tasks))), 0.0) for g in GROUPS
    }
    waiting: dict[str, list[tuple[float, str]]] = {g: [] for g in GROUPS}
    # (end day, task id, the group and unit it returns — or None)
    clock: list[tuple[float, str, str | None, int | None]] = []
    now = 0.0

    def run(item: str, start: float, unit: int | None) -> None:
        group = group_of(item)
        cursor = start
        last = members(item)[-1]
        for member in members(item):
            finish = cursor + by_id[member].duration_days
            out[member] = (cursor, finish, unit)
            returns = (group, unit) if member == last and unit is not None else (None, None)
            heapq.heappush(clock, (finish, member, returns[0], returns[1]))
            cursor = finish

    def becomes_ready(item: str) -> None:
        group = group_of(item)
        if group is None:
            run(item, now, None)
        else:
            waiting[group].append((now, item))

    for item in items:
        if open_count[item] == 0:
            becomes_ready(item)
    while True:
        # the free units of each group go to its waiting items, first ready first
        for group in GROUPS:
            waiting[group].sort()
            while waiting[group] and free[group]:
                _ready, item = waiting[group].pop(0)
                unit = min(free[group], key=lambda u: (free[group][u], u))
                del free[group][unit]
                run(item, now, unit)
        if not clock:
            break
        # every end at the next instant, before anything starts there
        now = clock[0][0]
        while clock and clock[0][0] == now:
            _end, task_id, group, unit = heapq.heappop(clock)
            if group is not None and unit is not None:
                free[group][unit] = now
            for item in unblocks[task_id]:
                open_count[item] -= 1
                if open_count[item] == 0:
                    becomes_ready(item)
    assert len(out) == len(tasks), "the simulation is stuck"
    return out


def random_problem(
    rng: random.Random, n_objects: int, *, cycle_size: int = 0
) -> tuple[list[QueueTask], list[tuple[str, ...]]]:
    """A small production-like DAG: a few development tasks, then per object
    PREP → STOPING → MUCKING → BACKFILL → CURE with extra cross-object
    dependencies; durations on a 0.25-day grid so ties are frequent. With
    ``cycle_size`` the BACKFILLs are grouped into blocks that all wait for the
    block's MUCKINGs (the PANEL_LIFT_V2 shape)."""
    rows: list[tuple[str, str, float, list[str]]] = []
    dev = [f"DEV:{i}" for i in range(rng.randint(1, 3))]
    for index, tid in enumerate(dev):
        rows.append((tid, "DEV", rng.randint(1, 8) * 0.25, dev[:index][-1:]))
    objects = [f"OBJ:{i:02d}" for i in range(n_objects)]
    blocks: list[tuple[str, ...]] = []
    grouped = (
        [objects[i : i + cycle_size] for i in range(0, n_objects, cycle_size)] if cycle_size else []
    )
    block_of = {obj: group for group in grouped for obj in group}
    for index, obj in enumerate(objects):
        gate = [rng.choice(dev)]
        if index and rng.random() < 0.4:
            gate.append(f"TASK:MUCKING:{rng.choice(objects[:index])}")
        rows.append((f"TASK:PREP:{obj}", "STOPE_PREPARATION", rng.randint(1, 6) * 0.25, gate))
        rows.append(
            (f"TASK:STOPING:{obj}", "STOPING", rng.randint(1, 12) * 0.25, [f"TASK:PREP:{obj}"])
        )
        rows.append(
            (f"TASK:MUCKING:{obj}", "MUCKING", rng.randint(1, 8) * 0.25, [f"TASK:STOPING:{obj}"])
        )
        fill_deps = [f"TASK:MUCKING:{obj}"]
        if obj in block_of:
            fill_deps = [f"TASK:MUCKING:{o}" for o in block_of[obj]]
            position = block_of[obj].index(obj)
            if position:
                fill_deps.append(f"TASK:BACKFILL:{block_of[obj][position - 1]}")
        rows.append((f"TASK:BACKFILL:{obj}", "BACKFILL", rng.randint(1, 8) * 0.25, fill_deps))
        if obj not in block_of or block_of[obj][-1] == obj:
            rows.append(
                (
                    f"TASK:CURE:{obj}",
                    "CURE_BACKFILL",
                    rng.randint(1, 4) * 0.5,
                    [f"TASK:BACKFILL:{obj}"],
                )
            )
    for group in grouped:
        blocks.append(tuple(f"TASK:BACKFILL:{obj}" for obj in group))
    return tasks_of(rows), blocks


# --------------------------------------------------------------------------- #
# a hand-checkable mine for the builder (on ``tests.analysis_support``)
# --------------------------------------------------------------------------- #

#: the development chain of ``analysis_support`` as an earliest-start DAG
HAND_DEV_DEPENDENCIES: dict[str, list[str]] = {
    "RAMP:1": [],
    "RAMP:2": ["RAMP:1"],
    "LEVEL_ACCESS:L01": ["RAMP:1"],
    "DRIFT:L01": ["LEVEL_ACCESS:L01"],
    "CROSSCUT:L01:0": ["DRIFT:L01"],
}
#: both stopes are ready when the crosscut ends on day 45
#: (PREP, STOPING, MUCKING, BACKFILL, CURE)
HAND_WINDOWS: dict[str, list[tuple[float, float]]] = {
    "STOPE:A": [(45.0, 50.0), (50.0, 60.0), (60.0, 70.0), (70.0, 75.0), (75.0, 80.0)],
    "STOPE:B": [(45.0, 50.0), (50.0, 65.0), (65.0, 75.0), (75.0, 85.0), (85.0, 95.0)],
}
HAND_END_DAY = 95.0
#: under 1 / 1 / 1 / 1 — B waits for A's preparation and stoping units
HAND_CONSTRAINED: dict[str, list[tuple[float, float]]] = {
    "STOPE:A": HAND_WINDOWS["STOPE:A"],
    "STOPE:B": [(50.0, 55.0), (60.0, 75.0), (75.0, 85.0), (85.0, 95.0), (95.0, 105.0)],
}
_CHAIN = ("PREP", "STOPING", "MUCKING", "BACKFILL", "CURE")
_STATES = (
    ("DEVELOPING", "PREP", 0),
    ("ACTIVE", "STOPING", 0),
    ("MINED", "STOPING", 1),
    ("VOID", "MUCKING", 1),
    ("BACKFILLED", "BACKFILL", 1),
    ("CLOSED", "CURE", 1),
)


def hand_timeline() -> dict[str, Any]:
    """``analysis_support.timeline_doc`` as a precedence-only earliest-start
    schedule (rule 82) with the stopes' state timelines: two stopes that are
    both ready on day 45, so a limit of one makes B wait for A."""
    doc = fx.timeline_doc()
    for task in doc["tasks"]:
        if task["targetKind"] == "DEVELOPMENT":
            task["dependencies"] = [
                f"TASK:DEVELOP:{d}" for d in HAND_DEV_DEPENDENCIES[task["targetId"]]
            ]
        else:
            start, end = HAND_WINDOWS[task["targetId"]][_CHAIN.index(task["id"].split(":")[1])]
            task.update(startDay=start, endDay=end, durationDays=end - start)
    doc["endDay"] = doc["metrics"]["endDay"] = HAND_END_DAY
    doc["stopes"] = [
        {
            "stopeId": sid,
            "initialState": "PLANNED",
            "transitions": [
                {"day": HAND_WINDOWS[sid][_CHAIN.index(name)][edge], "state": state}
                for state, name, edge in _STATES
            ],
        }
        for sid in HAND_WINDOWS
    ]
    return doc


def hand_inputs(
    *, timeline: dict[str, Any] | None = None, economics: bool = True, **kw: Any
) -> AnalysisInputs:
    document = hand_timeline() if timeline is None else timeline
    base = fx.inputs(timeline=document, **kw)
    return base if economics else dataclasses.replace(base, economics=None, economics_revision=None)


def request(preparation: int, stoping: int, mucking: int, backfill: int) -> CapacityRequest:
    return CapacityRequest.model_validate(
        {
            "policy": "FIFO_NONPREEMPTIVE_V1",
            "limits": {
                "preparation": preparation,
                "stoping": stoping,
                "mucking": mucking,
                "backfill": backfill,
            },
        }
    )


# --------------------------------------------------------------------------- #
# the frontend's fixture IS the real response
# --------------------------------------------------------------------------- #

FRONTEND_FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "components"
    / "panels"
    / "capacity.fixture.json"
)


def frontend_fixture() -> dict[str, Any]:
    """What ``capacity.fixture.json`` must contain: the responses of the hand
    mine exactly as the API serializes them. Regenerate the file with
    ``python -m tests.capacity_support`` (from ``backend/``)."""

    def dump(payload: Any) -> Any:
        return json.loads(payload.model_dump_json(by_alias=True))

    return {
        "baseline": dump(build_capacity_baseline(hand_inputs())),
        "binding": dump(build_capacity(hand_inputs(), request(1, 1, 1, 1))),
        "example": dump(build_capacity(hand_inputs(), request(2, 2, 2, 1))),
        "withoutEconomics": dump(build_capacity(hand_inputs(economics=False), request(1, 1, 1, 1))),
        "notAvailable": dump(build_capacity(fx.inputs(with_timeline=False), request(1, 1, 1, 1))),
    }


if __name__ == "__main__":
    FRONTEND_FIXTURE.write_text(
        json.dumps(frontend_fixture(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {FRONTEND_FIXTURE}")

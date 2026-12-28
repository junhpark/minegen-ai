"""E2 (rule 234) — ``FIFO_NONPREEMPTIVE_V1``: the hand calculations of the
directive (E2-01, E2-02, E2-03), determinism (E2-10), the independent
time-event simulation and the independent verifier.

Pure calculation on small task lists: FAST."""

from __future__ import annotations

import dataclasses
import random
import tracemalloc
from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from minegen.analysis.capacity.queue import (
    GROUPS,
    Assigned,
    CapacityInputError,
    QueueTask,
    solve_fifo,
)
from minegen.analysis.capacity.verify import baseline_problem, verify_assignment
from tests.capacity_support import random_problem, simulate, tasks_of
from tests.fill_cycle_support import (
    T1_SCHEDULE,
    Scheduled,
    cf_scenario,
    fill_cycle,
    schedule_synthetic,
    synthetic_cut_fill,
)
from tests.test_fill_cycles import T1_EXPECTED

WIDE = dict.fromkeys(GROUPS, 1_000_000)


def limits(**overrides: int) -> dict[str, int]:
    return {**dict.fromkeys(GROUPS, 1), **overrides}


def windows(assigned: Mapping[str, Assigned]) -> dict[str, tuple[float, float]]:
    return {tid: (a.start_day, a.end_day) for tid, a in assigned.items()}


def solved(
    tasks: Sequence[QueueTask],
    limit: Mapping[str, int],
    blocks: Sequence[Sequence[str]] = (),
) -> dict[str, Assigned]:
    """Solve, and hold the result against the verifier AND the simulation."""
    assigned = solve_fifo(tasks, limit, blocks)
    assert verify_assignment(tasks, limit, blocks, assigned) == []
    simulated = simulate(tasks, limit, blocks)
    assert set(simulated) == set(assigned)
    for tid, (start, end, slot) in simulated.items():
        a = assigned[tid]
        assert (a.start_day, a.end_day) == pytest.approx((start, end), abs=1e-12), tid
        assert a.slot == slot, tid
    return assigned


# --------------------------------------------------------------------------- #
# E2-01 — three tasks on one resource
# --------------------------------------------------------------------------- #

E2_01 = [("A", "STOPING", 3.0, ()), ("B", "STOPING", 2.0, ()), ("C", "STOPING", 1.0, ())]


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        (1, {"A": (0.0, 3.0), "B": (3.0, 5.0), "C": (5.0, 6.0)}),
        (2, {"A": (0.0, 3.0), "B": (0.0, 2.0), "C": (2.0, 3.0)}),
    ],
)
def test_e2_01_three_tasks_share_one_resource(
    limit: int, expected: dict[str, tuple[float, float]]
) -> None:
    tasks = tasks_of(E2_01)
    assert windows(solved(tasks, limits(stoping=limit))) == expected
    # the order of the input does not matter
    assert windows(solved(tasks[::-1], limits(stoping=limit))) == expected


def test_e2_01_slots_waits_and_slot_predecessors() -> None:
    one = solved(tasks_of(E2_01), limits(stoping=1))
    assert [one[t].slot for t in "ABC"] == [0, 0, 0]
    assert [one[t].slot_predecessor for t in "ABC"] == [None, "A", "B"]
    assert [one[t].slot_predecessor_end for t in "ABC"] == [None, 3.0, 5.0]
    assert [one[t].direct_wait_days for t in "ABC"] == [0.0, 3.0, 5.0]
    assert all(one[t].ready_day == 0.0 and one[t].latest_dependency is None for t in "ABC")
    two = solved(tasks_of(E2_01), limits(stoping=2))
    # B frees its unit on day 2 before A does on day 3: C follows B
    assert [two[t].slot for t in "ABC"] == [0, 1, 1]
    assert two["C"].slot_predecessor == "B" and two["C"].direct_wait_days == 2.0


# --------------------------------------------------------------------------- #
# E2-02 — two stopes: stoping, then mucking
# --------------------------------------------------------------------------- #

E2_02 = [
    ("STOPING:A", "STOPING", 2.0, ()),
    ("STOPING:B", "STOPING", 2.0, ()),
    ("MUCKING:A", "MUCKING", 3.0, ("STOPING:A",)),
    ("MUCKING:B", "MUCKING", 3.0, ("STOPING:B",)),
]


def test_e2_02_one_mucking_unit_serves_a_then_b() -> None:
    got = solved(tasks_of(E2_02), limits(stoping=2, mucking=1))
    assert windows(got) == {
        "STOPING:A": (0.0, 2.0),
        "STOPING:B": (0.0, 2.0),
        "MUCKING:A": (2.0, 5.0),
        "MUCKING:B": (5.0, 8.0),
    }
    # both are ready on day 2: the tie goes to the smaller id
    assert got["MUCKING:A"].ready_day == got["MUCKING:B"].ready_day == 2.0
    assert got["MUCKING:A"].direct_wait_days == 0.0
    assert got["MUCKING:B"].direct_wait_days == 3.0
    assert got["MUCKING:B"].slot_predecessor == "MUCKING:A"
    assert got["MUCKING:B"].latest_dependency == "STOPING:B"


def test_e2_02_two_mucking_units_finish_both_on_day_5() -> None:
    got = solved(tasks_of(E2_02), limits(stoping=2, mucking=2))
    assert got["MUCKING:A"].end_day == got["MUCKING:B"].end_day == 5.0
    assert got["MUCKING:B"].direct_wait_days == 0.0


# --------------------------------------------------------------------------- #
# E2-03 — fill cycles hold one backfill unit continuously
# --------------------------------------------------------------------------- #

E2_03 = [
    ("BACKFILL:A1", "BACKFILL", 1.0, ()),
    ("BACKFILL:A2", "BACKFILL", 2.0, ("BACKFILL:A1",)),
    ("BACKFILL:B1", "BACKFILL", 1.0, ()),
    ("CURE:A", "CURE_BACKFILL", 7.0, ("BACKFILL:A2",)),
    ("CURE:B", "CURE_BACKFILL", 7.0, ("BACKFILL:B1",)),
]
E2_03_BLOCKS = [("BACKFILL:A1", "BACKFILL:A2"), ("BACKFILL:B1",)]


def test_e2_03_a_cycle_is_filled_without_another_cycle_in_between() -> None:
    got = solved(tasks_of(E2_03), limits(backfill=1), E2_03_BLOCKS)
    assert windows(got) == {
        "BACKFILL:A1": (0.0, 1.0),
        "BACKFILL:A2": (1.0, 3.0),
        "BACKFILL:B1": (3.0, 4.0),
        # the cure holds no backfill unit: B is filled from day 3 while A cures
        "CURE:A": (3.0, 10.0),
        "CURE:B": (4.0, 11.0),
    }
    # only the first backfill of a cycle waits for a unit; the second follows it
    assert got["BACKFILL:A1"].continues is None and got["BACKFILL:A2"].continues == "BACKFILL:A1"
    assert got["BACKFILL:A2"].direct_wait_days == 0.0
    assert got["BACKFILL:A2"].slot == got["BACKFILL:A1"].slot == 0
    assert got["BACKFILL:B1"].direct_wait_days == 3.0
    # the unit comes back when the LAST fill ends (day 3), not when the cure does
    assert got["BACKFILL:B1"].slot_predecessor == "BACKFILL:A2"
    assert got["BACKFILL:B1"].slot_predecessor_end == 3.0


def test_e2_03_without_blocks_another_cycle_would_slip_in_between() -> None:
    """What the block is for: queued task by task, B1 (ready on day 0) is
    served before A2 (ready on day 1)."""
    loose = solve_fifo(tasks_of(E2_03), limits(backfill=1))
    assert windows(loose)["BACKFILL:B1"] == (1.0, 2.0)
    assert windows(loose)["BACKFILL:A2"] == (2.0, 4.0)


def test_a_block_waits_for_the_predecessors_of_all_its_members() -> None:
    rows = [
        ("MUCKING:1", "MUCKING", 1.0, ()),
        ("MUCKING:2", "MUCKING", 4.0, ()),
        ("BACKFILL:1", "BACKFILL", 1.0, ("MUCKING:1", "MUCKING:2")),
        ("BACKFILL:2", "BACKFILL", 1.0, ("MUCKING:1", "MUCKING:2", "BACKFILL:1")),
        ("BACKFILL:X", "BACKFILL", 2.0, ("MUCKING:1",)),
    ]
    got = solved(tasks_of(rows), limits(mucking=2, backfill=1), [("BACKFILL:1", "BACKFILL:2")])
    # X is ready on day 1 and is served first; the cycle is ready on day 4
    assert windows(got)["BACKFILL:X"] == (1.0, 3.0)
    assert windows(got)["BACKFILL:1"] == (4.0, 5.0)
    assert windows(got)["BACKFILL:2"] == (5.0, 6.0)
    assert got["BACKFILL:1"].ready_day == 4.0 and got["BACKFILL:1"].direct_wait_days == 0.0


# --------------------------------------------------------------------------- #
# rules of the queue
# --------------------------------------------------------------------------- #


def test_ready_day_comes_from_the_constrained_end_of_the_predecessors() -> None:
    """A one-off sort by baseline start would serve Y (baseline start 2)
    before X (baseline start 3); under the limit X is ready first."""
    rows = [
        ("P1", "STOPING", 3.0, ()),
        ("P2", "STOPING", 2.0, ()),
        ("X", "MUCKING", 1.0, ("P1",)),
        ("Y", "MUCKING", 1.0, ("P2",)),
    ]
    tasks = tasks_of(rows)
    assert {t.id: t.baseline_start for t in tasks}["Y"] == 2.0
    got = solved(tasks, limits())
    # stoping serialised: P1 0–3, P2 3–5 → X ready on day 3, Y on day 5
    assert windows(got)["X"] == (3.0, 4.0) and windows(got)["Y"] == (5.0, 6.0)


def test_development_and_cure_hold_no_resource() -> None:
    rows = [
        ("DEV:1", "DEV", 4.0, ()),
        ("DEV:2", "DEV", 4.0, ()),
        ("CURE:1", "CURE_BACKFILL", 5.0, ("DEV:1",)),
        ("CURE:2", "CURE_BACKFILL", 5.0, ("DEV:2",)),
    ]
    got = solved(tasks_of(rows), limits())
    assert windows(got) == {
        "DEV:1": (0.0, 4.0),
        "DEV:2": (0.0, 4.0),
        "CURE:1": (4.0, 9.0),
        "CURE:2": (4.0, 9.0),
    }
    assert all(a.group is None and a.slot is None for a in got.values())


def test_a_unit_freed_at_an_instant_serves_a_task_ready_at_that_instant() -> None:
    """Half-open windows: an end is processed before a start."""
    rows = [("A", "MUCKING", 2.0, ()), ("G", "STOPING", 2.0, ()), ("B", "MUCKING", 1.0, ("G",))]
    got = solved(tasks_of(rows), limits())
    assert windows(got)["B"] == (2.0, 3.0) and got["B"].direct_wait_days == 0.0


def test_task_ids_are_compared_as_raw_strings() -> None:
    # "S+10" < "S+2" and "Z" < "a" as raw strings, whatever the locale says
    rows = [(tid, "STOPING", 1.0, ()) for tid in ("S+2", "S+10", "a", "Z")]
    got = solved(tasks_of(rows), limits())
    assert sorted(got, key=lambda t: got[t].start_day) == ["S+10", "S+2", "Z", "a"]


def test_a_long_task_is_never_interrupted() -> None:
    rows = [("LONG", "STOPING", 100.0, ()), ("S1", "STOPING", 1.0, ()), ("S2", "STOPING", 1.0, ())]
    got = solved(tasks_of(rows), limits())
    assert windows(got) == {"LONG": (0.0, 100.0), "S1": (100.0, 101.0), "S2": (101.0, 102.0)}


def test_a_limit_above_the_task_count_changes_nothing_and_allocates_nothing() -> None:
    tasks, blocks = random_problem(random.Random(7), 12)
    enough = solve_fifo(tasks, dict.fromkeys(GROUPS, len(tasks)), blocks)
    tracemalloc.start()
    wide = solve_fifo(tasks, WIDE, blocks)
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert windows(wide) == windows(enough)
    # a slot is created only when a task takes it: never more slots than tasks
    for group in GROUPS:
        used = {a.slot for a in wide.values() if a.group == group}
        assert used == set(range(len(used)))
    assert peak < 1_000_000  # bytes — nothing proportional to the limit
    # and with every limit that wide, nothing waits: the baseline itself
    assert windows(wide) == {t.id: (t.baseline_start, t.baseline_end) for t in tasks}
    assert all(a.direct_wait_days == 0.0 for a in wide.values())


def test_an_empty_resource_group_is_accepted() -> None:
    rows = [("S", "STOPING", 1.0, ()), ("M", "MUCKING", 1.0, ("S",))]
    got = solved(tasks_of(rows), limits(backfill=3))
    assert not any(a.group in ("backfill", "preparation") for a in got.values())


@pytest.mark.parametrize("seed", range(40))
def test_e2_10_agrees_with_the_time_event_simulation_and_ignores_input_order(seed: int) -> None:
    rng = random.Random(seed)
    tasks, blocks = random_problem(rng, rng.randint(3, 9), cycle_size=rng.choice([0, 0, 2, 3]))
    limit = {group: rng.randint(1, 3) for group in GROUPS}
    reference = solved(tasks, limit, blocks)
    for _ in range(3):
        shuffled = [
            dataclasses.replace(
                t, dependencies=tuple(rng.sample(t.dependencies, len(t.dependencies)))
            )
            for t in rng.sample(tasks, len(tasks))
        ]
        again = solve_fifo(shuffled, limit, rng.sample(blocks, len(blocks)))
        assert again == reference
    # the same input twice is the same result, field by field
    assert solve_fifo(tasks, limit, blocks) == reference


@pytest.mark.parametrize("group", GROUPS)
def test_e2_10_one_limit_changed_at_a_time(group: str) -> None:
    """Raising ONE limit never makes a task of the problem start before its
    baseline, keeps every total and stays verifiable. (Whether the end day
    improves is NOT asserted: see the anomaly test below.)"""
    rng = random.Random(11)
    tasks, blocks = random_problem(rng, 10, cycle_size=2)
    for value in (1, 2, 3, 5):
        got = solved(tasks, limits(**{group: value}), blocks)
        assert all(got[t.id].start_day >= t.baseline_start - 1e-12 for t in tasks)
        assert sum(a.end_day - a.start_day for a in got.values()) == pytest.approx(
            sum(t.duration_days for t in tasks), abs=1e-9
        )


def test_e2_10_more_units_can_end_the_schedule_later() -> None:
    """A non-preemptive FIFO queue is not monotone in its limits. With ONE
    preparation unit M2 is ready a day before M1 and is mucked first; a
    SECOND preparation unit makes both ready on day 5, the tie goes to M1 by
    id, the short M2 waits behind the long M1 — and S, which needs M2, ends
    four days later. Recorded so that nobody asserts "more units is never
    worse" (found by search over small task lists, then checked by hand)."""
    rows = [
        ("P1", "STOPE_PREPARATION", 5.0, ()),
        ("P2", "STOPE_PREPARATION", 1.0, ()),
        ("M1", "MUCKING", 4.0, ("P1", "P2")),
        ("M2", "MUCKING", 1.0, ("P1",)),
        ("S", "STOPING", 5.0, ("P1", "P2", "M2")),
    ]
    tasks = tasks_of(rows)
    one = solved(tasks, limits(preparation=1))
    assert windows(one) == {
        "P1": (0.0, 5.0),
        "P2": (5.0, 6.0),
        "M2": (5.0, 6.0),
        "M1": (6.0, 10.0),
        "S": (6.0, 11.0),
    }
    two = solved(tasks, limits(preparation=2))
    assert windows(two) == {
        "P1": (0.0, 5.0),
        "P2": (0.0, 1.0),
        "M1": (5.0, 9.0),
        "M2": (9.0, 10.0),
        "S": (10.0, 15.0),
    }
    assert max(a.end_day for a in two.values()) - max(a.end_day for a in one.values()) == 4.0


# --------------------------------------------------------------------------- #
# refused inputs
# --------------------------------------------------------------------------- #


def _task(tid: str, task_type: str = "STOPING", deps: tuple[str, ...] = ()) -> QueueTask:
    return QueueTask(tid, task_type, False, 1.0, deps, 0.0, 1.0)


@pytest.mark.parametrize(
    ("tasks", "blocks", "message"),
    [
        ([_task("A"), _task("A")], (), "duplicate task A"),
        ([_task("A", deps=("NOPE",))], (), "unknown task NOPE"),
        ([_task("A", deps=("B", "B")), _task("B")], (), "lists a dependency twice"),
        ([_task("A", deps=("B",)), _task("B", deps=("A",))], (), "cycle"),
        ([_task("A", "HAULING")], (), "unregistered type HAULING"),
        ([_task("A")], [()], "empty block"),
        ([_task("A")], [("A", "Z")], "block member Z is not a task"),
        ([_task("A"), _task("B")], [("A", "B"), ("B",)], "is in two blocks"),
        ([_task("A"), _task("B", "MUCKING")], [("A", "B")], "mixes task types"),
    ],
)
def test_a_task_list_that_cannot_be_queued_is_refused(
    tasks: list[QueueTask], blocks: Sequence[Sequence[str]], message: str
) -> None:
    with pytest.raises(CapacityInputError, match=message):
        solve_fifo(tasks, limits(), blocks)


@pytest.mark.parametrize("bad", [0, -1, True, 1.0, "2", None])
def test_a_limit_that_is_not_a_positive_integer_is_refused(bad: object) -> None:
    with pytest.raises(CapacityInputError, match="must be a positive integer"):
        solve_fifo([_task("A")], {**limits(), "mucking": bad})  # type: ignore[dict-item]
    with pytest.raises(CapacityInputError, match="must be a positive integer"):
        solve_fifo([_task("A")], {"preparation": 1, "stoping": 1, "mucking": 1})


# --------------------------------------------------------------------------- #
# the independent verifier catches every way a result can be wrong
# --------------------------------------------------------------------------- #


def _reference() -> tuple[
    list[QueueTask], dict[str, int], list[tuple[str, ...]], dict[str, Assigned]
]:
    tasks, blocks = random_problem(random.Random(3), 8, cycle_size=2)
    limit = limits(stoping=2, mucking=2)
    return tasks, limit, blocks, solved(tasks, limit, blocks)


def _first(assigned: Mapping[str, Assigned], **where: object) -> Assigned:
    for tid in sorted(assigned):
        a = assigned[tid]
        if all(getattr(a, key) == value for key, value in where.items()):
            return a
    raise AssertionError(where)


def _waiting(assigned: Mapping[str, Assigned], group: str) -> Assigned:
    for tid in sorted(assigned):
        a = assigned[tid]
        if a.group == group and a.direct_wait_days > 0.0:
            return a
    raise AssertionError(group)


def test_the_verifier_accepts_the_reference() -> None:
    tasks, limit, blocks, assigned = _reference()
    assert verify_assignment(tasks, limit, blocks, assigned) == []


def test_the_verifier_reports_a_missing_or_unknown_task() -> None:
    tasks, limit, blocks, assigned = _reference()
    fewer = dict(assigned)
    fewer.pop(sorted(fewer)[0])
    assert "does not cover the task list" in verify_assignment(tasks, limit, blocks, fewer)[0]
    more = {**assigned, "GHOST": dataclasses.replace(next(iter(assigned.values())), id="GHOST")}
    assert "does not cover the task list" in verify_assignment(tasks, limit, blocks, more)[0]


MUTATIONS = {
    "later than its predecessors and its slot allow": lambda a: dataclasses.replace(
        a, start_day=a.start_day + 1.0, end_day=a.end_day + 1.0
    ),
    "a different duration": lambda a: dataclasses.replace(a, end_day=a.end_day + 0.5),
    "another group": lambda a: dataclasses.replace(
        a, group="backfill" if a.group != "backfill" else "mucking"
    ),
    "a slot beyond the limit": lambda a: dataclasses.replace(a, slot=99),
    "no slot": lambda a: dataclasses.replace(a, slot=None),
    "a wrong slot predecessor": lambda a: dataclasses.replace(
        a, slot_predecessor="TASK:PREP:OBJ:00"
    ),
    "a wrong ready day": lambda a: dataclasses.replace(a, ready_day=a.ready_day - 0.25),
    "a wrong direct wait": lambda a: dataclasses.replace(
        a, direct_wait_days=a.direct_wait_days + 1.0
    ),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_the_verifier_reports_a_tampered_window(name: str) -> None:
    tasks, limit, blocks, assigned = _reference()
    victim = _waiting(assigned, "stoping")
    tampered = {**assigned, victim.id: MUTATIONS[name](victim)}
    assert verify_assignment(tasks, limit, blocks, tampered), name


def test_the_verifier_reports_a_start_before_a_predecessor_ends() -> None:
    tasks, limit, blocks, assigned = _reference()
    victim = _first(assigned, group="mucking")
    early = dataclasses.replace(
        victim, start_day=victim.start_day - 0.25, end_day=victim.end_day - 0.25
    )
    problems = verify_assignment(tasks, limit, blocks, {**assigned, victim.id: early})
    assert any("before a predecessor ends" in p for p in problems)


def test_the_verifier_reports_a_moved_development_task() -> None:
    tasks, limit, blocks, assigned = _reference()
    victim = _first(assigned, group=None, id="DEV:0")
    moved = dataclasses.replace(
        victim, start_day=victim.start_day + 1.0, end_day=victim.end_day + 1.0
    )
    problems = verify_assignment(tasks, limit, blocks, {**assigned, victim.id: moved})
    assert any("development task DEV:0 moved" in p for p in problems)


def test_the_verifier_reports_a_broken_fill_cycle() -> None:
    tasks, limit, blocks, assigned = _reference()
    second = assigned[blocks[0][1]]
    apart = dataclasses.replace(
        second, start_day=second.start_day + 1.0, end_day=second.end_day + 1.0
    )
    problems = verify_assignment(tasks, limit, blocks, {**assigned, second.id: apart})
    assert any("does not continue its block" in p for p in problems)


def test_the_verifier_sweeps_the_limit_itself() -> None:
    """The event sweep is independent of the slot bookkeeping: the same
    windows held against a LOWER limit exceed it."""
    tasks, limit, blocks, assigned = _reference()
    problems = verify_assignment(tasks, {**limit, "stoping": 1}, blocks, assigned)
    assert any("exceed the limit 1" in p or "ran on slot 1" in p for p in problems)
    # two tasks put on one slot at once are an overlap
    a, b = [x for x in assigned.values() if x.group == "stoping" and x.slot == 0][:2]
    clash = dataclasses.replace(
        b, start_day=a.start_day, end_day=a.start_day + (b.end_day - b.start_day)
    )
    assert verify_assignment(tasks, limit, blocks, {**assigned, b.id: clash})


# --------------------------------------------------------------------------- #
# the baseline pre-check (rule 82)
# --------------------------------------------------------------------------- #


def test_the_earliest_start_baseline_is_accepted() -> None:
    tasks, _blocks = random_problem(random.Random(5), 9, cycle_size=3)
    assert baseline_problem(tasks) is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda t: dataclasses.replace(
                t, baseline_start=t.baseline_start + 2.0, baseline_end=t.baseline_end + 2.0
            ),
            "not the earliest start",
        ),
        (
            lambda t: dataclasses.replace(t, baseline_end=t.baseline_end + 1.0),
            "not start + duration",
        ),
        (
            lambda t: dataclasses.replace(t, dependencies=(*t.dependencies, "NOPE")),
            "unknown task NOPE",
        ),
        (
            lambda t: dataclasses.replace(t, dependencies=(*t.dependencies, *t.dependencies)),
            "dependency twice",
        ),
        (lambda t: dataclasses.replace(t, duration_days=float("nan")), "has the duration nan"),
        # a production task always takes time
        (
            lambda t: dataclasses.replace(t, duration_days=0.0, baseline_end=t.baseline_start),
            "has the duration 0.0",
        ),
        (lambda t: dataclasses.replace(t, duration_days=-1.0), "has the duration -1.0"),
    ],
)
def test_a_baseline_that_is_not_the_earliest_start_is_refused(change: object, message: str) -> None:
    tasks, _blocks = random_problem(random.Random(5), 9)
    # a task nothing depends on, so the first finding is about the task itself
    victim = next(t for t in tasks if t.id == "TASK:CURE:OBJ:03")
    changed = [change(t) if t is victim else t for t in tasks]  # type: ignore[operator]
    found = baseline_problem(changed)
    assert found is not None and message in found
    assert "duplicate task" in str(baseline_problem([*tasks, tasks[0]]))


# --------------------------------------------------------------------------- #
# E2-04 — E1's hand calculation and its partition invariance, under limits
# --------------------------------------------------------------------------- #


def _cut_fill_problem(scheduled: Scheduled) -> tuple[list[QueueTask], list[tuple[str, ...]]]:
    """A synthetic Cut & Fill schedule of the E1 tests (the real plan and the
    real solver) as queue input: its tasks and, under PANEL_LIFT_V2, the
    ordered backfills of every fill cycle."""
    tasks = [
        QueueTask(
            id=t.id,
            task_type=t.task_type.value,
            development=t.target_kind == "DEVELOPMENT",
            duration_days=t.duration_days,
            dependencies=tuple(t.dependencies),
            baseline_start=t.start_day,
            baseline_end=t.end_day,
        )
        for t in scheduled.tasks.values()
    ]
    blocks = [
        tuple(f"TASK:BACKFILL:{unit}" for unit in cycle.unit_ids)
        for cycle in scheduled.spec.cycles or ()
    ]
    return tasks, blocks


def _synthetic(mode: str, **document: Any) -> Scheduled:
    fill = fill_cycle(5.0) if mode == "V2" else None
    scheduled = schedule_synthetic(
        synthetic_cut_fill(fill=fill, **document), cf_scenario(fill=fill, schedule=T1_SCHEDULE)
    )
    assert not isinstance(scheduled, str), scheduled
    return scheduled


def _end(assigned: Mapping[str, Assigned]) -> float:
    return max(a.end_day for a in assigned.values())


@pytest.mark.parametrize(("mode", "fill_class"), sorted(T1_EXPECTED))
def test_e2_04_the_two_cut_hand_calculation_is_unchanged_without_contention(
    mode: str, fill_class: str
) -> None:
    """One panel: its tasks never need two units of a kind, so ONE unit of
    everything returns E1's own days — plain 17 (V2) / 29 (V1), cemented
    38 (V2) / 71 (V1)."""
    levels = ("L01", "L02") if fill_class == "plain" else ("L01", "L02", "L03")
    tasks, blocks = _cut_fill_problem(_synthetic(mode, level_ids=levels))
    assert baseline_problem(tasks) is None
    got = solved(tasks, limits(), blocks)
    assert windows(got) == {t.id: (t.baseline_start, t.baseline_end) for t in tasks}
    last_cure = max(
        a.end_day for tid, a in got.items() if tid.startswith("TASK:CURE:") and "L02-L01" in tid
    )
    assert last_cure == pytest.approx(T1_EXPECTED[(mode, fill_class)][5], abs=1e-12)


def test_e2_04_partition_invariance_holds_without_contention_and_with_one_fill_unit() -> None:
    """Re-partitioning one fill cycle into 1 / 2 / 4 / 8 cuts changes no end
    day under PANEL_LIFT_V2 — with one panel (nothing competes), and with two
    panels sharing ONE backfill unit: the second cycle waits for the whole
    first fill (1 day), however many cuts it has."""
    for cuts in (1, 2, 4, 8):
        alone, alone_blocks = _cut_fill_problem(_synthetic("V2", cuts_per_cycle=cuts))
        assert _end(solved(alone, limits(), alone_blocks)) == 17.0
        pair, pair_blocks = _cut_fill_problem(_synthetic("V2", panels=2, cuts_per_cycle=cuts))
        assert _end(solved(pair, limits(preparation=2, stoping=2, mucking=2), pair_blocks)) == 18.0
    # the per-cut cycle is not invariant in the first place: 17 / 29 / 53 / 101
    per_cut = []
    for cuts in (1, 2, 4, 8):
        tasks, blocks = _cut_fill_problem(_synthetic("V1", cuts_per_cycle=cuts))
        per_cut.append(_end(solved(tasks, limits(), blocks)))
    assert per_cut == [17.0, 29.0, 53.0, 101.0]


def test_e2_04_contention_for_a_stoping_unit_depends_on_the_partition() -> None:
    """RECORDED, not a defect: two panels in phase sharing ONE stoping unit.
    Stoping and mucking alternate cut by cut, so smaller cuts let the second
    panel in sooner — the end day is 19 / 18 / 17.5 / 17.25 for 1 / 2 / 4 / 8
    cuts. Partition invariance is a property of the schedule without
    contention (and of the continuous fill); it is not claimed under a
    stoping or mucking limit."""
    ends = []
    for cuts in (1, 2, 4, 8):
        tasks, blocks = _cut_fill_problem(_synthetic("V2", panels=2, cuts_per_cycle=cuts))
        assert max(t.baseline_end for t in tasks) == 17.0
        ends.append(_end(solved(tasks, limits(preparation=2, mucking=2, backfill=2), blocks)))
    assert ends == [19.0, 18.0, 17.5, 17.25]

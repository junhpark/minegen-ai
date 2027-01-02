"""Acceptance B1 — what a baseline timeline says about itself
(``scheduling/facts.py``), on schedules written by hand.

The schedule is an earliest-start baseline (rule 82): a task starts when its
last dependency ends. The chain that ends it is found by walking back through
the dependency that ends last; ties go to the smallest id and are counted.
"""

from __future__ import annotations

import pytest

from minegen.core.enums import TaskType
from minegen.scheduling.facts import critical_path, peak_concurrent, schedule_facts
from minegen.scheduling.models import TaskBasis, TimelinePayload, TimelineTask

BASIS = TaskBasis(quantity=1.0, quantity_unit="m", rate=1.0, rate_unit="m/day")


def task(
    tid: str,
    kind: TaskType,
    start: float,
    end: float,
    deps: tuple[str, ...] = (),
    target: str = "DEVELOPMENT",
) -> TimelineTask:
    return TimelineTask(
        id=tid,
        task_type=kind,
        target_kind=target,  # type: ignore[arg-type]
        target_id=f"target:{tid}",
        duration_days=end - start,
        start_day=start,
        end_day=end,
        dependencies=list(deps),
        basis=BASIS,
    )


def timeline(*tasks: TimelineTask, end: float | None = None) -> TimelinePayload:
    return TimelinePayload(
        status="SUCCESS",
        failure_reason=None,
        source_revision="0" * 16,
        start_day=0.0,
        end_day=max(t.end_day for t in tasks) if end is None else end,
        tasks=list(tasks),
        developments=[],
        stopes=[],
        metrics=None,
    )


def small() -> TimelinePayload:
    """A ramp, two level drives (one long, one short), a crosscut behind the
    long one, then one stope: prepared, stoped, mucked. Development of the
    SHORT level ends after production has started."""
    return timeline(
        task("T:RAMP", TaskType.DEVELOP_RAMP, 0.0, 100.0),
        task("T:LEVEL:A", TaskType.DEVELOP_LEVEL, 100.0, 130.0, ("T:RAMP",)),
        task("T:LEVEL:B", TaskType.DEVELOP_LEVEL, 100.0, 180.0, ("T:RAMP",)),
        task("T:XC:A", TaskType.DEVELOP_CROSSCUT, 130.0, 140.0, ("T:LEVEL:A",)),
        task("T:PREP:1", TaskType.STOPE_PREPARATION, 140.0, 145.0, ("T:XC:A",), "STOPE"),
        task("T:STOPING:1", TaskType.STOPING, 145.0, 165.0, ("T:PREP:1",), "STOPE"),
        task("T:MUCKING:1", TaskType.MUCKING, 165.0, 175.0, ("T:STOPING:1",), "STOPE"),
    )


def test_milestones_tell_development_from_production() -> None:
    facts = schedule_facts(small(), None)
    m = facts.milestones
    assert m.start_day == 0.0 and m.end_day == 180.0
    assert m.first_production_day == 145.0  # the first STOPING starts
    assert m.last_development_day == 180.0  # the last DEVELOPMENT-target task ends
    # production began before development ended: the two overlap
    assert m.first_production_day < m.last_development_day
    assert (m.last_stoping_day, m.last_mucking_day) == (165.0, 175.0)
    # a task type the schedule does not have is not applicable — never 0
    assert m.last_backfill_day is None and m.last_cure_day is None
    assert facts.fill_cycles is None


def test_task_counts_name_every_task_type_of_the_schedule_and_no_other() -> None:
    facts = schedule_facts(small(), None)
    assert facts.task_counts == {
        "DEVELOP_CROSSCUT": 1,
        "DEVELOP_LEVEL": 2,
        "DEVELOP_RAMP": 1,
        "MUCKING": 1,
        "STOPE_PREPARATION": 1,
        "STOPING": 1,
    }
    assert set(facts.critical_path.days_by_task_type) == set(facts.task_counts)


def test_the_chain_that_ends_the_schedule_is_walked_back_through_the_last_dependency() -> None:
    path = critical_path(small())
    # the schedule ends with the LONG level drive, behind the ramp — not with production
    assert path.target_task_id == "T:LEVEL:B"
    assert path.task_count == 2
    assert path.days_by_task_type == {
        "DEVELOP_CROSSCUT": 0.0,
        "DEVELOP_LEVEL": 80.0,
        "DEVELOP_RAMP": 100.0,
        "MUCKING": 0.0,
        "STOPE_PREPARATION": 0.0,
        "STOPING": 0.0,
    }
    assert (path.task_days, path.gap_days, path.tied_choices) == (180.0, 0.0, 0)
    assert path.reconciles
    # the parallel production chain (35 days) is not added to it
    assert path.task_days == small().end_day


def test_a_task_with_two_dependencies_follows_the_one_that_ends_last() -> None:
    schedule = timeline(
        task("T:A", TaskType.DEVELOP_LEVEL, 0.0, 40.0),
        task("T:B", TaskType.DEVELOP_CROSSCUT, 0.0, 55.0),
        task("T:C", TaskType.STOPING, 55.0, 60.0, ("T:A", "T:B"), "STOPE"),
    )
    path = critical_path(schedule)
    assert path.days_by_task_type == {
        "DEVELOP_CROSSCUT": 55.0,
        "DEVELOP_LEVEL": 0.0,
        "STOPING": 5.0,
    }
    assert path.tied_choices == 0 and path.reconciles


def test_a_tie_takes_the_smallest_id_and_is_counted() -> None:
    schedule = timeline(
        task("T:B", TaskType.DEVELOP_CROSSCUT, 0.0, 50.0),
        task("T:A", TaskType.DEVELOP_LEVEL, 10.0, 50.0),
        task("T:C", TaskType.STOPING, 50.0, 60.0, ("T:B", "T:A"), "STOPE"),
        task("T:D", TaskType.MUCKING, 52.0, 60.0, (), "STOPE"),
    )
    path = critical_path(schedule)
    # two tasks end the schedule on day 60 (C and D), and C's two dependencies
    # both end on day 50: each choice goes to the smallest id, and both are counted
    assert path.target_task_id == "T:C"
    assert path.days_by_task_type["DEVELOP_LEVEL"] == 40.0
    assert path.days_by_task_type["DEVELOP_CROSSCUT"] == 0.0
    assert path.tied_choices == 2
    # the chain through A starts at day 10: the 10 days before it are a gap, not task time
    assert (path.task_days, path.gap_days) == (50.0, 10.0)
    assert path.reconciles


def test_gaps_are_accounted_for_and_the_parts_add_up() -> None:
    """Not an earliest-start schedule: tasks wait after their dependency, the
    first starts late and the schedule ends after its last task. The task
    days are unchanged and every wait is a gap."""
    schedule = timeline(
        task("T:A", TaskType.DEVELOP_RAMP, 5.0, 25.0),
        task("T:B", TaskType.DEVELOP_LEVEL, 30.0, 50.0, ("T:A",)),
        task("T:C", TaskType.STOPING, 50.0, 70.0, ("T:B",), "STOPE"),
        end=80.0,
    )
    path = critical_path(schedule)
    assert path.task_days == 60.0
    assert path.gap_days == 20.0  # 5 before A, 5 between A and B, 10 after C
    assert path.reconciles
    assert path.task_days + path.gap_days == 80.0


def test_an_empty_schedule_has_no_chain() -> None:
    empty = TimelinePayload(
        status="SUCCESS",
        failure_reason=None,
        source_revision="0" * 16,
        start_day=0.0,
        end_day=0.0,
        tasks=[],
        developments=[],
        stopes=[],
        metrics=None,
    )
    path = critical_path(empty)
    assert path.target_task_id is None and path.task_count == 0
    assert path.days_by_task_type == {} and path.reconciles


def test_a_long_serial_chain_is_walked_without_recursion() -> None:
    tasks = [task("T:00000", TaskType.DEVELOP_RAMP, 0.0, 1.0)]
    for i in range(1, 30_000):
        tasks.append(
            task(f"T:{i:05d}", TaskType.STOPING, float(i), float(i + 1), (f"T:{i - 1:05d}",), "CUT")
        )
    path = critical_path(timeline(*tasks))
    assert path.task_count == 30_000
    assert path.days_by_task_type == {"DEVELOP_RAMP": 1.0, "STOPING": 29_999.0}
    assert path.reconciles


# --------------------------------------------------------------------------- #
# panel concurrency: half-open intervals, a group counts once
# --------------------------------------------------------------------------- #


def test_a_task_ending_on_the_day_another_starts_does_not_overlap_it() -> None:
    peak, day, busy = peak_concurrent({"P0": [(0.0, 10.0)], "P1": [(10.0, 20.0)]})
    assert (peak, day, busy) == (1, 0.0, 20.0)


def test_two_panels_at_once_are_two_and_the_peak_names_its_first_day() -> None:
    peak, day, busy = peak_concurrent(
        {"P0": [(0.0, 10.0)], "P1": [(4.0, 12.0)], "P2": [(20.0, 30.0)]}
    )
    assert (peak, day) == (2, 4.0)
    assert busy == 28.0


def test_a_panel_with_several_tasks_running_is_one_panel() -> None:
    peak, day, busy = peak_concurrent({"P0": [(0.0, 10.0), (3.0, 8.0), (10.0, 14.0)]})
    assert (peak, day) == (1, 0.0)
    # its busy time is the union of its tasks, not their sum
    assert busy == 14.0


def test_an_empty_interval_is_nothing() -> None:
    assert peak_concurrent({"P0": [(5.0, 5.0)], "P1": [(7.0, 6.0)]}) == (0, None, 0.0)
    assert peak_concurrent({}) == (0, None, 0.0)


@pytest.mark.parametrize("order", [("P0", "P1"), ("P1", "P0")])
def test_the_peak_does_not_depend_on_the_order_the_panels_are_given_in(
    order: tuple[str, str],
) -> None:
    spans = {"P0": [(0.0, 5.0), (5.0, 9.0)], "P1": [(5.0, 7.0)]}
    assert peak_concurrent({k: spans[k] for k in order}) == (2, 5.0, 11.0)

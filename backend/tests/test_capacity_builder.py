"""E2 (rule 234) — the capacity comparison over a hand-checkable mine: every
expected day, quantity and amount below is computed by hand from
``tests.capacity_support`` (two Longhole stopes that are both ready on day
45), never read back from the builder.

    baseline     A  PREP 45–50  STOPING 50–60  MUCKING 60–70  BACKFILL 70–75  CURE 75–80
                 B  PREP 45–50  STOPING 50–65  MUCKING 65–75  BACKFILL 75–85  CURE 85–95
    1/1/1/1      B  PREP 50–55  STOPING 60–75  MUCKING 75–85  BACKFILL 85–95  CURE 95–105

FAST: pure builder calls, no store."""

from __future__ import annotations

import ast
import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from minegen.analysis.capacity.builder import (
    build_capacity,
    build_capacity_baseline,
    evaluate_capacity,
)
from minegen.analysis.capacity.detail import (
    STATE_BOUNDARY,
    cycle_releases,
    state_boundaries,
    task_rows,
)
from minegen.analysis.capacity.models import (
    CAPACITY_LIMIT_MAX,
    CapacityPayload,
    CapacityRequest,
)
from minegen.analysis.capacity.statistics import (
    backlog,
    binding_path,
    max_concurrent,
    yearly_quantities,
)
from minegen.analysis.integrity import AnalysisSourceInconsistentError
from minegen.core.enums import MiningMethodType, ObjectState
from minegen.scheduling.models import TimelinePayload
from tests import analysis_support as fx
from tests.capacity_support import (
    FRONTEND_FIXTURE,
    HAND_CONSTRAINED,
    HAND_END_DAY,
    HAND_WINDOWS,
    frontend_fixture,
    hand_inputs,
    hand_timeline,
    request,
)

CHAIN = ("PREP", "STOPING", "MUCKING", "BACKFILL", "CURE")


def dump(payload: Any) -> dict[str, Any]:
    doc: dict[str, Any] = payload.model_dump(mode="json", by_alias=True)
    return doc


def compared(*limits: int, **kw: Any) -> dict[str, Any]:
    return dump(build_capacity(hand_inputs(**kw), request(*limits)))


# --------------------------------------------------------------------------- #
# the request
# --------------------------------------------------------------------------- #

GOOD = {
    "policy": "FIFO_NONPREEMPTIVE_V1",
    "limits": {"preparation": 2, "stoping": 2, "mucking": 2, "backfill": 1},
}


def _with(path: tuple[str, ...], value: Any) -> dict[str, Any]:
    doc = copy.deepcopy(GOOD)
    target: Any = doc
    for key in path[:-1]:
        target = target[key]
    if value is _DROP:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return doc


_DROP = object()


def test_the_example_request_is_accepted_and_every_field_is_required() -> None:
    parsed = CapacityRequest.model_validate(GOOD)
    assert parsed.limits.model_dump() == GOOD["limits"]
    assert CapacityRequest.model_validate(_with(("limits", "backfill"), CAPACITY_LIMIT_MAX))
    assert CAPACITY_LIMIT_MAX == 1_000_000


@pytest.mark.parametrize(
    "bad",
    [
        _with(("limits", "backfill"), 0),
        _with(("limits", "backfill"), -1),
        _with(("limits", "backfill"), True),
        _with(("limits", "backfill"), "2"),
        _with(("limits", "backfill"), 1.0),
        _with(("limits", "backfill"), 1.5),
        _with(("limits", "backfill"), None),
        _with(("limits", "backfill"), CAPACITY_LIMIT_MAX + 1),
        _with(("limits", "backfill"), _DROP),
        _with(("limits", "preparation"), _DROP),
        _with(("limits", "hauling"), 1),
        _with(("limits",), _DROP),
        _with(("limits",), None),
        _with(("policy",), _DROP),
        _with(("policy",), None),
        _with(("policy",), "FIFO"),
        _with(("policy",), "PRIORITY_V2"),
        _with(("unlimited",), True),
        {},
    ],
)
def test_a_request_that_is_not_four_positive_integers_and_the_policy_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError):
        CapacityRequest.model_validate(bad)


# --------------------------------------------------------------------------- #
# the baseline description (GET)
# --------------------------------------------------------------------------- #


def test_the_baseline_description_of_the_hand_mine() -> None:
    doc = dump(build_capacity_baseline(hand_inputs()))
    assert doc["status"] == "AVAILABLE" and doc["reason"] is None
    assert doc["label"] == "BASELINE SCHEDULE — PRECEDENCE ONLY, NO LIMIT APPLIED"
    assert doc["policies"] == ["FIFO_NONPREEMPTIVE_V1"]
    assert (doc["limitMin"], doc["limitMax"]) == (1, 1_000_000)
    assert doc["method"] == "LONGHOLE_OPEN_STOPING"
    assert doc["fillCycleMode"] is None and doc["unitKind"] == "STOPE"
    assert (doc["taskCount"], doc["productionTaskCount"]) == (15, 10)
    assert doc["quantities"] == {
        "stopedTonnes": 4000.0,
        "muckedTonnes": 4000.0,
        "backfillM3": 1600.0,
    }
    # A and B prepare together, stope together 50–60, muck together 65–70;
    # A's backfill ends on day 75 exactly when B's starts (half-open: 1)
    assert [(r["group"], r["baselineMaxConcurrent"], r["taskCount"]) for r in doc["groups"]] == [
        ("preparation", 2, 2),
        ("stoping", 2, 2),
        ("mucking", 2, 2),
        ("backfill", 1, 2),
    ]
    assert all(r["applicable"] for r in doc["groups"])
    schedule = fx.scenario().schedule
    assert [(r["unitRate"], r["rateUnit"]) for r in doc["groups"]] == [
        (None, None),
        (schedule.stoping_tonnes_per_day, "t/day"),
        (schedule.mucking_tonnes_per_day, "t/day"),
        (schedule.backfill_m3_per_day, "m3/day"),
    ]
    assert doc["rates"]["preparationBasis"] == "PER_UNIT"
    assert doc["rates"]["maxConcurrentPanels"] is None
    assert doc["milestones"] == {
        "firstStopingStart": 50.0,
        "firstMuckingEnd": 70.0,
        "lastMuckingEnd": 75.0,
        "lastBackfillEnd": 85.0,
        "lastCureEnd": 95.0,
        "endDay": 95.0,
        "daysAfterLastMucking": 20.0,
    }
    assert doc["muckedTonnesPerYear"] == pytest.approx(4000.0 * 365.0 / 95.0, rel=1e-12)
    assert doc["notApplicable"] == {
        "backlog.maxUnfilledCycles": "fill cycles exist under PANEL_LIFT_V2 only"
    }
    assert doc["sources"]["timelineRevision"] == "tl-rev"


# --------------------------------------------------------------------------- #
# the comparison, by hand
# --------------------------------------------------------------------------- #


def test_one_unit_of_everything_makes_b_wait_for_a() -> None:
    doc = compared(1, 1, 1, 1)
    assert doc["status"] == "AVAILABLE"
    assert doc["label"] == "CAPACITY COMPARISON — NOT THE BASELINE SCHEDULE"
    assert doc["policy"] == "FIFO_NONPREEMPTIVE_V1"
    assert doc["limits"] == {"preparation": 1, "stoping": 1, "mucking": 1, "backfill": 1}
    assert doc["baseline"]["milestones"]["endDay"] == 95.0
    assert doc["constrained"]["milestones"] == {
        "firstStopingStart": 50.0,
        "firstMuckingEnd": 70.0,
        "lastMuckingEnd": 85.0,
        "lastBackfillEnd": 95.0,
        "lastCureEnd": 105.0,
        "endDay": 105.0,
        "daysAfterLastMucking": 20.0,
    }
    # constrained − baseline, always
    delta = doc["delta"]
    assert (delta["endDay"], delta["lastMuckingEnd"], delta["lastBackfillEnd"]) == (
        10.0,
        10.0,
        10.0,
    )
    assert (delta["firstStopingStart"], delta["firstMuckingEnd"]) == (0.0, 0.0)
    assert delta["daysAfterLastMucking"] == 0.0
    assert delta["muckedTonnesPerYear"] == pytest.approx(
        4000.0 * 365.0 / 105.0 - 4000.0 * 365.0 / 95.0, rel=1e-12
    )
    assert doc["verification"]["holds"] is True and doc["verification"]["problems"] == []
    assert len(doc["verification"]["checks"]) == 8
    assert doc["notModelled"] and doc["fillCycleMode"] is None


def test_resource_use_of_the_hand_mine() -> None:
    rows = {r["group"]: r for r in compared(1, 1, 1, 1)["groups"]}
    prep, stoping, mucking, fill = (
        rows[g] for g in ("preparation", "stoping", "mucking", "backfill")
    )
    # B's preparation waits 5 days for the one crew; its stoping is ready on
    # day 55 and waits until A's ends on day 60
    assert (prep["waitedTaskCount"], prep["directWaitDaysTotal"], prep["directWaitDaysMax"]) == (
        1,
        5.0,
        5.0,
    )
    assert prep["longestWaitTaskId"] == "TASK:PREP:STOPE:B"
    assert (stoping["waitedTaskCount"], stoping["directWaitDaysTotal"]) == (1, 5.0)
    assert stoping["longestWaitTaskId"] == "TASK:STOPING:STOPE:B"
    # from then on B follows its own chain: nothing else waits
    assert (mucking["waitedTaskCount"], mucking["longestWaitTaskId"]) == (0, None)
    assert (fill["waitedTaskCount"], fill["directWaitDaysMax"]) == (0, 0.0)
    assert [r["busySlotDays"] for r in (prep, stoping, mucking, fill)] == [10.0, 25.0, 20.0, 15.0]
    assert [r["baselineMaxConcurrent"] for r in (prep, stoping, mucking, fill)] == [2, 2, 2, 1]
    assert [r["constrainedMaxConcurrent"] for r in (prep, stoping, mucking, fill)] == [1, 1, 1, 1]
    assert [r["slotsUsed"] for r in (prep, stoping, mucking, fill)] == [1, 1, 1, 1]
    # occupancy = busy slot-days ÷ (limit × days from the first production
    # PREP (day 45) to the end (day 105))
    assert all(r["occupancyPeriodDays"] == 60.0 for r in rows.values())
    assert [r["occupancy"] for r in (prep, stoping, mucking, fill)] == pytest.approx(
        [10 / 60, 25 / 60, 20 / 60, 15 / 60], rel=1e-12
    )
    # the fixture's tasks record a rate of 1 per day: one task at once = 1
    assert stoping["constrainedMaxRate"] == 1.0 and prep["constrainedMaxRate"] is None
    # with two units the same busy days are spread over twice the supply
    two = {r["group"]: r for r in compared(2, 2, 2, 2)["groups"]}
    assert two["stoping"]["occupancy"] == pytest.approx(25 / (2 * 50), rel=1e-12)
    assert two["stoping"]["occupancyPeriodDays"] == 50.0


def test_the_binding_path_adds_up_to_the_end_day() -> None:
    path = compared(1, 1, 1, 1)["bindingPath"]
    # CURE B ← BACKFILL B ← MUCKING B ← STOPING B ← (its unit) STOPING A ←
    # PREP A ← CROSSCUT ← DRIFT ← LEVEL_ACCESS ← RAMP:1
    assert path["targetTaskId"] == "TASK:CURE:STOPE:B" and path["endDay"] == 105.0
    assert path["taskCount"] == 10
    assert path["daysByCategory"] == {
        "development": 45.0,
        "preparation": 5.0,
        "stoping": 25.0,
        "mucking": 10.0,
        "backfill": 10.0,
        "cure": 10.0,
    }
    assert sum(path["daysByCategory"].values()) == path["endDay"]
    # B's 5-day wait IS A's stoping on the path — it is not added again
    assert path["unitLinks"] == {"preparation": 0, "stoping": 1, "mucking": 0, "backfill": 0}
    assert path["reconciles"] is True
    # without a binding limit the path is the original critical chain
    free = compared(2, 2, 2, 2)["bindingPath"]
    assert free["endDay"] == 95.0 and sum(free["unitLinks"].values()) == 0


def test_the_unfilled_backlog_of_the_hand_mine() -> None:
    doc = compared(1, 1, 1, 1)
    # baseline: A is unfilled on [70, 75), B on [75, 85) — one at a time;
    # 400 m³ from day 70, drained by day 75, then B's 1 200 m³ on day 75
    assert doc["baseline"]["backlog"] == {
        "objectCount": 2,
        "maxUnfilledObjects": 1,
        "maxUnfilledObjectsDay": 70.0,
        "maxWaitBeforeFillDays": 0.0,
        "maxWaitBeforeFillObjectId": "STOPE:A",
        "maxUnfilledVolumeM3": 1200.0,
        "maxUnfilledVolumeDay": 75.0,
        "totalVolumeM3": 1600.0,
        "residualVolumeM3": 0.0,
        "maxUnfilledCycles": None,
        "maxUnfilledCyclesDay": None,
    }
    after = doc["constrained"]["backlog"]
    assert (after["maxUnfilledObjects"], after["maxUnfilledVolumeM3"]) == (1, 1200.0)
    assert after["maxUnfilledVolumeDay"] == 85.0 and after["residualVolumeM3"] == 0.0
    assert doc["delta"]["maxUnfilledObjects"] == 0 and doc["delta"]["maxUnfilledVolumeM3"] == 0.0


def test_quantities_per_year_and_totals_do_not_change() -> None:
    doc = compared(1, 1, 1, 1)
    assert doc["quantities"] == {
        "stopedTonnes": 4000.0,
        "muckedTonnes": 4000.0,
        "backfillM3": 1600.0,
    }
    assert len(doc["yearly"]) == 1
    year = doc["yearly"][0]
    assert (year["year"], year["startDay"]) == (1, 0.0)
    whole = {"stopedTonnes": 4000.0, "muckedTonnes": 4000.0, "backfilledM3": 1600.0}
    assert year["baseline"] == pytest.approx(whole) and year["constrained"] == pytest.approx(whole)
    assert year["baselinePartial"] is True and year["constrainedPartial"] is True


def _hand_npv(
    stoping_b: tuple[float, float], mucking_b: tuple[float, float], end_day: float
) -> float:
    """The documented convention, recomputed here: every amount is spread
    linearly over its task's days into 30-day buckets (the last one closed
    at the end day), capital sits in bucket 0, and each bucket's net is
    discounted at its midpoint with a 365.25-day year at 10 %."""
    flows = [
        (0.0, 20.0, -1000.0),  # RAMP:1  100 m × 10
        (20.0, 30.0, -500.0),  # RAMP:2   50 m × 10
        (20.0, 30.0, -240.0),  # LEVEL_ACCESS 30 m × 8
        (30.0, 40.0, -240.0),  # DRIFT    40 m × 6
        (40.0, 45.0, -50.0),  # CROSSCUT 10 m × 5
        (50.0, 60.0, -2000.0),  # A stoping: 1 000 t × 2
        (*stoping_b, -6000.0),  # B stoping: 3 000 t × 2
        (60.0, 70.0, 5000.0 - 1000.0),  # A mucking: revenue 5/t − processing 1/t
        (*mucking_b, 15000.0 - 3000.0),  # B mucking
        (0.0, end_day, -10.0 * end_day),  # fixed operating cost
    ]
    count = math.ceil(end_day / 30.0)
    net = [0.0] * count
    net[0] -= 500.0  # initial capital
    for start, end, amount in flows:
        for index in range(count):
            low = max(start, index * 30.0)
            high = min(end, (index + 1) * 30.0 if index < count - 1 else math.inf)
            if high > low:
                net[index] += amount * (high - low) / (end - start)
    return math.fsum(n / 1.1 ** ((k + 0.5) * 30.0 / 365.25) for k, n in enumerate(net))


def test_economics_differ_by_the_fixed_cost_of_the_added_days_only() -> None:
    doc = compared(1, 1, 1, 1)
    money = doc["economics"]
    assert money["availability"] == "AVAILABLE" and money["quantityCostsIdentical"] is True
    assert money["fixedOperatingCostPerDay"] == 10.0 and money["expectedFixedCostDelta"] == 100.0
    base, moved = doc["baseline"]["economics"], doc["constrained"]["economics"]
    # by hand (``analysis_support.config_doc``): development 150·10 + 30·8 +
    # 40·6 + 10·5, mining 2/t, processing 1/t, revenue 5/t; the backfill rate
    # of the ledger is the Cut & Fill one — a Longhole fill carries no cost
    for side in (base, moved):
        assert side["developmentCost"] == 2030.0
        assert side["productionMiningCost"] == 8000.0
        assert side["processingCost"] == 4000.0
        assert side["backfillCost"] == 0.0
        assert side["initialCapitalCost"] == 500.0
        assert side["totalRevenue"] == 20000.0
    assert (base["fixedOperatingCost"], moved["fixedOperatingCost"]) == (950.0, 1050.0)
    assert base["undiscountedNetCashflow"] == pytest.approx(4520.0, abs=1e-9)
    assert moved["undiscountedNetCashflow"] == pytest.approx(4420.0, abs=1e-9)
    delta = doc["delta"]
    assert delta["fixedOperatingCost"] == pytest.approx(100.0, abs=1e-9)
    # the undiscounted difference is the fixed-cost difference with the sign turned
    assert delta["undiscountedNetCashflow"] == pytest.approx(-100.0, abs=1e-9)
    # the NPV is rebuilt from the cashflow buckets of each set of days
    assert base["npv"] == pytest.approx(_hand_npv((50.0, 65.0), (65.0, 75.0), 95.0), abs=1e-9)
    assert moved["npv"] == pytest.approx(_hand_npv((60.0, 75.0), (75.0, 85.0), 105.0), abs=1e-9)
    assert delta["npv"] == pytest.approx(moved["npv"] - base["npv"], abs=1e-9)
    assert delta["npv"] != pytest.approx(delta["undiscountedNetCashflow"], abs=1.0)


def test_a_zero_discount_rate_makes_the_npv_difference_the_fixed_cost_difference() -> None:
    config = {**fx.config_doc(), "annualDiscountRate": 0.0}
    doc = compared(1, 1, 1, 1, config=config)
    assert doc["economics"]["annualDiscountRate"] == 0.0
    assert doc["baseline"]["economics"]["npv"] == pytest.approx(4520.0, abs=1e-9)
    assert doc["delta"]["npv"] == pytest.approx(-100.0, abs=1e-9)


def test_without_economics_the_schedule_is_compared_and_the_money_is_not_available() -> None:
    doc = compared(1, 1, 1, 1, economics=False)
    assert doc["status"] == "AVAILABLE" and doc["delta"]["endDay"] == 10.0
    assert doc["economics"]["availability"] == "NOT_CONFIGURED"
    assert doc["economics"]["reason"] == "Planning economics is not configured."
    assert doc["baseline"]["economics"] is None and doc["constrained"]["economics"] is None
    assert doc["delta"]["npv"] is None and doc["delta"]["fixedOperatingCost"] is None
    assert doc["economics"]["expectedFixedCostDelta"] is None


# --------------------------------------------------------------------------- #
# E2-05 — limits that do not bind return the baseline itself
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("limits", [(2, 2, 2, 1), (2, 2, 2, 2), (7, 9, 8, 1_000_000)])
def test_e2_05_limits_at_or_above_the_baseline_concurrency_change_nothing(
    limits: tuple[int, int, int, int],
) -> None:
    evaluation = evaluate_capacity(hand_inputs(), request(*limits))
    assert evaluation.problem is not None and evaluation.assigned is not None
    doc = dump(evaluation.payload)
    constrained = {tid: (a.start_day, a.end_day) for tid, a in evaluation.assigned.items()}
    assert constrained == dict(evaluation.problem.baseline)
    assert doc["constrained"] == doc["baseline"]
    assert all(value in (0, 0.0) for value in doc["delta"].values())
    assert all(r["waitedTaskCount"] == 0 for r in doc["groups"])
    assert doc["economics"]["expectedFixedCostDelta"] == 0.0
    # state boundaries and every amount are the baseline's own
    assert state_boundaries(evaluation.problem, constrained) == dict(
        evaluation.problem.baseline_transitions
    )


# --------------------------------------------------------------------------- #
# the per-task detail and the re-derived states
# --------------------------------------------------------------------------- #


def test_task_rows_carry_both_windows_and_separate_the_wait_from_the_shift() -> None:
    evaluation = evaluate_capacity(hand_inputs(), request(1, 1, 1, 1))
    assert evaluation.problem is not None and evaluation.assigned is not None
    rows = {r["taskId"]: r for r in task_rows(evaluation.problem, evaluation.assigned)}
    assert len(rows) == 15 and list(rows) == sorted(rows)
    for stope, expected in HAND_CONSTRAINED.items():
        for name, window, before in zip(CHAIN, expected, HAND_WINDOWS[stope], strict=True):
            row = rows[f"TASK:{name}:{stope}"]
            assert (row["startDay"], row["endDay"]) == window, row["taskId"]
            assert (row["baselineStartDay"], row["baselineEndDay"]) == before
            assert row["shiftDays"] == window[0] - before[0]
    stoping_b = rows["TASK:STOPING:STOPE:B"]
    # shifted 10 days against the baseline, of which 5 are its own wait for
    # a unit; the other 5 it inherited from its preparation
    assert (stoping_b["shiftDays"], stoping_b["directWaitDays"], stoping_b["readyDay"]) == (
        10.0,
        5.0,
        55.0,
    )
    assert stoping_b["slotPredecessor"] == "TASK:STOPING:STOPE:A"
    assert stoping_b["slotPredecessorEndDay"] == 60.0
    assert stoping_b["latestDependency"] == "TASK:PREP:STOPE:B"
    mucking_b = rows["TASK:MUCKING:STOPE:B"]
    assert (mucking_b["shiftDays"], mucking_b["directWaitDays"]) == (10.0, 0.0)
    # development: no resource, not moved
    for row in rows.values():
        if row["development"]:
            assert row["group"] is None and row["slot"] is None and row["shiftDays"] == 0.0
            assert (row["startDay"], row["endDay"]) == (
                row["baselineStartDay"],
                row["baselineEndDay"],
            )
    assert rows["TASK:CURE:STOPE:B"]["group"] is None


def test_states_are_re_derived_from_the_constrained_task_boundaries() -> None:
    evaluation = evaluate_capacity(hand_inputs(), request(1, 1, 1, 1))
    assert evaluation.problem is not None and evaluation.assigned is not None
    constrained = {tid: (a.start_day, a.end_day) for tid, a in evaluation.assigned.items()}
    states = state_boundaries(evaluation.problem, constrained)
    assert states["STOPE:B"] == (
        ("DEVELOPING", 50.0),
        ("ACTIVE", 60.0),
        ("MINED", 75.0),
        ("VOID", 85.0),
        ("BACKFILLED", 95.0),
        ("CLOSED", 105.0),
    )
    # A did not move; the baseline's own transitions are untouched
    assert states["STOPE:A"] == evaluation.problem.baseline_transitions["STOPE:A"]
    assert evaluation.problem.baseline_transitions["STOPE:B"][-1] == ("CLOSED", 95.0)
    assert cycle_releases(evaluation.problem, constrained) == {}
    # every state of the product has a registered boundary
    assert set(STATE_BOUNDARY) == {s.value for s in ObjectState} - {"NOT_BUILT", "PLANNED"}


def test_the_payload_keeps_the_planning_vocabulary() -> None:
    """Rule 198: the analysis payload never says resource, reserve,
    recoverable, proven, economic grade or optimized schedule — the comparison
    speaks of operation groups, units and limits."""
    documents = (
        build_capacity_baseline(hand_inputs()),
        build_capacity(hand_inputs(), request(1, 1, 1, 1)),
        build_capacity(fx.inputs(with_timeline=False), request(1, 1, 1, 1)),
    )
    forbidden = ("resource", "reserve", "recoverable", "proven", "economic grade", "optimi")
    for document in documents:
        text = document.model_dump_json(by_alias=True).lower()
        for word in forbidden:
            assert word not in text, word
    for name in sorted(CAPACITY.glob("*.py")):
        fields = name.read_text(encoding="utf-8").lower()
        assert "resource" not in fields and "reserve" not in fields, name.name


def test_the_response_is_not_a_timeline() -> None:
    """The comparison can never be read as a schedule artifact."""
    doc = compared(1, 1, 1, 1)
    assert not {"tasks", "developments", "stopes", "startDay", "sourceRevision"} & set(doc)
    with pytest.raises(ValidationError):
        TimelinePayload.model_validate(doc)
    assert not any(issubclass(CapacityPayload, base) for base in (TimelinePayload,))


# --------------------------------------------------------------------------- #
# refusals
# --------------------------------------------------------------------------- #


def test_missing_sources_are_not_available_with_the_analysis_own_reason() -> None:
    for kw, needle in (
        ({"with_timeline": False}, "schedule (timeline.json not generated)"),
        ({"with_stopes": False}, "production (stopes.json not generated)"),
        ({"world_generated": False}, "world not generated"),
    ):
        inputs = fx.inputs(timeline=hand_timeline(), **kw)
        if kw == {"with_stopes": False}:
            inputs = fx.inputs(timeline=hand_timeline(), with_stopes=False, with_timeline=False)
        doc = dump(build_capacity(inputs, request(1, 1, 1, 1)))
        assert doc["status"] == "NOT_AVAILABLE" and needle in doc["reason"], doc["reason"]
        assert doc["reason"].startswith("SOURCE_NOT_AVAILABLE")
        assert doc["baseline"] is None and doc["constrained"] is None and doc["groups"] == []
        # the limits that were asked are echoed; nothing of an older result is
        assert doc["limits"] == {"preparation": 1, "stoping": 1, "mucking": 1, "backfill": 1}
        described = dump(build_capacity_baseline(inputs))
        assert described["status"] == "NOT_AVAILABLE" and needle in described["reason"]
        assert described["groups"] == [] and described["limitMax"] == 1_000_000


def test_a_baseline_that_waits_for_something_its_dependencies_do_not_name_is_refused() -> None:
    """``analysis_support.timeline_doc`` starts B's preparation on day 70
    although its only predecessor ends on day 45: not rule 82's schedule."""
    with pytest.raises(AnalysisSourceInconsistentError, match="not the earliest start"):
        build_capacity(fx.inputs(), request(1, 1, 1, 1))
    with pytest.raises(AnalysisSourceInconsistentError, match="not the earliest start"):
        build_capacity_baseline(fx.inputs())


def test_state_timelines_that_do_not_follow_the_task_boundaries_are_refused() -> None:
    late = hand_timeline()
    late["stopes"][1]["transitions"][3]["day"] += 1.0  # VOID a day after the mucking ends
    with pytest.raises(AnalysisSourceInconsistentError, match=r"STOPE:B enters VOID on day 76\.0"):
        build_capacity(hand_inputs(timeline=late), request(1, 1, 1, 1))
    missing = hand_timeline()
    missing["stopes"] = missing["stopes"][:1]
    with pytest.raises(
        AnalysisSourceInconsistentError, match="do not cover the production objects"
    ):
        build_capacity(hand_inputs(timeline=missing), request(1, 1, 1, 1))
    unknown = hand_timeline()
    unknown["stopes"][0]["transitions"].insert(0, {"day": 0.0, "state": "NOT_BUILT"})
    with pytest.raises(AnalysisSourceInconsistentError, match="no task boundary is registered"):
        build_capacity(hand_inputs(timeline=unknown), request(1, 1, 1, 1))


def test_a_method_that_does_not_match_its_artifacts_is_the_analysis_own_refusal() -> None:
    inputs = hand_inputs(method=MiningMethodType.CUT_AND_FILL)
    with pytest.raises(AnalysisSourceInconsistentError):
        build_capacity(inputs, request(1, 1, 1, 1))


# --------------------------------------------------------------------------- #
# statistics, by hand
# --------------------------------------------------------------------------- #


def test_max_concurrent_uses_half_open_windows() -> None:
    assert max_concurrent([(0.0, 2.0), (2.0, 4.0)]) == (1.0, 0.0)
    assert max_concurrent([(0.0, 2.0), (1.0, 3.0), (1.5, 1.75)]) == (3.0, 1.5)
    assert max_concurrent([(1.0, 1.0)]) == (0.0, None)
    assert max_concurrent([]) == (0.0, None)
    assert max_concurrent([(0.0, 2.0), (1.0, 3.0)], [1000.0, 1500.0]) == (2500.0, 1.0)


def _evaluated(*limits: int) -> Any:
    evaluation = evaluate_capacity(hand_inputs(), request(*limits))
    assert evaluation.problem is not None and evaluation.assigned is not None
    return evaluation


def test_the_backlog_counts_an_object_until_its_fill_ends_and_drains_volume_linearly() -> None:
    problem = _evaluated(1, 1, 1, 1).problem
    # A mucked on day 10 and filled 12–14; B mucked on day 11 and filled 14–20
    windows = dict(problem.baseline)
    windows["TASK:MUCKING:STOPE:A"] = (0.0, 10.0)
    windows["TASK:BACKFILL:STOPE:A"] = (12.0, 14.0)
    windows["TASK:MUCKING:STOPE:B"] = (1.0, 11.0)
    windows["TASK:BACKFILL:STOPE:B"] = (14.0, 20.0)
    got = backlog(problem, windows)
    assert got is not None
    # A on [10, 14), B on [11, 20): both from day 11 — an object being filled counts
    assert (got["maxUnfilledObjects"], got["maxUnfilledObjectsDay"]) == (2, 11.0)
    # 400 m³ on day 10, 1 600 m³ on day 11; A drains 200 m³/day from day 12
    assert (got["maxUnfilledVolumeM3"], got["maxUnfilledVolumeDay"]) == (1600.0, 11.0)
    assert (got["maxWaitBeforeFillDays"], got["maxWaitBeforeFillObjectId"]) == (3.0, "STOPE:B")
    assert got["residualVolumeM3"] == pytest.approx(0.0, abs=1e-9)
    assert got["totalVolumeM3"] == 1600.0


def test_quantities_are_spread_over_365_day_years() -> None:
    problem = _evaluated(1, 1, 1, 1).problem
    windows = dict(problem.baseline)
    # A's 1 000 t stoped over days 300–430: 65 of 130 days in each year
    windows["TASK:STOPING:STOPE:A"] = (300.0, 430.0)
    rows = yearly_quantities(problem, windows, 730.0)
    assert [r["year"] for r in rows] == [1, 2] and [r["partial"] for r in rows] == [False, False]
    assert rows[0]["stopedTonnes"] == pytest.approx(500.0 + 3000.0, rel=1e-12)
    assert rows[1]["stopedTonnes"] == pytest.approx(500.0, rel=1e-12)
    assert math.fsum(r["stopedTonnes"] for r in rows) == pytest.approx(4000.0, rel=1e-12)
    partial = yearly_quantities(problem, windows, 731.0)
    assert [r["partial"] for r in partial] == [False, False, True]
    assert partial[2]["endDay"] == 731.0


def test_the_binding_path_prefers_the_original_dependency_on_a_tie() -> None:
    evaluation = _evaluated(1, 1, 1, 1)
    path = binding_path(evaluation.problem, evaluation.assigned)
    assert path["sumOfCategories"] + path["startDayOfFirstTask"] == path["endDay"] == 105.0
    # under 2/2/2/1 B's backfill is ready on day 75, exactly when A's ends on
    # the one unit: the tie is the ORIGINAL dependency (B's mucking), so no
    # resource link is counted
    tied = _evaluated(2, 2, 2, 1)
    assert tied.assigned["TASK:BACKFILL:STOPE:B"].slot_predecessor == "TASK:BACKFILL:STOPE:A"
    assert tied.assigned["TASK:BACKFILL:STOPE:B"].direct_wait_days == 0.0
    assert binding_path(tied.problem, tied.assigned)["unitLinks"]["backfill"] == 0


def test_hand_fixture_end_day() -> None:
    assert max(w[1] for rows in HAND_WINDOWS.values() for w in rows) == HAND_END_DAY


def test_the_frontend_fixture_is_the_real_response() -> None:
    """``frontend/src/components/panels/capacity.fixture.json`` is what the
    panel tests render: it must be the API's own serialization of the hand
    mine, so the frontend types and texts can never be tested against a shape
    the backend does not emit (regenerate: ``python -m tests.capacity_support``)."""
    stored = json.loads(FRONTEND_FIXTURE.read_text(encoding="utf-8"))
    assert stored == frontend_fixture()


# --------------------------------------------------------------------------- #
# the boundary of the package
# --------------------------------------------------------------------------- #

SRC = Path(__file__).resolve().parents[1] / "src" / "minegen"
CAPACITY = SRC / "analysis" / "capacity"


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_the_calculation_has_no_api_file_or_geometry_code() -> None:
    """Pure calculation: no FastAPI, no file or network I/O, no world /
    orebody / geometry code and no service — the service hands it a bound
    snapshot and nothing here can write."""
    forbidden = (
        "fastapi",
        "starlette",
        "pathlib",
        "os",
        "io",
        "json",
        "shutil",
        "tempfile",
        "numpy",
        "minegen.api",
        "minegen.services",
        "minegen.world",
        "minegen.geometry",
        "minegen.design",
        "minegen.layout",
        "minegen.levels",
        "minegen.exchange",
        "minegen.adapters",
        "minegen.export",
        "minegen.demos",
    )
    modules = sorted(CAPACITY.glob("*.py"))
    assert {m.stem for m in modules} == {
        "__init__",
        "builder",
        "detail",
        "models",
        "projection",
        "queue",
        "statistics",
        "verify",
    }
    for module in modules:
        for name in _imports(module):
            assert not any(name == f or name.startswith(f + ".") for f in forbidden), (
                module.name,
                name,
            )
        source = module.read_text(encoding="utf-8")
        assert "open(" not in source and ".write_" not in source, module.name
    # the queue and its checker are the innermost layer: the standard library
    # and the shared day tolerance only
    assert _imports(CAPACITY / "queue.py") <= {
        "__future__",
        "heapq",
        "collections.abc",
        "dataclasses",
        "typing",
    }
    assert _imports(CAPACITY / "verify.py") <= {
        "__future__",
        "collections.abc",
        "minegen.analysis.capacity.queue",
        "minegen.scheduling.integrity",
    }


def test_only_the_analysis_service_and_its_router_reach_the_comparison() -> None:
    """The schedule builder, the 4D scene, MineExchange, the AnyLogic adapter
    and the demos never see a constrained day: nothing outside the package
    imports it except the read-only service and its router."""
    users = sorted(
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if CAPACITY not in path.parents
        and any(name.startswith("minegen.analysis.capacity") for name in _imports(path))
    )
    assert users == ["api/analysis.py", "services/analysis_service.py"]
    # and the baseline's own solver and contracts are not touched by it
    for name in ("scheduling/builder.py", "scheduling/integrity.py", "analysis/integrity.py"):
        assert "capacity" not in (SRC / name).read_text(encoding="utf-8").lower(), name


def test_the_service_methods_are_read_only_by_construction() -> None:
    """Each capacity method of the service is: take the bound snapshot,
    compute, check that nothing moved, return. It calls nothing else — in
    particular nothing that writes, saves or invalidates."""
    tree = ast.parse((SRC / "services" / "analysis_service.py").read_text(encoding="utf-8"))
    methods = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("capacity")
    }
    assert sorted(methods) == ["capacity", "capacity_baseline", "capacity_evaluation"]
    calls = {
        name: sorted(
            call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
        )
        for name, node in methods.items()
    }
    assert calls == {
        "capacity": ["capacity_evaluation"],
        "capacity_baseline": ["_bound_inputs", "_verify_unmoved", "build_capacity_baseline"],
        "capacity_evaluation": ["_bound_inputs", "_verify_unmoved", "evaluate_capacity"],
    }

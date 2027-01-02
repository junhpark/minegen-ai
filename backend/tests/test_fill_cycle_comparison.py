"""Acceptance B2 — the fill-cycle comparison on ONE mine
(``POST …/analysis/fill-cycle-comparison``), on mines built through the API.

The session's ``cut_fill_v1`` and ``cut_fill_v2`` mines are the SAME scenario
but for the fill cycle, each generated and stored by the product on its own.
That makes them each other's independent answer: what the comparison says the
other fill cycle WOULD give on one mine must be what the other mine's own
stored files say it DID give — schedule facts, quantities and economics.

The two guards are driven by standing in for the generator: an engine that no
longer reproduces the stored files (guard 1) and an "other side" that is not
the same mine item by item although its totals are (guard 2).

Mines: the session's ``evaluation_mines`` (never changed); a test that changes
a file works on ``copy_of``. Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from minegen.analysis import fill_cycle_comparison as module
from minegen.mining.models import CutFillPayload
from tests.evaluation_support import Mine, Mines, copy_of, state, unchanged
from tests.test_capacity_api import FILL

COMPARISON = "/analysis/fill-cycle-comparison"
V1: dict[str, Any] = {"mode": "PER_CUT_V1"}
V2: dict[str, Any] = dict(FILL)
#: the same fill cycle, its numbers written as whole numbers
V2_WHOLE: dict[str, Any] = {
    "mode": "PANEL_LIFT_V2",
    "preparationDaysPerCycle": int(FILL["preparationDaysPerCycle"]),
    "maxCycleStrikeM": int(FILL["maxCycleStrikeM"]),
}
#: mine → (the other fill cycle, the mine that was BUILT with it)
DIRECTIONS = {"cut_fill_v1": (V2, "cut_fill_v2"), "cut_fill_v2": (V1, "cut_fill_v1")}


def _compare(mine: Mine, body: dict[str, Any]) -> Any:
    return mine.client.post(mine.url(COMPARISON), json=body)


def _code(response: Any) -> Any:
    return response.json()["detail"]["code"]


def _facts(mine: Mine) -> dict[str, Any]:
    r = mine.client.get(mine.url("/analysis/schedule-facts"))
    assert r.status_code == 200 and r.json()["availability"] == "AVAILABLE", r.text[:300]
    return r.json()["facts"]


def _summary(mine: Mine) -> dict[str, Any]:
    r = mine.client.get(mine.url("/analysis"))
    assert r.status_code == 200, r.text[:300]
    return r.json()["economics"]["summary"]


def _rate(mine: Mine, key: str) -> float:
    r = mine.client.get(mine.url("/analysis/economics-config"))
    assert r.status_code == 200, r.text[:300]
    return float(r.json()["config"][key])


def _discounted_fixed_cost(mine: Mine) -> float:
    """Σ fixed operating cost of a cashflow bucket / (1 + rate)^(midDay / 365.25),
    from the analysis of the mine as it was built and stored."""
    rate = _rate(mine, "annualDiscountRate")
    r = mine.client.get(mine.url("/analysis"))
    assert r.status_code == 200, r.text[:300]
    return math.fsum(
        b["fixedOperatingCost"] / (1.0 + rate) ** (0.5 * (b["startDay"] + b["endDay"]) / 365.25)
        for b in r.json()["economics"]["cashflow"]
    )


@pytest.mark.parametrize("name", sorted(DIRECTIONS))
def test_b2_the_other_fill_cycle_on_this_mine_is_the_mine_that_was_built_with_it(
    evaluation_mines: Mines, name: str
) -> None:
    mine = evaluation_mines[name]
    body, other_name = DIRECTIONS[name]
    other = evaluation_mines[other_name]
    with unchanged(mine):
        r = _compare(mine, body)
    assert r.status_code == 200, r.text[:300]
    got = r.json()
    assert (got["availability"], got["reason"]) == ("AVAILABLE", None)
    assert got["baselineReproduced"] is True and got["persisted"] is False
    baseline, alternative = got["baseline"], got["alternative"]
    assert (baseline["origin"], baseline["status"]) == ("STORED", "SUCCESS")
    assert (alternative["origin"], alternative["status"]) == ("IN_MEMORY", "SUCCESS")
    assert alternative["fillCycle"]["mode"] == body["mode"]

    # the stored side IS this mine's own schedule, and the other side is what
    # the other mine's own stored files say — facts, quantities and money
    assert baseline["facts"] == _facts(mine)
    assert alternative["facts"] == _facts(other)
    for side, built in ((baseline, mine), (alternative, other)):
        summary = _summary(built)
        assert side["economics"]["availability"] == "AVAILABLE"
        assert side["economics"]["planningNpv"] == summary["npv"]
        assert side["economics"]["undiscountedNetCashflow"] == summary["undiscountedNetCashflow"]
        assert side["economics"]["fixedOperatingCost"] == summary["fixedOperatingCost"]
        totals = built.client.get(built.url("/analysis/playback")).json()["totals"]
        assert side["productionTonnes"] == pytest.approx(totals["productionTonnes"], rel=1e-12)
        assert side["backfillM3"] == pytest.approx(totals["backfillM3"], rel=1e-12)
        assert side["cementedBackfillM3"] == pytest.approx(totals["cementedBackfillM3"], rel=1e-12)

    # the same mine: every item, and the same ore and fill on both sides
    same = got["sameMine"]
    assert same == {
        "equivalent": True,
        "cutIds": True,
        "cutGeometry": True,
        "cutTonnes": True,
        "backfillVolumes": True,
        "backfillCemented": True,
        "panelsAndLifts": True,
        "developmentTasks": True,
        "differences": [],
    }
    for key in ("productionTonnes", "backfillM3", "cementedBackfillM3"):
        assert baseline[key] == alternative[key]

    # the differences are the other side minus the stored one
    a, b, d = baseline["facts"], alternative["facts"], got["differences"]
    assert d["endDay"] == b["milestones"]["endDay"] - a["milestones"]["endDay"]
    assert d["endDay"] != 0.0
    assert d["lastDevelopmentDay"] == 0.0
    assert d["fillCycleCount"] == (
        b["fillCycles"]["fillCycleCount"] - a["fillCycles"]["fillCycleCount"]
    )
    assert d["planningNpv"] == (
        alternative["economics"]["planningNpv"] - baseline["economics"]["planningNpv"]
    )
    assert set(d["criticalPathDays"]) == set(a["criticalPath"]["daysByTaskType"]) | set(
        b["criticalPath"]["daysByTaskType"]
    )
    # the same tonnes and fill at the same rates: undiscounted, the two sides
    # differ by the fixed operating cost of the days between their ends, alone
    assert d["undiscountedNetCashflow"] == pytest.approx(-d["fixedOperatingCost"], rel=1e-9)
    assert d["fixedOperatingCost"] == pytest.approx(
        d["endDay"] * _rate(mine, "fixedOperatingCostPerDay"), rel=1e-9
    )
    # the Planning NPV difference in its two parts: the discounted fixed
    # operating cost (held against the cashflow buckets of each built mine)
    # and the timing of everything else
    discounted = {
        side["origin"]: _discounted_fixed_cost(built)
        for side, built in ((baseline, mine), (alternative, other))
    }
    for side in (baseline, alternative):
        assert side["economics"]["discountedFixedOperatingCost"] == pytest.approx(
            discounted[side["origin"]], rel=1e-12
        )
    assert d["planningNpvFromFixedCost"] == pytest.approx(
        -(discounted["IN_MEMORY"] - discounted["STORED"]), rel=1e-9
    )
    assert d["planningNpvFromFixedCost"] + d["planningNpvFromTiming"] == pytest.approx(
        d["planningNpv"], rel=1e-12
    )
    assert d["planningNpvFromTiming"] != 0.0
    assert state(mine) == evaluation_mines.built_state(name)


def test_b2_the_two_directions_are_each_others_opposite(evaluation_mines: Mines) -> None:
    forward = _compare(evaluation_mines["cut_fill_v1"], V2).json()
    back = _compare(evaluation_mines["cut_fill_v2"], V1).json()
    assert forward["baseline"]["facts"] == back["alternative"]["facts"]
    assert forward["alternative"]["facts"] == back["baseline"]["facts"]
    a, b = forward["differences"], back["differences"]
    assert a["endDay"] == -b["endDay"]
    assert a["fillCycleCount"] == -b["fillCycleCount"] != 0
    assert a["planningNpv"] == -b["planningNpv"]
    assert a["criticalPathDays"] == {k: -v for k, v in b["criticalPathDays"].items()}
    # a cut shares its preparation and its cure under PANEL_LIFT_V2: fewer cycles
    assert a["fillCycleCount"] < 0
    # the identity names the stored sources of each mine, never the other side
    assert forward["identity"] != back["identity"]
    assert forward["sources"]["productionRevision"] != back["sources"]["productionRevision"]


def test_b2_other_numbers_of_the_same_mode_are_a_comparison_too(evaluation_mines: Mines) -> None:
    mine = evaluation_mines["cut_fill_v2"]
    shorter = {**V2, "preparationDaysPerCycle": V2["preparationDaysPerCycle"] / 2}
    with unchanged(mine):
        got = _compare(mine, shorter).json()
    assert got["sameMine"]["equivalent"] is True
    assert got["alternative"]["fillCycle"] == shorter
    d = got["differences"]
    assert d["fillCycleCount"] == 0
    assert d["endDay"] < 0.0
    # every day the chain is shorter by is a preparation day
    assert d["endDay"] == pytest.approx(d["preparationDays"], rel=1e-12)
    assert d["cureDays"] == pytest.approx(0.0, abs=1e-6)


def test_b2_an_alternative_that_cannot_be_generated_is_a_failed_side(
    evaluation_mines: Mines,
) -> None:
    mine = evaluation_mines["cut_fill_v1"]
    with unchanged(mine):
        r = _compare(mine, {**V2, "maxCycleStrikeM": 1.0})
    assert r.status_code == 200, r.text[:300]
    got = r.json()
    assert got["availability"] == "AVAILABLE" and got["baselineReproduced"] is True
    assert got["baseline"]["facts"] == _facts(mine)
    failed = got["alternative"]
    assert (failed["origin"], failed["status"]) == ("IN_MEMORY", "FAILED")
    assert failed["failureReason"].startswith("FILL_CYCLE_STRIKE_LIMIT_EXCEEDED")
    assert failed["facts"] is None and failed["economics"] is None
    assert failed["productionTonnes"] is None
    assert got["sameMine"] is None and got["differences"] is None


def test_b2_requests_that_are_not_a_comparison_are_refused_and_write_nothing(
    evaluation_mines: Mines,
) -> None:
    v1, v2 = evaluation_mines["cut_fill_v1"], evaluation_mines["cut_fill_v2"]
    longhole = evaluation_mines["longhole"]
    with unchanged(v1), unchanged(v2), unchanged(longhole):
        # the fill cycle the mine is stored with
        for mine, body in ((v1, V1), (v2, V2)):
            r = _compare(mine, body)
            assert (r.status_code, _code(r)) == (422, "FILL_CYCLE_COMPARISON_INVALID"), r.text
            assert "stored with" in r.json()["detail"]["message"]
        # a mine without fill cycles
        r = _compare(longhole, V2)
        assert (r.status_code, _code(r)) == (422, "FILL_CYCLE_COMPARISON_INVALID"), r.text
        assert "LONGHOLE_OPEN_STOPING" in r.json()["detail"]["message"]
        # PANEL_LIFT_V2 without BOTH of its numbers, PER_CUT_V1 with one, and
        # numbers that are not a positive finite number
        for body in (
            {"mode": "PANEL_LIFT_V2"},
            {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 5.0},
            {"mode": "PANEL_LIFT_V2", "maxCycleStrikeM": 60.0},
            {"mode": "PER_CUT_V1", "preparationDaysPerCycle": 5.0},
            {**V2, "preparationDaysPerCycle": 0},
            {**V2, "maxCycleStrikeM": -1.0},
            {**V2, "maxCycleStrikeM": "wide"},
            {"mode": "PER_PANEL"},
            {},
            {**V2, "concurrency": 3},
        ):
            r = _compare(v1, body)
            assert (r.status_code, _code(r)) == (422, "VALIDATION_ERROR"), (body, r.text[:200])
        r = v1.client.post(
            v1.url(COMPARISON),
            content=b'{"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": NaN, '
            b'"maxCycleStrikeM": 60}',
            headers={"content-type": "application/json"},
        )
        assert r.status_code == 422, r.text[:200]
        r = v1.client.post(f"/api/v1/scenarios/no-such-mine{COMPARISON}", json=V2)
        assert (r.status_code, _code(r)) == (404, "SCENARIO_NOT_FOUND"), r.text[:200]


def test_b2_without_economics_the_schedules_are_compared_and_no_money_is_shown(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    bare = copy_of(evaluation_mines["cut_fill_v1"], tmp_path / "no-economics")
    try:
        (bare.root / "economics.json").unlink()
        with unchanged(bare):
            got = _compare(bare, V2).json()
        assert got["availability"] == "AVAILABLE" and got["sameMine"]["equivalent"] is True
        for side in (got["baseline"], got["alternative"]):
            assert side["economics"]["availability"] == "NOT_CONFIGURED"
            assert side["economics"]["planningNpv"] is None
            assert side["economics"]["undiscountedNetCashflow"] is None
        d = got["differences"]
        assert d["endDay"] < 0.0
        assert (d["planningNpv"], d["undiscountedNetCashflow"], d["fixedOperatingCost"]) == (
            None,
            None,
            None,
        )
        assert (d["planningNpvFromFixedCost"], d["planningNpvFromTiming"]) == (None, None)
    finally:
        bare.close()


def test_b2_without_a_schedule_there_is_nothing_to_compare(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    unscheduled = copy_of(evaluation_mines["cut_fill_v1"], tmp_path / "no-timeline")
    try:
        (unscheduled.derived / "timeline.json").unlink()
        with unchanged(unscheduled):
            r = _compare(unscheduled, V2)
        assert r.status_code == 200, r.text[:300]
        got = r.json()
        assert got["availability"] == "NOT_AVAILABLE"
        assert got["reason"] == "SOURCE_NOT_AVAILABLE: requires schedule"
        assert got["baseline"] is None and got["alternative"] is None
        assert got["baselineReproduced"] is None
    finally:
        unscheduled.close()


# --------------------------------------------------------------------------- #
# the two guards, with the generator stood in for
# --------------------------------------------------------------------------- #
def _move_one_tonne(production: CutFillPayload) -> CutFillPayload:
    """The same plan with one tonne moved from its first cut to its second:
    the total is what it was, two items are not."""
    first, second = production.cuts[0], production.cuts[1]
    cuts = [
        first.model_copy(update={"tonnes": first.tonnes - 1.0}),
        second.model_copy(update={"tonnes": second.tonnes + 1.0}),
        *production.cuts[2:],
    ]
    return production.model_copy(update={"cuts": cuts})


def test_b2_guard_1_stored_files_the_engine_does_not_reproduce_are_not_compared(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = evaluation_mines["cut_fill_v1"]
    real = module._generate
    calls: list[str] = []

    def drifted(scenario: Any, world: Any, inputs: Any, *more: Any) -> Any:
        production, timeline, failure = real(scenario, world, inputs, *more)
        calls.append("generate")
        assert production is not None
        return _move_one_tonne(production), timeline, failure

    monkeypatch.setattr(module, "_generate", drifted)
    with unchanged(mine):
        r = _compare(mine, V2)
    assert r.status_code == 200, r.text[:300]
    got = r.json()
    assert got["availability"] == "NOT_AVAILABLE"
    assert got["baselineReproduced"] is False
    assert "regenerate Production and Schedule" in got["reason"]
    # the stored side is still told; no other side was generated after the guard
    assert got["baseline"]["facts"] == _facts(mine)
    assert got["alternative"] is None and got["differences"] is None
    assert calls == ["generate"]


def test_b2_guard_2_equal_totals_over_other_cuts_are_not_the_same_mine(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = evaluation_mines["cut_fill_v1"]
    real = module._generate
    calls: list[str] = []
    totals: list[float] = []

    def other_mine(scenario: Any, world: Any, inputs: Any, *more: Any) -> Any:
        production, timeline, failure = real(scenario, world, inputs, *more)
        calls.append("generate")
        if len(calls) == 1:  # the stored fill cycle: as the engine gives it
            return production, timeline, failure
        assert production is not None
        moved = _move_one_tonne(production)
        totals.extend(math.fsum(c.tonnes for c in p.cuts) for p in (production, moved))
        return moved, timeline, failure

    monkeypatch.setattr(module, "_generate", other_mine)
    with unchanged(mine):
        got = _compare(mine, V2).json()
    assert calls == ["generate", "generate"]
    assert got["availability"] == "AVAILABLE" and got["baselineReproduced"] is True
    # the totals agree …
    assert totals[1] == pytest.approx(totals[0], rel=1e-12) and totals[0] > 0.0
    # … and the comparison is withheld, naming what differs: no other side is
    # priced or shown beside the stored one
    same = got["sameMine"]
    assert same["equivalent"] is False
    assert same["cutTonnes"] is False
    assert same["cutIds"] is True and same["backfillVolumes"] is True
    assert same["differences"] == ["the tonnes or the volume of a cut"]
    assert got["alternative"] is None and got["differences"] is None
    assert got["baseline"]["facts"] == _facts(mine)


# --------------------------------------------------------------------------- #
# B1 — why a panel waits, and what the chain that ends the schedule is made of
# --------------------------------------------------------------------------- #
def _captured(mine: Mine, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any]:
    """The fixed inputs and the stored world the service hands the pure
    comparison for this mine — taken from one real request."""
    from minegen.services import analysis_service

    seen: dict[str, Any] = {}
    real = analysis_service.compare_fill_cycles

    def spy(inputs: Any, load_world: Any, choice: Any, *more: Any) -> Any:
        seen["inputs"], seen["world"] = inputs, load_world()
        return real(inputs, lambda: seen["world"], choice, *more)

    monkeypatch.setattr(analysis_service, "compare_fill_cycles", spy)
    assert _compare(mine, V2).status_code == 200
    monkeypatch.undo()
    return seen["inputs"], seen["world"]


@pytest.mark.parametrize("mode", ["PER_CUT_V1", "PANEL_LIFT_V2"])
def test_b1_a_panel_waits_for_the_precedence_rules_and_the_chain_follows_them(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """``cut_fill.py`` against the schedule it produces, for 1, 2 and 3
    concurrent panels: the first preparation of panel ``k + N`` depends on the
    last cure of panel ``k`` and starts the day its last dependency ends
    (rule 82); fewer concurrent panels never end sooner; one panel at a time
    puts every stoping day on the chain that ends the schedule."""
    mine = evaluation_mines["cut_fill_v1"]
    inputs, world = _captured(mine, monkeypatch)
    scenario = inputs.analysis.scenario
    parameters = scenario.mining.method_parameters
    cycle = None if mode == "PER_CUT_V1" else module.FillCycleChoice(**V2).as_fill_cycle()
    seen: dict[int, Any] = {}
    for limit in (1, 2, 3):
        mining = scenario.mining.model_copy(
            update={
                "method_parameters": parameters.model_copy(
                    update={"max_concurrent_panels": limit, "fill_cycle": cycle}
                )
            }
        )
        production, timeline, failure = module._generate(
            scenario.model_copy(update={"mining": mining}), world, inputs
        )
        assert failure is None and production is not None and timeline is not None
        facts = module.schedule_facts(timeline, production)
        seen[limit] = facts
        assert facts.fill_cycles is not None
        concurrency = facts.fill_cycles.concurrency
        assert concurrency.declared_limit == limit
        assert concurrency.peak_occupied_panels <= limit
        assert facts.critical_path.reconciles
        assert facts.critical_path.gap_days == pytest.approx(0.0, abs=1e-6)

        # the rule itself, read back from the tasks
        tasks = {t.id: t for t in timeline.tasks}
        panel_of = {cut.id: cut.panel_id for cut in production.cuts}
        assert production.sequencing is not None
        order = production.sequencing.panel_start_order
        first_preparation: dict[str, Any] = {}
        last_cure: dict[str, Any] = {}
        for task in timeline.tasks:
            if task.target_kind == "DEVELOPMENT":
                continue
            panel = panel_of[task.target_id]
            kind = task.task_type.value
            if kind == "STOPE_PREPARATION" and (
                panel not in first_preparation
                or task.start_day < first_preparation[panel].start_day
            ):
                first_preparation[panel] = task
            if kind == "CURE_BACKFILL" and (
                panel not in last_cure or task.end_day > last_cure[panel].end_day
            ):
                last_cure[panel] = task
        assert set(first_preparation) == set(last_cure) == set(order)
        waiting = 0
        for rank, panel in enumerate(order):
            task = first_preparation[panel]
            ends = {d: tasks[d].end_day for d in task.dependencies}
            # an earliest-start baseline: it starts the day its last dependency ends
            assert task.start_day == max(ends.values()), (limit, panel)
            development = [d for d in ends if tasks[d].target_kind == "DEVELOPMENT"]
            assert development, "a panel is prepared behind its own access"
            if rank >= limit:
                before = last_cure[order[rank - limit]]
                assert before.id in task.dependencies, (limit, panel)
                waiting += task.start_day == before.end_day
            else:
                assert all(tasks[d].target_kind == "DEVELOPMENT" for d in ends), (limit, panel)
        if limit == 1 and len(order) > 1:
            # one panel at a time: every later panel starts when the one before is cured
            assert waiting == len(order) - 1

    one, two, three = seen[1], seen[2], seen[3]
    # development is not a question of panels: its last day does not move
    assert (
        one.milestones.last_development_day
        == two.milestones.last_development_day
        == three.milestones.last_development_day
    )
    # production starts with the first panel that MAY start. One at a time
    # that is the panel first in the start order, whenever its access is
    # complete; with more at a time a later-ranked panel whose access is
    # complete sooner starts without it — never later, and here earlier
    assert (
        one.milestones.first_production_day
        >= two.milestones.first_production_day
        >= three.milestones.first_production_day
    )
    # fewer panels at a time never end sooner
    assert one.milestones.end_day >= two.milestones.end_day >= three.milestones.end_day
    assert one.milestones.end_day > two.milestones.end_day
    # one panel at a time: all stoping is on the chain; two at a time: less of it
    stoping = math.fsum(
        t.end_day - t.start_day
        for t in inputs.analysis.timeline.model.tasks
        if t.task_type.value == "STOPING"
    )
    assert one.critical_path.days_by_task_type["STOPING"] == pytest.approx(stoping, rel=1e-9)
    assert two.critical_path.days_by_task_type["STOPING"] < stoping
    assert one.fill_cycles.concurrency.peak_occupied_panels == 1
    assert two.fill_cycles.concurrency.peak_occupied_panels == 2


# --------------------------------------------------------------------------- #
# PR #73 review R4 — a PANEL_LIFT_V2 number is a JSON number, stated
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("field", ["preparationDaysPerCycle", "maxCycleStrikeM"])
def test_review73_r4_a_v2_number_that_is_not_a_positive_json_number_is_refused_before_the_engine(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    """A boolean is not a number of days or of metres. ``true`` used to be
    taken for 1.0 (and a text "5" for 5.0), generated and answered 200."""
    from minegen.services import analysis_service

    mine = evaluation_mines["cut_fill_v1"]
    reached: list[Any] = []

    def engine(*args: Any) -> Any:
        reached.append(args)
        raise AssertionError("a request that is not a comparison reached the engine")

    monkeypatch.setattr(analysis_service, "compare_fill_cycles", engine)
    with unchanged(mine):
        for value in (True, False, None, 0, 0.0, -1, -0.5, "5", "", [5], {"days": 5}):
            r = _compare(mine, {**V2, field: value})
            assert (r.status_code, _code(r)) == (422, "VALIDATION_ERROR"), (value, r.text[:200])
        missing = {key: number for key, number in V2.items() if key != field}
        r = _compare(mine, missing)
        assert (r.status_code, _code(r)) == (422, "VALIDATION_ERROR"), r.text[:200]
    assert reached == [], "a refused request reached the engine"


def test_review73_r4_whole_and_fractional_numbers_are_taken_as_they_are_and_v1_is_unchanged(
    evaluation_mines: Mines,
) -> None:
    v1, v2 = evaluation_mines["cut_fill_v1"], evaluation_mines["cut_fill_v2"]
    with unchanged(v1), unchanged(v2):
        r = _compare(v1, V2_WHOLE)
        assert r.status_code == 200, r.text[:300]
        assert r.json()["alternative"]["fillCycle"] == V2
        assert r.json() == _compare(v1, V2).json()  # 12 and 12.0 are one alternative
        fractional = {**V2, "preparationDaysPerCycle": 2.5, "maxCycleStrikeM": 60.25}
        r = _compare(v1, fractional)
        assert r.status_code == 200, r.text[:300]
        assert r.json()["alternative"]["fillCycle"]["preparationDaysPerCycle"] == 2.5
        assert r.json()["alternative"]["fillCycle"]["maxCycleStrikeM"] == 60.25
        # PER_CUT_V1 has no number, as before: stated without one, refused with one
        assert _compare(v2, V1).status_code == 200
        for body in ({**V1, "preparationDaysPerCycle": 5}, {**V1, "maxCycleStrikeM": True}):
            r = _compare(v2, body)
            assert (r.status_code, _code(r)) == (422, "VALIDATION_ERROR"), (body, r.text[:200])


# --------------------------------------------------------------------------- #
# PR #73 review R3 — identical comparisons asked together are computed once
# --------------------------------------------------------------------------- #
class _GatedEngine:
    """Stands in front of the comparison engine of the service: counts the
    calls that REACH it and holds each of them until ``release`` (the first
    may be made to fail instead of answering)."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, *, first_fails: Exception | None = None
    ) -> None:
        from minegen.services import analysis_service

        self.calls = 0
        #: the alternatives in the order they reached the engine
        self.order: list[Any] = []
        #: calls inside the engine right now, and the most there ever were
        self.inside = 0
        self.most = 0
        self.entered = threading.Semaphore(0)
        self.release = threading.Event()
        self._lock = threading.Lock()
        real = analysis_service.compare_fill_cycles

        def gated(inputs: Any, load_world: Any, choice: Any, *more: Any) -> Any:
            with self._lock:
                self.calls += 1
                number = self.calls
                self.order.append(choice.key())
                self.inside += 1
                self.most = max(self.most, self.inside)
            self.entered.release()
            try:
                assert self.release.wait(300), "the test never released the engine"
                if number == 1 and first_fails is not None:
                    raise first_fails
                return real(inputs, load_world, choice, *more)
            finally:
                with self._lock:
                    self.inside -= 1

        monkeypatch.setattr(analysis_service, "compare_fill_cycles", gated)


def _waiting() -> int:
    """Requests waiting for the computation of ANOTHER request (a build that
    shares no computation has none: it is judged by the engine calls alone)."""
    from minegen.services import analysis_service

    shared = getattr(analysis_service, "FILL_CYCLE_COMPARISONS", None)
    return 0 if shared is None else int(shared.waiting())


def _registry() -> Any:
    from minegen.services import analysis_service

    return getattr(analysis_service, "FILL_CYCLE_COMPARISONS", None)


def _queued() -> int:
    """Computations waiting for their turn (a build without turns has none)."""
    shared = _registry()
    return int(shared.queued()) if shared is not None and hasattr(shared, "queued") else 0


def _idle() -> bool:
    shared = _registry()
    return shared is None or (shared.running() == 0 and _queued() == 0 and shared.waiting() == 0)


def _until(condition: Any, what: str, seconds: float = 120.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, what
        time.sleep(0.01)


def _services(mine: Mine) -> tuple[Any, Any]:
    """A service pair of its own over the mine's store — what two requests
    of one process may each be handed."""
    from minegen.services.analysis_service import AnalysisService
    from minegen.services.world_service import WorldService

    return AnalysisService(mine.store), WorldService(mine.store)


def _choice(body: dict[str, Any]) -> Any:
    return module.FillCycleChoice.model_validate(body)


def test_review73_r3_identical_comparisons_asked_together_reach_the_engine_once(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three requests for the same alternative of the same files — one of
    them written 12 / 50 instead of 12.0 / 50.0, each through a service object
    of its own — while the first is still being computed: ONE computation,
    three identical answers, and nothing left occupied afterwards."""
    mine = evaluation_mines["cut_fill_v1"]
    engine = _GatedEngine(monkeypatch)
    with unchanged(mine), ThreadPoolExecutor(3) as pool:
        asked = []
        for body in (V2, V2, V2_WHOLE):
            service, worlds = _services(mine)
            asked.append(
                pool.submit(service.fill_cycle_comparison, mine.sid, _choice(body), worlds)
            )
            if len(asked) == 1:
                assert engine.entered.acquire(timeout=120), "the first never reached the engine"
        _until(
            lambda: engine.calls >= 2 or _waiting() == 2,
            "the second and third request neither reached the engine nor waited",
        )
        engine.release.set()
        answers = [future.result(timeout=300) for future in asked]
    assert engine.calls == 1, f"the same comparison was computed {engine.calls} times"
    assert answers[0].status == "SUCCESS" and answers[0].differences is not None
    assert answers[0] == answers[1] == answers[2]
    assert _waiting() == 0
    # … and the next request is a computation of its own (nothing is kept)
    service, worlds = _services(mine)
    again = service.fill_cycle_comparison(mine.sid, _choice(V2), worlds)
    assert engine.calls == 2 and again == answers[0]


def test_review73_r3_a_failed_computation_fails_everyone_who_waited_and_is_not_kept(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = evaluation_mines["cut_fill_v1"]
    failure = module.FillCycleComparisonInvalidError("the engine gave up")
    engine = _GatedEngine(monkeypatch, first_fails=failure)
    with unchanged(mine), ThreadPoolExecutor(2) as pool:
        asked = []
        for _ in range(2):
            service, worlds = _services(mine)
            asked.append(pool.submit(service.fill_cycle_comparison, mine.sid, _choice(V2), worlds))
            if len(asked) == 1:
                assert engine.entered.acquire(timeout=120)
        _until(lambda: engine.calls >= 2 or _waiting() == 1, "the second request did nothing")
        engine.release.set()
        for future in asked:
            with pytest.raises(module.FillCycleComparisonInvalidError, match="gave up"):
                future.result(timeout=300)
        assert engine.calls == 1
        assert _waiting() == 0
        # the failure occupies nothing: asked again, it is computed again
        service, worlds = _services(mine)
        retried = service.fill_cycle_comparison(mine.sid, _choice(V2), worlds)
    assert engine.calls == 2 and retried.status == "SUCCESS"


def test_review73_r3_another_alternative_and_other_files_are_never_given_this_answer(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """What is shared is ONE computation of ONE question: another alternative
    asked meanwhile is computed for itself — in its turn, never handed this
    answer (follow-up: it no longer enters the engine beside it); so is the
    same alternative asked after a file of the mine changed — and the
    computations that were asked for before it changed are answered as every
    read of a moving mine is."""
    from minegen.analysis.economics import EconomicsConfig
    from minegen.services.artifact_errors import ReadSnapshotChangedError
    from tests import analysis_support as fx

    mine = copy_of(evaluation_mines["cut_fill_v1"], tmp_path)
    try:
        engine = _GatedEngine(monkeypatch)
        service, worlds = _services(mine)
        with ThreadPoolExecutor(3) as pool:
            first = pool.submit(service.fill_cycle_comparison, mine.sid, _choice(V2), worlds)
            assert engine.entered.acquire(timeout=120)
            # another alternative: a computation of its own. It waits for its
            # TURN — not for the first one's answer
            second = pool.submit(
                service.fill_cycle_comparison, mine.sid, _choice(_days(4.0)), worlds
            )
            _until(lambda: _queued() == 1, "another alternative did not wait for its turn")
            assert engine.calls == 1 and _waiting() == 0
            # the assumptions are saved again while the first is computed …
            config = fx.config_doc()
            config["fixedOperatingCostPerDay"] += 1.0
            saved = service.put_economics_config(mine.sid, EconomicsConfig.model_validate(config))
            # … and the first alternative is asked for again: other files, a
            # question of its own — it is not handed the running answer
            third = pool.submit(service.fill_cycle_comparison, mine.sid, _choice(V2), worlds)
            _until(lambda: _queued() == 2, "other files were given a running answer")
            assert engine.calls == 1 and _waiting() == 0
            engine.release.set()
            for stale in (first, second):
                with pytest.raises(ReadSnapshotChangedError):
                    stale.result(timeout=900)
            fresh = third.result(timeout=900)
        assert engine.calls == 3 and engine.most == 1
        assert fresh.status == "SUCCESS"
        assert fresh.sources.economics_revision == saved.revision
        assert _idle()
    finally:
        mine.close()


# --------------------------------------------------------------------------- #
# PR #73 manual acceptance follow-up — R3: different comparisons, one at a time
# --------------------------------------------------------------------------- #
def _days(days: float) -> dict[str, Any]:
    return {**V2, "preparationDaysPerCycle": days}


def test_followup73_r3_different_alternatives_of_one_mine_enter_the_engine_one_at_a_time(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preparation days 4, 5 and 6 of ONE mine asked together. They are three
    questions — none is handed another's answer — but they used to be three
    computations in the engine at the same moment. Now the first computes and
    the other two wait their turn, in the order they arrived; each is
    answered with its own alternative, and nothing stays occupied."""
    mine = evaluation_mines["cut_fill_v1"]
    engine = _GatedEngine(monkeypatch)
    asked_days = (4.0, 5.0, 6.0)
    with unchanged(mine), ThreadPoolExecutor(3) as pool:
        asked = []
        for days in asked_days:
            service, worlds = _services(mine)
            asked.append(
                pool.submit(service.fill_cycle_comparison, mine.sid, _choice(_days(days)), worlds)
            )
            # one after the other: the order of arrival is the order asked in
            arrived = len(asked)
            _until(
                lambda arrived=arrived: engine.calls + _queued() >= arrived,
                "a request neither reached the engine nor waited for its turn",
            )
        assert engine.entered.acquire(timeout=120), "no comparison reached the engine"
        time.sleep(0.5)  # a second one that is NOT held back is given time to arrive
        assert engine.calls == 1, (
            f"{engine.calls} different comparisons of one mine were in the engine at once"
        )
        assert _queued() == 2
        engine.release.set()
        answers = [future.result(timeout=900) for future in asked]
    assert engine.calls == 3 and engine.most == 1
    assert [key[1] for key in engine.order] == list(asked_days)
    for days, answer in zip(asked_days, answers, strict=True):
        assert answer.status == "SUCCESS"
        assert answer.alternative.fill_cycle.preparation_days_per_cycle == days
    assert len({answer.alternative.facts.milestones.end_day for answer in answers}) == 3
    assert _idle()


def test_followup73_r3_two_mines_are_compared_at_once_and_a_third_waits(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The limit of the process is two: the comparisons of two mines run
    beside each other, and the comparison of a third mine waits for a place."""
    first_mine, second_mine = evaluation_mines["cut_fill_v1"], evaluation_mines["cut_fill_v2"]
    third_mine = copy_of(first_mine, tmp_path)
    try:
        engine = _GatedEngine(monkeypatch)
        with ThreadPoolExecutor(3) as pool:
            asked = []
            for mine, body in ((first_mine, V2), (second_mine, V1), (third_mine, V2)):
                service, worlds = _services(mine)
                asked.append(
                    pool.submit(service.fill_cycle_comparison, mine.sid, _choice(body), worlds)
                )
                arrived = len(asked)
                _until(
                    lambda arrived=arrived: engine.calls + _queued() >= arrived,
                    "a request neither reached the engine nor waited for its turn",
                )
            assert engine.entered.acquire(timeout=120) and engine.entered.acquire(timeout=120)
            time.sleep(0.5)  # a third one that is NOT held back is given time to arrive
            assert (engine.calls, _queued()) == (2, 1), "the third mine was not made to wait"
            engine.release.set()
            answers = [future.result(timeout=900) for future in asked]
        assert engine.calls == 3 and engine.most == 2
        assert [answer.status for answer in answers] == ["SUCCESS"] * 3
        assert _idle()
    finally:
        third_mine.close()


def test_followup73_r3_a_request_that_went_away_is_taken_off_and_the_next_takes_its_place(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clean-up after a cancel. Three alternatives of one mine: the first is
    being computed, the other two wait. The request of the SECOND goes away:
    its comparison gives its turn up and never reaches the engine. Then the
    request of the FIRST goes away too: nobody waits for what is being
    computed, so it stops at its next stage. The third is computed and
    answered; two computations reached the engine, not three."""
    from minegen.services.shared_computation import ComputationCancelledError, Interest

    mine = evaluation_mines["cut_fill_v1"]
    engine = _GatedEngine(monkeypatch)
    computing, waiting = Interest(), Interest()
    with unchanged(mine), ThreadPoolExecutor(3) as pool:
        service, worlds = _services(mine)
        first = pool.submit(
            service.fill_cycle_comparison, mine.sid, _choice(_days(4.0)), worlds, computing
        )
        assert engine.entered.acquire(timeout=120)
        second = pool.submit(
            service.fill_cycle_comparison, mine.sid, _choice(_days(5.0)), worlds, waiting
        )
        _until(lambda: _queued() == 1, "the second did not wait for its turn")
        third = pool.submit(service.fill_cycle_comparison, mine.sid, _choice(_days(6.0)), worlds)
        _until(lambda: _queued() == 2, "the third did not wait for its turn")
        waiting.leave()
        with pytest.raises(ComputationCancelledError):
            second.result(timeout=120)
        assert (engine.calls, _queued()) == (1, 1)
        computing.leave()
        engine.release.set()
        with pytest.raises(ComputationCancelledError):
            first.result(timeout=300)
        answer = third.result(timeout=900)
    assert answer.status == "SUCCESS"
    assert answer.alternative.fill_cycle.preparation_days_per_cycle == 6.0
    assert engine.calls == 2 and [key[1] for key in engine.order] == [4.0, 6.0]
    assert _idle()


def test_followup73_r3_a_comparison_somebody_still_waits_for_is_not_lost_when_another_leaves(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two requests for the same alternative share one computation. The
    request that STARTED it goes away; the other still waits — the comparison
    is computed to its end and the one that stayed is answered."""
    from minegen.services.shared_computation import Interest

    mine = evaluation_mines["cut_fill_v1"]
    engine = _GatedEngine(monkeypatch)
    starter = Interest()
    with unchanged(mine), ThreadPoolExecutor(2) as pool:
        service, worlds = _services(mine)
        first = pool.submit(service.fill_cycle_comparison, mine.sid, _choice(V2), worlds, starter)
        assert engine.entered.acquire(timeout=120)
        other_service, other_worlds = _services(mine)
        second = pool.submit(
            other_service.fill_cycle_comparison, mine.sid, _choice(V2_WHOLE), other_worlds
        )
        _until(lambda: _waiting() == 1, "the second request did not share the computation")
        starter.leave()
        engine.release.set()
        answer = second.result(timeout=900)
        assert first.result(timeout=900).model_dump() == answer.model_dump()
    assert answer.status == "SUCCESS" and engine.calls == 1
    assert _idle()


def test_followup73_r3_too_many_waiting_is_answered_429_and_nothing_is_queued_or_written(
    evaluation_mines: Mines, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the API, with the waiting room made as small as it can be: one
    comparison is being computed, and a DIFFERENT one is refused at once with
    a typed 429 — it is not queued, the engine is not reached a second time
    and no file is touched. The first one is answered as always."""
    from minegen.services import analysis_service
    from minegen.services.shared_computation import SharedComputations

    mine = evaluation_mines["cut_fill_v1"]
    monkeypatch.setattr(
        analysis_service,
        "FILL_CYCLE_COMPARISONS",
        SharedComputations(limit=1, per_group=1, max_waiting=0),
    )
    engine = _GatedEngine(monkeypatch)
    with unchanged(mine), ThreadPoolExecutor(1) as pool:
        first = pool.submit(_compare, mine, _days(4.0))
        assert engine.entered.acquire(timeout=120)
        refused = _compare(mine, _days(5.0))
        assert refused.status_code == 429, refused.text
        detail = refused.json()["detail"]
        assert detail["code"] == "FILL_CYCLE_COMPARISON_BUSY"
        assert (detail["running"], detail["waiting"]) == (1, 0)
        assert "busy" in detail["message"]
        assert engine.calls == 1
        engine.release.set()
        answered = first.result(timeout=900)
    assert answered.status_code == 200, answered.text
    assert answered.json()["status"] == "SUCCESS"
    # a place is free again: the one that was refused is answered when asked again
    again = _compare(mine, _days(5.0))
    assert again.status_code == 200 and engine.calls == 2
    assert _idle()

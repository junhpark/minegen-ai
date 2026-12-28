"""E1 (rule 232) — Cut & Fill fill cycles: PER_CUT_V1 kept, PANEL_LIFT_V2 added.

Hand-checkable SYNTHETIC documents (``tests/fill_cycle_support.py``) through
the real plan and the real earliest-start solver:

T1  the two-cut hand calculation of the directive (V1 / V2 × plain / cemented)
T3  one cut per cycle ⇒ V1 and V2 give the same days, quantities and task
    durations; re-partitioning one cycle into 1 / 2 / 4 / 8 cuts changes no
    preparation + cure total, no cycle end day and no quantity
T4  both block orders, several panels, rib pillars: vertical gates present,
    nothing overlaps inside a panel, independent panels do overlap, and at
    most ``maxConcurrentPanels`` panels are open on [start, end)
T5  a corrupted plan or task graph is refused (plan level and task level)
T6  the limits: the strike limit at / above the declared value, missing,
    infinite, negative and zero inputs, gaps, overlaps, a pillar crossing, a
    mixed fill class, an unsupported direction, non-integer partitions

The small seed-42 fixture, the analysis, the reader and MineExchange are in
``tests/test_fill_cycle_timeline.py``.
"""

from __future__ import annotations

import copy
import dataclasses
import itertools
import math
from typing import Any

import pytest
from pydantic import ValidationError

from minegen.core.enums import MiningMethodType, ObjectState, TaskType
from minegen.core.models import CutFillParameters, MiningConfig
from minegen.mining.methods import cut_fill as cut_fill_module
from minegen.mining.methods.fill_cycle_contract import (
    expected_production_task_count,
    rows_of_models,
    verify_panel_lift_tasks,
)
from minegen.mining.methods.fill_cycles import (
    GEOMETRY_TOLERANCE_M,
    FillCyclePlanError,
    build_fill_cycle_plan,
    cure_task_id,
    fill_cycle_id,
    fill_cycle_plan_integrity,
    fill_cycle_plan_of,
    prep_task_id,
)
from minegen.mining.methods.integrity import cut_fill_integrity
from minegen.scheduling.builder import _cycle_ownership_failure, solve_earliest_start
from minegen.scheduling.models import TimelineTask
from tests.fill_cycle_support import (
    T1_SCHEDULE,
    Scheduled,
    attach_plan,
    cf_scenario,
    dev_task_id,
    fill_cycle,
    schedule_synthetic,
    synthetic_cut_fill,
)

PREP = TaskType.STOPE_PREPARATION
CURE = TaskType.CURE_BACKFILL


def _scheduled(document: dict[str, Any], fill: dict[str, Any] | None, **kw: Any) -> Scheduled:
    out = schedule_synthetic(document, cf_scenario(fill=fill, schedule=T1_SCHEDULE, **kw))
    assert not isinstance(out, str), out
    return out


def _milestones(s: Scheduled, block: str) -> dict[str, float]:
    tasks = [t for t in s.production() if block in t.id]
    by = {tt: [t for t in tasks if t.task_type is tt] for tt in TaskType}
    return {
        "tasks": len(tasks),
        "firstStopingStart": min(t.start_day for t in by[TaskType.STOPING]),
        "firstMuckingEnd": min(t.end_day for t in by[TaskType.MUCKING]),
        "lastMuckingEnd": max(t.end_day for t in by[TaskType.MUCKING]),
        "lastBackfillEnd": max(t.end_day for t in by[TaskType.BACKFILL]),
        "lastCureEnd": max(t.end_day for t in by[CURE]),
        "tonnes": math.fsum(t.basis.quantity for t in by[TaskType.STOPING]),
        "volume": math.fsum(t.basis.quantity for t in by[TaskType.BACKFILL]),
    }


# --------------------------------------------------------------------------- #
# T1 — the two-cut hand calculation
# --------------------------------------------------------------------------- #

#: directive T1: one panel, one lift, two contiguous cuts of 100 t / 50 m³,
#: 100 t/day stoping and mucking, 100 m³/day fill, 5 days preparation, access
#: complete on day 0 (synthetic check values, not a mine)
T1_EXPECTED = {
    ("V1", "plain"): (10, 5.0, 7.0, 21.5, 22.0, 29.0),
    ("V2", "plain"): (8, 5.0, 7.0, 9.0, 10.0, 17.0),
    ("V1", "cemented"): (10, 5.0, 7.0, 42.5, 43.0, 71.0),
    ("V2", "cemented"): (8, 5.0, 7.0, 9.0, 10.0, 38.0),
}


@pytest.mark.parametrize(("mode", "fill_class"), sorted(T1_EXPECTED))
def test_t1_two_cut_hand_calculation(mode: str, fill_class: str) -> None:
    # a cemented cycle needs a block mined above an unmined one: two blocks,
    # the UPPER block's only lift is its cemented sill mat
    levels = ("L01", "L02") if fill_class == "plain" else ("L01", "L02", "L03")
    fill = fill_cycle(5.0) if mode == "V2" else None
    document = synthetic_cut_fill(level_ids=levels, fill=fill)
    assert cut_fill_integrity(document) is None
    s = _scheduled(document, fill)
    got = _milestones(s, "L02-L01")
    count, first_stoping, first_mucked, last_mucked, last_filled, last_cured = T1_EXPECTED[
        (mode, fill_class)
    ]
    assert got["tasks"] == count
    assert got["firstStopingStart"] == pytest.approx(first_stoping, abs=1e-12)
    assert got["firstMuckingEnd"] == pytest.approx(first_mucked, abs=1e-12)
    assert got["lastMuckingEnd"] == pytest.approx(last_mucked, abs=1e-12)
    assert got["lastBackfillEnd"] == pytest.approx(last_filled, abs=1e-12)
    assert got["lastCureEnd"] == pytest.approx(last_cured, abs=1e-12)
    # 200 t and 100 m³ in all four cases
    assert got["tonnes"] == pytest.approx(200.0, rel=1e-12)
    assert got["volume"] == pytest.approx(100.0, rel=1e-12)
    cemented = {
        b["sourceCutId"]: b["cemented"]
        for b in document["backfills"]
        if "L02-L01" in b["sourceCutId"]
    }
    assert set(cemented.values()) == {fill_class == "cemented"}


def test_t1_v2_plain_task_windows_and_the_state_at_day_9_75() -> None:
    fill = fill_cycle(5.0)
    document = synthetic_cut_fill(fill=fill)
    s = _scheduled(document, fill)
    cycle = fill_cycle_id("L02", "L01", 0, 0)
    first, second = document["fillCyclePlan"]["cycles"][0]["cutIds"]
    windows = {
        prep_task_id(cycle): (0.0, 5.0),
        f"TASK:STOPING:{first}": (5.0, 6.0),
        f"TASK:MUCKING:{first}": (6.0, 7.0),
        f"TASK:STOPING:{second}": (7.0, 8.0),
        f"TASK:MUCKING:{second}": (8.0, 9.0),
        f"TASK:BACKFILL:{first}": (9.0, 9.5),
        f"TASK:BACKFILL:{second}": (9.5, 10.0),
        cure_task_id(cycle): (10.0, 17.0),
    }
    assert {t.id for t in s.production()} == set(windows)
    for task_id, (start, end) in windows.items():
        assert s.task(task_id).start_day == pytest.approx(start, abs=1e-12), task_id
        assert s.task(task_id).end_day == pytest.approx(end, abs=1e-12), task_id
    # the PREP is anchored on the first cut, the CURE on the last; the other
    # cut carries neither — and no zero-day placeholder exists
    assert s.task(prep_task_id(cycle)).target_id == first
    assert s.task(cure_task_id(cycle)).target_id == second
    assert all(t.duration_days > 0.0 for t in s.production())
    # day 9.75: the first cut is filled, the second is still an open void and
    # the cycle is not released
    assert s.state(first, 9.75) is ObjectState.BACKFILLED
    assert s.state(second, 9.75) is ObjectState.VOID
    release = s.task(cure_task_id(cycle)).end_day
    assert release == pytest.approx(17.0, abs=1e-12) and release > 9.75
    # states are unchanged from PER_CUT_V1: ACTIVE at the STOPING start,
    # MINED at its end, VOID when mucked, BACKFILLED when its own fill ends
    assert s.state(first, 4.99) is ObjectState.PLANNED
    assert s.state(first, 5.0) is ObjectState.ACTIVE
    assert s.state(first, 6.0) is ObjectState.MINED
    assert s.state(first, 7.0) is ObjectState.VOID
    assert s.state(first, 9.5) is ObjectState.BACKFILLED
    assert s.state(second, 10.0) is ObjectState.BACKFILLED
    assert s.spec.cycles is not None and s.spec.verify_tasks is not None
    assert s.spec.verify_tasks(s.tasks) is None


def test_v2_uses_only_the_cycle_preparation_never_the_per_cut_one() -> None:
    """``preparationDaysPerCycle`` is the ONLY preparation of a V2 cycle: the
    per-cut ``schedule.stopePreparationDays`` is neither used nor added."""
    fill = fill_cycle(3.0)
    document = synthetic_cut_fill(fill=fill)
    sc = cf_scenario(fill=fill, schedule={**T1_SCHEDULE, "stope_preparation_days": 11.0})
    s = schedule_synthetic(document, sc)
    assert not isinstance(s, str), s
    preps = s.of_type(PREP)
    assert [t.duration_days for t in preps] == [3.0]
    assert preps[0].basis.quantity == 3.0 and preps[0].basis.quantity_unit == "day"
    # and V1 keeps using the per-cut value, once per cut
    v1 = schedule_synthetic(
        synthetic_cut_fill(), cf_scenario(schedule={**T1_SCHEDULE, "stope_preparation_days": 11.0})
    )
    assert not isinstance(v1, str), v1
    assert [t.duration_days for t in v1.of_type(PREP)] == [11.0, 11.0]


# --------------------------------------------------------------------------- #
# T3 — single-cut cycles and partition invariance
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("block_order", ["SHALLOW_TO_DEEP", "DEEP_TO_SHALLOW"])
def test_t3_one_cut_per_cycle_makes_v1_and_v2_coincide(block_order: str) -> None:
    """Equal preparation and exactly one cut per cycle: the two cycles are the
    same schedule — every task of a cut starts, ends and measures the same."""
    kw: dict[str, Any] = {
        "level_ids": ("L01", "L02", "L03"),
        "panels": 3,
        "lifts": 3,
        "cuts_per_cycle": 1,
        "block_order": block_order,
        "max_concurrent": 2,
    }
    fill = fill_cycle(5.0)
    v1 = _scheduled(synthetic_cut_fill(**kw), None, blockOrder=block_order)
    document = synthetic_cut_fill(**kw, fill=fill)
    v2 = _scheduled(document, fill, blockOrder=block_order)
    assert len(v1.production()) == len(v2.production()) == 5 * len(document["cuts"])
    cycle_of = {c["cutIds"][0]: c["id"] for c in document["fillCyclePlan"]["cycles"]}
    for cut in document["cuts"]:
        cid = cut["id"]
        pairs = [
            (f"TASK:PREP:{cid}", prep_task_id(cycle_of[cid])),
            (f"TASK:STOPING:{cid}", f"TASK:STOPING:{cid}"),
            (f"TASK:MUCKING:{cid}", f"TASK:MUCKING:{cid}"),
            (f"TASK:BACKFILL:{cid}", f"TASK:BACKFILL:{cid}"),
            (f"TASK:CURE:{cid}", cure_task_id(cycle_of[cid])),
        ]
        for a, b in pairs:
            ta, tb = v1.task(a), v2.task(b)
            assert (ta.task_type, ta.target_id) == (tb.task_type, tb.target_id)
            assert ta.start_day == tb.start_day and ta.end_day == tb.end_day, (a, b)
            assert ta.basis == tb.basis
        for day in (0.0, v1.task(f"TASK:MUCKING:{cid}").end_day):
            assert v1.state(cid, day) is v2.state(cid, day)
    assert max(t.end_day for t in v1.production()) == max(t.end_day for t in v2.production())


@pytest.mark.parametrize("fill_class", ["plain", "cemented"])
def test_t3_repartitioning_one_cycle_changes_no_prep_cure_total_end_day_or_quantity(
    fill_class: str,
) -> None:
    """The acceptance question of E1: cutting the SAME fill operation into
    more pieces for display and quantities must not add preparation or
    waiting. V2: identical for 1 / 2 / 4 / 8 cuts. V1 (kept): grows with N."""
    levels = ("L01", "L02") if fill_class == "plain" else ("L01", "L02", "L03")
    cure_days = 7.0 if fill_class == "plain" else 28.0
    fill = fill_cycle(5.0)
    v2: dict[int, dict[str, float]] = {}
    v1_wait: dict[int, float] = {}
    for n in (1, 2, 4, 8):
        document = synthetic_cut_fill(level_ids=levels, cuts_per_cycle=n, fill=fill)
        s = _scheduled(document, fill)
        tasks = [t for t in s.production() if "L02-L01" in t.id]
        v2[n] = {
            "prepPlusCure": math.fsum(
                t.duration_days for t in tasks if t.task_type in (PREP, CURE)
            ),
            "cycleEnd": max(t.end_day for t in tasks),
            "tonnes": math.fsum(t.basis.quantity for t in tasks if t.task_type is TaskType.STOPING),
            "volume": math.fsum(
                t.basis.quantity for t in tasks if t.task_type is TaskType.BACKFILL
            ),
            "firstMucked": min(t.end_day for t in tasks if t.task_type is TaskType.MUCKING),
        }
        # the cycle identity survives the re-partition
        assert next(c["id"] for c in document["fillCyclePlan"]["cycles"]) == fill_cycle_id(
            "L02", "L01", 0, 0
        )
        v1 = _scheduled(synthetic_cut_fill(level_ids=levels, cuts_per_cycle=n), None)
        v1_wait[n] = math.fsum(
            t.duration_days
            for t in v1.production()
            if "L02-L01" in t.id and t.task_type in (PREP, CURE)
        )
    for n in (2, 4, 8):
        assert v2[n]["prepPlusCure"] == pytest.approx(v2[1]["prepPlusCure"], abs=1e-12)
        assert v2[n]["cycleEnd"] == pytest.approx(v2[1]["cycleEnd"], rel=1e-12, abs=1e-9)
        assert v2[n]["tonnes"] == pytest.approx(v2[1]["tonnes"], rel=1e-12)
        assert v2[n]["volume"] == pytest.approx(v2[1]["volume"], rel=1e-12)
    assert v2[1]["prepPlusCure"] == pytest.approx(5.0 + cure_days)
    # what MAY differ: the first muck comes out earlier with smaller cuts
    assert v2[8]["firstMucked"] < v2[4]["firstMucked"] < v2[2]["firstMucked"] < v2[1]["firstMucked"]
    # PER_CUT_V1 is unchanged: preparation and cure are paid once per cut
    for n in (1, 2, 4, 8):
        assert v1_wait[n] == pytest.approx(n * (5.0 + cure_days))


# --------------------------------------------------------------------------- #
# T4 — block orders, several panels, rib pillars, concurrency
# --------------------------------------------------------------------------- #


def _panel_windows(s: Scheduled, document: dict[str, Any]) -> dict[str, tuple[float, float]]:
    out: dict[str, tuple[float, float]] = {}
    for cycle in document["fillCyclePlan"]["cycles"]:
        start = s.task(cycle["prepTaskId"]).start_day
        end = s.task(cycle["cureTaskId"]).end_day
        lo, hi = out.get(cycle["panelId"], (math.inf, -math.inf))
        out[cycle["panelId"]] = (min(lo, start), max(hi, end))
    return out


def _max_open(windows: list[tuple[float, float]]) -> int:
    """Largest number of windows open at once on HALF-OPEN [start, end)."""
    events = sorted([(s, 1) for s, _ in windows] + [(e, -1) for _, e in windows])
    best = current = 0
    for _, delta in sorted(events, key=lambda x: (x[0], x[1])):  # ends before starts
        current += delta
        best = max(best, current)
    return best


@pytest.mark.parametrize("block_order", ["SHALLOW_TO_DEEP", "DEEP_TO_SHALLOW"])
@pytest.mark.parametrize("concurrent", [1, 2, 3])
def test_t4_vertical_gates_panel_serial_and_the_concurrency_bound(
    block_order: str, concurrent: int
) -> None:
    fill = fill_cycle(5.0)
    document = synthetic_cut_fill(
        level_ids=("L01", "L02", "L03", "L04"),
        panels=4,
        lifts=3,
        cuts_per_cycle=3,
        rib=2.0,
        block_order=block_order,
        max_concurrent=concurrent,
        fill=fill,
    )
    assert cut_fill_integrity(document) is None
    s = _scheduled(document, fill, blockOrder=block_order, maxConcurrentPanels=concurrent)
    cycles = document["fillCyclePlan"]["cycles"]
    n, g = len(document["cuts"]), len(cycles)
    assert len(s.production()) == expected_production_task_count(n, g) == 3 * n + 2 * g
    # rib pillars are retained material: no task targets one
    pillar_ids = {p["id"] for p in document["ribPillars"]}
    assert pillar_ids and not any(t.target_id in pillar_ids for t in s.production())
    by_key = {(c["blockId"], c["panelIndex"], c["liftIndexInBlock"]): c for c in cycles}
    block = {b["id"]: b for b in document["blocks"]}
    above = {
        b["id"]: o["id"]
        for b in document["blocks"]
        for o in document["blocks"]
        if o["lowerLevelId"] == b["upperLevelId"]
    }
    below = {v: k for k, v in above.items()}
    top = max(c["liftIndexInBlock"] for c in cycles)
    gates = 0
    for c in cycles:
        prep = s.task(c["prepTaskId"])
        # every PREP waits for its OWN panel's production access
        assert dev_task_id(c["accessDevelopmentId"]) in prep.dependencies
        if block_order == "SHALLOW_TO_DEEP" and c["liftIndexInBlock"] == top:
            up = above.get(c["blockId"])
            if up is not None and block[up]["sillMatRequired"]:
                sill = by_key[(up, c["panelIndex"], 0)]
                assert sill["cemented"] is True
                assert sill["cureTaskId"] in prep.dependencies
                assert prep.start_day >= s.task(sill["cureTaskId"]).end_day
                gates += 1
        if block_order == "DEEP_TO_SHALLOW" and c["liftIndexInBlock"] == 0:
            down = below.get(c["blockId"])
            if down is not None:
                last = by_key[(down, c["panelIndex"], top)]
                assert last["cureTaskId"] in prep.dependencies
                assert prep.start_day >= s.task(last["cureTaskId"]).end_day
                gates += 1
    # 3 blocks → 2 vertical interfaces × 4 panel indices, none missing
    assert gates == 8
    # inside one panel nothing overlaps: its tasks are one serial chain
    for pid in {c["panelId"] for c in cycles}:
        owned = [c for c in cycles if c["panelId"] == pid]
        spans = sorted(
            (t.start_day, t.end_day)
            for c in owned
            for t in s.production()
            if t.target_id in c["cutIds"]
        )
        assert all(b[0] >= a[1] - 1e-9 for a, b in itertools.pairwise(spans)), pid
    windows = _panel_windows(s, document)
    open_at_once = _max_open(list(windows.values()))
    assert open_at_once <= concurrent
    if concurrent > 1:
        # independent panels really do overlap — the bound is used, not idle
        assert open_at_once >= 2
    # a cemented cycle cures for sillMatCureDays, every other one for the plain cure
    for c in cycles:
        assert s.task(c["cureTaskId"]).duration_days == (28.0 if c["cemented"] else 7.0)
    assert any(c["cemented"] for c in cycles) is (block_order == "SHALLOW_TO_DEEP")
    assert s.spec.verify_tasks is not None and s.spec.verify_tasks(s.tasks) is None


def test_t4_the_concurrency_slot_is_held_through_the_cure() -> None:
    """Panel k + P starts only after panel k's LAST CURE — never after its
    last BACKFILL (no early slot release)."""
    fill = fill_cycle(5.0)
    document = synthetic_cut_fill(panels=3, lifts=2, max_concurrent=1, fill=fill)
    s = _scheduled(document, fill, maxConcurrentPanels=1)
    order = document["sequencing"]["panelStartOrder"]
    cycles = document["fillCyclePlan"]["cycles"]
    for earlier, later in itertools.pairwise(order):
        last_cure = [c for c in cycles if c["panelId"] == earlier][-1]["cureTaskId"]
        first_prep = next(c for c in cycles if c["panelId"] == later)["prepTaskId"]
        assert last_cure in s.task(first_prep).dependencies
        assert s.task(first_prep).start_day == s.task(last_cure).end_day


# --------------------------------------------------------------------------- #
# T5 — corrupted plans and corrupted task graphs are refused
# --------------------------------------------------------------------------- #


def _v2_document(**kw: Any) -> dict[str, Any]:
    return synthetic_cut_fill(
        level_ids=("L01", "L02", "L03"),
        panels=2,
        lifts=2,
        cuts_per_cycle=3,
        fill=fill_cycle(5.0),
        **kw,
    )


def _move_cut_to_other_cycle(d: dict[str, Any]) -> None:
    plan = d["fillCyclePlan"]["cycles"]
    plan[0]["cutIds"][-1], plan[1]["cutIds"][-1] = plan[1]["cutIds"][-1], plan[0]["cutIds"][-1]


def _drop_cut_from_cycle(d: dict[str, Any]) -> None:
    d["fillCyclePlan"]["cycles"][0]["cutIds"].pop()
    d["fillCyclePlan"]["cycles"][0]["backfillIds"].pop()


def _flip_cycle_class(d: dict[str, Any]) -> None:
    cycle = next(c for c in d["fillCyclePlan"]["cycles"] if c["cemented"])
    cycle["cemented"] = False


def _wrong_prep_task(d: dict[str, Any]) -> None:
    d["fillCyclePlan"]["cycles"][0]["prepTaskId"] = d["fillCyclePlan"]["cycles"][1]["prepTaskId"]


def _wrong_access(d: dict[str, Any]) -> None:
    d["fillCyclePlan"]["cycles"][0]["accessDevelopmentId"] = "CROSSCUT:ELSEWHERE"


def _wrong_count(d: dict[str, Any]) -> None:
    d["fillCyclePlan"]["cycleCount"] += 1


def _drop_a_cycle(d: dict[str, Any]) -> None:
    d["fillCyclePlan"]["cycles"].pop()


def _stretch_extent(d: dict[str, Any]) -> None:
    d["fillCyclePlan"]["cycles"][0]["localBounds"]["uMax"] += 0.5
    d["fillCyclePlan"]["cycles"][0]["strikeLength"] += 0.5


def _unknown_mode(d: dict[str, Any]) -> None:
    d["fillCyclePlan"]["mode"] = "WHOLE_BLOCK_V3"


def _reorder_cuts(d: dict[str, Any]) -> None:
    d["fillCyclePlan"]["cycles"][0]["cutIds"].reverse()


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (_move_cut_to_other_cycle, "cutIds"),
        (_drop_cut_from_cycle, "cutIds"),
        (_flip_cycle_class, "cemented"),
        (_wrong_prep_task, "prepTaskId"),
        (_wrong_access, "accessDevelopmentId"),
        (_wrong_count, "cycleCount"),
        (_drop_a_cycle, "cycles"),
        (_stretch_extent, "uMax"),
        (_unknown_mode, "unknown fill cycle mode"),
        (_reorder_cuts, "cutIds"),
    ],
)
def test_t5_a_persisted_plan_that_is_not_the_plan_of_its_cuts_is_refused(
    mutate: Any, fragment: str
) -> None:
    document = _v2_document()
    assert fill_cycle_plan_integrity(document) is None
    mutate(document)
    reason = fill_cycle_plan_integrity(document)
    assert reason is not None and fragment in reason, reason
    # the base integrity carries it, so every consumer of the artifact sees it
    assert cut_fill_integrity(document) == reason
    # and the schedule turns it into a typed refusal, never a schedule
    refused = schedule_synthetic(document, cf_scenario(fill=fill_cycle(5.0), schedule=T1_SCHEDULE))
    assert refused == reason


def _strip(d: dict[str, Any]) -> dict[str, Any]:
    d = copy.deepcopy(d)
    d.pop("fillCyclePlan", None)
    return d


def _cemented_cut_ids(d: dict[str, Any]) -> list[str]:
    return [b["sourceCutId"] for b in d["backfills"] if b["cemented"]]


def _mixed_class(d: dict[str, Any]) -> None:
    # one backfill of a cemented cycle loses its flag (block flag kept): the
    # base integrity refuses it first — the cycle check would too
    next(b for b in d["backfills"] if b["cemented"])["cemented"] = False


def _gap(d: dict[str, Any]) -> None:
    cut = d["cuts"][0]
    cut["localBounds"]["uMax"] -= 0.25
    cut["strikeLength"] -= 0.25


def _overlap(d: dict[str, Any]) -> None:
    cut = d["cuts"][0]
    cut["localBounds"]["uMax"] += 0.25
    cut["strikeLength"] += 0.25


def _two_backfills(d: dict[str, Any]) -> None:
    extra = copy.deepcopy(d["backfills"][0])
    extra["id"] += ":B"
    d["backfills"].append(extra)


def _no_backfill(d: dict[str, Any]) -> None:
    d["backfills"].pop(0)


def _other_access(d: dict[str, Any]) -> None:
    d["cuts"][1]["accessDevelopmentId"] = "CROSSCUT:ELSEWHERE"


def _other_lift_height(d: dict[str, Any]) -> None:
    d["cuts"][1]["localBounds"]["vMin"] -= 1.0


def _interleaved_lifts(d: dict[str, Any]) -> None:
    ids = d["panels"][0]["cutIds"]
    ids[2], ids[3] = ids[3], ids[2]


def _empty_cycle(d: dict[str, Any]) -> None:
    panel = d["panels"][0]
    gone = [c for c in panel["cutIds"] if ":LF01:" in c]
    panel["cutIds"] = [c for c in panel["cutIds"] if c not in gone]
    d["cuts"] = [c for c in d["cuts"] if c["id"] not in gone]
    d["backfills"] = [b for b in d["backfills"] if b["sourceCutId"] not in gone]
    for lift in d["lifts"]:
        lift["cutIds"] = [c for c in lift["cutIds"] if c not in gone]


def _into_the_pillar(d: dict[str, Any]) -> None:
    # the last cut of a panel is stretched across the rib pillar beside it
    panel = d["panels"][0]
    reach = max(d["ribPillars"][0]["localBounds"]["uMax"], panel["uMax"]) + 0.0
    cut = max(
        (c for c in d["cuts"] if c["panelId"] == panel["id"] and c["liftIndexInBlock"] == 0),
        key=lambda c: c["localBounds"]["uMax"],
    )
    cut["localBounds"]["uMax"] = reach
    cut["strikeLength"] = reach - cut["localBounds"]["uMin"]


@pytest.mark.parametrize(
    ("mutate", "fragment", "rib"),
    [
        (_gap, "gap of", 0.0),
        (_overlap, "overlap", 0.0),
        (_two_backfills, "backfill", 0.0),
        (_no_backfill, "backfill", 0.0),
        (_other_access, "production access", 0.0),
        (_other_lift_height, "one lift per cycle", 0.0),
        (_interleaved_lifts, "whole cycles", 0.0),
        (_empty_cycle, "empty fill cycle", 0.0),
        (_mixed_class, "mixed fill class", 0.0),
        (_into_the_pillar, "rib pillar", 2.0),
    ],
)
def test_t5_t6_a_cycle_cannot_be_built_from_corrupted_cuts(
    mutate: Any, fragment: str, rib: float
) -> None:
    document = _strip(_v2_document(rib=rib))
    build_fill_cycle_plan(document, preparation_days_per_cycle=5.0, max_cycle_strike_m=1e6)
    mutate(document)
    with pytest.raises(FillCyclePlanError) as caught:
        build_fill_cycle_plan(document, preparation_days_per_cycle=5.0, max_cycle_strike_m=1e6)
    assert fragment in str(caught.value), str(caught.value)
    assert caught.value.code == "FILL_CYCLE_PLAN_INVALID"


def _verify(s: Scheduled, document: dict[str, Any], tasks: dict[str, TimelineTask]) -> str | None:
    """The two checks the timeline builder applies to a cycle schedule."""
    plan = fill_cycle_plan_of(document)
    assert plan is not None
    prod = [t for t in tasks.values() if t.target_kind == "CUT"]
    unit_ids = [c["id"] for c in document["cuts"]]
    return _cycle_ownership_failure(s.spec, unit_ids, prod, tasks) or verify_panel_lift_tasks(
        document,
        plan,
        rows_of_models(tasks),
        schedule=cf_scenario(schedule=T1_SCHEDULE).schedule,
    )


def _resolve(tasks: dict[str, TimelineTask]) -> None:
    assert solve_earliest_start(tasks) is None


def _first_cycle(document: dict[str, Any], *, cemented: bool | None = None) -> dict[str, Any]:
    return next(
        c
        for c in document["fillCyclePlan"]["cycles"]
        if cemented is None or c["cemented"] is cemented
    )


def _t5_drop_access(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    prep = tasks[c["prepTaskId"]]
    prep.dependencies.remove(dev_task_id(c["accessDevelopmentId"]))
    _resolve(tasks)


def _t5_early_fill(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    first = tasks[f"TASK:BACKFILL:{c['cutIds'][0]}"]
    first.dependencies[:] = [f"TASK:MUCKING:{c['cutIds'][0]}"]
    _resolve(tasks)


def _t5_early_fill_time_only(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    first = tasks[f"TASK:BACKFILL:{c['cutIds'][0]}"]
    first.start_day -= 1.0
    first.end_day -= 1.0


def _t5_early_cure(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    cure = tasks[c["cureTaskId"]]
    cure.dependencies[:] = [f"TASK:BACKFILL:{c['cutIds'][0]}"]
    _resolve(tasks)


def _t5_early_cure_time_only(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    cure = tasks[c["cureTaskId"]]
    cure.start_day -= 0.25
    cure.end_day -= 0.25


def _t5_no_sill_mat_cure(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d, cemented=True)
    cure = tasks[c["cureTaskId"]]
    cure.duration_days = 7.0
    cure.basis = cure.basis.model_copy(update={"quantity": 7.0})
    _resolve(tasks)


def _t5_wrong_prep_anchor(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    tasks[c["prepTaskId"]].target_id = c["cutIds"][1]


def _t5_wrong_cure_anchor(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    tasks[c["cureTaskId"]].target_id = c["cutIds"][0]


def _t5_linked_to_another_cycle(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    a, b = d["fillCyclePlan"]["cycles"][0], d["fillCyclePlan"]["cycles"][-1]
    tasks[f"TASK:STOPING:{a['cutIds'][0]}"].dependencies[:] = [b["prepTaskId"]]
    _resolve(tasks)


def _t5_drop_one_duplicate_another(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    """The count still adds up to 3·N + 2·G."""
    c = _first_cycle(d)
    gone = f"TASK:MUCKING:{c['cutIds'][1]}"
    kept = tasks[f"TASK:STOPING:{c['cutIds'][0]}"]
    for t in tasks.values():
        t.dependencies[:] = [x for x in t.dependencies if x != gone]
    del tasks[gone]
    twin = kept.model_copy(
        update={"id": kept.id + ":AGAIN", "dependencies": list(kept.dependencies)}
    )
    tasks[twin.id] = twin
    _resolve(tasks)


def _t5_wrong_rate(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    t = tasks[f"TASK:STOPING:{c['cutIds'][0]}"]
    t.basis = t.basis.model_copy(update={"rate": 2.0 * t.basis.rate})
    t.duration_days = t.basis.quantity / t.basis.rate
    _resolve(tasks)


def _t5_wrong_tonnes(tasks: dict[str, TimelineTask], d: dict[str, Any]) -> None:
    c = _first_cycle(d)
    t = tasks[f"TASK:MUCKING:{c['cutIds'][0]}"]
    t.basis = t.basis.model_copy(update={"quantity": 0.5 * t.basis.quantity})
    t.duration_days = t.basis.quantity / t.basis.rate
    _resolve(tasks)


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (_t5_drop_access, "wrong precedence"),
        (_t5_early_fill, "wrong precedence"),
        (_t5_early_fill_time_only, "starts on day"),
        (_t5_early_cure, "wrong precedence"),
        (_t5_early_cure_time_only, "starts on day"),
        (_t5_no_sill_mat_cure, "sillMatCureDays"),
        (_t5_wrong_prep_anchor, "anchored on"),
        (_t5_wrong_cure_anchor, "anchored on"),
        (_t5_linked_to_another_cycle, "wrong precedence"),
        (_t5_drop_one_duplicate_another, "do not carry exactly 3 tasks"),
        (_t5_wrong_rate, "basis rate"),
        (_t5_wrong_tonnes, "basis quantity"),
    ],
)
def test_t5_a_corrupted_task_graph_is_refused(mutate: Any, fragment: str) -> None:
    document = _v2_document()
    s = _scheduled(document, fill_cycle(5.0))
    tasks = {tid: t.model_copy(deep=True) for tid, t in s.tasks.items()}
    assert _verify(s, document, tasks) is None
    count = len([t for t in tasks.values() if t.target_kind == "CUT"])
    mutate(tasks, document)
    # the corruption keeps the 3·N + 2·G count: a count is not a contract
    assert len([t for t in tasks.values() if t.target_kind == "CUT"]) == count
    reason = _verify(s, document, tasks)
    assert reason is not None and fragment in reason, reason


def test_t5_the_contract_alone_catches_the_swap_that_keeps_the_count() -> None:
    """Without the builder's structural pass, the method contract still names
    the missing and the unexpected task."""
    document = _v2_document()
    s = _scheduled(document, fill_cycle(5.0))
    tasks = {tid: t.model_copy(deep=True) for tid, t in s.tasks.items()}
    _t5_drop_one_duplicate_another(tasks, document)
    plan = fill_cycle_plan_of(document)
    assert plan is not None
    reason = verify_panel_lift_tasks(document, plan, rows_of_models(tasks))
    assert reason is not None and "missing ['TASK:MUCKING:" in reason and ":AGAIN" in reason


def test_t5_the_builder_refuses_a_cycle_schedule_without_a_task_contract() -> None:
    """``verify_tasks`` is mandatory for a schedule with cycles — the builder
    never accepts ``3·N + 2·G`` as the whole check (source of the guard)."""
    import inspect

    from minegen.scheduling import builder

    src = inspect.getsource(builder.MineTimelineBuilder.build)
    assert "a production schedule with cycles carries no task contract" in src
    # and the PER_CUT_V1 / Longhole / Room & Pillar aggregate contract is the
    # unchanged formula with zero cycle tasks
    assert "spec.tasks_per_unit * n_units + spec.tasks_per_cycle * n_cycles" in src
    v1 = schedule_synthetic(synthetic_cut_fill(), cf_scenario(schedule=T1_SCHEDULE))
    assert not isinstance(v1, str)
    assert (v1.spec.tasks_per_unit, v1.spec.tasks_per_cycle, v1.spec.cycles) == (5, 0, None)
    assert v1.spec.verify_tasks is None


@pytest.mark.parametrize(
    ("scenario_fill", "strip", "fragment"),
    [
        (None, False, "FILL_CYCLE_CONFIG_MISMATCH"),
        (fill_cycle(5.0), True, "FILL_CYCLE_RESULT_MISSING"),
        (fill_cycle(6.0), False, "FILL_CYCLE_CONFIG_MISMATCH"),
        (fill_cycle(5.0, limit=999.0), False, "FILL_CYCLE_CONFIG_MISMATCH"),
    ],
)
def test_t5_a_fill_cycle_that_survives_on_one_side_only_is_never_scheduled_as_v1(
    scenario_fill: dict[str, Any] | None, strip: bool, fragment: str
) -> None:
    document = _v2_document()
    if strip:
        document = _strip(document)
    refused = schedule_synthetic(document, cf_scenario(fill=scenario_fill, schedule=T1_SCHEDULE))
    assert isinstance(refused, str) and refused.startswith(fragment), refused


# --------------------------------------------------------------------------- #
# T6 — limits of application
# --------------------------------------------------------------------------- #


def test_t6_the_declared_strike_limit_admits_equality_and_refuses_any_excess() -> None:
    document = synthetic_cut_fill(panels=3, lifts=2, cuts_per_cycle=3, panel_length=20.0)
    actual = 20.0
    for limit in (actual, actual + 1.0, actual - 0.5 * GEOMETRY_TOLERANCE_M):
        plan = build_fill_cycle_plan(
            document, preparation_days_per_cycle=5.0, max_cycle_strike_m=limit
        )
        assert len(plan.cycles) == 6
        assert max(c.strike_length for c in plan.cycles) == pytest.approx(actual)
    with pytest.raises(FillCyclePlanError) as caught:
        build_fill_cycle_plan(
            document,
            preparation_days_per_cycle=5.0,
            max_cycle_strike_m=actual - 10.0 * GEOMETRY_TOLERANCE_M,
        )
    err = caught.value
    assert err.code == "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED"
    text = str(err)
    # the panel, the lift, the actual and the declared value are all named
    assert "CYCLE:L02-L01:P00:LF00" in text and "panel PANEL:L02-L01:P00" in text
    assert "lift 0 of block BLOCK:L02-L01" in text
    assert "20.000000 m" in text and "maxCycleStrikeM 19.99999" in text
    assert "6 of 6 fill cycles" in text and "and 1 more" in text
    # width, height and exposed volume come with it; it is not a stability value
    assert "thickness 6.000 m" in text and "vertical height 4.000 m" in text and "m³" in text
    assert "not a stability criterion" in text and "nothing is split" in text


def test_t6_a_non_integer_real_partition_is_judged_on_its_actual_length() -> None:
    """Real panels are an equal partition of the strike extent, so the actual
    cycle length is rarely the nominal one: 200 m in 7 panels = 28.571… m."""
    actual = 200.0 / 7.0
    document = synthetic_cut_fill(panels=7, lifts=1, cuts_per_cycle=2, panel_length=actual)
    plan = build_fill_cycle_plan(document, preparation_days_per_cycle=5.0, max_cycle_strike_m=30.0)
    lengths = [c.strike_length for c in plan.cycles]
    assert len(lengths) == 7 and all(x == pytest.approx(actual, abs=1e-9) for x in lengths)
    # 28.5 m is below the actual 28.571 m: refused, never rounded or raised
    with pytest.raises(FillCyclePlanError) as caught:
        build_fill_cycle_plan(document, preparation_days_per_cycle=5.0, max_cycle_strike_m=28.5)
    assert caught.value.code == "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED"
    assert "28.571429 m" in str(caught.value)
    # with rib pillars the cycle is the MINED span, which is shorter
    ribbed = synthetic_cut_fill(panels=7, lifts=1, cuts_per_cycle=2, panel_length=actual, rib=3.0)
    plan = build_fill_cycle_plan(ribbed, preparation_days_per_cycle=5.0, max_cycle_strike_m=28.5)
    assert max(c.strike_length for c in plan.cycles) == pytest.approx(actual - 1.5, abs=1e-9)
    assert min(c.strike_length for c in plan.cycles) == pytest.approx(actual - 3.0, abs=1e-9)


@pytest.mark.parametrize("bad", [0.0, -1.0, math.inf, -math.inf, math.nan, None, "5", True])
@pytest.mark.parametrize("which", ["preparation_days_per_cycle", "max_cycle_strike_m"])
def test_t6_the_plan_function_refuses_non_positive_or_non_finite_inputs(
    bad: Any, which: str
) -> None:
    document = synthetic_cut_fill()
    kwargs: dict[str, Any] = {"preparation_days_per_cycle": 5.0, "max_cycle_strike_m": 50.0}
    kwargs[which] = bad
    with pytest.raises(FillCyclePlanError) as caught:
        build_fill_cycle_plan(document, **kwargs)
    assert caught.value.code == "FILL_CYCLE_CONFIG_INVALID"


FILL = {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 5.0, "maxCycleStrikeM": 50.0}


@pytest.mark.parametrize(
    ("block", "fragment"),
    [
        ({"mode": "PER_CUT_V1"}, "selected by OMITTING fillCycle"),
        ({"mode": "PER_CUT_V1", "preparationDaysPerCycle": 5.0}, "selected by OMITTING fillCycle"),
        ({**FILL, "mode": "WHOLE_BLOCK_V3"}, "PANEL_LIFT_V2"),
        ({"preparationDaysPerCycle": 5.0, "maxCycleStrikeM": 50.0}, "mode"),
        ({"mode": "PANEL_LIFT_V2", "maxCycleStrikeM": 50.0}, "preparationDaysPerCycle"),
        ({"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 5.0}, "maxCycleStrikeM"),
        ({**FILL, "preparationDaysPerCycle": 0.0}, "greater than 0"),
        ({**FILL, "preparationDaysPerCycle": -5.0}, "greater than 0"),
        ({**FILL, "maxCycleStrikeM": 0.0}, "greater than 0"),
        ({**FILL, "maxCycleStrikeM": -1.0}, "greater than 0"),
        ({**FILL, "maxCycleStrikeM": math.inf}, "finite"),
        ({**FILL, "preparationDaysPerCycle": math.nan}, "finite"),
        ({**FILL, "autoSplit": True}, "Extra inputs are not permitted"),
        ("PANEL_LIFT_V2", "fillCycle"),
    ],
)
def test_t6_the_schema_refuses_every_malformed_fill_cycle(block: Any, fragment: str) -> None:
    with pytest.raises(ValidationError) as caught:
        CutFillParameters.model_validate({"fillCycle": block})
    assert fragment in str(caught.value), str(caught.value)


def test_fill_cycle_input_contract_absent_is_per_cut_v1_and_serializes_no_key() -> None:
    plain = CutFillParameters()
    assert plain.fill_cycle is None and plain.fill_cycle_mode == "PER_CUT_V1"
    assert "fillCycle" not in plain.model_dump(mode="json", by_alias=True)
    assert "fill_cycle" not in plain.model_dump()
    # an explicit null is the same absence
    assert CutFillParameters.model_validate({"fillCycle": None}) == plain
    v2 = CutFillParameters.model_validate({"fillCycle": FILL})
    assert v2.fill_cycle_mode == "PANEL_LIFT_V2"
    assert v2.model_dump(mode="json", by_alias=True)["fillCycle"] == FILL
    # round trip through the scenario's mining block
    mining = MiningConfig.model_validate(
        {"method": "CUT_AND_FILL", "methodParameters": {"fillCycle": FILL}}
    )
    again = MiningConfig.model_validate(mining.model_dump(mode="json", by_alias=True))
    assert again == mining
    assert again.method_parameters is not None
    assert again.method_parameters.model_dump(mode="json", by_alias=True)["fillCycle"] == FILL
    # the default Cut & Fill document is exactly the pre-E1 one
    default = MiningConfig.model_validate({"method": "CUT_AND_FILL"})
    assert "fillCycle" not in default.model_dump(mode="json", by_alias=True)["methodParameters"]


@pytest.mark.parametrize(
    "method", [MiningMethodType.LONGHOLE_OPEN_STOPING, MiningMethodType.ROOM_AND_PILLAR]
)
def test_t6_a_fill_cycle_under_another_method_is_refused(method: MiningMethodType) -> None:
    with pytest.raises(ValidationError):
        MiningConfig.model_validate(
            {"method": method.value, "methodParameters": {"fillCycle": FILL}}
        )


def test_t6_underhand_keeps_its_typed_refusal_under_a_fill_cycle() -> None:
    fill = fill_cycle(5.0)
    document = synthetic_cut_fill(fill=fill)
    document["sequencing"]["stopingDirection"] = "UNDERHAND"
    refused = schedule_synthetic(
        document, cf_scenario(fill=fill, schedule=T1_SCHEDULE, stopingDirection="UNDERHAND")
    )
    assert isinstance(refused, str) and refused.startswith("UNSUPPORTED_STOPING_DIRECTION")


def test_the_cycle_tolerance_is_the_methods_existing_geometry_tolerance() -> None:
    assert GEOMETRY_TOLERANCE_M == cut_fill_module.STATION_TOLERANCE


def test_cycle_identity_names_block_panel_and_lift_never_a_cut() -> None:
    assert fill_cycle_id("L03", "L02", 7, 11) == "CYCLE:L03-L02:P07:LF11"
    document = synthetic_cut_fill(panels=2, lifts=2, cuts_per_cycle=4, fill=fill_cycle(5.0))
    plan = document["fillCyclePlan"]
    assert plan["cycleCount"] == 4 and plan["maxCutsPerCycle"] == 4
    assert plan["cementedCycleCount"] == 0
    for cycle in plan["cycles"]:
        assert cycle["id"] == fill_cycle_id(
            cycle["lowerLevelId"],
            cycle["upperLevelId"],
            cycle["panelIndex"],
            cycle["liftIndexInBlock"],
        )
        assert cycle["prepTaskId"] == f"TASK:PREP:{cycle['id']}"
        assert cycle["cureTaskId"] == f"TASK:CURE:{cycle['id']}"
        assert len(cycle["cutIds"]) == len(cycle["backfillIds"]) == 4
        assert cycle["strikeLength"] == pytest.approx(20.0)
    # the same panel × lift in 8 cuts is the SAME four cycles
    finer = synthetic_cut_fill(panels=2, lifts=2, cuts_per_cycle=8, fill=fill_cycle(5.0))
    assert [c["id"] for c in finer["fillCyclePlan"]["cycles"]] == [c["id"] for c in plan["cycles"]]
    for a, b in zip(finer["fillCyclePlan"]["cycles"], plan["cycles"], strict=True):
        assert a["localBounds"] == pytest.approx(b["localBounds"])
        assert a["geometricVolumeM3"] == pytest.approx(b["geometricVolumeM3"])
        assert a["tonnes"] == pytest.approx(b["tonnes"])


def test_attaching_a_plan_changes_nothing_else_in_the_document() -> None:
    plain = synthetic_cut_fill(level_ids=("L01", "L02", "L03"), panels=2, lifts=2)
    with_plan = attach_plan(copy.deepcopy(plain), fill_cycle(5.0))
    assert set(with_plan) - set(plain) == {"fillCyclePlan"}
    assert {k: v for k, v in with_plan.items() if k != "fillCyclePlan"} == plain


def test_spec_cycles_mirror_the_plan() -> None:
    document = _v2_document()
    s = _scheduled(document, fill_cycle(5.0))
    assert s.spec.cycles is not None
    plan = document["fillCyclePlan"]["cycles"]
    assert [dataclasses.asdict(c) for c in s.spec.cycles] == [
        {
            "cycle_id": c["id"],
            "block_id": c["blockId"],
            "panel_id": c["panelId"],
            "lift_index_in_block": c["liftIndexInBlock"],
            "cemented": c["cemented"],
            "unit_ids": tuple(c["cutIds"]),
            "prep_task_id": c["prepTaskId"],
            "cure_task_id": c["cureTaskId"],
        }
        for c in plan
    ]
    assert [u.unit_id for u in s.spec.units] == [c["id"] for c in document["cuts"]]

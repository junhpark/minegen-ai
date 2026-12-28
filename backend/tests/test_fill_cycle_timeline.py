"""E1 (rule 232) — fill cycles on the small seed-42 mine, through the REAL
generator, timeline builder, analysis and what-if (in memory; the API, the
stored files, MineExchange and the adapters are in
``tests/test_fill_cycle_e2e.py``).

T2  the PER_CUT_V1 record of the fixture is reproduced; the same geometry
    under PANEL_LIFT_V2 has the expected structure (84 cycles, 8 cemented,
    3·336 + 2·84 = 1 176 production tasks, 1 225 with the 49 development
    tasks) and its days are re-derived independently from tasks and
    dependencies alone
T3  50 m cuts in the 50 m panels (one cut per cycle): the two cycles give
    the same task windows, quantities and planning economics
T4  both block orders on the real geometry: every vertical gate present, no
    overlap inside a panel, real overlap between independent panels, at most
    ``maxConcurrentPanels`` panels open on [start, end)
T5  the timeline builder refuses a corrupted schedule; a corrupted stored
    pair is refused by the one contract the reader, the analysis and
    MineExchange share
T7  quantities and the direct variable costs are the same under both cycles;
    what differs is the fixed operating cost of the shorter duration and the
    timing — reconciled exactly; nothing is counted twice; no economics
    configuration → no NPV
T9  determinism: the same input gives the same normalized documents
"""

from __future__ import annotations

import copy
import dataclasses
import itertools
import json
import math
from typing import Any

import pytest

from minegen.analysis.builder import AnalysisInputs, SourceRead, build_analysis
from minegen.analysis.economics import EconomicsConfig
from minegen.analysis.integrity import AnalysisSourceInconsistentError
from minegen.analysis.sensitivity import SensitivityInputs, WhatIfFactors, evaluate_what_if
from minegen.analysis.timeseries import build_timeseries
from minegen.core.enums import TaskType
from minegen.core.models import Scenario
from minegen.demos.bake import DEMO_ECONOMICS
from minegen.mining.methods.contracts import ProductionScheduleSpec
from minegen.mining.methods.cut_fill import CutFillPlan
from minegen.mining.methods.fill_cycle_contract import verify_fill_cycle_timeline
from minegen.mining.models import parse_production_payload
from minegen.network.models import NetworkPayload
from minegen.scheduling.builder import MineTimelineBuilder
from minegen.scheduling.models import TimelinePayload
from minegen.world.synthetic_world import generate_world
from tests.fill_cycle_support import cf_scenario, fill_cycle
from tests.phase21a_parity_support import REV, _stopes
from tests.phase21bc_baseline_support import layout_full_chain

#: the per-panel strike length of the fixture (200 m of strike in 4 panels):
#: the declared limit of the V2 case — exactly the actual length
FILL = fill_cycle(5.0, 50.0)

# -- the PER_CUT_V1 record of the fixture (tests/fixtures/h2cf/
#    cut_fill_characterization_after.json, quoted by the E1 directive §T2) --- #
V1_RECORD = {
    "cuts": 336,
    "backfills": 336,
    "cementedBackfills": 32,
    "blocks": 3,
    "panelsPerBlock": 4,
    "liftIndices": 21,
    "productionTasks": 1680,
    "tasks": 1729,
    "developmentTasks": 49,
    "tonnes": 536345.5973278597,
    "volume": 191551.9990456642,
    "firstStopingDay": 298.17839147118497,
    "endDay": 3293.685054956718,
}
#: measured on this PR (PANEL_LIFT_V2, 5 days per cycle, 50 m): a
#: characterization of the real DAG, re-derived independently below — never
#: an estimate scaled from a task count
V2_END_DAY = 1529.685054956719


def _build(case: dict[str, Any], sc: Scenario, production: dict[str, Any]) -> TimelinePayload:
    return MineTimelineBuilder(sc).build(
        case["network"],
        production,
        case["ramp"],
        case["levels"],
        REV,
        accesses_payload=case["accesses"],
    )


@pytest.fixture(scope="module")
def chain() -> dict[str, Any]:
    """The V1 chain of the small scenario and the SAME upstream with the V2
    production + timeline."""
    sc1 = cf_scenario()
    world = generate_world(sc1)
    case = layout_full_chain(sc1, world)
    sc2 = cf_scenario(fill=FILL)
    production = _stopes(sc2, world, case["levels"])
    assert production["status"] == "SUCCESS", production["failureReason"]
    timeline = _build(case, sc2, production)
    assert timeline.status == "SUCCESS", timeline.failure_reason
    return {
        "world": world,
        "case": case,
        "v1": {"scenario": sc1, "stopes": case["stopes"], "timeline": case["timeline"]},
        "v2": {
            "scenario": sc2,
            "stopes": production,
            "timeline": timeline.model_dump(mode="json", by_alias=True),
        },
    }


def _recompute(tasks: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    """INDEPENDENT earliest-start recomputation from the task list and its
    dependencies only (no builder, no plan): Kahn order, start = latest
    predecessor end, end = start + duration. Raises on a missing dependency,
    a cycle, a duplicate id or a non-finite / negative duration."""
    by_id: dict[str, dict[str, Any]] = {}
    for t in tasks:
        assert t["id"] not in by_id, f"duplicate task {t['id']}"
        assert math.isfinite(t["durationDays"]) and t["durationDays"] >= 0.0, t["id"]
        by_id[t["id"]] = t
    indegree = {tid: 0 for tid in by_id}
    dependents: dict[str, list[str]] = {tid: [] for tid in by_id}
    for t in tasks:
        for dep in t["dependencies"]:
            assert dep in by_id, f"{t['id']} depends on missing {dep}"
            indegree[t["id"]] += 1
            dependents[dep].append(t["id"])
    ready = sorted(tid for tid, n in indegree.items() if n == 0)
    window: dict[str, tuple[float, float]] = {}
    while ready:
        tid = ready.pop()
        t = by_id[tid]
        start = max((window[d][1] for d in t["dependencies"]), default=0.0)
        window[tid] = (start, start + t["durationDays"])
        for nxt in dependents[tid]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)
    assert len(window) == len(by_id), "the task graph has a cycle"
    return window


# --------------------------------------------------------------------------- #
# T2 — the fixture: V1 record reproduced, V2 expected structure
# --------------------------------------------------------------------------- #


def test_t2_the_per_cut_v1_record_of_the_fixture_is_reproduced(chain: dict[str, Any]) -> None:
    production, timeline = chain["v1"]["stopes"], chain["v1"]["timeline"]
    m, tm = production["metrics"], timeline["metrics"]
    assert "fillCyclePlan" not in production
    assert "fillCycles" not in timeline["production"]
    assert "fillCycleMode" not in timeline["production"] and "fillCycleCount" not in tm
    assert (
        "fillCycle"
        not in chain["v1"]["scenario"].mining.model_dump(mode="json", by_alias=True)[
            "methodParameters"
        ]
    )
    assert (m["cutCount"], m["backfillCount"], m["cementedBackfillCount"]) == (
        V1_RECORD["cuts"],
        V1_RECORD["backfills"],
        V1_RECORD["cementedBackfills"],
    )
    assert m["blockCount"] == V1_RECORD["blocks"]
    assert m["panelCount"] == V1_RECORD["blocks"] * V1_RECORD["panelsPerBlock"]
    assert m["liftCount"] == V1_RECORD["liftIndices"]
    assert tm["productionTaskCount"] == V1_RECORD["productionTasks"] == 5 * V1_RECORD["cuts"]
    assert tm["taskCount"] == V1_RECORD["tasks"]
    assert tm["developmentTaskCount"] == V1_RECORD["developmentTasks"]
    assert m["totalTonnes"] == pytest.approx(V1_RECORD["tonnes"], rel=1e-12)
    assert m["totalGeometricVolumeM3"] == pytest.approx(V1_RECORD["volume"], rel=1e-12)
    assert tm["firstStopingDay"] == pytest.approx(V1_RECORD["firstStopingDay"], rel=1e-9)
    assert tm["endDay"] == pytest.approx(V1_RECORD["endDay"], rel=1e-9)
    # one fill cycle per cut: 336 cycles, 32 of them cemented
    preps = [t for t in timeline["tasks"] if t["taskType"] == "STOPE_PREPARATION"]
    cures = [t for t in timeline["tasks"] if t["taskType"] == "CURE_BACKFILL"]
    assert len(preps) == len(cures) == 336
    assert sum(1 for t in cures if t["durationDays"] == 28.0) == 32


def test_t2_the_same_geometry_under_panel_lift_v2_has_the_expected_structure(
    chain: dict[str, Any],
) -> None:
    v1, v2 = chain["v1"], chain["v2"]
    p1, p2 = v1["stopes"], v2["stopes"]
    # the SAME production geometry: everything but the plan block is identical
    assert set(p2) - set(p1) == {"fillCyclePlan"}
    for key in p1:
        assert p2[key] == p1[key], key
    plan = p2["fillCyclePlan"]
    assert plan["mode"] == "PANEL_LIFT_V2"
    assert (plan["preparationDaysPerCycle"], plan["maxCycleStrikeM"]) == (5.0, 50.0)
    # 21 global lift indices × 4 panels per block = 84 cycles (NOT × 12 panels)
    assert plan["cycleCount"] == len(plan["cycles"]) == 84 == 21 * 4
    assert plan["cementedCycleCount"] == 8
    assert plan["maxCutsPerCycle"] == 4 and plan["maxCycleStrikeLength"] == pytest.approx(50.0)
    assert {len(c["cutIds"]) for c in plan["cycles"]} == {4}
    assert sorted(cid for c in plan["cycles"] for cid in c["cutIds"]) == sorted(
        c["id"] for c in p2["cuts"]
    )
    cemented_cuts = {b["sourceCutId"] for b in p2["backfills"] if b["cemented"]}
    assert len(cemented_cuts) == 32
    assert {cid for c in plan["cycles"] if c["cemented"] for cid in c["cutIds"]} == cemented_cuts
    tl = v2["timeline"]
    tm = tl["metrics"]
    assert tm["productionTaskCount"] == 1176 == 3 * 336 + 2 * 84
    assert tm["taskCount"] == 1225 and tm["developmentTaskCount"] == 49
    assert tm["fillCycleCount"] == 84 and tm["productionObjectCount"] == 336
    assert tl["production"]["fillCycleMode"] == "PANEL_LIFT_V2"
    assert len(tl["production"]["fillCycles"]) == 84
    by_type: dict[str, int] = {}
    for t in tl["tasks"]:
        if t["targetKind"] == "CUT":
            by_type[t["taskType"]] = by_type.get(t["taskType"], 0) + 1
    assert by_type == {
        "STOPE_PREPARATION": 84,
        "STOPING": 336,
        "MUCKING": 336,
        "BACKFILL": 336,
        "CURE_BACKFILL": 84,
    }
    # the development schedule is untouched by the fill cycle
    dev1 = [t for t in v1["timeline"]["tasks"] if t["targetKind"] == "DEVELOPMENT"]
    dev2 = [t for t in tl["tasks"] if t["targetKind"] == "DEVELOPMENT"]
    assert dev1 == dev2 and len(dev2) == 49
    assert tl["developments"] == v1["timeline"]["developments"]
    # quantities: the same tonnes and the same fill volume
    assert tm["totalScheduledTonnes"] == v1["timeline"]["metrics"]["totalScheduledTonnes"]
    stoped = math.fsum(t["basis"]["quantity"] for t in tl["tasks"] if t["taskType"] == "STOPING")
    filled = math.fsum(t["basis"]["quantity"] for t in tl["tasks"] if t["taskType"] == "BACKFILL")
    assert stoped == pytest.approx(V1_RECORD["tonnes"], rel=1e-12)
    assert filled == pytest.approx(V1_RECORD["volume"], rel=1e-12)


def test_t2_v2_days_are_rederived_independently_from_tasks_and_dependencies(
    chain: dict[str, Any],
) -> None:
    tl = chain["v2"]["timeline"]
    window = _recompute(tl["tasks"])
    for t in tl["tasks"]:
        start, end = window[t["id"]]
        assert t["startDay"] == pytest.approx(start, rel=1e-12, abs=1e-9), t["id"]
        assert t["endDay"] == pytest.approx(end, rel=1e-12, abs=1e-9), t["id"]
    end_day = max(end for _, end in window.values())
    first_stoping = min(window[t["id"]][0] for t in tl["tasks"] if t["taskType"] == "STOPING")
    assert tl["metrics"]["endDay"] == pytest.approx(end_day, rel=1e-12)
    assert tl["metrics"]["firstStopingDay"] == pytest.approx(first_stoping, rel=1e-12)
    # equal preparation (5 days) → the first cut starts on the same day as V1
    assert first_stoping == pytest.approx(V1_RECORD["firstStopingDay"], rel=1e-9)
    assert end_day == pytest.approx(V2_END_DAY, rel=1e-9)
    assert end_day < V1_RECORD["endDay"]
    # every cycle is released when its cure ends, and never before its last fill
    tasks = {t["id"]: t for t in tl["tasks"]}
    for cycle in tl["production"]["fillCycles"]:
        cure = tasks[cycle["cureTaskId"]]
        assert cycle["releaseDay"] == cure["endDay"] == window[cure["id"]][1]
        last_fill = tasks[f"TASK:BACKFILL:{cycle['cutIds'][-1]}"]
        assert cure["startDay"] == last_fill["endDay"]
        assert tasks[cycle["prepTaskId"]]["targetId"] == cycle["cutIds"][0]
        assert cure["targetId"] == cycle["cutIds"][-1]
    # the pair holds the shared contract, with and without the scenario's rates
    production = chain["v2"]["stopes"]
    assert verify_fill_cycle_timeline(production, tl) is None
    assert (
        verify_fill_cycle_timeline(production, tl, schedule=chain["v2"]["scenario"].schedule)
        is None
    )
    # and so does the V1 pair — there is nothing to check for it
    assert verify_fill_cycle_timeline(chain["v1"]["stopes"], chain["v1"]["timeline"]) is None


def test_t2_a_cut_is_backfilled_before_its_cycle_is_released(chain: dict[str, Any]) -> None:
    tl = chain["v2"]["timeline"]
    units = {u["unitId"]: u for u in tl["production"]["units"]}
    tasks = {t["id"]: t for t in tl["tasks"]}
    for cycle in tl["production"]["fillCycles"]:
        first = cycle["cutIds"][0]
        states = {x["state"]: x["day"] for x in units[first]["transitions"]}
        assert list(states) == ["ACTIVE", "MINED", "VOID", "BACKFILLED"]
        assert states["ACTIVE"] == tasks[f"TASK:STOPING:{first}"]["startDay"]
        assert states["MINED"] == tasks[f"TASK:STOPING:{first}"]["endDay"]
        assert states["VOID"] == tasks[f"TASK:MUCKING:{first}"]["endDay"]
        assert states["BACKFILLED"] == tasks[f"TASK:BACKFILL:{first}"]["endDay"]
        # the first cut is filled while the last one is still open and the
        # cycle is not released
        last = cycle["cutIds"][-1]
        last_filled = tasks[f"TASK:BACKFILL:{last}"]["endDay"]
        assert states["BACKFILLED"] < last_filled < cycle["releaseDay"]


# --------------------------------------------------------------------------- #
# T4 — both block orders on the real geometry
# --------------------------------------------------------------------------- #


def _max_open(windows: list[tuple[float, float]]) -> int:
    events = sorted([(s, 1) for s, _ in windows] + [(e, -1) for _, e in windows])
    best = current = 0
    for _, delta in sorted(events, key=lambda x: (x[0], x[1])):  # [start, end)
        current += delta
        best = max(best, current)
    return best


@pytest.mark.parametrize("block_order", ["SHALLOW_TO_DEEP", "DEEP_TO_SHALLOW"])
@pytest.mark.parametrize("concurrent", [1, 2, 4])
def test_t4_block_orders_gates_and_concurrency_on_the_real_geometry(
    chain: dict[str, Any], block_order: str, concurrent: int
) -> None:
    sc = cf_scenario(fill=FILL, blockOrder=block_order, maxConcurrentPanels=concurrent)
    production = _stopes(sc, chain["world"], chain["case"]["levels"])
    assert production["status"] == "SUCCESS", production["failureReason"]
    built = _build(chain["case"], sc, production)
    assert built.status == "SUCCESS", built.failure_reason
    tl = built.model_dump(mode="json", by_alias=True)
    tasks = {t["id"]: t for t in tl["tasks"]}
    cycles = tl["production"]["fillCycles"]
    plan = {c["id"]: c for c in production["fillCyclePlan"]["cycles"]}
    block = {b["id"]: b for b in production["blocks"]}
    above = {
        b["id"]: o["id"]
        for b in production["blocks"]
        for o in production["blocks"]
        if o["lowerLevelId"] == b["upperLevelId"]
    }
    below = {v: k for k, v in above.items()}
    by_key = {
        (c["blockId"], plan[c["cycleId"]]["panelIndex"], c["liftIndexInBlock"]): c for c in cycles
    }
    top = {bid: max(c["liftIndexInBlock"] for c in cycles if c["blockId"] == bid) for bid in block}
    gates = 0
    for c in cycles:
        prep = tasks[c["prepTaskId"]]
        index = plan[c["cycleId"]]["panelIndex"]
        if block_order == "SHALLOW_TO_DEEP" and c["liftIndexInBlock"] == top[c["blockId"]]:
            up = above.get(c["blockId"])
            if up is not None and block[up]["sillMatRequired"]:
                sill = by_key[(up, index, 0)]
                assert sill["cemented"] and sill["cureTaskId"] in prep["dependencies"]
                assert prep["startDay"] >= tasks[sill["cureTaskId"]]["endDay"]
                gates += 1
        if block_order == "DEEP_TO_SHALLOW" and c["liftIndexInBlock"] == 0:
            down = below.get(c["blockId"])
            if down is not None:
                last = by_key[(down, index, top[down])]
                assert last["cureTaskId"] in prep["dependencies"]
                assert prep["startDay"] >= tasks[last["cureTaskId"]]["endDay"]
                gates += 1
    # 3 blocks → 2 interfaces × 4 panel indices: not one vertical gate missing
    assert gates == 8
    owner = {cid: c["panelId"] for c in cycles for cid in c["cutIds"]}
    spans: dict[str, list[tuple[float, float]]] = {}
    for t in tl["tasks"]:
        if t["targetKind"] == "CUT":
            spans.setdefault(owner[t["targetId"]], []).append((t["startDay"], t["endDay"]))
    for pid, windows in spans.items():
        windows.sort()
        assert all(b[0] >= a[1] - 1e-9 for a, b in itertools.pairwise(windows)), (
            f"tasks overlap inside {pid}"
        )
    panel_windows = [(min(s for s, _ in w), max(e for _, e in w)) for w in spans.values()]
    open_at_once = _max_open(panel_windows)
    assert open_at_once <= concurrent
    if concurrent > 1:
        assert open_at_once >= 2  # independent panels really are worked together
    assert any(c["cemented"] for c in cycles) is (block_order == "SHALLOW_TO_DEEP")
    assert verify_fill_cycle_timeline(production, tl, schedule=sc.schedule) is None


# --------------------------------------------------------------------------- #
# T5 — the builder and the shared contract refuse corruption
# --------------------------------------------------------------------------- #


def _first_cycle(spec: ProductionScheduleSpec, *, cemented: bool | None = None) -> Any:
    assert spec.cycles is not None
    return next(c for c in spec.cycles if cemented is None or c.cemented is cemented)


def _edit(spec: ProductionScheduleSpec, task_id: str, **changes: Any) -> ProductionScheduleSpec:
    tasks = [dataclasses.replace(t, **changes) if t.id == task_id else t for t in spec.tasks]
    assert tasks != spec.tasks, task_id
    return dataclasses.replace(spec, tasks=tasks)


def _g_drop_access(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    c = _first_cycle(spec)
    prep = next(t for t in spec.tasks if t.id == c.prep_task_id)
    kept = [d for d in prep.dependencies if not d.startswith("TASK:DEVELOP")]
    assert len(kept) == len(prep.dependencies) - 1
    return _edit(spec, c.prep_task_id, dependencies=kept)


def _g_early_fill(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    c = _first_cycle(spec)
    return _edit(
        spec, f"TASK:BACKFILL:{c.unit_ids[0]}", dependencies=[f"TASK:MUCKING:{c.unit_ids[0]}"]
    )


def _g_early_cure(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    c = _first_cycle(spec)
    return _edit(spec, c.cure_task_id, dependencies=[f"TASK:BACKFILL:{c.unit_ids[0]}"])


def _g_no_sill_mat_cure(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    c = _first_cycle(spec, cemented=True)
    cure = next(t for t in spec.tasks if t.id == c.cure_task_id)
    return _edit(
        spec,
        c.cure_task_id,
        duration_days=7.0,
        basis=cure.basis.model_copy(update={"quantity": 7.0}),
    )


def _g_wrong_anchor(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    c = _first_cycle(spec)
    return _edit(spec, c.prep_task_id, target_id=c.unit_ids[1])


def _g_other_cycle(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    assert spec.cycles is not None
    # the LAST cycle's first cut is hung on the FIRST cycle's preparation (a
    # task that already exists when the builder inserts it)
    first, last = spec.cycles[0], spec.cycles[-1]
    return _edit(spec, f"TASK:STOPING:{last.unit_ids[0]}", dependencies=[first.prep_task_id])


def _g_swap_keeping_the_count(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    """One task removed and another duplicated: still 3·N + 2·G tasks. The
    removed one is the LAST cycle's cure (nothing depends on it and no cut
    state is bound to it), so the task list stays insertable and solvable."""
    assert spec.cycles is not None
    gone = spec.cycles[-1].cure_task_id
    kept = next(t for t in spec.tasks if t.id == f"TASK:STOPING:{spec.cycles[0].unit_ids[0]}")
    tasks = [
        dataclasses.replace(kept, id=kept.id + ":AGAIN") if t.id == gone else t for t in spec.tasks
    ]
    assert len(tasks) == len(spec.tasks) and not any(gone in t.dependencies for t in tasks)
    return dataclasses.replace(spec, tasks=tasks)


def _g_no_contract(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    return dataclasses.replace(spec, verify_tasks=None)


def _g_no_cycles(spec: ProductionScheduleSpec) -> ProductionScheduleSpec:
    return dataclasses.replace(spec, cycles=None)


@pytest.mark.parametrize(
    ("corrupt", "fragment"),
    [
        (_g_drop_access, "wrong precedence"),
        (_g_early_fill, "wrong precedence"),
        (_g_early_cure, "wrong precedence"),
        (_g_no_sill_mat_cure, "sillMatCureDays"),
        (_g_wrong_anchor, "anchored on"),
        (_g_other_cycle, "wrong precedence"),
        (_g_swap_keeping_the_count, "has no cure task"),
        (_g_no_contract, "carries no task contract"),
        (_g_no_cycles, "tasksPerCycle"),
    ],
)
def test_t5_the_timeline_builder_refuses_a_corrupted_fill_cycle_schedule(
    chain: dict[str, Any], monkeypatch: pytest.MonkeyPatch, corrupt: Any, fragment: str
) -> None:
    """GENERATION: whatever a plan hands the builder, a schedule that is not
    the fill-cycle contract of the production artifact is a FAILED timeline —
    including the swap that keeps 3·N + 2·G."""
    original = CutFillPlan.production_schedule

    def corrupted(self: CutFillPlan, *args: Any, **kw: Any) -> ProductionScheduleSpec | str:
        spec = original(self, *args, **kw)
        assert not isinstance(spec, str), spec
        return corrupt(spec)

    monkeypatch.setattr(CutFillPlan, "production_schedule", corrupted)
    built = _build(chain["case"], chain["v2"]["scenario"], chain["v2"]["stopes"])
    assert built.status == "FAILED" and built.tasks == []
    assert built.failure_reason is not None and fragment in built.failure_reason


def _task(tl: dict[str, Any], task_id: str) -> dict[str, Any]:
    return next(t for t in tl["tasks"] if t["id"] == task_id)


def _cycle0(tl: dict[str, Any], *, cemented: bool | None = None) -> dict[str, Any]:
    return next(
        c for c in tl["production"]["fillCycles"] if cemented is None or c["cemented"] is cemented
    )


def _d_drop_access(p: dict[str, Any], tl: dict[str, Any]) -> None:
    prep = _task(tl, _cycle0(tl)["prepTaskId"])
    prep["dependencies"] = [d for d in prep["dependencies"] if not d.startswith("TASK:DEVELOP")]


def _d_early_fill(p: dict[str, Any], tl: dict[str, Any]) -> None:
    t = _task(tl, f"TASK:BACKFILL:{_cycle0(tl)['cutIds'][0]}")
    t["startDay"] -= 1.0
    t["endDay"] -= 1.0


def _d_early_cure(p: dict[str, Any], tl: dict[str, Any]) -> None:
    t = _task(tl, _cycle0(tl)["cureTaskId"])
    t["startDay"] -= 0.5
    t["endDay"] -= 0.5


def _d_plain_cure_on_a_sill_mat(p: dict[str, Any], tl: dict[str, Any]) -> None:
    c = _cycle0(tl, cemented=True)
    t = _task(tl, c["cureTaskId"])
    t["durationDays"] = 7.0
    t["basis"]["quantity"] = 7.0
    t["endDay"] = t["startDay"] + 7.0


def _d_sill_mat_dropped_everywhere(p: dict[str, Any], tl: dict[str, Any]) -> None:
    """The cemented class is removed consistently from the timeline's own
    records — only the production artifact still knows."""
    c = _cycle0(tl, cemented=True)
    c["cemented"] = False
    _d_plain_cure_on_a_sill_mat(p, tl)


def _d_wrong_anchor(p: dict[str, Any], tl: dict[str, Any]) -> None:
    c = _cycle0(tl)
    _task(tl, c["cureTaskId"])["targetId"] = c["cutIds"][0]


def _d_other_cycle(p: dict[str, Any], tl: dict[str, Any]) -> None:
    cycles = tl["production"]["fillCycles"]
    a, b = cycles[0], cycles[1]
    a["cutIds"][-1], b["cutIds"][-1] = b["cutIds"][-1], a["cutIds"][-1]


def _d_swap_keeping_the_count(p: dict[str, Any], tl: dict[str, Any]) -> None:
    c = _cycle0(tl)
    gone = f"TASK:MUCKING:{c['cutIds'][1]}"
    twin = copy.deepcopy(_task(tl, f"TASK:STOPING:{c['cutIds'][0]}"))
    twin["id"] += ":AGAIN"
    tl["tasks"] = [t for t in tl["tasks"] if t["id"] != gone] + [twin]


def _d_duplicate_task_id(p: dict[str, Any], tl: dict[str, Any]) -> None:
    tl["tasks"].append(copy.deepcopy(tl["tasks"][-1]))


def _d_release_day(p: dict[str, Any], tl: dict[str, Any]) -> None:
    _cycle0(tl)["releaseDay"] -= 3.0


def _d_cycles_lost(p: dict[str, Any], tl: dict[str, Any]) -> None:
    del tl["production"]["fillCycles"]
    del tl["production"]["fillCycleMode"]
    del tl["metrics"]["fillCycleCount"]


def _d_plan_lost(p: dict[str, Any], tl: dict[str, Any]) -> None:
    del p["fillCyclePlan"]


def _d_plan_edited(p: dict[str, Any], tl: dict[str, Any]) -> None:
    p["fillCyclePlan"]["cycles"][0]["cutIds"].reverse()


def _d_state_boundary(p: dict[str, Any], tl: dict[str, Any]) -> None:
    tl["production"]["units"][0]["transitions"][-1]["day"] -= 1.0


def _d_count(p: dict[str, Any], tl: dict[str, Any]) -> None:
    tl["metrics"]["fillCycleCount"] += 1


def _d_count_missing(p: dict[str, Any], tl: dict[str, Any]) -> None:
    # PR #65 review B2: ONLY the declared count is gone — this used to pass
    del tl["metrics"]["fillCycleCount"]


def _d_count_not_an_integer(p: dict[str, Any], tl: dict[str, Any]) -> None:
    tl["metrics"]["fillCycleCount"] = float(tl["metrics"]["fillCycleCount"])


DOCUMENT_CORRUPTIONS = [
    (_d_drop_access, "wrong precedence"),
    (_d_early_fill, "starts on day"),
    (_d_early_cure, "starts on day"),
    (_d_plain_cure_on_a_sill_mat, "sillMatCureDays"),
    (_d_sill_mat_dropped_everywhere, "sillMatCureDays"),
    (_d_wrong_anchor, "CURE is anchored on its LAST cut"),
    (_d_other_cycle, "cutIds"),
    (_d_swap_keeping_the_count, "missing ['TASK:MUCKING:"),
    (_d_duplicate_task_id, "duplicate task id"),
    (_d_release_day, "releaseDay == CURE.endDay"),
    (_d_cycles_lost, "never read as PER_CUT_V1"),
    (_d_plan_lost, "declares none (PER_CUT_V1)"),
    (_d_plan_edited, "not the plan of its own cuts"),
    (_d_state_boundary, "enters BACKFILLED"),
    (_d_count, "fillCycleCount"),
    (_d_count_missing, "metrics.fillCycleCount None is not the integer count"),
    (_d_count_not_an_integer, "metrics.fillCycleCount 84.0 is not the integer count"),
]


@pytest.mark.parametrize(("corrupt", "fragment"), DOCUMENT_CORRUPTIONS)
def test_t5_a_corrupted_stored_pair_fails_the_shared_contract(
    chain: dict[str, Any], corrupt: Any, fragment: str
) -> None:
    """RE-READ / ANALYSIS / EXPORT share ``verify_fill_cycle_timeline``: this
    is the function the artifact reader, ``analysis/integrity`` and
    MineExchange call (the wiring is exercised end to end in
    ``test_fill_cycle_e2e.py``)."""
    production = copy.deepcopy(chain["v2"]["stopes"])
    timeline = copy.deepcopy(chain["v2"]["timeline"])
    assert verify_fill_cycle_timeline(production, timeline) is None
    corrupt(production, timeline)
    reason = verify_fill_cycle_timeline(production, timeline)
    assert reason is not None and fragment in reason, reason


def _inputs(
    chain: dict[str, Any],
    which: str,
    *,
    production: dict[str, Any] | None = None,
    timeline: dict[str, Any] | None = None,
    economics: bool = True,
) -> AnalysisInputs:
    side = chain[which]
    p = production if production is not None else side["stopes"]
    t = timeline if timeline is not None else side["timeline"]
    network = chain["case"]["network"]
    return AnalysisInputs(
        scenario=side["scenario"],
        scenario_revision="scenario-rev",
        world_generated=True,
        network=SourceRead(NetworkPayload.model_validate(network), network, "net-rev"),
        production=SourceRead(parse_production_payload(p), p, "prod-rev"),
        timeline=SourceRead(TimelinePayload.model_validate(t), t, "tl-rev"),
        economics=EconomicsConfig.model_validate(DEMO_ECONOMICS) if economics else None,
        economics_revision="eco-rev" if economics else None,
    )


@pytest.mark.parametrize(
    ("corrupt", "fragment"),
    [c for c in DOCUMENT_CORRUPTIONS if c[0] is not _d_duplicate_task_id],
)
def test_t5_the_analysis_refuses_a_corrupted_fill_cycle_pair(
    chain: dict[str, Any], corrupt: Any, fragment: str
) -> None:
    production = copy.deepcopy(chain["v2"]["stopes"])
    timeline = copy.deepcopy(chain["v2"]["timeline"])
    corrupt(production, timeline)
    with pytest.raises(AnalysisSourceInconsistentError):
        build_analysis(_inputs(chain, "v2", production=production, timeline=timeline))


# --------------------------------------------------------------------------- #
# PR #65 review B1 / B2 — the analysis, in memory (the stored files and every
# route are in ``tests/test_fill_cycle_e2e.py``)
# --------------------------------------------------------------------------- #


def test_b1_the_analysis_refuses_a_production_that_is_not_of_the_scenarios_fill_cycle(
    chain: dict[str, Any],
) -> None:
    """Scenario ↔ production, where the analysis reads them: a plan generated
    under another declared limit; a PANEL_LIFT_V2 scenario whose production
    AND timeline lost every fill-cycle key (the pair check alone has nothing
    to object to); and a per-cut scenario handed a PANEL_LIFT_V2 pair."""
    other_limit = copy.deepcopy(chain["v2"]["stopes"])
    other_limit["fillCyclePlan"]["maxCycleStrikeM"] = 51.0
    with pytest.raises(AnalysisSourceInconsistentError, match="FILL_CYCLE_CONFIG_MISMATCH"):
        build_analysis(_inputs(chain, "v2", production=other_limit))

    production = copy.deepcopy(chain["v2"]["stopes"])
    timeline = copy.deepcopy(chain["v2"]["timeline"])
    _d_plan_lost(production, timeline)
    _d_cycles_lost(production, timeline)
    assert verify_fill_cycle_timeline(production, timeline) is None  # the pair is blind to it
    with pytest.raises(AnalysisSourceInconsistentError, match="FILL_CYCLE_RESULT_MISSING"):
        build_analysis(_inputs(chain, "v2", production=production, timeline=timeline))
    with pytest.raises(AnalysisSourceInconsistentError, match="FILL_CYCLE_RESULT_MISSING"):
        build_timeseries(_inputs(chain, "v2", production=production, timeline=timeline), 30.0)

    with pytest.raises(AnalysisSourceInconsistentError, match=r"declares none \(PER_CUT_V1\)"):
        build_analysis(
            _inputs(
                chain,
                "v1",
                production=chain["v2"]["stopes"],
                timeline=chain["v2"]["timeline"],
            )
        )
    # the two real pairs are, of course, analysed
    for which in ("v1", "v2"):
        assert build_analysis(_inputs(chain, which)).schedule.availability == "AVAILABLE"


@pytest.mark.parametrize("which", ["v1", "v2"])
def test_b2_the_analysis_never_prices_an_end_day_the_tasks_do_not_carry(
    chain: dict[str, Any], which: str
) -> None:
    """The fixed operating cost is charged over ``endDay − startDay`` and the
    cashflow is bucketed up to ``endDay``: a stored end day ten days after the
    latest task end used to be priced. Per-cut and panel-lift alike."""
    clean = build_analysis(_inputs(chain, which)).model_dump(mode="json", by_alias=True)
    tasks = chain[which]["timeline"]["tasks"]
    assert clean["schedule"]["endDay"] == max(t["endDay"] for t in tasks)
    for path, fragment in (
        (("endDay",), "is not the latest task end"),
        (("metrics", "endDay"), "metrics.endDay"),
    ):
        timeline = copy.deepcopy(chain[which]["timeline"])
        node = timeline
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] += 10.0
        with pytest.raises(AnalysisSourceInconsistentError, match=fragment):
            build_analysis(_inputs(chain, which, timeline=timeline))
        with pytest.raises(AnalysisSourceInconsistentError, match=fragment):
            build_timeseries(_inputs(chain, which, timeline=timeline), 30.0)
    started = copy.deepcopy(chain[which]["timeline"])
    started["startDay"] = 1.0
    with pytest.raises(AnalysisSourceInconsistentError, match=r"startDay 1\.0 is not day 0"):
        build_analysis(_inputs(chain, which, timeline=started))


# --------------------------------------------------------------------------- #
# T7 — economics and mass balance
# --------------------------------------------------------------------------- #

VARIABLE_COSTS = ("developmentCost", "productionMiningCost", "processingCost", "backfillCost")


def test_t7_quantities_and_direct_variable_costs_are_the_same_under_both_cycles(
    chain: dict[str, Any],
) -> None:
    a1 = build_analysis(_inputs(chain, "v1")).model_dump(mode="json", by_alias=True)
    a2 = build_analysis(_inputs(chain, "v2")).model_dump(mode="json", by_alias=True)
    # mass balance: the same objects, volume, tonnes, grade proxy and fill
    for key in (
        "productionObjectCount",
        "totalProductionVolumeM3",
        "totalPlannedMinedTonnes",
        "weightedMeanGradeProxy",
    ):
        assert a2["production"][key] == a1["production"][key], key
    d1, d2 = a1["production"]["detail"], a2["production"]["detail"]
    for key in ("cutCount", "liftCount", "backfillCount", "totalBackfillVolumeM3"):
        assert d2[key] == d1[key], key
    # the V1 detail carries no fill-cycle key; the V2 one names its cycle
    assert not {"fillCycleMode", "fillCycleCount", "cementedFillCycleCount"} & set(d1)
    assert (d2["fillCycleMode"], d2["fillCycleCount"], d2["cementedFillCycleCount"]) == (
        "PANEL_LIFT_V2",
        84,
        8,
    )
    assert a2["development"] == a1["development"]
    s1, s2 = a1["economics"]["summary"], a2["economics"]["summary"]
    # direct variable costs at the same unit rates, the capital and the
    # revenue: identical (the totals are sums over the same cuts)
    for key in (*VARIABLE_COSTS, "initialCapitalCost", "totalRevenue"):
        assert s2[key] == pytest.approx(s1[key], rel=1e-12), key
    # every tonne and every m³ is charged ONCE (no double counting)
    config = EconomicsConfig.model_validate(DEMO_ECONOMICS)
    tonnes = a1["production"]["totalPlannedMinedTonnes"]
    assert s2["totalRevenue"] == pytest.approx(
        tonnes * config.gross_revenue_per_mined_tonne, rel=1e-12
    )
    assert s2["processingCost"] == pytest.approx(
        tonnes * config.processing_cost_per_tonne, rel=1e-12
    )
    assert s2["productionMiningCost"] == pytest.approx(
        tonnes * config.production_costs.cut_and_fill_per_tonne, rel=1e-12
    )
    assert s2["backfillCost"] == pytest.approx(
        d1["totalBackfillVolumeM3"] * config.backfill_cost_per_m3, rel=1e-12
    )
    # the reconciliation: the ONLY undiscounted difference is the fixed
    # operating cost of the days the shorter schedule does not run
    days1 = a1["schedule"]["mineDurationDays"]
    days2 = a2["schedule"]["mineDurationDays"]
    assert days1 == pytest.approx(V1_RECORD["endDay"], rel=1e-9)
    assert days2 == pytest.approx(V2_END_DAY, rel=1e-9)
    fixed_delta = (days1 - days2) * config.fixed_operating_cost_per_day
    assert s1["fixedOperatingCost"] - s2["fixedOperatingCost"] == pytest.approx(
        fixed_delta, rel=1e-12
    )
    assert s2["undiscountedNetCashflow"] - s1["undiscountedNetCashflow"] == pytest.approx(
        fixed_delta, rel=1e-9
    )
    assert s2["totalCost"] == pytest.approx(
        math.fsum(s2[k] for k in (*VARIABLE_COSTS, "fixedOperatingCost", "initialCapitalCost")),
        rel=1e-12,
    )
    # the discounted figure also moves with the TIMING of revenue and cost —
    # it is reported, never reconciled to a target
    assert s1["npv"] != s2["npv"]
    for a in (a1, a2):
        buckets = a["economics"]["cashflow"]
        assert math.fsum(b["revenue"] for b in buckets) == pytest.approx(
            a["economics"]["summary"]["totalRevenue"], rel=1e-9
        )
        assert math.fsum(b["netCashflow"] for b in buckets) == pytest.approx(
            a["economics"]["summary"]["undiscountedNetCashflow"], rel=1e-9
        )


def test_t7_time_series_totals_are_the_same_and_no_economics_means_no_npv(
    chain: dict[str, Any],
) -> None:
    t1 = build_timeseries(_inputs(chain, "v1"), 30.0).model_dump(mode="json", by_alias=True)
    t2 = build_timeseries(_inputs(chain, "v2"), 30.0).model_dump(mode="json", by_alias=True)
    for key in ("productionTonnes", "backfillM3", "cementedBackfillM3", "developmentLengthM"):
        assert t2["totals"][key] == pytest.approx(t1["totals"][key], rel=1e-9), key
    assert t2["totals"]["revenue"] == pytest.approx(t1["totals"]["revenue"], rel=1e-9)
    assert t2["bucketCount"] < t1["bucketCount"]
    bare = build_analysis(_inputs(chain, "v2", economics=False)).model_dump(
        mode="json", by_alias=True
    )
    assert bare["economics"]["availability"] == "NOT_CONFIGURED"
    assert bare["economics"]["summary"] is None
    assert bare["production"]["detail"]["fillCycleCount"] == 84


def test_t3_one_cut_per_cycle_has_the_same_times_quantities_and_costs(
    chain: dict[str, Any],
) -> None:
    """Directive T3 on the real geometry: 50 m cuts in the 50 m panels — ONE
    cut per panel × lift. With the same preparation the two cycles are the
    same schedule: every production task window and basis, the quantities,
    and the whole planning economics (costs, revenue, cashflow, NPV)."""
    one: dict[str, Any] = {"case": chain["case"]}
    for which, fill in (("v1", None), ("v2", FILL)):
        sc = cf_scenario(fill=fill, cutLengthM=50.0)
        production = _stopes(sc, chain["world"], chain["case"]["levels"])
        assert production["status"] == "SUCCESS", production["failureReason"]
        timeline = _build(chain["case"], sc, production)
        assert timeline.status == "SUCCESS", timeline.failure_reason
        one[which] = {
            "scenario": sc,
            "stopes": production,
            "timeline": timeline.model_dump(mode="json", by_alias=True),
        }
    cuts = one["v1"]["stopes"]["cuts"]
    assert len(cuts) == 84 == one["v2"]["stopes"]["fillCyclePlan"]["cycleCount"]
    assert one["v2"]["stopes"]["fillCyclePlan"]["maxCutsPerCycle"] == 1

    def windows(which: str) -> dict[tuple[str, str], tuple[float, float, Any]]:
        return {
            (t["taskType"], t["targetId"]): (t["startDay"], t["endDay"], t["basis"])
            for t in one[which]["timeline"]["tasks"]
        }

    w1, w2 = windows("v1"), windows("v2")
    # 5 tasks per cut on both sides (3·N + 2·G with G = N), the same windows
    assert len(w1) == len(w2) == 49 + 5 * len(cuts)
    assert w1 == w2
    a1 = build_analysis(_inputs(one, "v1")).model_dump(mode="json", by_alias=True)
    a2 = build_analysis(_inputs(one, "v2")).model_dump(mode="json", by_alias=True)
    assert a2["economics"] == a1["economics"]
    assert a2["schedule"]["mineDurationDays"] == a1["schedule"]["mineDurationDays"]
    for key in ("totalProductionVolumeM3", "totalPlannedMinedTonnes", "weightedMeanGradeProxy"):
        assert a2["production"][key] == a1["production"][key], key


def test_what_if_reschedule_keeps_the_fill_cycle_and_its_membership(chain: dict[str, Any]) -> None:
    """``analysis/sensitivity``: the in-memory reschedule reads the same
    production artifact and scenario, so PANEL_LIFT_V2 survives; the existing
    ``miningRate`` factor still scales stoping AND mucking together."""
    case = chain["case"]

    def what_if(which: str, **factors: float) -> Any:
        return evaluate_what_if(
            SensitivityInputs(
                analysis=_inputs(chain, which),
                ramp_payload=case["ramp"],
                levels_payload=case["levels"],
                accesses_payload=case["accesses"],
                shafts_payload=None,
            ),
            WhatIfFactors(**factors),
        )

    base = what_if("v2")
    assert base.status == "AVAILABLE" and base.schedule_rebuilt is False
    assert base.end_day == pytest.approx(V2_END_DAY, rel=1e-9)
    faster = what_if("v2", mining_rate=2.0)
    assert faster.status == "AVAILABLE" and faster.schedule_rebuilt is True, faster.reason
    # an independent rebuild with both tonnes-per-day rates doubled
    sc = chain["v2"]["scenario"]
    doubled = sc.model_copy(
        update={
            "schedule": sc.schedule.model_copy(
                update={
                    "stoping_tonnes_per_day": 2.0 * sc.schedule.stoping_tonnes_per_day,
                    "mucking_tonnes_per_day": 2.0 * sc.schedule.mucking_tonnes_per_day,
                }
            )
        }
    )
    rebuilt = _build(case, doubled, chain["v2"]["stopes"])
    assert rebuilt.status == "SUCCESS", rebuilt.failure_reason
    assert rebuilt.production is not None and rebuilt.production.fill_cycles is not None
    assert len(rebuilt.production.fill_cycles) == 84
    assert [c.cut_ids for c in rebuilt.production.fill_cycles] == [
        c["cutIds"] for c in chain["v2"]["timeline"]["production"]["fillCycles"]
    ]
    assert faster.end_day == pytest.approx(rebuilt.end_day, rel=1e-12)
    assert faster.end_day < base.end_day
    # V1 stays V1 under the same what-if
    v1_faster = what_if("v1", mining_rate=2.0)
    assert v1_faster.status == "AVAILABLE" and v1_faster.end_day > faster.end_day


# --------------------------------------------------------------------------- #
# T9 — determinism
# --------------------------------------------------------------------------- #


def test_t9_the_same_input_gives_the_same_documents(chain: dict[str, Any]) -> None:
    sc = cf_scenario(fill=FILL)
    world = generate_world(sc)
    production = _stopes(sc, world, chain["case"]["levels"])
    timeline = _build(chain["case"], sc, production).model_dump(mode="json", by_alias=True)
    assert json.dumps(production, sort_keys=True) == json.dumps(
        chain["v2"]["stopes"], sort_keys=True
    )
    assert json.dumps(timeline, sort_keys=True) == json.dumps(
        chain["v2"]["timeline"], sort_keys=True
    )
    again = _build(chain["case"], sc, copy.deepcopy(production)).model_dump(
        mode="json", by_alias=True
    )
    assert [(t["id"], t["dependencies"], t["startDay"], t["endDay"]) for t in again["tasks"]] == [
        (t["id"], t["dependencies"], t["startDay"], t["endDay"]) for t in timeline["tasks"]
    ]


def test_t9_task_types_and_unit_order_of_v2_are_stable(chain: dict[str, Any]) -> None:
    tl = chain["v2"]["timeline"]
    assert [t["id"] for t in tl["tasks"]] == sorted(t["id"] for t in tl["tasks"])
    assert [u["unitId"] for u in tl["production"]["units"]] == [
        c["id"] for c in chain["v2"]["stopes"]["cuts"]
    ]
    assert {t["taskType"] for t in tl["tasks"] if t["targetKind"] == "CUT"} == {
        TaskType.STOPE_PREPARATION.value,
        TaskType.STOPING.value,
        TaskType.MUCKING.value,
        TaskType.BACKFILL.value,
        TaskType.CURE_BACKFILL.value,
    }

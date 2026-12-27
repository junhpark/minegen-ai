"""E1 (rule 232) — synthetic Cut & Fill production documents and a schedule
harness for the fill-cycle tests.

``synthetic_cut_fill`` writes a small, internally consistent raw
``stopes.json`` document (blocks × panels × lifts × cuts with 1:1 backfills,
the H2-CF ``sequencing`` block, optional rib pillars) by hand — no world, no
orebody, no solids — so a schedule can be checked against numbers a person
can add up. It satisfies ``cut_fill_integrity`` exactly as a generated
document does; nothing in the production code path is bypassed.

``schedule_synthetic`` runs the REAL ``CutFillPlan.production_schedule`` and
the REAL earliest-start solver over it, with each panel's production access
represented by a development task that is complete on day 0.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from minegen.core.enums import MiningMethodType, ObjectState, TaskType
from minegen.core.models import MiningConfig, Scenario
from minegen.mining.methods.contracts import ProductionScheduleContext, ProductionScheduleSpec
from minegen.mining.methods.cut_fill import (
    CutFillPlan,
    backfill_id,
    block_id,
    cut_id,
    panel_id,
    rib_pillar_id,
)
from minegen.mining.methods.fill_cycles import build_fill_cycle_plan
from minegen.scheduling.builder import solve_earliest_start
from minegen.scheduling.models import StateTransition, TaskBasis, TimelineTask, state_at
from tests.conftest import small_scenario
from tests.phase21a_parity_support import with_method

#: the hand-calculation rates of directive T1 (synthetic check values)
T1_SCHEDULE = {
    "stope_preparation_days": 5.0,
    "stoping_tonnes_per_day": 100.0,
    "mucking_tonnes_per_day": 100.0,
    "backfill_m3_per_day": 100.0,
    "backfill_cure_days": 7.0,
}


def fill_cycle(prep: float = 5.0, limit: float = 1.0e6) -> dict[str, Any]:
    return {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": prep, "maxCycleStrikeM": limit}


def cf_scenario(
    *,
    fill: dict[str, Any] | None = None,
    schedule: dict[str, float] | None = None,
    **params: Any,
) -> Scenario:
    """A Cut & Fill scenario with explicit method parameters (validated as a
    client PUT would be) and optional schedule-rate overrides."""
    sc = with_method(small_scenario(), MiningMethodType.CUT_AND_FILL)
    mining = sc.mining.model_dump(by_alias=True, exclude={"method_parameters"})
    assert sc.mining.method_parameters is not None
    block = sc.mining.method_parameters.model_dump(mode="json", by_alias=True)
    block.update(params)
    if fill is not None:
        block["fillCycle"] = fill
    mining["methodParameters"] = block
    update: dict[str, Any] = {"mining": MiningConfig.model_validate(mining)}
    if schedule is not None:
        update["schedule"] = sc.schedule.model_copy(update=schedule)
    return sc.model_copy(update=update)


def access_id(lower: str, panel_index: int) -> str:
    return f"CROSSCUT:{lower}:P{panel_index:02d}"


def synthetic_cut_fill(
    *,
    level_ids: Sequence[str] = ("L01", "L02"),
    panels: int = 1,
    lifts: int = 1,
    cuts_per_cycle: int = 2,
    panel_length: float = 20.0,
    rib: float = 0.0,
    tonnes_per_cycle: float = 200.0,
    volume_per_cycle: float = 100.0,
    block_order: str = "SHALLOW_TO_DEEP",
    max_concurrent: int = 2,
    sill_mat_cure_days: float = 28.0,
    fill: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A raw Cut & Fill production document. ``level_ids`` runs top → bottom
    (as the levels artifact lists them); every adjacent pair is one block
    (lower = the deeper level). Every panel × lift carries ``cuts_per_cycle``
    equal cuts in the snake order; the tonnes / volume of a panel × lift are
    the same whatever the partition, so re-partitioning changes no total.
    ``fill`` attaches the PANEL_LIFT_V2 plan exactly as generation does."""
    pairs = [(level_ids[i + 1], level_ids[i]) for i in range(len(level_ids) - 1)]
    shallow_first = block_order == "SHALLOW_TO_DEEP"
    ordered = pairs if shallow_first else list(reversed(pairs))
    half = 0.5 * panels * panel_length
    span_total = lifts * 4.0
    blocks: list[dict[str, Any]] = []
    panel_docs: list[dict[str, Any]] = []
    lift_docs: list[dict[str, Any]] = []
    cuts_by_panel: dict[str, list[dict[str, Any]]] = {}
    fills_by_panel: dict[str, list[dict[str, Any]]] = {}
    pillars: list[dict[str, Any]] = []
    for depth_rank, (lower, upper) in enumerate(pairs):  # shallow → deep
        bid = block_id(lower, upper)
        # the deepest block has no block below; every other block mined above
        # an unmined block needs a cemented sill mat (SHALLOW_TO_DEEP only)
        sill = shallow_first and depth_rank < len(pairs) - 1
        blocks_below = len(pairs) - 1 - depth_rank
        block_v0 = 100.0 * depth_rank
        lift_indices = [blocks_below * lifts + k for k in range(lifts)]
        panel_ids: list[str] = []
        lift_cut_ids: dict[int, list[str]] = {k: [] for k in range(lifts)}
        for p in range(panels):
            pid = panel_id(lower, upper, p)
            panel_ids.append(pid)
            p0 = -half + p * panel_length
            u0 = p0 + (0.5 * rib if p > 0 else 0.0)
            u1 = p0 + panel_length - (0.5 * rib if p < panels - 1 else 0.0)
            width = (u1 - u0) / cuts_per_cycle
            spans = [(u0 + i * width, u0 + (i + 1) * width) for i in range(cuts_per_cycle)]
            spans[-1] = (spans[-1][0], u1)
            cuts: list[dict[str, Any]] = []
            fills: list[dict[str, Any]] = []
            for k in range(lifts):
                # lift 0 is the bottom of the block: the largest down-dip v
                v_max = block_v0 + span_total - 4.0 * k
                v_min = v_max - 4.0
                order = spans if k % 2 == 0 else list(reversed(spans))
                for index, (c0, c1) in enumerate(order):
                    cid = cut_id(lower, upper, p, k, index)
                    share = (c1 - c0) / (u1 - u0)
                    cuts.append(
                        {
                            "id": cid,
                            "method": "CUT_AND_FILL",
                            "blockId": bid,
                            "panelId": pid,
                            "panelIndex": p,
                            "liftIndex": lift_indices[k],
                            "liftIndexInBlock": k,
                            "cutIndex": index,
                            "lowerLevelId": lower,
                            "upperLevelId": upper,
                            "accessDevelopmentId": access_id(lower, p),
                            "localBounds": {
                                "uMin": c0,
                                "uMax": c1,
                                "vMin": v_min,
                                "vMax": v_max,
                                "wMin": -3.0,
                                "wMax": 3.0,
                            },
                            "strikeLength": c1 - c0,
                            "downDipSpan": 4.0,
                            "verticalHeight": 4.0,
                            "thickness": 6.0,
                            "geometricVolumeM3": volume_per_cycle * share,
                            "tonnes": tonnes_per_cycle * share,
                            "meanGradeProxy": None,
                            "plannedState": "PLANNED",
                        }
                    )
                    fills.append(
                        {
                            "id": backfill_id(cid),
                            "sourceCutId": cid,
                            "volumeM3": volume_per_cycle * share,
                            "cemented": sill and k == 0,
                        }
                    )
                    lift_cut_ids[k].append(cid)
            cuts_by_panel[pid] = cuts
            fills_by_panel[pid] = fills
            panel_docs.append(
                {
                    "id": pid,
                    "blockId": bid,
                    "panelIndex": p,
                    "lowerLevelId": lower,
                    "upperLevelId": upper,
                    "startOrder": -1,
                    "uMin": u0,
                    "uMax": u1,
                    "strikeLength": u1 - u0,
                    "accessDevelopmentId": access_id(lower, p),
                    "cutIds": [c["id"] for c in cuts],
                }
            )
            if rib > 0.0 and p < panels - 1:
                pillars.append(
                    {
                        "id": rib_pillar_id(lower, upper, p),
                        "blockId": bid,
                        "leftPanelId": pid,
                        "rightPanelId": panel_id(lower, upper, p + 1),
                        "localBounds": {
                            "uMin": u1,
                            "uMax": u1 + rib,
                            "vMin": block_v0,
                            "vMax": block_v0 + span_total,
                            "wMin": -3.0,
                            "wMax": 3.0,
                        },
                        "geometricVolumeM3": rib * span_total * 6.0,
                        "tonnesEquivalent": rib * span_total * 6.0 * 2.8,
                        "meanGradeProxy": None,
                    }
                )
        for k in range(lifts):
            lift_docs.append(
                {
                    "liftIndex": lift_indices[k],
                    "blockId": bid,
                    "liftIndexInBlock": k,
                    "lowerLevelId": lower,
                    "upperLevelId": upper,
                    "vMin": block_v0 + span_total - 4.0 * (k + 1),
                    "vMax": block_v0 + span_total - 4.0 * k,
                    "verticalHeight": 4.0,
                    "cutIds": lift_cut_ids[k],
                }
            )
        blocks.append(
            {
                "id": bid,
                "lowerLevelId": lower,
                "upperLevelId": upper,
                "startOrder": ordered.index((lower, upper)),
                "vMin": block_v0,
                "vMax": block_v0 + span_total,
                "verticalHeight": span_total,
                "panelIds": panel_ids,
                "liftIndices": lift_indices,
                "sillMatRequired": sill,
            }
        )
    panel_by_id = {p["id"]: p for p in panel_docs}
    start_order = [panel_id(lo, up, p) for lo, up in ordered for p in range(panels)]
    for rank, pid in enumerate(start_order):
        panel_by_id[pid]["startOrder"] = rank
    blocks.sort(key=lambda b: b["startOrder"])
    panel_docs.sort(key=lambda p: p["startOrder"])
    cuts_out = [c for pid in start_order for c in cuts_by_panel[pid]]
    fills_out = [f for pid in start_order for f in fills_by_panel[pid]]
    document: dict[str, Any] = {
        "status": "SUCCESS",
        "failureReason": None,
        "sourceRevision": "synthetic",
        "method": "CUT_AND_FILL",
        "cutFillModelVersion": 2,
        "sequencing": {
            "stopingDirection": "OVERHAND",
            "blockOrder": block_order,
            "panelLengthM": panel_length,
            "ribPillarWidthM": rib,
            "maxConcurrentPanels": max_concurrent,
            "sillMatCureDays": sill_mat_cure_days,
            "blockOrderIds": [block_id(lo, up) for lo, up in ordered],
            "panelStartOrder": start_order,
        },
        "blocks": blocks,
        "panels": panel_docs,
        "lifts": lift_docs,
        "cuts": cuts_out,
        "backfills": fills_out,
        "ribPillars": pillars,
        "metrics": None,
    }
    if fill is not None:
        attach_plan(document, fill)
    return document


def attach_plan(document: dict[str, Any], fill: dict[str, Any]) -> dict[str, Any]:
    """Attach the PANEL_LIFT_V2 plan of ``document`` exactly as production
    generation does (``cut_fill._with_fill_cycle_plan``)."""
    document.pop("fillCyclePlan", None)
    plan = build_fill_cycle_plan(
        document,
        preparation_days_per_cycle=fill["preparationDaysPerCycle"],
        max_cycle_strike_m=fill["maxCycleStrikeM"],
    )
    document["fillCyclePlan"] = plan.to_model().model_dump(mode="json", by_alias=True)
    return document


@dataclass(frozen=True)
class Scheduled:
    spec: ProductionScheduleSpec
    tasks: dict[str, TimelineTask]

    def task(self, task_id: str) -> TimelineTask:
        return self.tasks[task_id]

    def production(self) -> list[TimelineTask]:
        return [t for t in self.tasks.values() if t.target_kind != "DEVELOPMENT"]

    def of_type(self, task_type: TaskType) -> list[TimelineTask]:
        return [t for t in self.production() if t.task_type is task_type]

    def state(self, unit_id: str, day: float) -> ObjectState:
        unit = next(u for u in self.spec.units if u.unit_id == unit_id)
        transitions = [
            StateTransition(
                day=(
                    self.tasks[t.task_id].start_day
                    if t.boundary == "start"
                    else self.tasks[t.task_id].end_day
                ),
                state=t.state,
            )
            for t in unit.transitions
        ]
        return state_at(ObjectState.PLANNED, transitions, day)

    def total(self, task_type: TaskType) -> float:
        return float(math.fsum(t.duration_days for t in self.of_type(task_type)))


def dev_task_id(edge_id: str) -> str:
    return f"TASK:DEV:{edge_id}"


def schedule_synthetic(
    document: dict[str, Any],
    scenario: Scenario,
    *,
    access_days: dict[str, float] | None = None,
) -> Scheduled | str:
    """Schedule a synthetic document through the real plan and solver. Every
    production access is a development task finishing on day 0 unless
    ``access_days`` gives it a duration. Returns the plan's failure reason
    when it refuses the document."""
    edges = sorted({str(p["accessDevelopmentId"]) for p in document["panels"]})
    dev_task_by_edge = {edge: dev_task_id(edge) for edge in edges}
    ctx = ProductionScheduleContext(
        nodes={},
        development_task_by_edge=dev_task_by_edge,
        crosscut_tasks_by_access_node={},
        schedule=scenario.schedule,
    )
    spec = CutFillPlan().production_schedule(scenario, copy.deepcopy(document), ctx)
    if isinstance(spec, str):
        return spec
    tasks: dict[str, TimelineTask] = {}
    for edge in edges:
        days = float((access_days or {}).get(edge, 0.0))
        tasks[dev_task_id(edge)] = TimelineTask(
            id=dev_task_id(edge),
            task_type=TaskType.DEVELOP_CROSSCUT,
            target_kind="DEVELOPMENT",
            target_id=edge,
            duration_days=days,
            start_day=0.0,
            end_day=0.0,
            dependencies=[],
            basis=TaskBasis(quantity=days, quantity_unit="m", rate=1.0, rate_unit="m/day"),
        )
    for t in spec.tasks:
        assert t.id not in tasks, t.id
        tasks[t.id] = TimelineTask(
            id=t.id,
            task_type=t.task_type,
            target_kind=t.target_kind,
            target_id=t.target_id,
            duration_days=t.duration_days,
            start_day=0.0,
            end_day=0.0,
            dependencies=list(t.dependencies),
            basis=t.basis,
        )
    failure = solve_earliest_start(tasks)
    assert failure is None, failure
    return Scheduled(spec=spec, tasks=tasks)

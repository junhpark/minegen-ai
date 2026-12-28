"""E2 (rule 234) — ``GET`` / ``POST …/analysis/capacity`` over REAL chains
(layout → levels → production → network → timeline) of every registered
method: Longhole, Cut & Fill PER_CUT_V1, Cut & Fill PANEL_LIFT_V2 and Room &
Pillar (directive E2-05 … E2-10 on the real code paths).

Every structural check below is done HERE, from the stored documents and the
returned task rows — not by asking the production verifier again — and the
order of service is held against the independent time-event simulation of
``tests.capacity_support``.

Module-scoped stacks (minutes): registered ``e2e`` in ``conftest``."""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import math
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient

import minegen.services.analysis_service as analysis_service_module
from minegen.analysis.capacity.builder import CapacityEvaluation
from minegen.analysis.capacity.detail import cycle_releases, state_boundaries, task_rows
from minegen.analysis.capacity.models import CapacityRequest
from minegen.core.artifacts import STOPES_ARTIFACT, TIMELINE_ARTIFACT
from minegen.services.analysis_service import AnalysisService
from tests import analysis_support as fx
from tests.capacity_support import simulate
from tests.conftest import small_scenario
from tests.test_analysis_api import _put_config
from tests.test_exchange_bundle import TabularStack
from tests.test_exchange_mining_method import _post
from tests.test_layout_v2_api import _generate_layout, _winner
from tests.test_world_api import _create

GROUPS = ("preparation", "stoping", "mucking", "backfill")
TYPE_OF = {
    "preparation": "STOPE_PREPARATION",
    "stoping": "STOPING",
    "mucking": "MUCKING",
    "backfill": "BACKFILL",
}
FILL = {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 12.0, "maxCycleStrikeM": 50.0}
#: the small mine's two concurrent Cut & Fill panels are worked ten days
#: apart; at the default rates a cut's tasks are so short that the panels
#: never need the same crew at once. These slower (synthetic) rates make them
#: compete — baseline concurrency 2 / 2 / 2 / 2 — so a limit of one binds
SLOW = {
    "stopePreparationDays": 12.0,
    "stopingTonnesPerDay": 60.0,
    "muckingTonnesPerDay": 90.0,
    "backfillM3PerDay": 30.0,
}
METHODS = ("longhole", "cut_fill_v1", "cut_fill_v2", "room_pillar")
EXPECTED = {
    "longhole": ("LONGHOLE_OPEN_STOPING", None, "STOPE"),
    "cut_fill_v1": ("CUT_AND_FILL", "PER_CUT_V1", "CUT"),
    "cut_fill_v2": ("CUT_AND_FILL", "PANEL_LIFT_V2", "CUT"),
    "room_pillar": ("ROOM_AND_PILLAR", None, "ROOM_EXTRACTION"),
}
ONE = (1, 1, 1, 1)
#: the baseline concurrency of each stack (preparation / stoping / mucking /
#: backfill), asserted below — Room & Pillar is one serial chain by contract
BASELINE_CONCURRENCY = {
    "longhole": (2, 5, 5, 5),
    "cut_fill_v1": (2, 2, 2, 2),
    "cut_fill_v2": (2, 2, 2, 2),
    "room_pillar": (1, 1, 1, 0),
}
#: the stacks on which one unit of everything delays the schedule
BINDING = ("longhole", "cut_fill_v1", "cut_fill_v2")


def _stack(
    root: Any, method: str, params: dict[str, Any] | None, schedule: dict[str, float]
) -> TabularStack:
    """layout → levels → production → network → timeline for a method on the
    small mine, with explicit schedule rates."""
    stack = TabularStack(root)
    c = stack.client
    payload = small_scenario(with_fault=True).model_dump(
        by_alias=True, exclude={"id", "schema_version"}
    )
    payload["mining"]["method"] = method
    if params is not None:
        payload["mining"]["methodParameters"] = params
    payload["schedule"].update(schedule)
    r = c.post("/api/v1/scenarios", json=payload)
    assert r.status_code == 201, r.text
    stack.sid = str(r.json()["id"])
    base = f"/api/v1/scenarios/{stack.sid}"
    _post(c, f"{base}/world/generate")
    catalogue = _generate_layout(c, stack.sid)
    _post(c, f"{base}/design/layout-v2/activate", json={"candidateId": _winner(catalogue)})
    for step in ("design/levels", "design/production", "network/generate", "design/timeline"):
        out = _post(c, f"{base}/{step}")
        assert out["status"] == "SUCCESS", (step, out.get("failureReason"))
    return stack


@pytest.fixture(scope="module")
def stacks(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, TabularStack]]:
    recipes: dict[str, tuple[str, dict[str, Any] | None, dict[str, float]]] = {
        "longhole": ("LONGHOLE_OPEN_STOPING", None, {}),
        "cut_fill_v1": ("CUT_AND_FILL", None, SLOW),
        "cut_fill_v2": ("CUT_AND_FILL", {"kind": "CUT_AND_FILL", "fillCycle": FILL}, SLOW),
        "room_pillar": (
            "ROOM_AND_PILLAR",
            {"kind": "ROOM_AND_PILLAR", "roomWidthM": 12.0, "pillarWidthM": 8.0, "benchCount": 1},
            {},
        ),
    }
    built: dict[str, TabularStack] = {}
    try:
        for name, (method, params, schedule) in recipes.items():
            built[name] = _stack(tmp_path_factory.mktemp(f"e2-{name}"), method, params, schedule)
            _put_config(built[name], fx.config_doc())
        yield built
    finally:
        for stack in built.values():
            stack.close()


def _url(stack: TabularStack) -> str:
    return f"/api/v1/scenarios/{stack.sid}/analysis/capacity"


def _body(limits: tuple[int, int, int, int]) -> dict[str, Any]:
    return {"policy": "FIFO_NONPREEMPTIVE_V1", "limits": dict(zip(GROUPS, limits, strict=True))}


def _described(stack: TabularStack) -> dict[str, Any]:
    r = stack.client.get(_url(stack))
    assert r.status_code == 200, r.text
    doc: dict[str, Any] = r.json()
    return doc


def _compared(stack: TabularStack, limits: tuple[int, int, int, int]) -> dict[str, Any]:
    r = stack.client.post(_url(stack), json=_body(limits))
    assert r.status_code == 200, r.text
    doc: dict[str, Any] = r.json()
    assert doc["status"] == "AVAILABLE", doc["reason"]
    return doc


def _evaluated(stack: TabularStack, limits: tuple[int, int, int, int]) -> CapacityEvaluation:
    service = AnalysisService(stack.store)
    evaluation = service.capacity_evaluation(
        stack.sid, CapacityRequest.model_validate(_body(limits))
    )
    assert evaluation.problem is not None and evaluation.assigned is not None
    return evaluation


def _hashes(stack: TabularStack) -> dict[str, tuple[str, int]]:
    root = stack.store.scenario_path(stack.sid).parent
    return {
        str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _sweep(windows: list[tuple[float, float]]) -> int:
    """The most windows open at once, half-open, ends first — the test's own."""
    events = sorted(
        [(start, 1) for start, end in windows if end > start]
        + [(end, 0) for start, end in windows if end > start]
    )
    running = most = 0
    for _day, kind in events:
        running += 1 if kind else -1
        most = max(most, running)
    return most


def _baseline_limits(doc: dict[str, Any]) -> tuple[int, int, int, int]:
    limits = tuple(max(1, r["baselineMaxConcurrent"]) for r in doc["groups"])
    assert len(limits) == 4
    return limits  # type: ignore[return-value]


# --------------------------------------------------------------------------- #
# the baseline description
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", METHODS)
def test_the_baseline_is_described_for_every_method(
    stacks: dict[str, TabularStack], name: str
) -> None:
    stack = stacks[name]
    doc = _described(stack)
    method, mode, kind = EXPECTED[name]
    assert doc["status"] == "AVAILABLE", doc["reason"]
    assert (doc["method"], doc["fillCycleMode"], doc["unitKind"]) == (method, mode, kind)
    assert (doc["limitMin"], doc["limitMax"]) == (1, 1_000_000)
    timeline = stack.artifact(TIMELINE_ARTIFACT)
    production = [t for t in timeline["tasks"] if t["targetKind"] != "DEVELOPMENT"]
    assert doc["taskCount"] == len(timeline["tasks"])
    assert doc["productionTaskCount"] == len(production)
    assert doc["milestones"]["endDay"] == timeline["endDay"]
    # the concurrency of the baseline, swept here from the stored tasks
    assert tuple(r["baselineMaxConcurrent"] for r in doc["groups"]) == BASELINE_CONCURRENCY[name]
    for row in doc["groups"]:
        own = [t for t in production if t["taskType"] == TYPE_OF[row["group"]]]
        assert row["taskCount"] == len(own), row["group"]
        assert row["applicable"] is bool(own)
        assert row["baselineMaxConcurrent"] == _sweep([(t["startDay"], t["endDay"]) for t in own])
    scenario = stack.client.get(f"/api/v1/scenarios/{stack.sid}").json()
    schedule = scenario["schedule"]
    assert doc["rates"]["stopingTonnesPerDay"] == schedule["stopingTonnesPerDay"]
    assert doc["rates"]["muckingTonnesPerDay"] == schedule["muckingTonnesPerDay"]
    assert doc["rates"]["backfillM3PerDay"] == schedule["backfillM3PerDay"]
    if name == "cut_fill_v2":
        assert doc["rates"]["preparationBasis"] == "PER_FILL_CYCLE"
        assert doc["rates"]["preparationDays"] == FILL["preparationDaysPerCycle"]
        assert doc["backlog"]["maxUnfilledCycles"] >= 1
    else:
        assert doc["rates"]["preparationBasis"] == "PER_UNIT"
        assert doc["rates"]["preparationDays"] == schedule["stopePreparationDays"]
    assert (doc["rates"]["maxConcurrentPanels"] is not None) is (method == "CUT_AND_FILL")


def test_room_and_pillar_has_no_backfill_and_says_so(stacks: dict[str, TabularStack]) -> None:
    stack = stacks["room_pillar"]
    described = _described(stack)
    fill = described["groups"][3]
    assert (fill["group"], fill["applicable"], fill["taskCount"]) == ("backfill", False, 0)
    assert fill["baselineMaxConcurrent"] == 0
    assert described["backlog"] is None
    assert described["milestones"]["lastBackfillEnd"] is None
    assert described["milestones"]["lastCureEnd"] is None
    assert described["quantities"]["backfillM3"] is None
    for key in ("lastBackfillEnd", "lastCureEnd", "backlog", "groups.backfill"):
        assert "ROOM_AND_PILLAR schedules no" in described["notApplicable"][key], key
    # the backfill limit is a required input all the same, and applies to nothing
    for backfill in (1, 5):
        doc = _compared(stack, (1, 1, 1, backfill))
        row = doc["groups"][3]
        assert (row["limit"], row["applicable"], row["taskCount"]) == (backfill, False, 0)
        assert (row["busySlotDays"], row["slotsUsed"], row["occupancy"]) == (0.0, 0, None)
        assert doc["constrained"]["backlog"] is None and doc["delta"]["maxUnfilledObjects"] is None
        assert doc["delta"]["lastBackfillEnd"] is None
    assert (
        _compared(stack, (1, 1, 1, 1))["constrained"]
        == _compared(stack, (1, 1, 1, 5))["constrained"]
    )
    # no BACKFILL or CURE task is invented for it
    evaluation = _evaluated(stack, ONE)
    assert evaluation.assigned is not None
    assert not [tid for tid in evaluation.assigned if "BACKFILL" in tid or "CURE" in tid]


# --------------------------------------------------------------------------- #
# E2-05 — limits that do not bind
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", METHODS)
def test_e2_05_limits_at_the_baseline_concurrency_return_the_baseline(
    stacks: dict[str, TabularStack], name: str
) -> None:
    stack = stacks[name]
    limits = _baseline_limits(_described(stack))
    doc = _compared(stack, limits)
    assert doc["constrained"] == doc["baseline"]
    assert all(value in (0, 0.0, None) for value in doc["delta"].values()), doc["delta"]
    assert doc["delta"]["endDay"] == 0.0
    assert all(r["waitedTaskCount"] == 0 for r in doc["groups"])
    assert doc["economics"]["quantityCostsIdentical"] is True
    assert doc["economics"]["expectedFixedCostDelta"] == 0.0
    assert doc["baseline"]["economics"] == doc["constrained"]["economics"]
    # every task window is the stored one, exactly
    evaluation = _evaluated(stack, limits)
    assert evaluation.problem is not None and evaluation.assigned is not None
    stored = {
        t["id"]: (t["startDay"], t["endDay"]) for t in stack.artifact(TIMELINE_ARTIFACT)["tasks"]
    }
    constrained = {tid: (a.start_day, a.end_day) for tid, a in evaluation.assigned.items()}
    assert constrained == stored
    # … and so is every state boundary and every release day
    assert state_boundaries(evaluation.problem, constrained) == dict(
        evaluation.problem.baseline_transitions
    )
    assert cycle_releases(evaluation.problem, constrained) == dict(
        evaluation.problem.baseline_release
    )
    # a limit far above the number of tasks is the same result
    wide = _compared(stack, (1_000_000, 1_000_000, 1_000_000, 1_000_000))
    assert wide["constrained"] == doc["constrained"] and wide["delta"] == doc["delta"]


# --------------------------------------------------------------------------- #
# E2-06 — a binding limit keeps every contract of the method
# --------------------------------------------------------------------------- #


def _rows(evaluation: CapacityEvaluation) -> dict[str, dict[str, Any]]:
    assert evaluation.problem is not None and evaluation.assigned is not None
    return {r["taskId"]: r for r in task_rows(evaluation.problem, evaluation.assigned)}


def _structure_problems(
    timeline: dict[str, Any], rows: dict[str, dict[str, Any]], limits: tuple[int, int, int, int]
) -> list[str]:
    """Everything E2-06 counts, from the stored tasks and the returned rows."""
    found: list[str] = []
    tasks = {t["id"]: t for t in timeline["tasks"]}
    if sorted(rows) != sorted(tasks) or len(rows) != len(timeline["tasks"]):
        found.append("the rows do not cover the tasks exactly once")
        return found
    for tid, task in tasks.items():
        row = rows[tid]
        if abs((row["endDay"] - row["startDay"]) - task["durationDays"]) > 1e-9:
            found.append(f"{tid}: duration changed")
        if row["startDay"] < task["startDay"] - 1e-9:
            found.append(f"{tid}: earlier than the baseline")
        if task["targetKind"] == "DEVELOPMENT" and (
            row["startDay"] != task["startDay"] or row["endDay"] != task["endDay"]
        ):
            found.append(f"{tid}: development moved")
        for dependency in task["dependencies"]:
            if row["startDay"] < rows[dependency]["endDay"] - 1e-9:
                found.append(f"{tid}: starts before {dependency} ends")
    for group, limit in zip(GROUPS, limits, strict=True):
        own = [r for r in rows.values() if r["group"] == group]
        if _sweep([(r["startDay"], r["endDay"]) for r in own]) > limit:
            found.append(f"{group}: more than {limit} at once")
        by_slot: dict[int, list[dict[str, Any]]] = {}
        for r in own:
            by_slot.setdefault(r["slot"], []).append(r)
        for slot, held in by_slot.items():
            if not 0 <= slot < limit or _sweep([(r["startDay"], r["endDay"]) for r in held]) > 1:
                found.append(f"{group}: slot {slot} overlaps or is out of range")
    return found


@pytest.mark.parametrize("limits", [ONE, (2, 2, 2, 1), (1, 2, 1, 2)])
@pytest.mark.parametrize("name", METHODS)
def test_e2_06_a_binding_limit_keeps_the_original_schedule_contract(
    stacks: dict[str, TabularStack], name: str, limits: tuple[int, int, int, int]
) -> None:
    stack = stacks[name]
    timeline = stack.artifact(TIMELINE_ARTIFACT)
    evaluation = _evaluated(stack, limits)
    assert evaluation.problem is not None and evaluation.assigned is not None
    rows = _rows(evaluation)
    assert _structure_problems(timeline, rows, limits) == []
    # the order of service, against the independent time-event simulation
    simulated = simulate(
        evaluation.problem.tasks, dict(zip(GROUPS, limits, strict=True)), evaluation.problem.blocks
    )
    for tid, (start, end, slot) in simulated.items():
        row = rows[tid]
        assert (row["startDay"], row["endDay"]) == pytest.approx((start, end), abs=1e-6), tid
        assert row["slot"] == slot, tid
    payload = evaluation.payload
    assert payload.verification is not None and payload.verification.holds
    assert payload.binding_path is not None and payload.binding_path.reconciles
    assert payload.delta is not None and payload.delta.end_day >= 0.0
    if limits == ONE:
        # one unit of everything delays every mine whose baseline runs two
        # tasks of a kind at once; Room & Pillar is one chain and is untouched
        assert (payload.delta.end_day > 0.0) is (name in BINDING)
    # cure and development hold nothing
    assert all(
        r["group"] is None
        for r in rows.values()
        if r["development"] or r["taskType"] == "CURE_BACKFILL"
    )


def test_e2_06_longhole_keeps_both_accesses(stacks: dict[str, TabularStack]) -> None:
    stack = stacks["longhole"]
    timeline = stack.artifact(TIMELINE_ARTIFACT)
    rows = _rows(_evaluated(stack, ONE))
    preparations = [t for t in timeline["tasks"] if t["taskType"] == "STOPE_PREPARATION"]
    assert preparations
    for task in preparations:
        accesses = [d for d in task["dependencies"] if d.startswith("TASK:DEVELOP:CROSSCUT:")]
        assert len(accesses) == 2, task["id"]  # the upper and the lower access
        assert rows[task["id"]]["readyDay"] == max(rows[d]["endDay"] for d in task["dependencies"])


@pytest.mark.parametrize("name", ["cut_fill_v1", "cut_fill_v2"])
def test_e2_06_cut_and_fill_keeps_its_gates_and_its_panel_bound(
    stacks: dict[str, TabularStack], name: str
) -> None:
    stack = stacks[name]
    production = stack.artifact(STOPES_ARTIFACT)
    timeline = stack.artifact(TIMELINE_ARTIFACT)
    scenario = stack.client.get(f"/api/v1/scenarios/{stack.sid}").json()
    max_panels = scenario["mining"]["methodParameters"]["maxConcurrentPanels"]
    rows = _rows(_evaluated(stack, ONE))
    panel_of = {c["id"]: c["panelId"] for c in production["cuts"]}
    # panels open from their first preparation to their last cure
    spans: dict[str, list[float]] = {}
    for task in timeline["tasks"]:
        if task["targetKind"] != "CUT":
            continue
        row = rows[task["id"]]
        span = spans.setdefault(panel_of[task["targetId"]], [math.inf, -math.inf])
        span[0], span[1] = min(span[0], row["startDay"]), max(span[1], row["endDay"])
    assert _sweep([(low, high) for low, high in spans.values()]) <= max_panels
    # a cemented fill keeps its own (longer) cure, a plain fill its own
    cures = [t for t in timeline["tasks"] if t["taskType"] == "CURE_BACKFILL"]
    assert len({t["durationDays"] for t in cures}) == 2
    for task in cures:
        assert rows[task["id"]]["endDay"] - rows[task["id"]]["startDay"] == pytest.approx(
            task["durationDays"], abs=1e-9
        )
    if name == "cut_fill_v2":
        for cycle in timeline["production"]["fillCycles"]:
            fills = [rows[f"TASK:BACKFILL:{cut}"] for cut in cycle["cutIds"]]
            # one backfill unit, back to back, in the cycle's own cut order …
            assert len({f["slot"] for f in fills}) == 1
            for before, after in itertools.pairwise(fills):
                assert after["startDay"] == before["endDay"]
                assert after["directWaitDays"] == 0.0 and after["continues"] == fills[0]["taskId"]
            # … after EVERY cut of the cycle is mucked
            mucked = max(rows[f"TASK:MUCKING:{cut}"]["endDay"] for cut in cycle["cutIds"])
            assert fills[0]["startDay"] >= mucked - 1e-9
            # the cure follows the last fill at once; the unit is back by then
            assert rows[cycle["cureTaskId"]]["startDay"] == fills[-1]["endDay"]


def test_e2_06_v2_release_days_are_re_derived_never_copied(stacks: dict[str, TabularStack]) -> None:
    stack = stacks["cut_fill_v2"]
    evaluation = _evaluated(stack, ONE)
    assert evaluation.problem is not None and evaluation.assigned is not None
    constrained = {tid: (a.start_day, a.end_day) for tid, a in evaluation.assigned.items()}
    releases = cycle_releases(evaluation.problem, constrained)
    stored = {
        c["cycleId"]: c for c in stack.artifact(TIMELINE_ARTIFACT)["production"]["fillCycles"]
    }
    assert set(releases) == set(stored)
    moved = 0
    for cycle_id, day in releases.items():
        assert day == constrained[stored[cycle_id]["cureTaskId"]][1]
        assert day >= stored[cycle_id]["releaseDay"] - 1e-9
        moved += day > stored[cycle_id]["releaseDay"] + 1e-6
    assert moved > 0  # one unit of everything does delay releases here
    states = state_boundaries(evaluation.problem, constrained)
    for cut, transitions in states.items():
        assert [s for s, _ in transitions] == ["ACTIVE", "MINED", "VOID", "BACKFILLED"]
        assert transitions[3][1] == constrained[f"TASK:BACKFILL:{cut}"][1]


def test_e2_06_room_and_pillar_keeps_its_serial_order(stacks: dict[str, TabularStack]) -> None:
    stack = stacks["room_pillar"]
    timeline = stack.artifact(TIMELINE_ARTIFACT)
    rows = _rows(_evaluated(stack, ONE))
    # a unit is prepared only after the unit before it is mucked
    chained = [
        t
        for t in timeline["tasks"]
        if t["targetKind"] == "ROOM_EXTRACTION"
        and any(
            d.startswith("TASK:MUCKING:") and not d.endswith(t["targetId"])
            for d in t["dependencies"]
        )
    ]
    assert chained and {t["taskType"] for t in chained} == {"STOPE_PREPARATION"}
    for task in chained:
        for dependency in task["dependencies"]:
            assert rows[task["id"]]["startDay"] >= rows[dependency]["endDay"] - 1e-9
    # one chain: the limits apply to it and change nothing
    stored = {t["id"]: (t["startDay"], t["endDay"]) for t in timeline["tasks"]}
    assert {tid: (r["startDay"], r["endDay"]) for tid, r in rows.items()} == stored


# --------------------------------------------------------------------------- #
# E2-07 — quantities and money
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", METHODS)
def test_e2_07_quantities_do_not_move_and_the_ledger_reconciles(
    stacks: dict[str, TabularStack], name: str
) -> None:
    stack = stacks[name]
    doc = _compared(stack, ONE)
    described = _described(stack)
    assert doc["quantities"] == described["quantities"]
    for side in ("baseline", "constrained"):
        partial = f"{side}Partial"
        years = [y for y in doc["yearly"] if y[side] is not None]
        assert [y[partial] for y in years[:-1]] == [False] * (len(years) - 1)
        for key, total in (
            ("stopedTonnes", doc["quantities"]["stopedTonnes"]),
            ("muckedTonnes", doc["quantities"]["muckedTonnes"]),
            ("backfilledM3", doc["quantities"]["backfillM3"] or 0.0),
        ):
            assert math.fsum(y[side][key] for y in years) == pytest.approx(
                total, rel=1e-9, abs=1e-6
            )
        end_day = doc[side]["milestones"]["endDay"]
        assert len(years) == math.ceil(end_day / 365.0)
        assert doc[side]["muckedTonnesPerYear"] == pytest.approx(
            doc["quantities"]["muckedTonnes"] * 365.0 / end_day, rel=1e-12
        )
        log = doc[side]["backlog"]
        if log is not None:
            assert log["residualVolumeM3"] == pytest.approx(0.0, abs=1e-6)
            assert log["totalVolumeM3"] == pytest.approx(doc["quantities"]["backfillM3"], rel=1e-12)
            assert 0.0 < log["maxUnfilledVolumeM3"] <= log["totalVolumeM3"] + 1e-6
    # money: the same quantities priced at two sets of days
    money = doc["economics"]
    assert money["availability"] == "AVAILABLE" and money["quantityCostsIdentical"] is True
    base, moved, delta = doc["baseline"]["economics"], doc["constrained"]["economics"], doc["delta"]
    for key in (
        "developmentCost",
        "productionMiningCost",
        "processingCost",
        "backfillCost",
        "initialCapitalCost",
        "totalRevenue",
    ):
        assert moved[key] == pytest.approx(base[key], rel=1e-12), key
    added_days = delta["endDay"]
    assert (added_days > 0.0) is (name in BINDING)
    assert money["expectedFixedCostDelta"] == pytest.approx(added_days * 10.0, rel=1e-12)
    assert delta["fixedOperatingCost"] == pytest.approx(added_days * 10.0, rel=1e-9)
    assert delta["undiscountedNetCashflow"] == pytest.approx(-added_days * 10.0, rel=1e-9, abs=1e-6)
    assert delta["npv"] == pytest.approx(moved["npv"] - base["npv"], abs=1e-9)
    # the baseline side is the analysis' own economics, untouched
    analysis = stack.client.get(f"/api/v1/scenarios/{stack.sid}/analysis").json()
    assert base["npv"] == analysis["economics"]["summary"]["npv"]
    assert base["fixedOperatingCost"] == analysis["economics"]["summary"]["fixedOperatingCost"]


def test_e2_07_a_zero_discount_rate_and_no_configuration(stacks: dict[str, TabularStack]) -> None:
    stack = stacks["cut_fill_v2"]
    try:
        _put_config(stack, {**fx.config_doc(), "annualDiscountRate": 0.0})
        doc = _compared(stack, ONE)
        assert doc["delta"]["npv"] == pytest.approx(
            doc["delta"]["undiscountedNetCashflow"], rel=1e-9
        )
        assert doc["delta"]["npv"] == pytest.approx(-doc["delta"]["endDay"] * 10.0, rel=1e-9)
        (stack.store.scenario_dir(stack.sid) / "economics.json").unlink()
        bare = _compared(stack, ONE)
        assert bare["economics"]["availability"] == "NOT_CONFIGURED"
        assert bare["baseline"]["economics"] is None and bare["delta"]["npv"] is None
        # the schedule comparison is the same without the money
        assert bare["delta"]["endDay"] == doc["delta"]["endDay"]
        assert bare["groups"] == doc["groups"]
    finally:
        _put_config(stack, fx.config_doc())


# --------------------------------------------------------------------------- #
# E2-08 — refused requests and refused sources
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "change",
    [
        lambda b: b["limits"].update(backfill=0),
        lambda b: b["limits"].update(backfill=-2),
        lambda b: b["limits"].update(backfill=True),
        lambda b: b["limits"].update(backfill="1"),
        lambda b: b["limits"].update(backfill=1.5),
        lambda b: b["limits"].update(backfill=1.0),
        lambda b: b["limits"].update(backfill=None),
        lambda b: b["limits"].update(backfill=1_000_001),
        lambda b: b["limits"].pop("mucking"),
        lambda b: b["limits"].update(hauling=1),
        lambda b: b.pop("limits"),
        lambda b: b.pop("policy"),
        lambda b: b.update(policy="FIFO_PREEMPTIVE_V1"),
        lambda b: b.update(unlimited=True),
        lambda b: b.update(method="LONGHOLE_OPEN_STOPING"),
    ],
)
def test_e2_08_a_malformed_request_is_422(
    stacks: dict[str, TabularStack], change: Callable[[dict[str, Any]], Any]
) -> None:
    stack = stacks["longhole"]
    body = _body((2, 2, 2, 1))
    change(body)
    r = stack.client.post(_url(stack), json=body)
    assert r.status_code == 422, (body, r.text[:200])


def test_e2_08_an_empty_or_non_json_body_is_422(stacks: dict[str, TabularStack]) -> None:
    stack = stacks["longhole"]
    assert stack.client.post(_url(stack)).status_code == 422
    assert stack.client.post(_url(stack), json=None).status_code == 422
    assert stack.client.post(_url(stack), json=[2, 2, 2, 1]).status_code == 422
    r = stack.client.post(
        _url(stack),
        content=b'{"policy": "FIFO_NONPREEMPTIVE_V1", "limits": {"preparation": NaN}}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 422


def test_e2_08_missing_sources_are_not_available_and_unknown_mines_are_404(
    client: TestClient,
) -> None:
    sid = _create(client)
    url = f"/api/v1/scenarios/{sid}/analysis/capacity"
    for response in (client.get(url), client.post(url, json=_body(ONE))):
        assert response.status_code == 200, response.text
        doc = response.json()
        assert doc["status"] == "NOT_AVAILABLE" and "world not generated" in doc["reason"]
        assert doc["groups"] == [] and doc["notModelled"]
    assert client.post(f"/api/v1/scenarios/{sid}/world/generate").status_code == 200
    doc = client.post(url, json=_body(ONE)).json()
    assert doc["status"] == "NOT_AVAILABLE" and "timeline.json not generated" in doc["reason"]
    assert doc["baseline"] is None and doc["constrained"] is None and doc["verification"] is None
    for response in (
        client.get("/api/v1/scenarios/NOPE/analysis/capacity"),
        client.post("/api/v1/scenarios/NOPE/analysis/capacity", json=_body(ONE)),
    ):
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "SCENARIO_NOT_FOUND"


@contextmanager
def _stored(
    stack: TabularStack,
    *,
    production: Callable[[dict[str, Any]], None] | None = None,
    timeline: Callable[[dict[str, Any]], None] | None = None,
) -> Iterator[None]:
    """Rewrite the stored production / timeline for the block; put the
    original bytes AND their file revision back afterwards."""
    paths = {name: stack.derived / name for name in (STOPES_ARTIFACT, TIMELINE_ARTIFACT)}
    saved = {name: path.read_bytes() for name, path in paths.items()}
    stats = {name: path.stat() for name, path in paths.items()}
    try:
        for name, mutate in ((STOPES_ARTIFACT, production), (TIMELINE_ARTIFACT, timeline)):
            if mutate is not None:
                document = json.loads(saved[name])
                mutate(document)
                paths[name].write_bytes(json.dumps(document).encode())
        yield
    finally:
        for name, data in saved.items():
            paths[name].write_bytes(data)
            os.utime(paths[name], ns=(stats[name].st_atime_ns, stats[name].st_mtime_ns))


def _refused(stack: TabularStack, *codes: str) -> list[str]:
    messages = []
    for response in (
        stack.client.get(_url(stack)),
        stack.client.post(_url(stack), json=_body(ONE)),
    ):
        assert response.status_code == 409, response.text[:300]
        detail = response.json()["detail"]
        assert detail["code"] in codes, detail
        messages.append(str(detail["message"]))
    return messages


def _drop_cycle_keys(document: dict[str, Any]) -> None:
    for holder in (document, document.get("production") or {}, document.get("metrics") or {}):
        for key in ("fillCyclePlan", "fillCycles", "fillCycleMode", "fillCycleCount"):
            holder.pop(key, None)


def _end_day_plus_ten(document: dict[str, Any]) -> None:
    document["endDay"] += 10.0


def _drop_cycle_count(document: dict[str, Any]) -> None:
    del document["metrics"]["fillCycleCount"]


def _release_a_day_early(document: dict[str, Any]) -> None:
    document["production"]["fillCycles"][0]["releaseDay"] -= 1.0


def _another_declared_limit(document: dict[str, Any]) -> None:
    document["fillCyclePlan"]["maxCycleStrikeM"] = 40.0


def _start_a_day_late(document: dict[str, Any]) -> None:
    task = next(t for t in document["tasks"] if t["taskType"] == "MUCKING")
    task["startDay"] += 1.0
    task["endDay"] += 1.0


SOURCE_DEFECTS: dict[str, dict[str, Callable[[dict[str, Any]], None]]] = {
    "the plan was generated under another declared limit": {"production": _another_declared_limit},
    "production and timeline both lost their PANEL_LIFT_V2 keys": {
        "production": _drop_cycle_keys,
        "timeline": _drop_cycle_keys,
    },
    "the stored end day is not the tasks' end": {"timeline": _end_day_plus_ten},
    "the fill-cycle count is missing": {"timeline": _drop_cycle_count},
    "a cycle is released before its cure ends": {"timeline": _release_a_day_early},
    "a task starts later than its predecessors end": {"timeline": _start_a_day_late},
}


@pytest.mark.parametrize("defect", sorted(SOURCE_DEFECTS))
def test_e2_08_an_inconsistent_stored_source_is_a_409_and_never_a_result(
    stacks: dict[str, TabularStack], defect: str
) -> None:
    stack = stacks["cut_fill_v2"]
    good = _compared(stack, ONE)
    with _stored(stack, **SOURCE_DEFECTS[defect]):
        _refused(stack, "ARTIFACT_MALFORMED", "ANALYSIS_SOURCE_INCONSISTENT")
    # the files are back: the comparison is computed again, and is the same
    assert _compared(stack, ONE) == good


def test_e2_08_a_per_cut_scenario_is_never_read_as_a_cycle_plan(
    stacks: dict[str, TabularStack],
) -> None:
    """A V1 mine whose timeline is given V2 keys is refused — the absence or
    the presence of the keys is never reinterpreted."""
    stack = stacks["cut_fill_v1"]

    def claim_cycles(document: dict[str, Any]) -> None:
        document["production"]["fillCycleMode"] = "PANEL_LIFT_V2"
        document["production"]["fillCycles"] = []
        document["metrics"]["fillCycleCount"] = 0

    with _stored(stack, timeline=claim_cycles):
        _refused(stack, "ARTIFACT_MALFORMED", "ANALYSIS_SOURCE_INCONSISTENT")
    assert _compared(stack, ONE)["fillCycleMode"] == "PER_CUT_V1"


def test_e2_08_state_boundaries_that_do_not_follow_the_tasks_are_refused(
    stacks: dict[str, TabularStack],
) -> None:
    stack = stacks["longhole"]

    def void_a_day_late(document: dict[str, Any]) -> None:
        document["stopes"][0]["transitions"][3]["day"] += 1.0

    with _stored(stack, timeline=void_a_day_late):
        messages = _refused(stack, "ANALYSIS_SOURCE_INCONSISTENT")
        assert all("enters VOID on day" in m for m in messages)
    assert _described(stack)["status"] == "AVAILABLE"


def test_e2_08_a_file_that_moves_while_computing_is_read_snapshot_changed(
    stacks: dict[str, TabularStack], monkeypatch: pytest.MonkeyPatch
) -> None:
    stack = stacks["longhole"]
    good = _compared(stack, ONE)
    real = analysis_service_module.evaluate_capacity
    path = stack.store.scenario_dir(stack.sid) / "economics.json"

    def racing(inputs: Any, request: Any) -> Any:
        out = real(inputs, request)
        # the assumptions move while the comparison runs
        path.write_text(json.dumps(dict(fx.config_doc(), initialCapitalCost=1.0)))
        return out

    monkeypatch.setattr(analysis_service_module, "evaluate_capacity", racing)
    r = stack.client.post(_url(stack), json=_body(ONE))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "READ_SNAPSHOT_CHANGED", r.text
    monkeypatch.setattr(analysis_service_module, "evaluate_capacity", real)
    _put_config(stack, fx.config_doc())
    assert _compared(stack, ONE) == good


# --------------------------------------------------------------------------- #
# E2-09 — read-only; the baseline, the 4D and the exports are what they were
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", METHODS)
def test_e2_09_nothing_is_written_and_every_other_read_is_unchanged(
    stacks: dict[str, TabularStack], name: str
) -> None:
    stack = stacks[name]
    base = f"/api/v1/scenarios/{stack.sid}"
    reads = (
        f"{base}",
        f"{base}/analysis",
        f"{base}/analysis/timeseries",
        f"{base}/design/timeline",
        f"{base}/design/production",
        f"{base}/scene",
    )
    files = _hashes(stack)
    before = {url: stack.client.get(url).content for url in reads}
    assert all(stack.client.get(url).status_code == 200 for url in reads)
    first = _compared(stack, ONE)
    _described(stack)
    _compared(stack, (2, 2, 2, 1))
    assert _hashes(stack) == files  # bytes AND modification times, every file
    assert {url: stack.client.get(url).content for url in reads} == before
    # no schedule-shaped key, no state, no release day in the response
    text = json.dumps(first)
    for forbidden in (
        '"tasks"',
        '"transitions"',
        '"releaseDay"',
        '"developments"',
        '"sourceRevision"',
    ):
        assert forbidden not in text, forbidden
    # the same request again, and after a "restart" (another application over
    # the same store), is the same response byte for byte
    again = stack.client.post(_url(stack), json=_body(ONE))
    assert again.json() == first
    resumed = TabularStack(stack.store.scenario_path(stack.sid).parents[2])
    resumed.sid = stack.sid
    try:
        assert resumed.client.post(_url(resumed), json=_body(ONE)).content == again.content
        assert (
            resumed.client.get(f"{base}/design/timeline").content
            == before[f"{base}/design/timeline"]
        )
    finally:
        resumed.close()
    assert _hashes(stack) == files


def test_e2_09_what_if_and_sensitivity_keep_their_own_baseline(
    stacks: dict[str, TabularStack],
) -> None:
    stack = stacks["longhole"]
    base = f"/api/v1/scenarios/{stack.sid}/analysis"
    what_if_before = stack.client.post(f"{base}/what-if", json={"miningRate": 2.0}).json()
    sensitivity_before = stack.client.get(f"{base}/sensitivity").json()
    _compared(stack, ONE)
    assert stack.client.post(f"{base}/what-if", json={"miningRate": 2.0}).json() == what_if_before
    assert stack.client.get(f"{base}/sensitivity").json() == sensitivity_before


# --------------------------------------------------------------------------- #
# E2-10 — one limit at a time
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", METHODS)
def test_e2_10_one_limit_lowered_at_a_time(stacks: dict[str, TabularStack], name: str) -> None:
    stack = stacks[name]
    described = _described(stack)
    wide = _baseline_limits(described)
    timeline = stack.artifact(TIMELINE_ARTIFACT)
    for index, group in enumerate(GROUPS):
        limits = list(wide)
        limits[index] = 1
        chosen = (limits[0], limits[1], limits[2], limits[3])
        evaluation = _evaluated(stack, chosen)
        assert _structure_problems(timeline, _rows(evaluation), chosen) == [], group
        doc = evaluation.payload.model_dump(mode="json", by_alias=True)
        assert doc["quantities"] == described["quantities"]
        waited = {r["group"]: r["waitedTaskCount"] for r in doc["groups"]}
        if wide[index] == 1 or not described["groups"][index]["applicable"]:
            # the limit was already the baseline's: nothing changes at all
            assert doc["delta"]["endDay"] == 0.0 and not any(waited.values())
        else:
            # the lowered group now makes tasks wait for its one unit (what
            # that does to the other groups and to the end day is not
            # asserted: a FIFO queue is not monotone in its limits)
            assert waited[group] > 0
        # the response is a pure function of the stored files and the request
        assert stack.client.post(_url(stack), json=_body(chosen)).json() == copy.deepcopy(doc)

"""E1 (rule 232) — Cut & Fill fill cycles through the REAL API: scenario
create / PUT, production, timeline, scene, analysis, time series, what-if,
MineExchange and the AnyLogic package, over stored files (directive T8, and
the re-read / analysis / export wiring of T5). Module-scoped stacks:
registered ``e2e`` in ``conftest``.

T8-1  a new Cut & Fill mine created with PANEL_LIFT_V2 is generated, shown
      (scene), analysed and read back unchanged by a SECOND application over
      the same store (save → resume)
T8-2  a 4D day inside a cycle: its first cut BACKFILLED, its last cut still an
      open VOID, the cycle not released
T8-3  the MineExchange bundle carries the cycle mode, inputs, cut order, task
      references and release days without loss (``cutFillFillCycles``
      extension); a PER_CUT_V1 bundle declares no extension and carries no
      fill-cycle field; the AnyLogic package keeps the cycles
T8-4  the user path: a declared limit that the panels exceed FAILS production
      with the panel, the lift, the actual and the declared value; fixing the
      input succeeds; switching back to PER_CUT_V1 invalidates every stale
      result and regenerates the pre-E1 documents
T5    a corrupted STORED timeline is refused by every read — timeline, scene,
      analysis, time series, what-if, MineExchange, AnyLogic — and serving
      resumes when the file is restored

PR #65 review (the stored files of a scenario are judged as ONE observation):

B1    scenario ↔ production ↔ timeline: a plan generated under another
      declared limit, a PANEL_LIFT_V2 scenario whose production AND timeline
      lost every fill-cycle key, and a per-cut scenario beside a PANEL_LIFT_V2
      plan are refused by EVERY read (production included) with the typed 409
      — the scene in its own error format — and nothing is repaired; a FAILED
      production, a mine before generation and a normal per-cut mine read as
      before
B2    the end day and the counts are re-derived from the tasks: a stored
      ``endDay`` its tasks do not carry, a wrong count and a missing / non-
      integer ``fillCycleCount`` are refused by the timeline and everything
      that depends on it, before anything is priced; the production alone is
      still served
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from minegen.adapters.bundle_reader import read_mine_exchange_bundle
from minegen.core.artifacts import STOPES_ARTIFACT, TIMELINE_ARTIFACT
from minegen.exchange.models import (
    FILL_CYCLE_EXTENSION,
    FILL_CYCLE_EXTENSION_VERSION,
    ExchangeMiningMethod,
    ExchangeProductionCutFill,
    ExchangeTimeline,
)
from minegen.mining.methods.fill_cycle_contract import verify_fill_cycle_timeline
from minegen.scheduling.integrity import timeline_summary_failure
from minegen.services.artifact_reader import STATE_MALFORMED, STATE_VALID, ArtifactReader
from tests import adapter_support as ad
from tests import analysis_support as fx
from tests.fill_cycle_support import attach_plan
from tests.test_analysis_api import _full_stack, _put_config
from tests.test_exchange_bundle import TabularStack, assert_integrity, export
from tests.test_exchange_mining_method import _post
from tests.test_layout_v2_api import _generate_layout, _winner

FILL = {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 5.0, "maxCycleStrikeM": 50.0}
CYCLE_KEYS = ("fillCycle", "fillCyclePlan", "fillCycles", "fillCycleMode", "fillCycleCount")


def _api(stack: TabularStack) -> str:
    return f"/api/v1/scenarios/{stack.sid}"


@pytest.fixture(scope="module")
def v2(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TabularStack]:
    stack = _full_stack(
        tmp_path_factory.mktemp("e1-v2"),
        "CUT_AND_FILL",
        {"kind": "CUT_AND_FILL", "fillCycle": FILL},
    )
    yield stack
    stack.close()


@pytest.fixture(scope="module")
def v1(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TabularStack]:
    stack = _full_stack(tmp_path_factory.mktemp("e1-v1"), "CUT_AND_FILL")
    yield stack
    stack.close()


def _get(client: TestClient, url: str) -> dict[str, Any]:
    r = client.get(url)
    assert r.status_code == 200, r.text
    doc: dict[str, Any] = r.json()
    return doc


def _hashes(stack: TabularStack) -> dict[str, str]:
    root = stack.store.scenario_path(stack.sid).parent
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# --------------------------------------------------------------------------- #
# T8-1 — create, generate, show, analyse, save and resume
# --------------------------------------------------------------------------- #


def test_t8_a_new_v2_mine_is_generated_shown_and_analysed(v2: TabularStack) -> None:
    c, base = v2.client, _api(v2)
    scenario = _get(c, base)
    assert scenario["mining"]["methodParameters"]["fillCycle"] == FILL
    production = _get(c, f"{base}/design/production")
    plan = production["fillCyclePlan"]
    assert production["status"] == "SUCCESS" and plan["mode"] == "PANEL_LIFT_V2"
    assert (plan["cycleCount"], plan["cementedCycleCount"], plan["maxCutsPerCycle"]) == (84, 8, 4)
    assert plan["maxCycleStrikeLength"] == pytest.approx(50.0)
    assert (plan["preparationDaysPerCycle"], plan["maxCycleStrikeM"]) == (5.0, 50.0)
    timeline = _get(c, f"{base}/design/timeline")
    assert timeline["status"] == "SUCCESS"
    assert timeline["metrics"]["productionTaskCount"] == 1176 == 3 * 336 + 2 * 84
    assert timeline["metrics"]["fillCycleCount"] == 84
    assert timeline["production"]["fillCycleMode"] == "PANEL_LIFT_V2"
    assert len(timeline["production"]["fillCycles"]) == 84
    # the scene is what the UI and 4D read: the SAME documents, nothing dropped
    scene = _get(c, f"{base}/scene")
    assert scene["miningMethod"]["methodParameters"]["fillCycle"] == FILL
    assert scene["stopes"]["fillCyclePlan"] == plan
    assert scene["timeline"]["production"]["fillCycles"] == timeline["production"]["fillCycles"]
    # the registry default of a new Cut & Fill mine is still PER_CUT_V1
    default = next(
        m["defaultParameters"]
        for m in scene["miningMethod"]["availableMethods"]
        if m["method"] == "CUT_AND_FILL"
    )
    assert "fillCycle" not in default
    analysis = _get(c, f"{base}/analysis")
    detail = analysis["production"]["detail"]
    assert (detail["fillCycleMode"], detail["fillCycleCount"]) == ("PANEL_LIFT_V2", 84)
    assert detail["cementedFillCycleCount"] == 8 and detail["cutCount"] == 336
    assert analysis["schedule"]["endDay"] == timeline["endDay"]
    series = _get(c, f"{base}/analysis/timeseries")
    assert series["availability"] == "AVAILABLE"
    assert series["totals"]["productionTonnes"] == pytest.approx(
        analysis["production"]["totalPlannedMinedTonnes"], rel=1e-9
    )
    what_if = _post(c, f"{base}/analysis/what-if", json={"miningRate": 2.0})
    assert what_if["status"] == "AVAILABLE" and what_if["scheduleRebuilt"] is True
    assert what_if["endDay"] < timeline["endDay"]


def test_t8_a_second_application_resumes_the_stored_v2_mine_unchanged(v2: TabularStack) -> None:
    """Save → resume: another application process over the SAME store reads
    the mode, both inputs, the plan and the schedule exactly as stored, and
    reading writes nothing."""
    before = _hashes(v2)
    root = v2.store.scenario_path(v2.sid).parents[2]
    resumed = TabularStack(root)
    resumed.sid = v2.sid
    try:
        c, base = resumed.client, _api(resumed)
        assert _get(c, base)["mining"]["methodParameters"]["fillCycle"] == FILL
        for route, artifact in (
            (f"{base}/design/production", STOPES_ARTIFACT),
            (f"{base}/design/timeline", TIMELINE_ARTIFACT),
        ):
            assert _get(c, route) == _get(v2.client, route) == v2.artifact(artifact)
        scene = _get(c, f"{base}/scene")
        assert scene["stopes"]["fillCyclePlan"]["cycleCount"] == 84
        assert scene["timeline"]["metrics"]["fillCycleCount"] == 84
        detail = _get(c, f"{base}/analysis")["production"]["detail"]
        assert detail["fillCycleMode"] == "PANEL_LIFT_V2" and detail["fillCycleCount"] == 84
    finally:
        resumed.close()
    assert _hashes(v2) == before


def test_t8_a_4d_day_inside_a_cycle(v2: TabularStack) -> None:
    """The state the 4D view evaluates from the timeline alone (rule 84:
    the latest transition whose day ≤ the day)."""
    timeline = _get(v2.client, f"{_api(v2)}/design/timeline")
    units = {u["unitId"]: u for u in timeline["production"]["units"]}

    def state(cut: str, day: float) -> str:
        current = units[cut]["initialState"]
        for t in units[cut]["transitions"]:
            if t["day"] <= day:
                current = t["state"]
        return str(current)

    tasks = {t["id"]: t for t in timeline["tasks"]}
    checked = 0
    for cycle in timeline["production"]["fillCycles"]:
        first, last = cycle["cutIds"][0], cycle["cutIds"][-1]
        first_filled = tasks[f"TASK:BACKFILL:{first}"]["endDay"]
        last_filled = tasks[f"TASK:BACKFILL:{last}"]["endDay"]
        day = 0.5 * (first_filled + last_filled)
        assert state(first, day) == "BACKFILLED"
        assert state(last, day) == "VOID"
        assert cycle["releaseDay"] > day
        assert state(last, cycle["releaseDay"]) == "BACKFILLED"
        checked += 1
    assert checked == 84


# --------------------------------------------------------------------------- #
# T8-3 — MineExchange round trip and the AnyLogic package
# --------------------------------------------------------------------------- #


def test_t8_mine_exchange_carries_the_fill_cycles_without_loss(v2: TabularStack) -> None:
    b = export(v2.client, v2.sid)
    assert_integrity(b)  # mineExchangeVersion stays 1.3.1, every hash holds
    ext = b.manifest["extensions"][FILL_CYCLE_EXTENSION]
    assert set(b.manifest["extensions"]) == {FILL_CYCLE_EXTENSION}
    assert ext["extensionVersion"] == FILL_CYCLE_EXTENSION_VERSION == "1.0.0"
    assert (ext["mode"], ext["preparationDaysPerCycle"], ext["maxCycleStrikeM"]) == (
        "PANEL_LIFT_V2",
        5.0,
        50.0,
    )
    assert (ext["cutCount"], ext["cycleCount"], ext["cementedCycleCount"]) == (336, 84, 8)
    assert ext["timelineExported"] is True
    # the bundle parses with the STRICT reader and DTOs the adapters use
    bundle = read_mine_exchange_bundle(b.data)
    method = bundle.document("semantics/mining_method.json", ExchangeMiningMethod)
    cut_fill = bundle.document("production/cut_fill.json", ExchangeProductionCutFill)
    timeline = bundle.document("operations/timeline.json", ExchangeTimeline)
    # -- mode and inputs ------------------------------------------------------ #
    for parameters in (
        b.json("semantics/mining_method.json")["parameters"]["methodParameters"],
        b.json("production/cut_fill.json")["parameters"],
    ):
        assert parameters["fillCycle"] == FILL
    assert method.parameters.method_parameters is not None
    # -- the plan: cut order, access, class, extents, task references --------- #
    source_plan = v2.artifact(STOPES_ARTIFACT)["fillCyclePlan"]
    plan = b.json("production/cut_fill.json")["fillCyclePlan"]
    for key in (
        "mode",
        "preparationDaysPerCycle",
        "maxCycleStrikeM",
        "cycleCount",
        "cementedCycleCount",
        "maxCutsPerCycle",
        "maxCycleStrikeLength",
        "maxCycleVolumeM3",
    ):
        assert plan[key] == source_plan[key], key
    assert cut_fill.fill_cycle_plan is not None
    assert len(plan["cycles"]) == len(source_plan["cycles"]) == 84
    entities = b.entities
    for out, src in zip(plan["cycles"], source_plan["cycles"], strict=True):
        assert out["cycleId"] == src["id"]
        for key in (
            "blockId",
            "panelId",
            "panelIndex",
            "liftIndex",
            "liftIndexInBlock",
            "lowerLevelId",
            "upperLevelId",
            "accessDevelopmentId",
            "cemented",
            "cutIds",
            "backfillIds",
            "localBounds",
            "strikeLength",
            "downDipSpan",
            "verticalHeight",
            "thickness",
            "geometricVolumeM3",
            "tonnes",
            "prepTaskId",
            "cureTaskId",
        ):
            assert out[key] == src[key], (src["id"], key)
        assert [entities[e]["kind"] for e in out["cutEntityIds"]] == ["CUT"] * 4
        assert [entities[e]["sourceId"] for e in out["cutEntityIds"]] == src["cutIds"]
        assert [entities[e]["kind"] for e in out["backfillEntityIds"]] == ["BACKFILL"] * 4
        assert entities[out["accessEntityId"]]["kind"] == "CROSSCUT"
    # -- the schedule: ownership and release ---------------------------------- #
    source_timeline = v2.artifact(TIMELINE_ARTIFACT)
    doc = b.json("operations/timeline.json")
    assert doc["fillCycleMode"] == "PANEL_LIFT_V2" and doc["metrics"]["fillCycleCount"] == 84
    assert timeline.fill_cycles is not None and len(timeline.fill_cycles) == 84
    tasks = {t["taskId"]: t for t in doc["tasks"]}
    assert len(tasks) == len(source_timeline["tasks"]) == 1225
    for out, src in zip(
        doc["fillCycles"], source_timeline["production"]["fillCycles"], strict=True
    ):
        for key in (
            "cycleId",
            "blockId",
            "panelId",
            "liftIndexInBlock",
            "cemented",
            "cutIds",
            "prepTaskId",
            "cureTaskId",
            "releaseDay",
        ):
            assert out[key] == src[key], (src["cycleId"], key)
        prep, cure = tasks[out["prepTaskId"]], tasks[out["cureTaskId"]]
        assert prep["taskType"] == "STOPE_PREPARATION" and cure["taskType"] == "CURE_BACKFILL"
        assert prep["targetReference"]["id"] == out["cutEntityIds"][0]
        assert cure["targetReference"]["id"] == out["cutEntityIds"][-1]
        assert out["releaseDay"] == cure["endDay"]
    for out, src in zip(doc["tasks"], source_timeline["tasks"], strict=True):
        assert (out["taskId"], out["dependencies"], out["startDay"], out["endDay"]) == (
            src["id"],
            src["dependencies"],
            src["startDay"],
            src["endDay"],
        )
    # the task table has no new column: every 1.3.1 reader still parses it
    assert b.text("operations/tasks.csv").splitlines()[0].count(",") == 12


def _mentions_fill_cycle(payload: bytes) -> bool:
    return any(key.encode() in payload for key in CYCLE_KEYS)


def test_t8_a_per_cut_v1_bundle_declares_no_extension_and_no_cycle_field(
    v1: TabularStack,
) -> None:
    for name in (STOPES_ARTIFACT, TIMELINE_ARTIFACT):
        assert not _mentions_fill_cycle((v1.derived / name).read_bytes()), name
    assert not _mentions_fill_cycle(v1.store.scenario_path(v1.sid).read_bytes())
    b = export(v1.client, v1.sid)
    assert_integrity(b)
    assert b.manifest["extensions"] == {}
    for path, data in b.entries.items():
        if path.endswith((".json", ".csv", ".txt")):
            assert not _mentions_fill_cycle(data), path
    assert not any("fill cycle" in note.lower() for note in b.manifest["notes"])
    r = v1.client.post(f"{_api(v1)}/export/anylogic")
    assert r.status_code == 200, r.text
    files = ad.unzip(r.content)
    assert "data/fill_cycles.csv" not in files
    assert b"fill_cycles" not in files["README.txt"]
    assert "fillCycleCount" not in ad.manifest(files)["details"]
    scene = _get(v1.client, f"{_api(v1)}/scene")
    assert not _mentions_fill_cycle(json.dumps(scene).encode())
    detail = _get(v1.client, f"{_api(v1)}/analysis")["production"]["detail"]
    assert set(detail) == {
        "kind",
        "cutCount",
        "liftCount",
        "backfillCount",
        "totalBackfillVolumeM3",
    }


def test_t8_the_anylogic_package_keeps_the_fill_cycles(v2: TabularStack) -> None:
    r = v2.client.post(f"{_api(v2)}/export/anylogic")
    assert r.status_code == 200, r.text
    files = ad.unzip(r.content)
    header, rows = ad.table(files, "data/fill_cycles.csv")
    assert header == [
        "cycleId",
        "blockId",
        "panelId",
        "liftIndexInBlock",
        "cemented",
        "cutEntityIds",
        "prepTaskId",
        "cureTaskId",
        "releaseDay",
    ]
    source = v2.artifact(TIMELINE_ARTIFACT)["production"]["fillCycles"]
    assert len(rows) == len(source) == 84
    _, task_rows = ad.table(files, "data/tasks.csv")
    task_ids = {t["taskId"] for t in task_rows}
    for row, src in zip(rows, source, strict=True):
        assert row["cycleId"] == src["cycleId"]
        assert json.loads(row["cutEntityIds"]) == [f"cut:{cid}" for cid in src["cutIds"]]
        assert {row["prepTaskId"], row["cureTaskId"]} <= task_ids
        assert float(row["releaseDay"]) == src["releaseDay"]
    details = ad.manifest(files)["details"]
    assert (details["fillCycleMode"], details["fillCycleCount"]) == ("PANEL_LIFT_V2", 84)
    assert b"fill_cycles.csv" in files["README.txt"]


# --------------------------------------------------------------------------- #
# T5 — a corrupted stored timeline is refused by every read
# --------------------------------------------------------------------------- #


def _corrupt_early_cure(doc: dict[str, Any]) -> None:
    cycle = doc["production"]["fillCycles"][0]
    task = next(t for t in doc["tasks"] if t["id"] == cycle["cureTaskId"])
    task["startDay"] -= 0.5
    task["endDay"] -= 0.5


def _corrupt_lost_cycles(doc: dict[str, Any]) -> None:
    del doc["production"]["fillCycles"]
    del doc["production"]["fillCycleMode"]
    del doc["metrics"]["fillCycleCount"]


def _corrupt_dropped_access(doc: dict[str, Any]) -> None:
    cycle = doc["production"]["fillCycles"][0]
    prep = next(t for t in doc["tasks"] if t["id"] == cycle["prepTaskId"])
    prep["dependencies"] = [d for d in prep["dependencies"] if not d.startswith("TASK:DEVELOP")]


@pytest.mark.parametrize(
    ("corrupt", "fragment"),
    [
        (_corrupt_early_cure, "starts on day"),
        (_corrupt_lost_cycles, "never read as PER_CUT_V1"),
        (_corrupt_dropped_access, "wrong precedence"),
    ],
)
def test_t5_a_corrupted_stored_timeline_is_refused_by_every_read(
    v2: TabularStack, corrupt: Any, fragment: str
) -> None:
    c, base = v2.client, _api(v2)
    path = v2.derived / TIMELINE_ARTIFACT
    good = path.read_bytes()
    doc = json.loads(good)
    corrupt(doc)
    try:
        path.write_text(json.dumps(doc), encoding="utf-8")
        reads = {
            "timeline": c.get(f"{base}/design/timeline"),
            "analysis": c.get(f"{base}/analysis"),
            "timeseries": c.get(f"{base}/analysis/timeseries"),
            "what-if": c.post(f"{base}/analysis/what-if", json={"miningRate": 2.0}),
            "mine-exchange": c.post(f"{base}/export/mine-exchange"),
            "anylogic": c.post(f"{base}/export/anylogic"),
        }
        for name, r in reads.items():
            assert r.status_code == 409, (name, r.status_code, r.text[:200])
            detail = r.json()["detail"]
            assert detail["code"] == "ARTIFACT_MALFORMED", (name, detail)
            assert TIMELINE_ARTIFACT in detail["message"] and fragment in detail["message"], name
        scene = c.get(f"{base}/scene")
        assert scene.status_code == 409
        detail = scene.json()["detail"]
        assert detail["code"] == "SCENE_ARTIFACT_INVALID"
        assert [(a["artifact"], a["state"]) for a in detail["artifacts"]] == [
            (TIMELINE_ARTIFACT, "MALFORMED")
        ]
        assert fragment in detail["artifacts"][0]["message"]
        # the production artifact itself is intact and still served
        assert c.get(f"{base}/design/production").status_code == 200
    finally:
        path.write_bytes(good)
    assert c.get(f"{base}/design/timeline").status_code == 200
    assert c.get(f"{base}/scene").status_code == 200


def test_t5_a_stored_production_that_lost_its_plan_is_refused(v2: TabularStack) -> None:
    """The fill-cycle RESULT lost on the production side while the scenario
    still declares PANEL_LIFT_V2 and the timeline still carries its cycles.

    Since the PR #65 review (B1) this defect is stopped at an EARLIER
    boundary than the pair check that used to report it: the production
    artifact itself is no longer the production of this scenario
    (``FILL_CYCLE_RESULT_MISSING``), so the production read is refused too and
    every dependent read names that cause. The pair check it used to reach is
    still in force (asserted on the same two documents below); nothing is
    repaired, no per-cut schedule is ever built from it, and regenerating the
    production is the recovery."""
    c, base = v2.client, _api(v2)
    path = v2.derived / STOPES_ARTIFACT
    timeline_path = v2.derived / TIMELINE_ARTIFACT
    good, good_timeline = path.read_bytes(), timeline_path.read_bytes()
    doc = json.loads(good)
    del doc["fillCyclePlan"]
    broken = json.dumps(doc).encode()
    try:
        path.write_bytes(broken)
        # -- the earlier boundary: the production read itself ------------------- #
        r = c.get(f"{base}/design/production")
        assert r.status_code == 409, r.text[:200]
        detail = r.json()["detail"]
        assert detail["code"] == "ARTIFACT_MALFORMED"
        assert STOPES_ARTIFACT in detail["message"]
        assert "FILL_CYCLE_RESULT_MISSING" in detail["message"]
        assert "never falls back to PER_CUT_V1" in detail["message"]
        # -- every dependent read names the same cause -------------------------- #
        for name, r in _dependent_reads(v2).items():
            assert r.status_code == 409, (name, r.status_code, r.text[:200])
            detail = r.json()["detail"]
            assert detail["code"] == "ARTIFACT_MALFORMED", (name, detail)
            assert "FILL_CYCLE_RESULT_MISSING" in detail["message"], name
        scene = c.get(f"{base}/scene")
        assert scene.status_code == 409
        assert scene.json()["detail"]["code"] == "SCENE_ARTIFACT_INVALID"
        assert [(a["artifact"], a["state"]) for a in scene.json()["detail"]["artifacts"]] == [
            (STOPES_ARTIFACT, "MALFORMED"),
            (TIMELINE_ARTIFACT, "MALFORMED"),
        ]
        # -- the pair check the old assertion pinned is still in force ---------- #
        pair = verify_fill_cycle_timeline(doc, json.loads(good_timeline))
        assert pair is not None and "declares none (PER_CUT_V1)" in pair
        # -- no schedule is built on it: not a FAILED one, not a per-cut one ---- #
        rebuilt = c.post(f"{base}/design/timeline")
        assert rebuilt.status_code == 409, rebuilt.text[:200]
        assert "FILL_CYCLE_RESULT_MISSING" in rebuilt.json()["detail"]["message"]
        # nothing was repaired or rewritten by any of those reads
        assert path.read_bytes() == broken
        assert timeline_path.read_bytes() == good_timeline
        # -- the recovery: regenerate the production, then the schedule --------- #
        regenerated = _post(c, f"{base}/design/production")
        assert regenerated["status"] == "SUCCESS"
        assert regenerated["fillCyclePlan"]["cycleCount"] == 84
        stale = c.get(f"{base}/design/timeline")  # rule 86: the old schedule is gone
        assert stale.status_code == 409
        assert stale.json()["detail"]["code"] == "TIMELINE_NOT_GENERATED"
        again = _post(c, f"{base}/design/timeline")
        assert again["status"] == "SUCCESS" and again["metrics"]["fillCycleCount"] == 84
        assert c.get(f"{base}/design/production").status_code == 200
        for name, r in _dependent_reads(v2).items():
            assert r.status_code == 200, (name, r.status_code, r.text[:200])
        assert c.get(f"{base}/scene").status_code == 200
    finally:
        if b'"fillCyclePlan"' not in path.read_bytes():
            # the test stopped before the recovery: leave the shared stack whole
            path.write_bytes(good)
            _post(c, f"{base}/design/timeline")


# --------------------------------------------------------------------------- #
# T8-4 — the user path: an inadmissible limit, the fix, and back to V1
# --------------------------------------------------------------------------- #


def _regenerate(stack: TabularStack, *, expect_production: str = "SUCCESS") -> dict[str, Any]:
    """The guided chain after a scenario PUT (every derived file was cleared)."""
    c, base = stack.client, _api(stack)
    _post(c, f"{base}/world/generate")
    catalogue = _generate_layout(c, stack.sid)
    _post(c, f"{base}/design/layout-v2/activate", json={"candidateId": _winner(catalogue)})
    levels = _post(c, f"{base}/design/levels")
    assert levels["status"] == "SUCCESS", levels.get("failureReason")
    production = _post(c, f"{base}/design/production")
    assert production["status"] == expect_production, production.get("failureReason")
    return production


def _editable(scenario: dict[str, Any]) -> dict[str, Any]:
    """The ScenarioCreate body of a stored scenario (what the UI submits)."""
    return {k: v for k, v in scenario.items() if k not in ("id", "schemaVersion")}


def _put_fill_cycle(stack: TabularStack, fill: dict[str, Any] | None) -> dict[str, Any]:
    c, base = stack.client, _api(stack)
    document = _editable(_get(c, base))
    parameters = dict(document["mining"]["methodParameters"])
    parameters.pop("fillCycle", None)
    if fill is not None:
        parameters["fillCycle"] = fill
    document["mining"]["methodParameters"] = parameters
    r = c.put(base, json=document)
    assert r.status_code == 200, r.text
    stored: dict[str, Any] = r.json()
    return stored


def test_t8_an_inadmissible_limit_fails_then_the_fix_then_back_to_v1(
    tmp_path: Path, v1: TabularStack
) -> None:
    stack = _full_stack(
        tmp_path / "e1-user-path", "CUT_AND_FILL", {"kind": "CUT_AND_FILL", "fillCycle": FILL}
    )
    try:
        c, base = stack.client, _api(stack)
        # -- 1. a declared limit below the actual 50 m panels ------------------- #
        too_short = {**FILL, "maxCycleStrikeM": 30.0}
        stored = _put_fill_cycle(stack, too_short)
        assert stored["mining"]["methodParameters"]["fillCycle"] == too_short
        # the PUT cleared every derived result (rule 40): nothing stale is served
        assert c.get(f"{base}/design/timeline").status_code == 409
        assert c.get(f"{base}/design/production").status_code == 409
        failed = _regenerate(stack, expect_production="FAILED")
        reason = failed["failureReason"]
        assert reason.startswith("FILL_CYCLE_STRIKE_LIMIT_EXCEEDED")
        assert "84 of 84 fill cycles" in reason and "maxCycleStrikeM 30.0 m" in reason
        assert "panel PANEL:" in reason and "lift 0 of block BLOCK:" in reason
        assert "50.000000 m of strike" in reason
        assert failed["cuts"] == [] and "fillCyclePlan" not in failed
        # the FAILED production is still what the user is shown — a
        # PANEL_LIFT_V2 scenario beside a production without a plan is only
        # refused when that production claims SUCCESS (PR #65 review B1)
        shown = _get(c, f"{base}/design/production")
        assert shown["status"] == "FAILED" and shown["failureReason"] == reason
        assert c.get(f"{base}/scene").status_code == 200
        # nothing downstream is built on a FAILED production — no V1 schedule
        _post(c, f"{base}/network/generate")
        timeline = _post(c, f"{base}/design/timeline")
        assert timeline["status"] == "FAILED" and timeline["tasks"] == []
        # -- 2. the user corrects the input ------------------------------------- #
        _put_fill_cycle(stack, FILL)
        production = _regenerate(stack)
        assert production["fillCyclePlan"]["cycleCount"] == 84
        _post(c, f"{base}/network/generate")
        timeline = _post(c, f"{base}/design/timeline")
        assert timeline["status"] == "SUCCESS" and timeline["metrics"]["fillCycleCount"] == 84
        v2_end = timeline["endDay"]
        # -- 3. back to PER_CUT_V1 ---------------------------------------------- #
        stored = _put_fill_cycle(stack, None)
        assert "fillCycle" not in stored["mining"]["methodParameters"]
        for route in ("design/timeline", "design/production"):
            assert c.get(f"{base}/{route}").status_code == 409
        production = _regenerate(stack)
        assert "fillCyclePlan" not in production
        _post(c, f"{base}/network/generate")
        timeline = _post(c, f"{base}/design/timeline")
        assert timeline["status"] == "SUCCESS"
        assert timeline["metrics"]["productionTaskCount"] == 1680
        assert "fillCycleCount" not in timeline["metrics"]
        assert "fillCycles" not in timeline["production"]
        assert timeline["endDay"] > v2_end
        # the regenerated V1 documents are the documents of a mine that never
        # declared a fill cycle (revisions aside)
        reference_p = copy.deepcopy(v1.artifact(STOPES_ARTIFACT))
        reference_t = copy.deepcopy(v1.artifact(TIMELINE_ARTIFACT))
        mine_p = copy.deepcopy(stack.artifact(STOPES_ARTIFACT))
        mine_t = copy.deepcopy(stack.artifact(TIMELINE_ARTIFACT))
        for doc in (reference_p, reference_t, mine_p, mine_t):
            doc.pop("sourceRevision")
        assert mine_p == reference_p
        assert mine_t == reference_t
    finally:
        stack.close()


def test_the_api_refuses_malformed_fill_cycle_inputs(v1: TabularStack) -> None:
    """422 at the boundary — nothing is stored, nothing is invalidated."""
    c, base = v1.client, _api(v1)
    before = _hashes(v1)
    document = _editable(_get(c, base))
    for bad in (
        {"mode": "PER_CUT_V1"},
        {"mode": "WHOLE_BLOCK_V3", "preparationDaysPerCycle": 5.0, "maxCycleStrikeM": 50.0},
        {"mode": "PANEL_LIFT_V2"},
        {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 0.0, "maxCycleStrikeM": 50.0},
        {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 5.0, "maxCycleStrikeM": -1.0},
        {**FILL, "autoSplit": True},
    ):
        body = copy.deepcopy(document)
        body["mining"]["methodParameters"]["fillCycle"] = bad
        r = c.put(base, json=body)
        assert r.status_code == 422, (bad, r.status_code, r.text[:200])
    longhole = copy.deepcopy(document)
    longhole["mining"]["method"] = "LONGHOLE_OPEN_STOPING"
    longhole["mining"]["methodParameters"] = {"fillCycle": FILL}
    assert c.put(base, json=longhole).status_code == 422
    assert _hashes(v1) == before
    assert c.get(f"{base}/design/timeline").status_code == 200


# --------------------------------------------------------------------------- #
# PR #65 review — B1 (scenario ↔ production ↔ timeline) and B2 (the summary)
# --------------------------------------------------------------------------- #


def _dependent_reads(stack: TabularStack) -> dict[str, Any]:
    """Every route that reads the timeline or builds on it (the scene is
    asserted apart — it keeps its own error format)."""
    c, base = stack.client, _api(stack)
    return {
        "timeline": c.get(f"{base}/design/timeline"),
        "analysis": c.get(f"{base}/analysis"),
        "timeseries": c.get(f"{base}/analysis/timeseries"),
        "what-if": c.post(f"{base}/analysis/what-if", json={"miningRate": 1.1}),
        "mine-exchange": c.post(f"{base}/export/mine-exchange"),
        "anylogic": c.post(f"{base}/export/anylogic"),
    }


@contextmanager
def _stored(
    stack: TabularStack,
    *,
    production: Callable[[dict[str, Any]], None] | None = None,
    timeline: Callable[[dict[str, Any]], None] | None = None,
) -> Iterator[dict[str, bytes]]:
    """Rewrite the stored production / timeline of ``stack`` for the block and
    put the ORIGINAL BYTES back afterwards. Yields the bytes written."""
    paths = {name: stack.derived / name for name in (STOPES_ARTIFACT, TIMELINE_ARTIFACT)}
    saved = {name: path.read_bytes() for name, path in paths.items()}
    stats = {name: path.stat() for name, path in paths.items()}
    written: dict[str, bytes] = {}
    try:
        for name, mutate in ((STOPES_ARTIFACT, production), (TIMELINE_ARTIFACT, timeline)):
            if mutate is None:
                continue
            document = json.loads(saved[name])
            mutate(document)
            written[name] = json.dumps(document).encode()
            paths[name].write_bytes(written[name])
        yield written
    finally:
        # the bytes AND the stat identity (the file revision) of the originals
        for name, data in saved.items():
            paths[name].write_bytes(data)
            os.utime(paths[name], ns=(stats[name].st_atime_ns, stats[name].st_mtime_ns))


def _refused(response: Any, *fragments: str, where: str = "") -> str:
    assert response.status_code == 409, (where, response.status_code, response.text[:300])
    detail = response.json()["detail"]
    assert detail["code"] == "ARTIFACT_MALFORMED", (where, detail)
    message = str(detail["message"])
    for fragment in fragments:
        assert fragment in message, (where, fragment, message)
    return message


def _all_served(stack: TabularStack) -> None:
    c, base = stack.client, _api(stack)
    assert c.get(f"{base}/design/production").status_code == 200
    reads = _dependent_reads(stack)
    for name, r in reads.items():
        assert r.status_code == 200, (name, r.status_code, r.text[:200])
    assert reads["what-if"].json()["status"] in ("AVAILABLE", "NOT_AVAILABLE")
    assert c.get(f"{base}/scene").status_code == 200


def _scene_refusal(stack: TabularStack) -> list[tuple[str, str, str]]:
    scene = stack.client.get(f"{_api(stack)}/scene")
    assert scene.status_code == 409, scene.text[:200]
    detail = scene.json()["detail"]
    assert detail["code"] == "SCENE_ARTIFACT_INVALID", detail
    return [(a["artifact"], a["state"], a["message"]) for a in detail["artifacts"]]


def _b1_other_limit(production: dict[str, Any]) -> None:
    production["fillCyclePlan"]["maxCycleStrikeM"] = 51.0


def _b1_other_preparation(production: dict[str, Any]) -> None:
    production["fillCyclePlan"]["preparationDaysPerCycle"] = 6.0


@pytest.mark.parametrize(
    ("mutate", "persisted"),
    [
        (_b1_other_limit, "('PANEL_LIFT_V2', 5.0, 51.0)"),
        (_b1_other_preparation, "('PANEL_LIFT_V2', 6.0, 50.0)"),
    ],
)
def test_b1_a_plan_generated_under_another_declaration_is_refused_by_every_read(
    v2: TabularStack, mutate: Any, persisted: str
) -> None:
    """Review B1, reproduction 1: the scenario declares 5 days / 50 m, the
    stored plan says otherwise. The production, the timeline, the scene, the
    analysis, the time series, the what-if and both exports used to answer
    200 (the what-if with a FAILED body); every one is now the typed 409."""
    c, base = v2.client, _api(v2)
    before = _hashes(v2)
    with _stored(v2, production=mutate) as written:
        message = _refused(
            c.get(f"{base}/design/production"),
            STOPES_ARTIFACT,
            "FILL_CYCLE_CONFIG_MISMATCH",
            "the scenario declares fillCycle ('PANEL_LIFT_V2', 5.0, 50.0)",
            persisted,
        )
        assert "regenerate the production" in message
        for name, r in _dependent_reads(v2).items():
            _refused(r, "FILL_CYCLE_CONFIG_MISMATCH", persisted, where=name)
        listed = _scene_refusal(v2)
        assert [(a, state) for a, state, _ in listed] == [
            (STOPES_ARTIFACT, "MALFORMED"),
            (TIMELINE_ARTIFACT, "MALFORMED"),
        ]
        assert all("FILL_CYCLE_CONFIG_MISMATCH" in m for _, _, m in listed)
        # a schedule is never (re)built on it either
        _refused(c.post(f"{base}/design/timeline"), "FILL_CYCLE_CONFIG_MISMATCH")
        # nothing was repaired: the stored bytes are still the ones written
        assert (v2.derived / STOPES_ARTIFACT).read_bytes() == written[STOPES_ARTIFACT]
    assert _hashes(v2) == before
    _all_served(v2)


def _b1_strip_plan(production: dict[str, Any]) -> None:
    del production["fillCyclePlan"]


def _b1_strip_cycles(timeline: dict[str, Any]) -> None:
    del timeline["production"]["fillCycles"]
    del timeline["production"]["fillCycleMode"]
    del timeline["metrics"]["fillCycleCount"]


def test_b1_a_v2_scenario_whose_results_lost_every_fill_cycle_key_is_not_a_per_cut_mine(
    v2: TabularStack,
) -> None:
    """Review B1, reproduction 2: the production lost its plan AND the
    timeline lost its cycles, mode and count. Nothing on disk names a fill
    cycle any more except the scenario — and the pair check, which compares
    the two artifacts with each other, has nothing to object to. The scenario
    boundary does: the mine declares PANEL_LIFT_V2."""
    c, base = v2.client, _api(v2)
    before = _hashes(v2)
    with _stored(v2, production=_b1_strip_plan, timeline=_b1_strip_cycles) as written:
        production = json.loads(written[STOPES_ARTIFACT])
        timeline = json.loads(written[TIMELINE_ARTIFACT])
        assert not any(_mentions_fill_cycle(data) for data in written.values())
        # the pair alone is blind to it (why the scenario must be consulted) …
        assert verify_fill_cycle_timeline(production, timeline) is None
        assert timeline_summary_failure(timeline) is None
        # … and it is still the 3·336 + 2·84 schedule of the fill cycle
        assert timeline["metrics"]["productionTaskCount"] == 1176
        _refused(
            c.get(f"{base}/design/production"),
            STOPES_ARTIFACT,
            "FILL_CYCLE_RESULT_MISSING",
            "the scenario declares the PANEL_LIFT_V2 fill cycle",
        )
        for name, r in _dependent_reads(v2).items():
            _refused(r, "FILL_CYCLE_RESULT_MISSING", where=name)
        assert [(a, state) for a, state, _ in _scene_refusal(v2)] == [
            (STOPES_ARTIFACT, "MALFORMED"),
            (TIMELINE_ARTIFACT, "MALFORMED"),
        ]
        for name, path in ((n, v2.derived / n) for n in written):
            assert path.read_bytes() == written[name], name
    assert _hashes(v2) == before
    _all_served(v2)


def _b1_attach_plan(production: dict[str, Any]) -> None:
    attach_plan(production, FILL)


def test_b1_a_per_cut_scenario_beside_a_panel_lift_plan_is_refused(v1: TabularStack) -> None:
    """The reverse direction: the scenario declares no fill cycle (PER_CUT_V1)
    and the stored production carries a — perfectly well-formed — plan of its
    own cuts."""
    c, base = v1.client, _api(v1)
    before = _hashes(v1)
    with _stored(v1, production=_b1_attach_plan):
        _refused(
            c.get(f"{base}/design/production"),
            STOPES_ARTIFACT,
            "FILL_CYCLE_CONFIG_MISMATCH",
            "the scenario declares none (PER_CUT_V1)",
        )
        for name, r in _dependent_reads(v1).items():
            _refused(r, "FILL_CYCLE_CONFIG_MISMATCH", where=name)
        assert [(a, state) for a, state, _ in _scene_refusal(v1)] == [
            (STOPES_ARTIFACT, "MALFORMED"),
            (TIMELINE_ARTIFACT, "MALFORMED"),
        ]
    assert _hashes(v1) == before
    _all_served(v1)


def test_b1_the_scenario_and_the_production_are_one_observation(
    v1: TabularStack, v2: TabularStack
) -> None:
    """The reader judges the production against the scenario document it
    observed under the SAME lock hold (``ArtifactSnapshot.scenario_data``) —
    never a second look at the file: the same production bytes are VALID
    beside the scenario they were captured with and MALFORMED beside another
    one, without touching the file system in between."""
    reader = ArtifactReader(v2.store)
    snapshot = reader.snapshot(v2.sid, (STOPES_ARTIFACT, TIMELINE_ARTIFACT))
    assert snapshot.scenario_data == v2.store.scenario_path(v2.sid).read_bytes()
    assert reader.read(snapshot, STOPES_ARTIFACT).state == STATE_VALID
    assert reader.read(snapshot, TIMELINE_ARTIFACT).state == STATE_VALID
    per_cut = v1.store.scenario_path(v1.sid).read_bytes()
    other = dataclasses.replace(snapshot, scenario_data=per_cut)
    for name in (STOPES_ARTIFACT, TIMELINE_ARTIFACT):
        read = reader.read(other, name)
        assert read.state == STATE_MALFORMED, name
        assert "the scenario declares none (PER_CUT_V1)" in str(read.error), name
    # a snapshot that does not observe the production does not read the scenario
    assert reader.snapshot(v2.sid, ()).scenario_data is None
    # … and a scenario document that cannot be read is the scenario's own
    # refusal, never a reason to refuse (or to pass) the production here
    unreadable = dataclasses.replace(snapshot, scenario_data=None)
    assert reader.read(unreadable, STOPES_ARTIFACT).state == STATE_VALID


def test_b1_reads_that_must_stay_as_they_were(v1: TabularStack, tmp_path: Path) -> None:
    """A normal per-cut mine is served and names no fill cycle; a mine before
    generation answers its own not-generated codes (a PANEL_LIFT_V2 scenario
    included — a declaration without ANY production is not a mismatch)."""
    _all_served(v1)
    assert not _mentions_fill_cycle((v1.derived / STOPES_ARTIFACT).read_bytes())
    stack = _full_stack(
        tmp_path / "e1-before", "CUT_AND_FILL", {"kind": "CUT_AND_FILL", "fillCycle": FILL}
    )
    try:
        c, base = stack.client, _api(stack)
        # a scenario PUT clears the world and every derived file (rule 40)
        _put_fill_cycle(stack, {**FILL, "preparationDaysPerCycle": 4.0})
        r = c.get(f"{base}/design/production")
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "WORLD_NOT_GENERATED")
        _post(c, f"{base}/world/generate")
        for route, code in (
            ("design/production", "STOPES_NOT_GENERATED"),
            ("design/timeline", "TIMELINE_NOT_GENERATED"),
        ):
            r = c.get(f"{base}/{route}")
            assert (r.status_code, r.json()["detail"]["code"]) == (409, code), route
    finally:
        stack.close()


# -- B2 ----------------------------------------------------------------------- #


def _b2(path: str, change: Callable[[Any], Any]) -> Callable[[dict[str, Any]], None]:
    def mutate(timeline: dict[str, Any]) -> None:
        node = timeline
        *parents, leaf = path.split(".")
        for key in parents:
            node = node[key]
        node[leaf] = change(node[leaf])

    return mutate


def _b2_drop_count(timeline: dict[str, Any]) -> None:
    del timeline["metrics"]["fillCycleCount"]


B2_CASES = [
    (_b2("endDay", lambda day: day + 10.0), "is not the latest task end"),
    (_b2("metrics.endDay", lambda day: day + 10.0), "metrics.endDay"),
    (_b2("startDay", lambda _: 1.0), "startDay 1.0 is not day 0"),
    (_b2("metrics.taskCount", lambda n: n + 1), "metrics.taskCount"),
    (_b2("metrics.productionTaskCount", lambda n: n - 1), "metrics.productionTaskCount"),
    (_b2("metrics.firstStopingDay", lambda day: day + 1.0), "metrics.firstStopingDay"),
    (_b2_drop_count, "metrics.fillCycleCount None is not the integer count"),
    (_b2("metrics.fillCycleCount", lambda n: n + 1), "metrics.fillCycleCount 85"),
    (_b2("metrics.fillCycleCount", float), "metrics.fillCycleCount 84.0 is not the integer"),
]


@pytest.mark.parametrize(("mutate", "fragment"), B2_CASES)
def test_b2_a_summary_the_tasks_do_not_carry_is_refused_before_anything_is_read_from_it(
    v2: TabularStack, mutate: Any, fragment: str
) -> None:
    """Review B2: the timeline and everything built on it answer the typed
    409 — nothing is computed from the stored summary. The production
    artifact, which is not wrong, is still served."""
    c, base = v2.client, _api(v2)
    with _stored(v2, timeline=mutate) as written:
        assert c.get(f"{base}/design/production").status_code == 200
        for name, r in _dependent_reads(v2).items():
            _refused(r, TIMELINE_ARTIFACT, fragment, where=name)
        listed = _scene_refusal(v2)
        assert [(a, state) for a, state, _ in listed] == [(TIMELINE_ARTIFACT, "MALFORMED")]
        assert fragment in listed[0][2]
        assert (v2.derived / TIMELINE_ARTIFACT).read_bytes() == written[TIMELINE_ARTIFACT]
    _all_served(v2)


def test_b2_ten_days_on_the_stored_end_day_no_longer_buy_fixed_cost(tmp_path: Path) -> None:
    """The review's measurement, as a regression: with a fixed operating cost
    of 20 000 per day, a stored ``endDay`` moved by 10 days (tasks and
    quantities untouched) used to be served with 200 000 more fixed cost and
    another NPV. It is refused; the restored file prices exactly as before."""
    stack = _full_stack(
        tmp_path / "e1-b2", "CUT_AND_FILL", {"kind": "CUT_AND_FILL", "fillCycle": FILL}
    )
    try:
        _put_config(stack, dict(fx.config_doc(), fixedOperatingCostPerDay=20000.0))
        c, base = stack.client, _api(stack)
        clean = _get(c, f"{base}/analysis")
        end_day = clean["schedule"]["endDay"]
        latest = max(t["endDay"] for t in stack.artifact(TIMELINE_ARTIFACT)["tasks"])
        assert end_day == latest
        summary = clean["economics"]["summary"]
        assert summary["fixedOperatingCost"] == pytest.approx(20000.0 * end_day, rel=1e-12)
        with _stored(stack, timeline=_b2("endDay", lambda day: day + 10.0)):
            for name, r in _dependent_reads(stack).items():
                _refused(r, TIMELINE_ARTIFACT, "is not the latest task end", where=name)
        assert _get(c, f"{base}/analysis")["economics"]["summary"] == summary
    finally:
        stack.close()

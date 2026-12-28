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
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Iterator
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
from tests import adapter_support as ad
from tests.test_analysis_api import _full_stack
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
    """The fill-cycle RESULT lost on the production side: the timeline next to
    it still carries its cycles, so the pair is refused — never read as V1."""
    c, base = v2.client, _api(v2)
    path = v2.derived / STOPES_ARTIFACT
    good = path.read_bytes()
    doc = json.loads(good)
    del doc["fillCyclePlan"]
    try:
        path.write_text(json.dumps(doc), encoding="utf-8")
        for r in (
            c.get(f"{base}/design/timeline"),
            c.get(f"{base}/analysis"),
            c.post(f"{base}/export/mine-exchange"),
        ):
            assert r.status_code == 409, r.text[:200]
            assert "declares none (PER_CUT_V1)" in r.json()["detail"]["message"]
        # and a regeneration of the schedule refuses the input that lost its result
        regenerated = c.post(f"{base}/design/timeline")
        assert regenerated.status_code == 200
        body = regenerated.json()
        assert body["status"] == "FAILED"
        assert body["failureReason"].startswith("FILL_CYCLE_RESULT_MISSING")
    finally:
        path.write_bytes(good)
        again = _post(c, f"{base}/design/timeline")
        assert again["status"] == "SUCCESS" and again["metrics"]["fillCycleCount"] == 84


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

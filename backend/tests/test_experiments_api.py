"""Phase 24A (rule 237) on real mines, through the API: fixed inputs and kept
runs — acceptance A01 … A05 of the directive.

A01  BASE and D120 are defined, run, opened after a restart and run again
A02  the mine's assumptions are re-saved, changed, removed — and the mine itself
A03  what is refused when an experiment is defined, and that nothing is left
A04  kept inputs that are not what was kept are never evaluated
A05  nothing is written outside the experiment store (the running half; the
     static half is ``test_module_boundaries.py``)

Mines: the session's ``evaluation_mines`` (never changed — held against their
built state when the session ends); a test that changes a mine works on
``copy_of``. Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

import pytest

import minegen.experiments.runner as runner_module
import minegen.services.experiment_store as store_module
from minegen.core.models import SCENARIO_SCHEMA_VERSION
from minegen.experiments.errors import ExperimentInputsDamagedError
from minegen.scheduling.builder import MineTimelineBuilder
from minegen.services.analysis_service import AnalysisService
from minegen.services.design_service import DesignService
from minegen.services.scenario_service import ScenarioStore
from minegen.services.world_service import WorldService
from tests.evaluation_support import Mine, Mines, as_version_1, copy_of, state
from tests.experiment_support import ExperimentStack, WrittenPaths
from tests.test_evaluation_snapshot import (
    _after,
    _config_b,
    _counted,
    _refusal,
    _same_bytes_again,
    _write_document,
)

WHAT_IF = "/analysis/what-if"
ECONOMICS = "/analysis/economics-config"
BASE_AND_D120 = [
    {"label": "BASE", "factors": {}},
    {"label": "D120", "factors": {"developmentRate": 1.2}},
]
D120 = {"developmentRate": 1.2}


def _live(mine: Mine, factors: dict[str, float]) -> dict[str, Any]:
    """What the EXISTING single what-if route answers for these factors."""
    r = mine.client.post(mine.url(WHAT_IF), json=factors)
    assert r.status_code == 200, r.text[:300]
    out: dict[str, Any] = r.json()
    return out


def _outcomes(run: dict[str, Any]) -> list[Any]:
    return [case["outcome"] for case in run["cases"]]


def _stored(stack: ExperimentStack) -> list[str]:
    return sorted(k for k in stack.files() if k != ".owner.lock")


# --------------------------------------------------------------------------- #
# A01 — define, run, restart, open, run again
# --------------------------------------------------------------------------- #
def test_a01_base_and_d120_are_kept_opened_after_a_restart_and_run_again(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    before = state(mine)
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    with (
        _counted(ScenarioStore, "read_bound") as captures,
        _counted(runner_module, "evaluate_case") as evaluations,
        _counted(AnalysisService, "restore_evaluation") as restores,
        WrittenPaths() as written,
    ):
        experiment = stack.created(mine.sid, name="first path", cases=BASE_AND_D120)
        # defining an experiment captures the mine ONCE and evaluates nothing
        assert (len(captures), len(evaluations), len(restores)) == (1, 0, 0)
        eid = experiment["experimentId"]
        assert experiment["scenarioId"] == mine.sid and experiment["runs"] == []
        assert experiment["source"]["relation"] == "SAME"
        assert experiment["inputs"] == {
            "state": "OK",
            "checked": "PRESENCE_AND_SIZE",
            "problems": [],
        }
        assert experiment["contracts"]["storeFormat"] == "experiment-store-v1"
        assert experiment["contracts"]["evaluationContract"] == "evaluation-v1"
        assert experiment["units"] == {
            "time": "d",
            "currency": "USD",
            "irr": "FRACTION_PER_YEAR",
            "factor": "MULTIPLIER",
        }
        assert [
            (c["ordinal"], c["label"], c["baseline"]) for c in experiment["definition"]["cases"]
        ] == [
            (1, "BASE", True),
            (2, "D120", False),
        ]

        first = stack.finished(eid)
        assert (len(captures), len(evaluations), len(restores)) == (1, 2, 1)
        rid = first["runId"]
        assert first["status"] == "SUCCEEDED" and first["reasonCode"] is None
        assert first["counts"] == {
            "total": 2,
            "available": 2,
            "notAvailable": 0,
            "evaluationFailed": 0,
            "executionErrors": 0,
            "notRun": 0,
        }
        assert first["evaluations"] == 2 and first["parentRunId"] is None
        assert first["warnings"] == [] and not first["cancelRequested"]
        # every stored outcome is, value for value, what the existing single
        # what-if answers for the same mine and factors
        assert _outcomes(first) == [_live(mine, {}), _live(mine, D120)]
        base, d120 = first["cases"]
        assert (base["outcome"]["scheduleRebuilt"], d120["outcome"]["scheduleRebuilt"]) == (
            False,
            True,
        )
        assert d120["difference"]["basis"] == "CASE_MINUS_BASELINE"
        assert d120["difference"]["baselineCaseId"] == base["caseId"] == first["baselineCaseId"]
        assert d120["difference"]["endDay"] == d120["outcome"]["endDay"] - base["outcome"]["endDay"]
        assert d120["difference"]["planningNpv"] == (
            d120["outcome"]["planningNpv"] - base["outcome"]["planningNpv"]
        )
        assert d120["difference"]["endDay"] < 0 and base["difference"]["endDay"] == 0.0

        # ---- "a new server process": a new service on the same directories ----
        kept = stack.files()
        again = stack.restart()
        counted = (len(captures), len(evaluations), len(restores))
        listed = again.client.get("/api/v1/experiments").json()
        opened = again.experiment(eid).json()
        reopened = again.run(eid, rid).json()
        # opening evaluates nothing, restores nothing, captures nothing …
        assert (len(captures), len(evaluations), len(restores)) == counted
        # … writes nothing, and shows what was stored, value for value
        assert again.files() == kept
        assert reopened == first
        assert [item["experimentId"] for item in listed["items"]] == [eid]
        assert listed["items"][0]["latestRun"]["runId"] == rid and listed["nextCursor"] is None
        assert opened["definition"] == experiment["definition"]
        assert opened["snapshot"] == experiment["snapshot"]
        assert [r["runId"] for r in opened["runs"]] == [rid]
        assert opened["runs"][0]["status"] == "SUCCEEDED"

        # ---- run again: a new run of the SAME kept inputs ----
        second = again.finished(eid, {"retryOf": rid})
        assert second["runId"] != rid and second["parentRunId"] == rid
        assert second["status"] == "SUCCEEDED" and _outcomes(second) == _outcomes(first)
        assert [c["caseId"] for c in second["cases"]] == [c["caseId"] for c in first["cases"]]
        assert [c["difference"] for c in second["cases"]] == [
            c["difference"] for c in first["cases"]
        ]
        # the mine was not captured again: one capture, ever
        assert (len(captures), len(evaluations), len(restores)) == (1, 4, 2)
        assert again.run(eid, rid).json() == first  # the first run is as it was
        history = again.experiment(eid).json()["runs"]
        assert [(r["runId"], r["parentRunId"]) for r in history] == [
            (rid, None),
            (second["runId"], rid),
        ]
        again.close()
    # A05: every write of all of the above went below the experiment root,
    # and the mine is byte for byte, time stamp for time stamp, what it was
    assert written.outside(tmp_path / "experiments") == []
    assert state(mine) == before


def test_a01_the_record_of_a_capture_says_where_every_file_came_from_and_what_is_kept(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["cut_fill_v2"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = stack.created(mine.sid, cases=BASE_AND_D120)
    snapshot = experiment["snapshot"]
    captured = AnalysisService(mine.store).capture_evaluation(mine.sid)
    assert snapshot["contentId"] == captured.content_id()
    assert snapshot["scenarioId"] == mine.sid and snapshot["formatVersion"] == "experiment-store-v1"
    p = snapshot["provenance"]
    assert p["scenarioRevision"] == captured.provenance.scenario_revision
    assert p["arraysRevision"] == captured.provenance.arrays_revision
    assert p["economicsRevision"] == captured.provenance.economics_revision
    assert p["economicsFileRevision"] == captured.provenance.economics_file_revision
    assert p["activeRampSource"] == "LAYOUT_V2" and p["worldGenerated"] is True
    assert [(f["name"], f["present"], f["revision"]) for f in p["files"]] == [
        (f.name, f.present, f.revision) for f in captured.provenance.files
    ]
    sources = mine.client.get(mine.url("/analysis")).json()["sources"]
    assert snapshot["sources"] == sources
    document = json.loads((mine.root / "scenario.json").read_bytes())
    assert snapshot["scenario"] == {
        "name": document["name"],
        "seed": document["seed"],
        "schemaVersion": SCENARIO_SCHEMA_VERSION,
        "miningMethod": "CUT_AND_FILL",
        "fillCycleMode": "PANEL_LIFT_V2",
    }
    assert snapshot["currencyCode"] == "USD"
    # every observed file: its revision in the mine, and the kept bytes
    files = {f["name"]: f for f in snapshot["files"]}
    assert [f["kind"] for f in snapshot["files"]][:2] == ["SCENARIO", "WORLD_RECORD"]
    assert snapshot["files"][-1]["kind"] == "ECONOMICS"
    for name, path in (
        ("scenario.json", mine.root / "scenario.json"),
        ("world.json", mine.derived / "world.json"),
        ("timeline.json", mine.derived / "timeline.json"),
        ("stopes.json", mine.derived / "stopes.json"),
        ("layout_v2_selected.json", mine.derived / "layout_v2_selected.json"),
    ):
        data = path.read_bytes()
        assert files[name]["present"] and files[name]["size"] == len(data), name
        assert files[name]["sha256"] == hashlib.sha256(data).hexdigest(), name
        blob = stack.root / "blobs" / files[name]["sha256"][:2] / files[name]["sha256"]
        assert blob.read_bytes() == data, name
    # a file that was not there is recorded as absent, with nothing kept
    assert files["decline_smoothed.json"] == {
        "name": "decline_smoothed.json",
        "kind": "DERIVED",
        "present": False,
        "revision": None,
        "size": None,
        "sha256": None,
    }
    assert snapshot["totalBytes"] == sum(f["size"] or 0 for f in snapshot["files"])
    assert experiment["limits"]["inputBytes"] == snapshot["totalBytes"]
    # no world array and no mesh is kept: nothing an evaluation does not read
    assert not any(name.endswith((".npz", ".glb")) for name in files)
    assert max(p.stat().st_size for p in (stack.root / "blobs").rglob("*") if p.is_file()) == max(
        f["size"] or 0 for f in snapshot["files"]
    )
    stack.close()


# --------------------------------------------------------------------------- #
# A02 — the mine moves on; what was kept does not
# --------------------------------------------------------------------------- #
def test_a02_assumptions_saved_again_changed_and_removed(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = stack.created(mine.sid, cases=BASE_AND_D120)
    eid = experiment["experimentId"]
    first = stack.finished(eid)
    rid = first["runId"]
    recorded = experiment["snapshot"]["provenance"]
    assert stack.experiment(eid).json()["source"]["relation"] == "SAME"

    def economics_difference() -> dict[str, Any]:
        source = stack.experiment(eid).json()["source"]
        assert source["relation"] == "CHANGED" and source["reason"] is None
        assert [d["file"] for d in source["differences"]] == ["economics.json"]
        out: dict[str, Any] = source["differences"][0]
        assert out["recorded"] == {
            "name": "economics.json",
            "present": True,
            "revision": recorded["economicsFileRevision"],
        }
        return out

    # ---- (1) the SAME content saved again: the file moved, the content did not
    config = mine.client.get(mine.url(ECONOMICS)).json()
    assert mine.client.put(mine.url(ECONOMICS), json=config["config"]).status_code == 200
    moved = economics_difference()["current"]
    assert moved["present"] and moved["revision"] != recorded["economicsFileRevision"]
    blobs = {k: v for k, v in stack.files().items() if k.startswith("blobs/")}
    same_content = stack.created(mine.sid, cases=BASE_AND_D120)
    # another record of another capture — over the same kept bytes
    assert same_content["snapshot"]["snapshotId"] != experiment["snapshot"]["snapshotId"]
    assert same_content["snapshot"]["contentId"] == experiment["snapshot"]["contentId"]
    assert same_content["snapshot"]["inputsDigest"] == experiment["snapshot"]["inputsDigest"]
    after = same_content["snapshot"]["provenance"]
    assert after["economicsRevision"] == recorded["economicsRevision"]
    assert after["economicsFileRevision"] == moved["revision"]
    assert {k: v for k, v in stack.files().items() if k.startswith("blobs/")} == blobs
    assert same_content["source"]["relation"] == "SAME"

    # ---- (2) other assumptions: the mine answers differently, the experiment does not
    assert mine.client.put(mine.url(ECONOMICS), json=_config_b()).status_code == 200
    assert economics_difference()["current"]["present"]
    assert _live(mine, D120)["planningNpv"] != first["cases"][1]["outcome"]["planningNpv"]
    assert stack.run(eid, rid).json() == first
    rerun = stack.finished(eid, {"retryOf": rid})
    assert _outcomes(rerun) == _outcomes(first)
    changed = stack.created(mine.sid, cases=BASE_AND_D120)
    assert changed["snapshot"]["contentId"] != experiment["snapshot"]["contentId"]
    assert _outcomes(stack.finished(changed["experimentId"])) == [
        _live(mine, {}),
        _live(mine, D120),
    ]

    # ---- (3) the assumptions removed
    (mine.root / "economics.json").unlink()
    gone = economics_difference()["current"]
    assert gone == {"name": "economics.json", "present": False, "revision": None}
    assert _live(mine, {})["planningNpv"] is None
    assert stack.run(eid, rid).json() == first
    assert _outcomes(stack.finished(eid)) == _outcomes(first)
    stack.close()
    mine.close()


def test_a02_the_mine_is_removed_and_what_was_kept_is_opened_and_run_again(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = stack.created(mine.sid, axes=[{"key": "developmentRate", "values": [1.0, 1.2]}])
    eid = experiment["experimentId"]
    first = stack.finished(eid)
    # an observed file written again with its own bytes is a move of the mine
    _same_bytes_again(mine.derived / "timeline.json")
    source = stack.experiment(eid).json()["source"]
    assert source["relation"] == "CHANGED"
    assert [d["file"] for d in source["differences"]] == ["timeline.json"]
    # the mine cannot be OBSERVED: that is not a statement about the mine
    derived = mine.derived
    parked = derived.with_name("derived-parked")
    derived.rename(parked)
    derived.write_text("not a directory", encoding="utf-8")
    unknown = stack.experiment(eid).json()["source"]
    assert unknown["relation"] == "UNKNOWN" and unknown["differences"] == []
    assert unknown["reason"] == "the scenario could not be observed (NotADirectoryError)"
    derived.unlink()
    parked.rename(derived)
    # ---- gone, completely
    shutil.rmtree(mine.root)
    again = stack.restart()
    opened = again.experiment(eid).json()
    assert opened["source"]["relation"] == "DELETED" and opened["source"]["differences"] == []
    assert opened["source"]["reason"] == f"scenario '{mine.sid}' does not exist any more"
    assert opened["inputs"]["state"] == "OK" and opened["snapshot"] == experiment["snapshot"]
    assert again.run(eid, first["runId"]).json() == first
    assert (
        again.client.get("/api/v1/experiments", params={"scenarioId": mine.sid}).json()["items"][0][
            "experimentId"
        ]
        == eid
    )
    rerun = again.finished(eid, {"retryOf": first["runId"]})
    assert rerun["status"] == "SUCCEEDED" and rerun["runId"] != first["runId"]
    assert _outcomes(rerun) == _outcomes(first)
    # a NEW experiment needs a mine: there is none to capture
    assert _refusal(
        again.post_experiment(
            mine.sid,
            {"kind": "WHAT_IF", "expectedScenarioRevision": "x", "cases": BASE_AND_D120},
        )
    ) == (404, "SCENARIO_NOT_FOUND")
    assert not mine.root.exists()  # looking at the experiment made nothing of the mine
    again.close()
    mine.close()


# --------------------------------------------------------------------------- #
# A03 — what is refused when an experiment is defined, and what it leaves
# --------------------------------------------------------------------------- #
def test_a03_a_mine_that_is_not_the_expected_one_is_refused_and_nothing_is_kept(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    before = state(mine)
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    revision = stack.revision(mine.sid)
    sources = mine.client.get(mine.url("/analysis")).json()["sources"]

    def refused(body: dict[str, Any]) -> tuple[int, str, str]:
        r = stack.post_experiment(mine.sid, {"kind": "WHAT_IF", "cases": BASE_AND_D120, **body})
        detail = r.json()["detail"]
        return r.status_code, detail["code"], detail["message"]

    status, code, message = refused({"expectedScenarioRevision": "0" * 16})
    assert (status, code) == (409, "READ_SNAPSHOT_CHANGED")
    assert f"scenario.json is at revision {revision}, not the expected {'0' * 16}" in message
    # the wider expectation: each source the caller names is held too
    for field, value in (
        ("timelineRevision", "0" * 16),
        ("networkRevision", None),  # "there is none" — there is one
        ("economicsRevision", "0" * 64),
        ("productionRevision", "x"),
    ):
        status, code, message = refused(
            {"expectedScenarioRevision": revision, "expectedSources": {field: value}}
        )
        assert (status, code) == (409, "READ_SNAPSHOT_CHANGED"), field
        assert "not the expected" in message
    # the mine moves WHILE it is captured (the timeline is rewritten after the
    # sources were read and before the capture's last look)
    with _after(
        AnalysisService, "_evaluation_of", lambda: _same_bytes_again(mine.derived / "timeline.json")
    ):
        status, code, message = refused({"expectedScenarioRevision": revision})
    assert (status, code) == (409, "READ_SNAPSHOT_CHANGED")
    assert "changed while the evaluation inputs were captured" in message
    assert _stored(stack) == []  # not a record, not a kept byte, not a claimed key
    # … and with the right expectations the same request is an experiment
    moved = mine.client.get(mine.url("/analysis")).json()["sources"]
    assert moved["timelineRevision"] != sources["timelineRevision"]
    r = stack.post_experiment(
        mine.sid,
        {
            "kind": "WHAT_IF",
            "expectedScenarioRevision": revision,
            "expectedSources": {k: moved[k] for k in moved if k != "scenarioRevision"},
            "cases": BASE_AND_D120,
        },
    )
    assert r.status_code == 201, r.text
    # nothing of the mine was written by any of it (the test moved one mtime)
    after = state(mine)
    assert sorted(after) == sorted(before)
    assert [k for k in before if before[k] != after[k]] == ["derived/timeline.json"]
    assert after["derived/timeline.json"][2] == before["derived/timeline.json"][2]
    stack.close()
    mine.close()


def test_a03_an_older_document_a_demo_and_a_damaged_source(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    body = {"kind": "WHAT_IF", "cases": BASE_AND_D120}

    # ---- a document of an earlier schema version: never migrated here
    old = copy_of(evaluation_mines["longhole"], tmp_path / "old")
    current = json.loads((old.root / "scenario.json").read_text(encoding="utf-8"))
    _write_document(old, as_version_1(current))
    before = state(old)
    stack = ExperimentStack(old.store, tmp_path / "experiments-old")
    r = stack.post_experiment(old.sid, {**body, "expectedScenarioRevision": "anything"})
    detail = r.json()["detail"]
    assert (r.status_code, detail["code"]) == (409, "SCENARIO_UPGRADE_REQUIRED")
    assert detail["foundVersion"] == 1 and detail["currentVersion"] == SCENARIO_SCHEMA_VERSION
    assert "open the scenario through the application once" in detail["message"]
    # the document was NOT migrated, the derived artifacts are all there
    assert state(old) == before and _stored(stack) == []
    # the existing single what-if is unchanged: it migrates on read, as documented
    assert old.client.post(old.url(WHAT_IF), json={}).status_code == 200
    assert state(old) != before
    stack.close()
    old.close()

    # ---- a demo: read-only as for every other POST on it
    source = evaluation_mines["longhole"]
    demo_root = tmp_path / "demos"
    shutil.copytree(source.root, demo_root / source.sid, copy_function=shutil.copy2)
    demos = ScenarioStore(tmp_path / "saved", demo_root=demo_root)
    assert demos.is_demo(source.sid)
    demo_stack = ExperimentStack(demos, tmp_path / "experiments-demo")
    before_demo = {
        p.relative_to(demo_root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(demo_root.rglob("*"))
        if p.is_file()
    }
    revision = demo_stack.revision(source.sid)
    r = demo_stack.post_experiment(source.sid, {**body, "expectedScenarioRevision": revision})
    assert _refusal(r) == (409, "DEMO_READ_ONLY")
    assert "clone the demo" in r.json()["detail"]["message"]
    assert _stored(demo_stack) == [] and list((tmp_path / "saved").iterdir()) == []
    assert before_demo == {
        p.relative_to(demo_root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(demo_root.rglob("*"))
        if p.is_file()
    }
    demo_stack.close()

    # ---- a source that is there and unusable: its own typed 409, nothing kept
    broken = copy_of(evaluation_mines["longhole"], tmp_path / "broken")
    stack = ExperimentStack(broken.store, tmp_path / "experiments-broken")
    revision = stack.revision(broken.sid)
    (broken.derived / "timeline.json").write_text('{"tasks": "not a timeline"}', encoding="utf-8")
    r = stack.post_experiment(broken.sid, {**body, "expectedScenarioRevision": revision})
    assert _refusal(r) == (409, "ARTIFACT_MALFORMED")
    (broken.root / "economics.json").write_text("{", encoding="utf-8")
    r = stack.post_experiment(broken.sid, {**body, "expectedScenarioRevision": revision})
    assert _refusal(r) == (409, "ARTIFACT_MALFORMED")
    assert _stored(stack) == []
    # a newer schema than this build: the application's own typed 422
    document = json.loads((broken.root / "scenario.json").read_text(encoding="utf-8"))
    _write_document(broken, {**document, "schemaVersion": SCENARIO_SCHEMA_VERSION + 1})
    r = stack.post_experiment(broken.sid, {**body, "expectedScenarioRevision": revision})
    assert _refusal(r) == (422, "SCENARIO_SCHEMA_UNSUPPORTED")
    assert _stored(stack) == []
    stack.close()
    broken.close()


def test_a03_no_world_and_no_assumptions_are_captured_as_they_are(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """A mine that lacks a source is not refused: the experiment is of that
    mine, and its results say what is missing."""
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    (mine.root / "economics.json").unlink()
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = stack.created(mine.sid, cases=BASE_AND_D120)
    assert experiment["units"]["currency"] is None
    assert experiment["snapshot"]["currencyCode"] is None
    economics = experiment["snapshot"]["files"][-1]
    assert economics == {
        "name": "economics.json",
        "kind": "ECONOMICS",
        "present": False,
        "revision": None,
        "size": None,
        "sha256": None,
    }
    run = stack.finished(experiment["experimentId"])
    # the schedule is there: AVAILABLE, with no money and the reason
    assert run["status"] == "SUCCEEDED" and _outcomes(run) == [_live(mine, {}), _live(mine, D120)]
    for case in run["cases"]:
        assert case["outcome"]["planningNpv"] is None
        assert case["outcome"]["reason"] == "Planning economics is not configured."
        assert case["outcome"]["planningIrr"]["status"] == "NOT_CONFIGURED"
        assert case["difference"]["planningNpv"] is None and case["difference"]["reason"] is None
    assert run["cases"][1]["difference"]["endDay"] < 0
    stack.close()
    mine.close()


def test_review_71_02_a_real_capture_without_assumptions_answers_no_question_about_an_amount(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """Independent review of PR #71 (71-02), on real captures of ONE mine:
    first with its assumptions (the control), then with ``economics.json``
    gone — the two cases of the review, run by the real service each time.

    Without assumptions the run stores no amount and has no currency. Asked
    for an amount — an objective in the currency, or the planning-NPV bound —
    it answered 200 with cases that merely lack a value (``NO_VALUE``) under
    a bound without a unit, and the stored reason was lost. Now THAT question
    is refused with the cause; a question that names no amount is answered;
    the run and its exports are as they were; and with assumptions every one
    of the questions is answered in the currency, 0 and a bound below zero
    being bounds. Asking evaluates nothing and leaves the mine as it is."""
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    cases = [{"label": "BASE", "factors": {}}, {"factors": {"developmentCost": 1.2}}]
    priced = stack.created(mine.sid, name="with assumptions", cases=cases)
    assert priced["units"]["currency"] == "USD"
    priced_run = stack.finished(priced["experimentId"])
    (mine.root / "economics.json").unlink()
    bare = stack.created(mine.sid, name="without assumptions", cases=cases)
    assert bare["units"]["currency"] is None and bare["snapshot"]["currencyCode"] is None
    bare_run = stack.finished(bare["experimentId"])
    assert priced_run["status"] == bare_run["status"] == "SUCCEEDED"
    for case in bare_run["cases"]:
        assert case["outcome"]["status"] == "AVAILABLE"
        assert case["outcome"]["reason"] == "Planning economics is not configured."
        assert case["outcome"]["planningNpv"] is None
        assert case["outcome"]["undiscountedNetCashflow"] is None

    def ask(run: dict[str, Any], **question: Any) -> Any:
        url = f"/api/v1/experiments/{run['experimentId']}/runs/{run['runId']}/objectives"
        return stack.client.get(url, params=question)

    day, life, npv = "firstProductionDay", "mineDurationDays", "planningNpv"
    cash, rate = "undiscountedNetCashflow", "planningIrr"
    amounts: list[tuple[dict[str, Any], list[str]]] = [
        ({"x": day, "y": npv}, [npv]),
        ({"x": cash, "y": life}, [cash]),
        ({"x": npv, "y": cash}, [npv, cash]),
        ({"x": day, "y": life, "minPlanningNpv": "0"}, ["minPlanningNpv"]),
        ({"x": day, "y": life, "minPlanningNpv": "-25.5"}, ["minPlanningNpv"]),
        ({"x": day, "y": rate, "minPlanningNpv": "0"}, ["minPlanningNpv"]),
    ]
    before = state(mine)
    files = stack.files()
    with _counted(runner_module, "evaluate_case") as evaluations:
        # -- without assumptions ------------------------------------------------- #
        for question, names in amounts:
            refused = ask(bare_run, **question)
            assert refused.status_code == 409, (question, refused.text[:300])
            detail = refused.json()["detail"]
            assert detail["code"] == "EXPERIMENT_OBJECTIVES_UNAVAILABLE", detail
            assert detail["reasonCode"] == "ECONOMICS_NOT_CONFIGURED", detail
            assert detail["amounts"] == names and detail["snapshotId"] == bare_run["snapshotId"]
            assert "holds no economic assumptions" in detail["message"]
            assert not {"rows", "state", "coverage", "constraints"} & set(detail)
        schedule = ask(bare_run, x=day, y=life)
        assert schedule.status_code == 200, schedule.text[:300]
        answer = schedule.json()
        assert answer["state"] == "READY" and answer["coverage"]["eligible"] == 2
        assert answer["source"]["currencyCode"] is None
        assert answer["constraints"] == {"minPlanningNpv": None, "maxFirstProductionDay": None}
        assert all(row["values"][npv] is None for row in answer["rows"])
        by_day = ask(bare_run, x=day, y=life, maxFirstProductionDay="0").json()
        assert by_day["constraints"]["maxFirstProductionDay"]["unit"] == "d"
        assert by_day["coverage"]["outside"] == 2
        # a rate is no amount: answered, row by row, as it was stored
        by_rate = ask(bare_run, x=day, y=rate).json()
        assert by_rate["state"] == "INSUFFICIENT"
        for row in by_rate["rows"]:
            assert [(r["metric"], r["status"], r["reason"]) for r in row["reasons"]] == [
                (rate, "NOT_CONFIGURED", None)
            ]
        # the run and its two exports are as they were
        again = stack.run(bare_run["experimentId"], bare_run["runId"])
        assert again.status_code == 200 and again.json() == bare_run
        for fmt in ("json", "csv"):
            exported = stack.client.get(
                f"/api/v1/experiments/{bare_run['experimentId']}/runs/{bare_run['runId']}/export",
                params={"format": fmt},
            )
            assert exported.status_code == 200, (fmt, exported.text[:300])
        # -- the control: the same mine, captured WITH its assumptions ------------- #
        for question, names in amounts:
            answered = ask(priced_run, **question)
            assert answered.status_code == 200, (question, answered.text[:300])
            document = answered.json()
            assert document["source"]["currencyCode"] == "USD"
            bound = document["constraints"]["minPlanningNpv"]
            assert (bound is None) == ("minPlanningNpv" not in names)
            if bound is not None:
                assert bound["unit"] == "USD"
                assert bound["value"] == float(question["minPlanningNpv"])
            for axis in (document["x"], document["y"]):
                if axis["key"] in (npv, cash):
                    assert axis["unit"] == "USD"
        priced_schedule = ask(priced_run, x=day, y=life).json()
        assert priced_schedule["state"] == "READY"
        assert priced_schedule["source"]["currencyCode"] == "USD"
    assert evaluations == [], "asking evaluated a case"
    assert state(mine) == before and stack.files() == files
    stack.close()
    mine.close()


# --------------------------------------------------------------------------- #
# A04 — kept inputs that are not what was kept
# --------------------------------------------------------------------------- #
def _two_mines(evaluation_mines: Mines, root: Path) -> tuple[Mine, str]:
    """Longhole and Cut & Fill V2 in ONE scenario store (copies)."""
    first = copy_of(evaluation_mines["longhole"], root)
    other = evaluation_mines["cut_fill_v2"]
    shutil.copytree(other.root, root / "scenarios" / other.sid, copy_function=shutil.copy2)
    return first, other.sid


def _snapshot_file(stack: ExperimentStack, experiment: dict[str, Any]) -> Path:
    return stack.root / "snapshots" / f"{experiment['snapshot']['snapshotId']}.json"


def _edit(path: Path, change: Any) -> None:
    document = json.loads(path.read_bytes())
    change(document)
    path.write_text(json.dumps(document), encoding="utf-8")


def _damaged_run(stack: ExperimentStack, eid: str, evaluations: list[Any]) -> dict[str, Any]:
    """A run on kept BYTES that do not restore (the records are sound, so the
    run is registered): FAILED, nothing evaluated."""
    made = len(evaluations)
    run = stack.finished(eid)
    assert (run["status"], run["reasonCode"]) == ("FAILED", "INPUTS_DAMAGED"), run["reason"]
    assert len(evaluations) == made and run["evaluations"] == 0
    assert run["counts"]["notRun"] == run["counts"]["total"]
    assert all(c["execution"] == "NOT_RUN" and c["outcome"] is None for c in run["cases"])
    return run


def _refused_run(stack: ExperimentStack, eid: str, evaluations: list[Any]) -> list[str]:
    """A run asked for on a capture record that is not the record the
    experiment was defined on (PR #69 review 69-02): refused BEFORE it is
    registered — no run record, no evaluation — and the experiment says so.
    Returns what is wrong."""
    made = len(evaluations)
    runs = stack.experiment(eid).json()["runs"]
    answer = stack.start(eid)
    assert _refusal(answer) == (409, "EXPERIMENT_RECORD_DAMAGED"), answer.text
    assert _refusal(stack.start(eid, {"retryOf": runs[0]["runId"]})) == (
        409,
        "EXPERIMENT_RECORD_DAMAGED",
    )
    assert len(evaluations) == made
    view = stack.experiment(eid).json()
    assert view["runs"] == runs  # nothing was registered
    problems: list[str] = answer.json()["detail"]["problems"]
    assert problems and view["integrity"] == {"state": "DAMAGED", "problems": problems}
    # nothing is derived from a capture that is not established as its own
    assert view["source"]["relation"] == "UNKNOWN" and view["source"]["differences"] == []
    assert view["inputs"]["state"] == "UNKNOWN"
    assert view["newRuns"]["allowed"] is False
    assert view["newRuns"]["code"] == "EXPERIMENT_RECORD_DAMAGED"
    assert view["newRuns"]["reasons"] == problems
    return problems


def _restore_reason(stack: ExperimentStack, path: Path) -> str:
    """The SECOND line behind that refusal: the restore itself, handed the
    record directly, does not evaluate it either."""
    record = stack.store.read_snapshot(path.stem)
    with pytest.raises(ExperimentInputsDamagedError) as refused:
        stack.service.restore(record)
    return refused.value.message


def test_a04_the_record_of_one_mine_over_the_kept_bytes_of_another_is_never_evaluated(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine, other_sid = _two_mines(evaluation_mines, tmp_path / "both")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    longhole = stack.created(mine.sid, cases=BASE_AND_D120)
    cut_fill = stack.created(other_sid, cases=BASE_AND_D120)
    eid = longhole["experimentId"]
    first = stack.finished(eid)
    assert first["status"] == "SUCCEEDED"
    assert stack.finished(cut_fill["experimentId"])["status"] == "SUCCEEDED"
    path = _snapshot_file(stack, longhole)
    sound = path.read_bytes()
    other = json.loads(_snapshot_file(stack, cut_fill).read_bytes())

    with _counted(runner_module, "evaluate_case") as evaluations:
        cases: dict[str, Any] = {
            # the provenance of C2 under the kept bytes of L
            "the provenance of the other mine": lambda d: d.update(provenance=other["provenance"]),
            # the kept bytes of C2 under the record of L
            "the files of the other mine": lambda d: d.update(files=other["files"]),
            # the same mine at another revision of one source
            "another revision of the timeline": lambda d: [
                f.update(revision="0" * 16) for f in d["files"] if f["name"] == "timeline.json"
            ],
            "another revision of the scenario": lambda d: d["provenance"].update(
                scenarioRevision="0" * 16
            ),
            "another content identifier": lambda d: d.update(contentId="0" * 64),
            "another active ramp source": lambda d: d["provenance"].update(
                activeRampSource="LEGACY"
            ),
            "a source recorded as absent": lambda d: [
                f.update(present=False, revision=None, size=None, sha256=None)
                for f in d["files"]
                if f["name"] == "stopes.json"
            ],
            "the scenario document of the other mine": lambda d: [
                f.update({k: v for k, v in g.items() if k in ("size", "sha256")})
                for f in d["files"]
                for g in other["files"]
                if f["name"] == g["name"] == "scenario.json"
            ],
            "no scenario document": lambda d: d.update(
                files=[f for f in d["files"] if f["kind"] != "SCENARIO"]
            ),
        }
        reasons = {}
        for what, change in cases.items():
            path.write_bytes(sound)
            _edit(path, change)
            problems = _refused_run(stack, eid, evaluations)
            assert problems[0].startswith(
                "capture: it is not the capture this experiment was defined on"
            ), (what, problems)
            reasons[what] = _restore_reason(stack, path)
        assert all(reasons.values()), reasons
        assert reasons["another content identifier"] == (
            "the kept inputs restore to another content than the one that was captured"
        )
        assert "does not hold exactly one scenario document" in reasons["no scenario document"]
        # the stored results of the first run are still what they were — the
        # run's own, with what happened to the experiment as a warning
        kept = stack.run(eid, first["runId"]).json()
        assert {**kept, "warnings": []} == first and len(kept["warnings"]) == 1
        assert kept["warnings"][0].startswith(
            "the records of this experiment do not belong together any more (capture: "
        )
        assert kept["warnings"][0].endswith(
            f"the results below are this run's own (the definition it was registered with, "
            f"capture {longhole['snapshot']['snapshotId']} of scenario '{mine.sid}'), "
            "and they cannot be computed again here"
        )

        # a record that is not a record: the run view of a stored run still answers
        path.write_text("{", encoding="utf-8")
        assert _refusal(stack.start(eid)) == (409, "EXPERIMENT_RECORD_DAMAGED")
        assert _refusal(stack.experiment(eid)) == (409, "EXPERIMENT_RECORD_DAMAGED")
        shown = stack.run(eid, first["runId"]).json()
        assert _outcomes(shown) == _outcomes(first)
        assert shown["warnings"] == [
            "the record of the kept inputs of this experiment cannot be read: the results "
            "below are what was stored, and they cannot be computed again"
        ]

        # with the sound record back, the same experiment runs as before —
        # nothing of the mine as it is today was put in the place of anything
        path.write_bytes(sound)
        made = len(evaluations)
        again = stack.finished(eid)
        assert again["status"] == "SUCCEEDED" and _outcomes(again) == _outcomes(first)
        assert len(evaluations) == made + 2
    stack.close()
    mine.close()


def test_a04_kept_bytes_that_are_missing_or_changed(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = stack.created(mine.sid, cases=BASE_AND_D120)
    eid = experiment["experimentId"]
    first = stack.finished(eid)
    files = {f["name"]: f for f in experiment["snapshot"]["files"]}
    timeline = (
        stack.root
        / "blobs"
        / files["timeline.json"]["sha256"][:2]
        / files["timeline.json"]["sha256"]
    )
    sound = timeline.read_bytes()

    with _counted(runner_module, "evaluate_case") as evaluations:
        # ---- one byte changed, the size kept: a stat cannot tell, the restore does
        flipped = bytearray(sound)
        flipped[len(flipped) // 2] ^= 0x01
        timeline.write_bytes(bytes(flipped))
        assert stack.experiment(eid).json()["inputs"]["state"] == "OK"
        run = _damaged_run(stack, eid, evaluations)
        assert run["reason"] == (
            "the kept bytes of timeline.json are not the bytes that were kept "
            "(size or SHA-256 differs)"
        )
        # ---- valid JSON of the same size that is another timeline: the same answer
        timeline.write_bytes(sound.replace(b"0", b"1", 1))
        _damaged_run(stack, eid, evaluations)

        # ---- the bytes are gone: seen at once, a new run is refused before it is registered
        timeline.unlink()
        opened = stack.experiment(eid).json()
        assert opened["inputs"] == {
            "state": "DAMAGED",
            "checked": "PRESENCE_AND_SIZE",
            "problems": ["the kept bytes of timeline.json are missing or of another size"],
        }
        runs_before = [r["runId"] for r in opened["runs"]]
        r = stack.start(eid)
        assert _refusal(r) == (409, "EXPERIMENT_INPUTS_DAMAGED")
        assert (
            "its stored results stay readable, a new run is refused"
            in r.json()["detail"]["message"]
        )
        assert [r["runId"] for r in stack.experiment(eid).json()["runs"]] == runs_before
        # the stored results are shown, WITH the warning — and as stored
        shown = stack.run(eid, first["runId"]).json()
        assert shown["warnings"] == [
            "the kept inputs of this experiment are damaged: the results below are what was "
            "stored, and they cannot be computed again"
        ]
        assert {**shown, "warnings": []} == first
        # the mine is right there, unchanged, with the very same timeline —
        # and it is not used to fill the gap
        assert (mine.derived / "timeline.json").read_bytes() == sound
        assert len(evaluations) == 0

        # ---- a new capture of the same mine keeps the bytes again; the old
        # experiment is whole again because the bytes ARE the same content
        fresh = stack.created(mine.sid, cases=BASE_AND_D120)
        assert fresh["snapshot"]["contentId"] == experiment["snapshot"]["contentId"]
        assert timeline.read_bytes() == sound
        assert stack.experiment(eid).json()["inputs"]["state"] == "OK"
        assert _outcomes(stack.finished(eid)) == _outcomes(first)
    stack.close()
    mine.close()


def test_a04_a_stored_result_that_is_not_what_was_published_shows_no_number(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = stack.created(mine.sid, cases=BASE_AND_D120)
    eid = experiment["experimentId"]
    first = stack.finished(eid)
    run_dir = stack.root / "experiments" / eid / "runs" / first["runId"]
    d120 = next(run_dir.glob("cases/0002-*.json"))
    sound = d120.read_bytes()
    npv = first["cases"][1]["outcome"]["planningNpv"]
    # a number changed inside a result that still validates
    d120.write_bytes(sound.replace(repr(npv).encode(), repr(npv + 1.0).encode()))
    assert d120.read_bytes() != sound
    shown = stack.run(eid, first["runId"]).json()
    case = shown["cases"][1]
    assert case["execution"] == "DAMAGED" and case["outcome"] is None and case["difference"] is None
    assert case["problem"].startswith("the stored result is not the result that was published")
    assert shown["cases"][0] == first["cases"][0]  # the other result is sound and shown
    assert shown["status"] == "SUCCEEDED" and shown["counts"] == first["counts"]
    assert shown["warnings"] == [
        "1 stored case result(s) could not be read as published; no number of them is shown"
    ]
    assert str(npv + 1.0) not in json.dumps(shown)
    # the baseline's result gone: no difference is shown for any case
    d120.write_bytes(sound)
    next(run_dir.glob("cases/0001-*.json")).unlink()
    blind = stack.run(eid, first["runId"]).json()
    assert [c["execution"] for c in blind["cases"]] == ["DAMAGED", "COMPLETED"]
    assert blind["cases"][0]["problem"] == "the stored result is missing"
    assert blind["cases"][1]["outcome"] == first["cases"][1]["outcome"]
    assert all(c["difference"] is None for c in blind["cases"]) and len(blind["warnings"]) == 2
    # a final record that is not one is not interpreted
    (run_dir / "final.json").write_text('{"status": "SUCCEEDED"}', encoding="utf-8")
    assert _refusal(stack.run(eid, first["runId"])) == (409, "EXPERIMENT_RECORD_DAMAGED")
    # a new run of the experiment is not affected by any of it
    assert _outcomes(stack.finished(eid)) == _outcomes(first)
    stack.close()


def test_a04_two_experiments_on_one_mine_share_what_is_kept(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["room_pillar"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    first = stack.created(mine.sid, cases=BASE_AND_D120)
    blobs = {k: v for k, v in stack.files().items() if k.startswith("blobs/")}
    with WrittenPaths() as written:
        second = stack.created(mine.sid, axes=[{"key": "miningRate", "values": [1.0, 1.2]}])
    # not one kept byte was written again: verified, and shared
    assert not [p for p in written.paths if f"{os.sep}blobs{os.sep}" in p]
    assert {k: v for k, v in stack.files().items() if k.startswith("blobs/")} == blobs
    present = [f for f in first["snapshot"]["files"] if f["sha256"]]
    assert len(blobs) == len({f["sha256"] for f in present})
    assert sum(size for size, _mtime in blobs.values()) == first["snapshot"]["totalBytes"]
    # two captures, two records — with the same content and the same bytes
    assert first["snapshot"]["snapshotId"] != second["snapshot"]["snapshotId"]
    assert first["snapshot"]["contentId"] == second["snapshot"]["contentId"]
    assert first["snapshot"]["inputsDigest"] == second["snapshot"]["inputsDigest"]
    assert first["snapshot"]["files"] == second["snapshot"]["files"]
    assert first["snapshot"]["provenance"] == second["snapshot"]["provenance"]
    assert stack.finished(first["experimentId"])["status"] == "SUCCEEDED"
    assert stack.finished(second["experimentId"])["status"] == "SUCCEEDED"
    stack.close()


# --------------------------------------------------------------------------- #
# A05 — where the writes go (the running half)
# --------------------------------------------------------------------------- #
@contextmanager
def generators_counted() -> Iterator[dict[str, int]]:
    """Every generator of a mine — the world, each design step, the geometry
    and the meshes it makes, the selection it changes — counted while the
    block runs. What is left in the mapping was CALLED (name → times)."""
    names = [
        name
        for name in dir(DesignService)
        if name.startswith(("generate_", "select_", "activate_", "set_", "reset_"))
    ]
    assert {"generate_tunnel", "generate_stopes", "generate_timeline"} <= set(names), names
    called: dict[str, int] = {}
    with ExitStack() as stack:
        counts = {
            f"{owner.__name__}.{name}": stack.enter_context(_counted(owner, name))
            for owner, name in [(DesignService, n) for n in names] + [(WorldService, "generate")]
        }
        try:
            yield called
        finally:
            called.update({name: len(calls) for name, calls in counts.items() if calls})


def test_a05_nothing_is_written_outside_the_experiment_store_and_no_engine_is_run(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """A whole life — define, run, refuse, cancel, restart, run again — on a
    mine with a shaft and a LEGACY ramp: every write below the experiment
    root, the mine as it was, no design or world generation, one timeline
    build per rescheduled case."""
    mine = evaluation_mines["legacy_shaft"]
    before = state(mine)
    root = tmp_path / "experiments"
    with (
        generators_counted() as generated,
        WrittenPaths() as written,
        _counted(MineTimelineBuilder, "build") as builds,
    ):
        stack = ExperimentStack(mine.store, root)
        experiment = stack.created(mine.sid, key="k-1", cases=BASE_AND_D120)
        eid = experiment["experimentId"]
        assert experiment["snapshot"]["provenance"]["activeRampSource"] == "LEGACY"
        first = stack.finished(eid, key="run-1")
        assert first["status"] == "SUCCEEDED" and len(builds) == 1
        assert _outcomes(first) == [_live(mine, {}), _live(mine, D120)]
        builds.clear()  # the two live requests above built one more
        assert stack.create(mine.sid, key="k-1", cases=[{"factors": {}}]).status_code == 409
        assert stack.post_experiment(mine.sid, {"kind": "WHAT_IF"}).status_code == 422
        assert stack.cancel(eid, first["runId"]).json() == first
        again = stack.restart()
        assert again.run(eid, first["runId"]).json() == first
        assert _outcomes(again.finished(eid, {"retryOf": first["runId"]})) == _outcomes(first)
        assert len(builds) == 1
        again.close()
    assert written.paths and written.outside(root) == []
    assert state(mine) == before == evaluation_mines.built_state("legacy_shaft")
    assert generated == {}, "a generator of the mine was called"


def test_a05_a_write_aimed_at_the_mine_is_seen_by_the_watch(
    evaluation_mines: Mines, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control of the test above: the SAME watch and the same state
    comparison, with a store that — against its contract — also touches the
    scenario directory. Both notice."""
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    before = state(mine)
    root = tmp_path / "experiments"
    real = store_module.ExperimentStore.put_blob

    def leaking(self: Any, data: bytes) -> Any:
        (mine.root / "experiment-was-here.txt").write_bytes(b"x")
        return real(self, data)

    monkeypatch.setattr(store_module.ExperimentStore, "put_blob", leaking)
    with WrittenPaths() as written:
        stack = ExperimentStack(mine.store, root)
        stack.created(mine.sid, cases=BASE_AND_D120)
        stack.close()
    assert written.outside(root) == [str(mine.root / "experiment-was-here.txt")]
    assert sorted(set(state(mine)) - set(before)) == ["experiment-was-here.txt"]
    mine.close()

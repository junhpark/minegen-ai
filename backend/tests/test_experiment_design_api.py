"""Phase 24C (rule 238) on real mines, through the API: two layout candidates
of one catalogue, each designed again from the kept inputs — acceptance
C01 … C06 of the directive (and the backend half of D01, D02, D04).

C01  two candidates alone, in order, reversed, with the baseline exchanged
C02  what is refused when a design experiment is defined, and that nothing
     of the mine is written and nothing is left behind
C03  one candidate fails; a cancellation between two stages; no room to work
     in — and what the private roots look like afterwards
C04  the mine is changed, then deleted: the kept inputs design it again
C05  two mines with the same candidate names; records that do not belong
     together; a procedure and a contract this build does not run
C06  the original mine is used while its candidates are designed, and every
     write of a whole life is watched

"Alone" is an INDEPENDENT design of one candidate — the five input files
copied (with their times) into a store of their own and the existing
operations called there, the way the reference of the directive was made;
nothing of ``minegen.experiments`` is involved in it.

Mines: the session's ``evaluation_mines`` (never changed); a test that
changes a mine works on ``copy_of``. Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import minegen.services.experiment_design as design_module
from minegen.analysis.evaluation import EvaluationBudget, WhatIfFactors, evaluate_case
from minegen.core.revision import file_revision
from minegen.experiments.design import STAGES, DesignDefinition
from minegen.experiments.errors import ExperimentInputsDamagedError
from minegen.experiments.export import COLUMNS
from minegen.experiments.integrity import definition_digest, run_request_digest, snapshot_digest
from minegen.experiments.records import DesignCaptureRecord, ExperimentRecord
from minegen.services.analysis_service import AnalysisService
from minegen.services.design_service import DesignService
from minegen.services.experiment_design import DESIGN_FILES, DesignWorkshop
from minegen.services.scenario_service import ScenarioStore
from minegen.services.world_service import WorldService
from tests.evaluation_support import Mine, Mines, copy_of, state
from tests.experiment_support import ExperimentStack, Gate, WrittenPaths, at, stack_on
from tests.test_evaluation_snapshot import _counted
from tests.test_experiments_api import generators_counted

KIND = "LAYOUT_CANDIDATE"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _listing(stack: ExperimentStack, sid: str) -> dict[str, Any]:
    r = stack.client.get(f"/api/v1/scenarios/{sid}/experiments/design-candidates")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def _pair(listing: dict[str, Any]) -> tuple[str, str]:
    """Two candidates that differ in what they were generated for: the
    catalogue's first, and its first one of another gradient."""
    eligible = [c for c in listing["candidates"] if c["eligible"]]
    first = eligible[0]
    other = next(c for c in eligible if c["targetGradient"] != first["targetGradient"])
    a, b = first["candidateId"], other["candidateId"]
    return a, b


def _body(listing: dict[str, Any], ids: list[str], baseline: str, **over: Any) -> dict[str, Any]:
    return {
        "kind": KIND,
        "expectedScenarioRevision": listing["scenarioRevision"],
        "expectedLayoutRevision": listing["layoutRevision"],
        "candidateIds": ids,
        "baselineCandidateId": baseline,
        **over,
    }


def _define(
    stack: ExperimentStack, sid: str, ids: list[str], baseline: str, key: str | None = None
) -> dict[str, Any]:
    r = stack.post_experiment(sid, _body(_listing(stack, sid), ids, baseline), key)
    assert r.status_code == 201, r.text
    view: dict[str, Any] = r.json()
    return view


def _stored(stack: ExperimentStack) -> list[str]:
    return sorted(k for k in stack.files() if k != ".owner.lock")


def _work(stack: ExperimentStack) -> list[str]:
    """What is left in the work directory of design runs."""
    root = stack.service.workspace.root
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")) if root.exists() else []


def _by_candidate(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {case["candidateId"]: case for case in run["cases"]}


def _independent(mine: Mine, candidate_id: str, root: Path) -> dict[str, Any]:
    """ONE candidate designed alone, without any experiment code: the five
    input files copied with their times into a store of their own, the
    existing operations in their order, and the existing evaluation."""
    target = root / mine.sid
    for _kind, name in DESIGN_FILES:
        source = mine.root / name
        if source.is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)
    store = ScenarioStore(root)
    design = DesignService(store, WorldService(store))
    design.activate_layout_candidate(mine.sid, candidate_id)
    design.generate_levels(mine.sid)
    design.generate_network(mine.sid)
    design.generate_capability_graph(mine.sid)
    design.generate_production(mine.sid)
    design.generate_timeline(mine.sid)
    snapshot = AnalysisService(store).capture_evaluation(mine.sid)
    outcome: dict[str, Any] = evaluate_case(snapshot, WhatIfFactors()).model_dump(
        mode="json", by_alias=True
    )
    return outcome


def _mine_facts(mine: Mine) -> dict[str, Any]:
    """What the mine says of its own catalogue and selection, through its API."""
    catalogue = mine.client.get(mine.url("/design/layout-v2")).json()
    selected = mine.client.get(mine.url("/design/layout-v2/selected")).json()
    source = mine.client.get(mine.url("/design/ramp-source")).json()
    return {
        "winnerId": catalogue["winnerId"],
        "ranking": catalogue["ranking"],
        "selected": selected["candidateId"],
        "activeSource": source["activeSource"],
    }


def _rows(text: str) -> list[dict[str, str]]:
    rows = list(csv.reader(io.StringIO(text, newline="")))
    assert rows[0] == list(COLUMNS)
    return [dict(zip(rows[0], row, strict=True)) for row in rows[1:]]


def _rewrite(path: Path, change: Any) -> None:
    raw = json.loads(path.read_text())
    change(raw)
    path.write_text(json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


# --------------------------------------------------------------------------- #
# the three runs most tests look at — made once
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def shared(
    evaluation_mines: Mines, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict[str, Any]]:
    mine = evaluation_mines["longhole"]
    root = tmp_path_factory.mktemp("design-shared")
    before, facts = state(mine), _mine_facts(mine)
    stack = ExperimentStack(mine.store, root / "experiments")
    listing = _listing(stack, mine.sid)
    a, b = _pair(listing)
    runs: dict[str, dict[str, Any]] = {}
    experiments: dict[str, dict[str, Any]] = {}
    with generators_counted() as generated:
        for name, ids, baseline in (
            ("forward", [a, b], a),
            ("reverse", [b, a], a),
            ("swapped", [a, b], b),
        ):
            experiments[name] = _define(stack, mine.sid, ids, baseline)
            runs[name] = stack.finished(experiments[name]["experimentId"])
    yield {
        "mine": mine,
        "stack": stack,
        "listing": listing,
        "a": a,
        "b": b,
        "runs": runs,
        "experiments": experiments,
        "generated": generated,
        "before": before,
        "facts": facts,
        "root": root,
    }
    stack.close()


# --------------------------------------------------------------------------- #
# C01 — alone, in order, reversed, the baseline exchanged
# --------------------------------------------------------------------------- #
def test_c01_two_candidates_alone_in_order_reversed_and_with_the_baseline_exchanged(
    shared: dict[str, Any], tmp_path: Path
) -> None:
    mine, a, b, runs = shared["mine"], shared["a"], shared["b"], shared["runs"]
    alone = {
        a: _independent(mine, a, tmp_path / "alone-a"),
        b: _independent(mine, b, tmp_path / "alone-b"),
    }
    assert alone[a] != alone[b], "the two candidates are one design"
    assert alone[a]["status"] == alone[b]["status"] == "AVAILABLE"
    assert alone[a]["mineDurationDays"] != alone[b]["mineDurationDays"]
    forward = _by_candidate(runs["forward"])
    for name, run in runs.items():
        assert run["status"] == "SUCCEEDED" and run["kind"] == KIND, name
        assert run["counts"] == {
            "total": 2,
            "available": 2,
            "notAvailable": 0,
            "evaluationFailed": 0,
            "executionErrors": 0,
            "notRun": 0,
        }
        assert run["evaluations"] == 2 and run["warnings"] == [] and run["current"] is None
        cases = _by_candidate(run)
        for candidate in (a, b):
            case = cases[candidate]
            # every field of the outcome is the one of the candidate designed alone
            assert case["outcome"] == alone[candidate], (name, candidate)
            assert case["caseId"] == forward[candidate]["caseId"]  # order and baseline: no part
            assert [s["stage"] for s in case["stages"]] == list(STAGES)
            assert {s["status"] for s in case["stages"]} == {"COMPLETED"}
            provenance = case["provenance"]
            assert provenance["timelineBuiltInDesign"] is True
            assert case["outcome"]["scheduleRebuilt"] is False  # the EVALUATION built none again
            assert provenance["workRootRemoved"] is True and provenance["workBytes"] > 0
            assert provenance["designInputsId"] == run["design"]["designInputsId"]
            assert provenance["evaluationContentId"] is not None
            produced = [f["name"] for f in provenance["artifacts"]]
            assert "derived/timeline.json" in produced and "derived/network.json" in produced
            assert not [n for n in produced if n.endswith(".glb")]  # no mesh was made
    assert forward[a]["caseId"] != forward[b]["caseId"]
    # the order of the rows is the order of the definition, whatever it is
    assert [c["candidateId"] for c in runs["forward"]["cases"]] == [a, b]
    assert [c["candidateId"] for c in runs["reverse"]["cases"]] == [b, a]
    assert [c["ordinal"] for c in runs["reverse"]["cases"]] == [1, 2]
    assert [c["baseline"] for c in runs["reverse"]["cases"]] == [False, True]
    # the difference is candidate − baseline of the SAME run, from stored numbers
    against_a = forward[b]["difference"]
    for key in ("planningNpv", "mineDurationDays", "firstProductionDay", "endDay"):
        assert against_a[key] == alone[b][key] - alone[a][key]
    assert forward[a]["difference"]["planningNpv"] == 0.0
    assert _by_candidate(runs["reverse"])[b]["difference"] == against_a  # order: nothing
    against_b = _by_candidate(runs["swapped"])[a]["difference"]
    assert runs["swapped"]["baselineCaseId"] == forward[b]["caseId"]
    for key in ("planningNpv", "mineDurationDays", "firstProductionDay", "endDay"):
        assert against_b[key] == -against_a[key] != 0.0  # the baseline exchanged: the sign
    # every existing operation ran once per candidate, in private — and no world or mesh
    generated = shared["generated"]
    for operation in (
        "activate_layout_candidate",
        "generate_levels",
        "generate_network",
        "generate_capability_graph",
        "generate_production",
        "generate_timeline",
    ):
        assert generated[f"DesignService.{operation}"] == 6, (operation, generated)
    for never in (
        "WorldService.generate",
        "DesignService.generate_layout_v2",
        "DesignService.generate_tunnel",
        "DesignService.generate_development_mesh",
        "DesignService.generate_shafts",
        "DesignService.generate_decline",
    ):
        assert never not in generated, generated
    # and the mine is the mine it was: its files, its ranking, its selection
    assert state(mine) == shared["before"]
    assert _mine_facts(mine) == shared["facts"]
    assert _work(shared["stack"]) == []


def test_d01_a_design_experiment_is_opened_again_as_it_was_and_looking_computes_nothing(
    shared: dict[str, Any],
) -> None:
    stack, mine = shared["stack"], shared["mine"]
    experiment, run = shared["experiments"]["reverse"], shared["runs"]["reverse"]
    eid = experiment["experimentId"]
    files = stack.files()
    with (
        _counted(DesignWorkshop, "design") as designed,
        _counted(design_module, "evaluate_case") as evaluated,
        generators_counted() as generated,
    ):
        again = stack.experiment(eid).json()
        listed = stack.client.get("/api/v1/experiments", params={"scenarioId": mine.sid}).json()
        assert stack.run(eid, run["runId"]).json() == run
    assert designed == [] and evaluated == [] and generated == {}
    assert stack.files() == files
    assert again["definition"]["kind"] == KIND
    assert [c["candidateId"] for c in again["definition"]["cases"]] == [shared["b"], shared["a"]]
    assert [c["baseline"] for c in again["definition"]["cases"]] == [False, True]
    assert again["definition"]["catalogue"]["layoutRevision"] == shared["listing"]["layoutRevision"]
    snapshot = again["snapshot"]
    assert snapshot["kind"] == KIND and snapshot["inputsFormat"] == "design-inputs-v1"
    assert [(f["kind"], f["name"]) for f in snapshot["files"]] == list(DESIGN_FILES)
    assert all(f["present"] and f["sha256"] and f["mtimeNs"] for f in snapshot["files"])
    assert again["units"]["currency"] == snapshot["currencyCode"] == "USD"
    assert again["source"]["relation"] == "SAME" and again["inputs"]["state"] == "OK"
    assert again["integrity"] == {"state": "OK", "problems": []}
    assert again["newRuns"]["allowed"] is True
    assert again["limits"]["caseCount"] == again["limits"]["maxCases"] == 2
    assert [r["runId"] for r in again["runs"]] == [run["runId"]]
    assert {item["kind"] for item in listed["items"]} == {KIND}
    assert len(listed["items"]) == 3 and listed["items"][0]["latestRun"]["status"] == "SUCCEEDED"
    # the three experiments share the kept bytes: five files, kept once
    assert len([name for name in files if name.startswith("blobs/")]) == 5
    assert len([name for name in files if name.startswith("snapshots/")]) == 3


def test_d04_a_design_run_is_exported_as_it_is_stored(shared: dict[str, Any]) -> None:
    stack, a, b = shared["stack"], shared["a"], shared["b"]
    run = shared["runs"]["swapped"]
    eid = shared["experiments"]["swapped"]["experimentId"]
    url = f"/api/v1/experiments/{eid}/runs/{run['runId']}/export"
    files = stack.files()
    with _counted(DesignWorkshop, "design") as designed:
        document = stack.client.get(url, params={"format": "json"}).json()
        text = stack.client.get(url, params={"format": "csv"}).content.decode("utf-8")
    assert designed == [] and stack.files() == files
    assert document["experiment"]["kind"] == KIND
    assert document["definition"]["baselineCaseId"] == run["baselineCaseId"]
    assert [c["candidate"]["candidateId"] for c in document["cases"]] == [a, b]
    assert [c["outcome"] for c in document["cases"]] == [c["outcome"] for c in run["cases"]]
    assert [c["difference"] for c in document["cases"]] == [c["difference"] for c in run["cases"]]
    assert document["inputs"]["catalogue"] == run["design"]["catalogue"]
    rows = _rows(text)
    assert [r["candidateId"] for r in rows] == [a, b]
    assert [r["baseline"] for r in rows] == ["false", "true"]
    for row, case in zip(rows, run["cases"], strict=True):
        assert row["planningNpv"] == repr(case["outcome"]["planningNpv"])
        assert row["mineDurationDays"] == repr(case["outcome"]["mineDurationDays"])
        assert row["difference.planningNpv"] == repr(case["difference"]["planningNpv"])
        assert row["candidateRank"] == str(case["rank"]) and row["kind"] == KIND
        assert row["currencyCode"] == "USD" and row["timeUnit"] == "d"
    for never in ("mtimeNs", "requestDigest", str(shared["root"])):
        assert never not in json.dumps(document) and never not in text
    assert stack.client.get(url, params={"format": "xlsx"}).status_code == 422


# --------------------------------------------------------------------------- #
# D06 / directive §10 — design experiments switched off
# --------------------------------------------------------------------------- #
def test_d06_design_experiments_switched_off_block_new_designs_and_nothing_else(
    shared: dict[str, Any], tmp_path: Path
) -> None:
    """``MINEGEN_EXPERIMENTS_DESIGN_ENABLED=0``: no new design experiment is
    defined and no candidate is designed again — a new run and a retry are
    refused with the reason the experiment's own view already gives. What is
    stored is read and exported as it was, nothing is written or deleted,
    and a WHAT_IF experiment is defined and run as ever."""
    mine, a, b = shared["mine"], shared["a"], shared["b"]
    experiment, run = shared["experiments"]["forward"], shared["runs"]["forward"]
    eid = experiment["experimentId"]
    url = f"/api/v1/experiments/{eid}/runs/{run['runId']}/export"
    exported = shared["stack"].client.get(url, params={"format": "csv"}).content
    # the records as a server that is started again finds them
    root = tmp_path / "experiments"
    shutil.copytree(shared["root"] / "experiments", root)
    before = state(mine)
    code = "EXPERIMENT_DESIGN_DISABLED"
    with stack_on(mine.store, root, design_enabled=False) as off:
        kept = off.files()
        with _counted(DesignWorkshop, "design") as designed:
            # -- what is stored: read and exported exactly as it was ---------- #
            assert off.run(eid, run["runId"]).json() == run
            again = off.experiment(eid).json()
            assert again["definition"] == experiment["definition"]
            assert again["integrity"] == {"state": "OK", "problems": []}
            assert again["inputs"]["state"] == "OK"
            assert off.client.get(url, params={"format": "csv"}).content == exported
            # -- and it says itself that it cannot be run here ---------------- #
            assert again["newRuns"]["allowed"] is False
            assert again["newRuns"]["code"] == code
            assert "MINEGEN_EXPERIMENTS_DESIGN_ENABLED" in again["newRuns"]["reasons"][0]
            for body in (None, {"retryOf": run["runId"]}):
                refused = off.start(eid, body)
                assert refused.status_code == 403, refused.text
                assert refused.json()["detail"]["code"] == code
            # -- the mine is described as it is, and nothing is defined on it -- #
            listing = _listing(off, mine.sid)
            assert listing["supported"] is False and listing["reasons"] == [code]
            assert listing["candidates"] == shared["listing"]["candidates"]
            assert listing["layoutRevision"] == shared["listing"]["layoutRevision"]
            response = off.post_experiment(mine.sid, _body(shared["listing"], [a, b], a), "key-off")
            assert response.status_code == 403, response.text
            assert response.json()["detail"]["code"] == code
            # a request that is no design request at all is told so first
            assert (
                off.post_experiment(mine.sid, _body(shared["listing"], [a, a], a)).status_code
                == 422
            )
        assert designed == []
        assert off.files() == kept, "a refused design request wrote or deleted something"
        assert _work(off) == []
        # -- a WHAT_IF experiment does not know the switch --------------------- #
        what_if = off.created(mine.sid, axes=[{"key": "miningRate", "values": [1, 1.2]}])
        assert what_if["newRuns"]["allowed"] is True
        done = off.finished(what_if["experimentId"])
        assert done["status"] == "SUCCEEDED" and done["counts"]["available"] == 2
        assert "kind" not in done
    assert state(mine) == before
    # switched on again over the same records, the experiment runs as before
    with stack_on(mine.store, root) as on:
        assert on.experiment(eid).json()["newRuns"]["allowed"] is True
        assert _listing(on, mine.sid)["supported"] is True


# --------------------------------------------------------------------------- #
# C02 — what is refused, and that nothing is left
# --------------------------------------------------------------------------- #
def _refused(stack: ExperimentStack, sid: str, body: dict[str, Any], status: int, code: str) -> Any:
    r = stack.post_experiment(sid, body)
    assert r.status_code == status, r.text
    detail: dict[str, Any] = r.json()["detail"]
    if isinstance(detail, dict):
        assert detail["code"] == code, detail
    assert _stored(stack) == [], "a refused definition left something behind"
    return detail


def test_c02_what_is_refused_when_a_design_experiment_is_defined(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    before = state(mine)
    root = tmp_path / "experiments"
    with WrittenPaths() as written, generators_counted() as generated:
        stack = ExperimentStack(mine.store, root)
        listing = _listing(stack, mine.sid)
        a, b = _pair(listing)
        infeasible = next(c for c in listing["candidates"] if c["status"] == "INFEASIBLE")
        unvalidated = next(c for c in listing["candidates"] if c["status"] == "NOT_VALIDATED")
        assert not infeasible["eligible"] and infeasible["reasons"]
        assert sum(1 for c in listing["candidates"] if c["selectedInSource"]) == 1
        good = _body(listing, [a, b], a)
        invalid = "EXPERIMENT_DEFINITION_INVALID"
        # decided before the mine is read
        _refused(stack, mine.sid, {**good, "candidateIds": [a]}, 422, invalid)
        _refused(stack, mine.sid, {**good, "candidateIds": [a, a]}, 422, invalid)
        _refused(stack, mine.sid, {**good, "candidateIds": [a, b, a]}, 422, invalid)
        _refused(stack, mine.sid, {**good, "baselineCandidateId": "elsewhere"}, 422, invalid)
        # decided on the captured catalogue: never replaced by its first candidate
        for candidate in (
            infeasible["candidateId"],
            unvalidated["candidateId"],
            "NOT-IN-THIS-MINE",
        ):
            detail = _refused(stack, mine.sid, _body(listing, [a, candidate], a), 422, invalid)
            assert detail["candidateId"] == candidate
        # another document, another catalogue than the caller is looking at
        for field in ("expectedScenarioRevision", "expectedLayoutRevision"):
            _refused(stack, mine.sid, {**good, field: "0" * 16}, 409, "READ_SNAPSHOT_CHANGED")
        # not a request of this kind at all
        assert stack.post_experiment(mine.sid, {**good, "factors": {}}).status_code == 422
        assert stack.post_experiment(mine.sid, {**good, "kind": "WHAT_IF"}).status_code == 422
        missing = {k: v for k, v in good.items() if k != "expectedLayoutRevision"}
        assert stack.post_experiment(mine.sid, missing).status_code == 422
        assert stack.post_experiment("no-such-mine", good).status_code == 404
        assert _stored(stack) == []
        # a what-if on the same mine is what it always was
        assert stack.create(mine.sid, cases=[{"factors": {}}]).status_code == 201
        stack.close()
    assert written.outside(root) == [] and generated == {}
    assert state(mine) == before
    assert not (tmp_path / "experiments-work").exists()


def test_c02_a_mine_no_candidate_can_be_designed_again_for_says_why(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["layout_shaft"]
    before = state(mine)
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    listing = _listing(stack, mine.sid)
    assert listing["supported"] is False
    assert any("SHAFTS_DECLARED" in reason for reason in listing["reasons"])
    a, b = [c["candidateId"] for c in listing["candidates"] if c["eligible"]][:2]
    detail = _refused(
        stack, mine.sid, _body(listing, [a, b], a), 422, "EXPERIMENT_DESIGN_UNSUPPORTED"
    )
    assert detail["reasons"] == [r for r in listing["reasons"] if "SHAFTS_DECLARED" in r]
    stack.close()
    assert state(mine) == before


def test_c02_a_mine_that_moves_or_is_not_one_is_refused_and_nothing_is_kept(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    listing = _listing(stack, mine.sid)
    a, b = _pair(listing)
    good = _body(listing, [a, b], a)
    # a file that is written WHILE the inputs are captured (the same bytes, a new revision)
    real = stack.service.design_inputs.capture
    economics = mine.root / "economics.json"

    def moved(*args: Any, **kwargs: Any) -> Any:
        captured = real(*args, **kwargs)
        os.utime(economics, ns=(1, economics.stat().st_mtime_ns + 1_000_000))
        return captured

    stack.service.design_inputs.capture = moved  # type: ignore[method-assign]
    _refused(stack, mine.sid, good, 409, "READ_SNAPSHOT_CHANGED")
    stack.service.design_inputs.capture = real  # type: ignore[method-assign]
    assert stack.post_experiment(mine.sid, good).status_code == 201  # and it is one, unmoved
    stack.close()
    shutil.rmtree(tmp_path / "experiments")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    # the catalogue generated again (another revision): the old list is no list of it
    catalogue = mine.derived / "layout_v2.json"
    os.utime(catalogue, ns=(1, catalogue.stat().st_mtime_ns + 1_000_000))
    _refused(stack, mine.sid, good, 409, "READ_SNAPSHOT_CHANGED")
    renewed = _listing(stack, mine.sid)
    assert renewed["layoutRevision"] != listing["layoutRevision"]
    # no catalogue at all
    catalogue.rename(tmp_path / "catalogue.json")
    _refused(stack, mine.sid, good, 409, "LAYOUT_V2_NOT_GENERATED")
    r = stack.client.get(f"/api/v1/scenarios/{mine.sid}/experiments/design-candidates")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "LAYOUT_V2_NOT_GENERATED"
    (tmp_path / "catalogue.json").rename(catalogue)
    # a world that is not the committed generation of this document
    document = mine.root / "scenario.json"
    os.utime(document, ns=(1, document.stat().st_mtime_ns + 1_000_000))
    moved_listing = stack.client.get(f"/api/v1/scenarios/{mine.sid}/experiments/design-candidates")
    assert moved_listing.status_code == 409
    assert moved_listing.json()["detail"]["code"] == "WORLD_PUBLICATION_STALE"
    stale = {**good, "expectedScenarioRevision": file_revision(document)}
    _refused(stack, mine.sid, stale, 409, "WORLD_PUBLICATION_STALE")
    stack.close()
    mine.close()


def test_d02_the_same_request_key_is_one_experiment_also_when_two_arrive_together(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    listing = _listing(stack, mine.sid)
    a, b = _pair(listing)
    body = _body(listing, [a, b], a, name="together")
    answers: list[Any] = []
    url = f"/api/v1/scenarios/{mine.sid}/experiments"

    def post(client: TestClient) -> None:
        answers.append(client.post(url, json=body, headers={"Idempotency-Key": "key-1"}))

    with _counted(type(stack.service.design_inputs), "capture") as captures:
        threads = [
            threading.Thread(target=post, args=(TestClient(stack.client.app),)) for _ in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60.0)
        again = stack.post_experiment(mine.sid, body, "key-1")
    assert sorted(r.status_code for r in answers) == [200, 201] and again.status_code == 200
    assert len({r.json()["experimentId"] for r in [*answers, again]}) == 1
    assert len(captures) == 1  # the mine was captured ONCE
    # the same key for another request is no request of that key
    other = stack.post_experiment(mine.sid, _body(listing, [b, a], a, name="together"), "key-1")
    assert other.status_code == 409
    assert other.json()["detail"]["code"] == "EXPERIMENT_REQUEST_KEY_CONFLICT"
    # a run: the same key is the same run, whatever state it is in
    eid = again.json()["experimentId"]
    first = stack.start(eid, None, "run-key")
    assert first.status_code == 202
    second = stack.start(eid, None, "run-key")
    assert second.status_code == 200 and second.json()["runId"] == first.json()["runId"]
    ended = stack.wait(eid, first.json()["runId"])
    assert ended["status"] == "SUCCEEDED"
    assert stack.start(eid, None, "run-key").json()["runId"] == ended["runId"]
    assert len(stack.experiment(eid).json()["runs"]) == 1
    stack.close()


# --------------------------------------------------------------------------- #
# C03 — a candidate fails, a run is cancelled, there is no room
# --------------------------------------------------------------------------- #
def test_c03_the_first_candidate_fails_and_the_second_is_what_it_is_alone(
    shared: dict[str, Any], tmp_path: Path
) -> None:
    mine, a, b = shared["mine"], shared["a"], shared["b"]
    holder: dict[str, Any] = {}

    def break_the_first() -> None:
        # its own private root, between two of its stages: the selection is gone
        (root,) = holder["stack"].service.workspace.root.glob("*/0001-*")
        (root / "scenarios" / mine.sid / "derived" / "layout_v2_selected.json").unlink()

    stack = ExperimentStack(
        mine.store, tmp_path / "experiments", checkpoint=at("stage_LEVELS", 1, break_the_first)
    )
    holder["stack"] = stack
    experiment = _define(stack, mine.sid, [a, b], a)
    run = stack.finished(experiment["experimentId"])
    assert run["status"] == "PARTIAL" and run["reasonCode"] is None
    assert (run["counts"]["available"], run["counts"]["executionErrors"]) == (1, 1)
    failed, sound = run["cases"]
    assert failed["execution"] == "ERROR" and failed["outcome"] is None
    # the code is the one the existing operation answers for that state
    assert failed["error"] == {
        "code": "LAYOUT_V2_NOT_SELECTED",
        "stage": "LEVELS",
        "needed": None,
        "limit": None,
        "scope": None,
    }
    assert [(s["stage"], s["status"]) for s in failed["stages"]] == [
        ("RESTORE", "COMPLETED"),
        ("ACTIVATE", "COMPLETED"),
        ("LEVELS", "FAILED"),
    ]
    assert failed["provenance"]["evaluationContentId"] is None
    assert failed["provenance"]["timelineBuiltInDesign"] is False
    # the second candidate: exactly what it is in a run where nothing failed
    clean = _by_candidate(shared["runs"]["forward"])[b]
    assert sound["execution"] == "COMPLETED" and sound["outcome"] == clean["outcome"]
    assert sound["caseId"] == clean["caseId"]
    assert sound["difference"]["planningNpv"] is None  # the baseline of THIS run has no result
    assert sound["difference"]["reason"] == "the baseline has no result in this run"
    assert run["evaluations"] == 1 and _work(stack) == []
    # run again, in full, as a NEW run: the first one stays what it was
    again = stack.finished(experiment["experimentId"], {"retryOf": run["runId"]})
    assert again["runId"] != run["runId"] and again["parentRunId"] == run["runId"]
    assert again["status"] == "SUCCEEDED"
    assert (
        _by_candidate(again)[a]["outcome"] == _by_candidate(shared["runs"]["forward"])[a]["outcome"]
    )
    assert stack.run(experiment["experimentId"], run["runId"]).json() == run
    stack.close()
    assert state(mine) == shared["before"]


def test_c03_a_capability_graph_that_failed_is_that_candidates_failure(
    shared: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A candidate whose mine does not pass the product's own capability
    validation is not evaluated as if it had: the stage is FAILED like every
    other generating stage whose answer is FAILED, and the other candidate is
    designed as if alone."""
    mine, a, b = shared["mine"], shared["a"], shared["b"]
    generate = DesignService.generate_capability_graph
    calls: list[str] = []

    def first_one_fails(self: DesignService, scenario_id: str) -> Any:
        payload = generate(self, scenario_id)
        calls.append(payload.status)
        if len(calls) == 1:
            return payload.model_copy(
                update={"status": "FAILED", "failure_reason": "a required capability has no path"}
            )
        return payload

    monkeypatch.setattr(DesignService, "generate_capability_graph", first_one_fails)
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = _define(stack, mine.sid, [a, b], a)
    run = stack.finished(experiment["experimentId"])
    assert calls == ["SUCCESS", "SUCCESS"]  # the operation itself answered; the answer was FAILED
    assert run["status"] == "PARTIAL"
    failed, sound = run["cases"]
    assert failed["execution"] == "ERROR" and failed["outcome"] is None
    assert (failed["error"]["code"], failed["error"]["stage"]) == (
        "CAPABILITY_FAILED",
        "CAPABILITY",
    )
    assert [(s["stage"], s["status"]) for s in failed["stages"]][-1] == ("CAPABILITY", "FAILED")
    assert [s["stage"] for s in failed["stages"]] == list(STAGES[: STAGES.index("CAPABILITY") + 1])
    clean = _by_candidate(shared["runs"]["forward"])[b]
    assert sound["execution"] == "COMPLETED" and sound["outcome"] == clean["outcome"]
    assert run["evaluations"] == 1 and _work(stack) == []
    stack.close()
    assert state(mine) == shared["before"]


def test_c03_a_cancellation_between_two_stages_and_a_run_with_no_room_to_work_in(
    shared: dict[str, Any], tmp_path: Path
) -> None:
    mine, a, b = shared["mine"], shared["a"], shared["b"]
    gate = Gate("stage_NETWORK", 2)
    stack = ExperimentStack(mine.store, tmp_path / "experiments", checkpoint=gate)
    experiment = _define(stack, mine.sid, [a, b], a)
    eid = experiment["experimentId"]
    started = stack.start(eid)
    assert started.status_code == 202
    run_id = started.json()["runId"]
    gate.wait()
    # held between two stages of the SECOND candidate: it is told as it is
    held = stack.run(eid, run_id).json()
    assert held["status"] == "RUNNING" and held["counts"]["available"] == 1
    assert held["current"] == {
        "ordinal": 2,
        "caseId": held["cases"][1]["caseId"],
        "candidateId": b,
        "stage": "NETWORK",
    }
    assert [c["execution"] for c in held["cases"]] == ["COMPLETED", "PENDING"]
    export = stack.client.get(f"/api/v1/experiments/{eid}/runs/{run_id}/export")
    assert export.status_code == 409
    assert export.json()["detail"]["code"] == "EXPERIMENT_RUN_NOT_FINISHED"
    assert len(_work(stack)) > 1  # its private root is there, and it is the only one
    accepted = stack.cancel(eid, run_id).json()
    assert accepted["status"] == "RUNNING" and accepted["cancelRequested"] is True
    gate.open()
    ended = stack.wait(eid, run_id)
    assert (ended["status"], ended["reasonCode"]) == ("CANCELLED", "CANCELLED_BY_REQUEST")
    assert [c["execution"] for c in ended["cases"]] == ["COMPLETED", "NOT_RUN"]
    assert ended["counts"]["notRun"] == 1 and ended["current"] is None
    kept = ended["cases"][0]
    assert kept["outcome"] == _by_candidate(shared["runs"]["forward"])[a]["outcome"]
    assert ended["cases"][1]["outcome"] is None and ended["cases"][1]["stages"] is None
    assert _work(stack) == []  # the candidate that was stopped left nothing
    assert stack.cancel(eid, run_id).json() == ended  # a cancellation never changes an end
    # the export of a cancelled run holds the case that was never run
    rows = _rows(
        stack.client.get(
            f"/api/v1/experiments/{eid}/runs/{run_id}/export", params={"format": "csv"}
        ).text
    )
    assert [(r["execution"], r["planningNpv"] != "") for r in rows] == [
        ("COMPLETED", True),
        ("NOT_RUN", False),
    ]
    # -- no room: decided before a run is registered --------------------------- #
    runs_before = _stored(stack)
    stack.service.workspace.min_free_bytes = 1 << 60
    refused = stack.start(eid)
    assert refused.status_code == 507
    assert refused.json()["detail"]["code"] == "EXPERIMENT_STORAGE_INSUFFICIENT"
    assert _stored(stack) == runs_before and _work(stack) == []
    stack.service.workspace.min_free_bytes = 0
    # -- a work directory that cannot be used: a typed refusal, nothing registered -- #
    usable = stack.service.workspace.root
    occupied = tmp_path / "occupied"
    occupied.write_text("a file where the work directory would be")
    stack.service.workspace.root = occupied
    unusable = stack.start(eid)
    assert unusable.status_code == 500
    assert unusable.json()["detail"]["code"] == "EXPERIMENT_STORAGE_FAILED"
    assert _stored(stack) == runs_before
    stack.service.workspace.root = usable
    stack.close()
    # -- no room for the SECOND candidate only: it is an error, the first one stays
    holder: dict[str, Any] = {}

    def fill_up() -> None:
        holder["stack"].service.workspace.min_free_bytes = 1 << 60

    stack = ExperimentStack(
        mine.store, tmp_path / "experiments", checkpoint=at("case_published", 1, fill_up)
    )
    holder["stack"] = stack
    stack.service.start()
    short = stack.finished(eid)
    assert short["status"] == "PARTIAL"
    assert short["cases"][0]["execution"] == "COMPLETED"
    assert short["cases"][1]["error"]["code"] == "EXPERIMENT_STORAGE_INSUFFICIENT"
    assert short["cases"][1]["error"]["stage"] == "RESTORE"
    assert _work(stack) == []
    stack.close()
    assert state(mine) == shared["before"]


# --------------------------------------------------------------------------- #
# C04 — the mine is changed, then deleted
# --------------------------------------------------------------------------- #
def test_c04_the_kept_inputs_design_the_candidates_again_when_the_mine_is_changed_or_gone(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    a, b = _pair(_listing(stack, mine.sid))
    experiment = _define(stack, mine.sid, [a, b], a)
    eid = experiment["experimentId"]
    first = stack.finished(eid)
    assert first["status"] == "SUCCEEDED"
    outcomes = [c["outcome"] for c in first["cases"]]
    kept = stack.files()
    # -- the mine is CHANGED: other assumptions, and another selection --------- #
    config = mine.client.get(mine.url("/analysis/economics-config")).json()["config"]
    config["initialCapitalCost"] = float(config["initialCapitalCost"]) * 3.0
    assert mine.client.put(mine.url("/analysis/economics-config"), json=config).status_code == 200
    r = mine.client.post(mine.url("/design/layout-v2/activate"), json={"candidateId": b})
    assert r.status_code == 200, r.text
    changed = stack.experiment(eid).json()
    assert changed["source"]["relation"] == "CHANGED"
    assert [d["file"] for d in changed["source"]["differences"]] == ["economics.json"]
    assert changed["inputs"]["state"] == "OK" and changed["newRuns"]["allowed"] is True
    assert stack.run(eid, first["runId"]).json() == first  # what was stored is what was stored
    second = stack.finished(eid, {"retryOf": first["runId"]})
    assert second["status"] == "SUCCEEDED" and second["runId"] != first["runId"]
    assert [c["outcome"] for c in second["cases"]] == outcomes  # the KEPT assumptions
    assert [c["difference"] for c in second["cases"]] == [c["difference"] for c in first["cases"]]
    # -- the mine is DELETED ---------------------------------------------------- #
    mine.close()
    shutil.rmtree(tmp_path / "copy")
    stack = stack.restart()  # a new server process, and no mine
    with _counted(DesignWorkshop, "design") as designed:
        gone = stack.experiment(eid).json()
        assert stack.run(eid, first["runId"]).json() == first
        listed = stack.client.get("/api/v1/experiments").json()
    assert designed == []
    assert gone["source"]["relation"] == "DELETED" and gone["source"]["differences"] == []
    assert gone["inputs"]["state"] == "OK" and gone["newRuns"]["allowed"] is True
    assert [item["experimentId"] for item in listed["items"]] == [eid]
    third = stack.finished(eid, {"retryOf": second["runId"]})
    assert third["status"] == "SUCCEEDED" and third["parentRunId"] == second["runId"]
    assert [c["outcome"] for c in third["cases"]] == outcomes
    exported = stack.client.get(f"/api/v1/experiments/{eid}/runs/{third['runId']}/export")
    assert exported.status_code == 200
    assert [c["outcome"] for c in exported.json()["cases"]] == outcomes
    # nothing that was kept was rewritten, and no mine came back
    after = stack.files()
    assert {name: after[name] for name in kept} == kept
    assert not (tmp_path / "copy").exists() and _work(stack) == []
    # -- kept bytes that are not the bytes that were kept: the run stops -------- #
    arrays = next(f for f in gone["snapshot"]["files"] if f["kind"] == "ARRAYS")
    blob = stack.root / "blobs" / arrays["sha256"][:2] / arrays["sha256"]
    original = blob.read_bytes()
    blob.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))  # the same size
    with _counted(DesignWorkshop, "design") as designed:
        damaged = stack.finished(eid)
    assert (damaged["status"], damaged["reasonCode"]) == ("FAILED", "INPUTS_DAMAGED")
    assert designed == [] and damaged["counts"]["notRun"] == 2 and damaged["evaluations"] == 0
    blob.unlink()
    refused = stack.start(eid)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "EXPERIMENT_INPUTS_DAMAGED"
    assert stack.experiment(eid).json()["newRuns"]["code"] == "EXPERIMENT_INPUTS_DAMAGED"
    assert stack.run(eid, third["runId"]).json()["cases"][0]["outcome"] == outcomes[0]
    stack.close()


# --------------------------------------------------------------------------- #
# C05 — records that do not belong together are never designed
# --------------------------------------------------------------------------- #
def test_c05_two_mines_with_the_same_candidate_names_are_never_taken_for_each_other(
    shared: dict[str, Any], evaluation_mines: Mines, tmp_path: Path
) -> None:
    first, second = shared["mine"], evaluation_mines["cut_fill_v1"]
    root = tmp_path / "experiments"
    stack_a = ExperimentStack(first.store, root)
    here = {c["candidateId"] for c in _listing(stack_a, first.sid)["candidates"] if c["eligible"]}
    stack_b_listing = ExperimentStack(second.store, tmp_path / "other")
    there = {
        c["candidateId"]
        for c in _listing(stack_b_listing, second.sid)["candidates"]
        if c["eligible"]
    }
    stack_b_listing.close()
    names = sorted(here & there)[:2]
    assert len(names) == 2, "the two mines share no two candidate names"
    one = _define(stack_a, first.sid, names, names[0])
    stack_a.close()
    stack_b = ExperimentStack(second.store, root)  # the SAME experiment store
    stack_b.service.start()
    two = _define(stack_b, second.sid, names, names[0])
    # the same names, other mines: other inputs, so other cases
    assert [c["candidateId"] for c in one["definition"]["cases"]] == names
    assert [c["candidateId"] for c in two["definition"]["cases"]] == names
    assert not {c["caseId"] for c in one["definition"]["cases"]} & {
        c["caseId"] for c in two["definition"]["cases"]
    }
    assert one["definition"]["designInputsId"] != two["definition"]["designInputsId"]
    eid = one["experimentId"]
    record = root / "experiments" / eid / "experiment.json"
    sound = record.read_bytes()
    stack = stack_b

    def refused(change: Any, code: str, says: str) -> dict[str, Any]:
        record.write_bytes(sound)
        _rewrite(record, change)
        before = _stored(stack)
        with _counted(DesignWorkshop, "design") as designed:
            r = stack.start(eid)
            view = stack.experiment(eid)
        assert r.status_code == 409 and r.json()["detail"]["code"] == code, r.text
        assert says in r.json()["detail"]["message"], r.json()["detail"]["message"]
        assert designed == [] and _stored(stack) == before and _work(stack) == []
        assert view.status_code == 200
        shown: dict[str, Any] = view.json()
        assert shown["newRuns"]["allowed"] is False and shown["newRuns"]["code"] == code
        return shown

    # the capture of the OTHER mine put in its place: an identifier is no proof
    crossed = refused(
        lambda raw: raw.update(snapshotId=two["snapshot"]["snapshotId"]),
        "EXPERIMENT_RECORD_DAMAGED",
        "do not belong together",
    )
    assert crossed["integrity"]["state"] == "DAMAGED"
    assert crossed["source"]["relation"] == "UNKNOWN" and crossed["inputs"]["state"] == "UNKNOWN"
    # the candidate of a case changed under its unchanged identifier
    other = sorted(here - set(names))[0]
    refused(
        lambda raw: raw["definition"]["cases"][1].update(candidateId=other),
        "EXPERIMENT_RECORD_DAMAGED",
        "do not belong together",
    )

    # the baseline moved
    def move_baseline(raw: dict[str, Any]) -> None:
        raw["definition"]["cases"][0]["baseline"] = False
        raw["definition"]["cases"][1]["baseline"] = True

    refused(move_baseline, "EXPERIMENT_RECORD_DAMAGED", "do not belong together")

    # a procedure this build does not run — written consistently: READ, not run
    def other_procedure(raw: dict[str, Any]) -> None:
        raw["definition"]["procedure"] = "design-regeneration-v0"
        changed = ExperimentRecord.model_validate(raw)
        raw["definitionDigest"] = definition_digest(changed.definition)

    shown = refused(other_procedure, "EXPERIMENT_CONTRACT_UNSUPPORTED", "design-regeneration-v0")
    assert shown["integrity"]["state"] == "OK"  # it IS an experiment; this build does not run it
    refused(
        lambda raw: raw["contracts"].update(evaluationContract="evaluation-v0"),
        "EXPERIMENT_CONTRACT_UNSUPPORTED",
        "evaluation-v0",
    )
    record.write_bytes(sound)
    # -- a run whose own record changed is not read, and not retried ------------ #
    run = stack.finished(eid)
    assert run["status"] == "SUCCEEDED"
    run_file = root / "experiments" / eid / "runs" / run["runId"] / "run.json"
    kept = run_file.read_bytes()
    _rewrite(run_file, lambda raw: raw["definition"]["cases"][1].update(candidateId=other))
    with _counted(DesignWorkshop, "design") as designed:
        retry = stack.start(eid, {"retryOf": run["runId"]})
        looked = stack.run(eid, run["runId"])
    assert retry.status_code == looked.status_code == 409 and designed == []
    assert retry.json()["detail"]["code"] == "EXPERIMENT_RECORD_DAMAGED"
    run_file.write_bytes(kept)
    # -- PR #70 review 70-01 / 70-02: the run record names another mine, other
    # content, another capture — or a parent it cannot have. Not shown, not
    # exported, not retried; no candidate is designed
    export_url = f"/api/v1/experiments/{eid}/runs/{run['runId']}/export"
    # (a run this experiment does not have: the run of ANOTHER experiment as the
    # parent is the same refusal, and is made in ``test_experiment_run_records``)
    no_such_run = "9" * 16
    other_record = json.loads(
        (root / "experiments" / two["experimentId"] / "experiment.json").read_bytes()
    )

    def with_parent(parent: str, *, recomputed: bool) -> Any:
        def change(raw: dict[str, Any]) -> None:
            raw["parentRunId"] = parent
            if recomputed:
                raw["request"]["requestDigest"] = run_request_digest(raw["experimentId"], parent)

        return change

    edits: list[tuple[Any, str]] = [
        (lambda raw: raw.update(scenarioId=second.sid), f"the record says scenario '{second.sid}'"),
        (
            lambda raw: raw.update(contentId=other_record["contentId"]),
            "names other content than the design inputs its own definition was made on",
        ),
        (
            lambda raw: raw.update(
                scenarioId=second.sid,
                snapshotId=other_record["snapshotId"],
                snapshotDigest=other_record["snapshotDigest"],
            ),
            "its experiment, whose own capture is intact, is of capture",
        ),
        (with_parent(run["runId"], recomputed=False), "the request it was registered by"),
        (with_parent(no_such_run, recomputed=False), "the request it was registered by"),
        (with_parent(run["runId"], recomputed=True), "a run does not retry itself"),
        (with_parent(no_such_run, recomputed=True), f"experiment '{eid}' has no such run"),
    ]
    for change, says in edits:
        _rewrite(run_file, change)
        before = _stored(stack)
        with _counted(DesignWorkshop, "design") as designed:
            answers = [
                stack.run(eid, run["runId"]),
                stack.client.get(export_url, params={"format": "json"}),
                stack.client.get(export_url, params={"format": "csv"}),
                stack.start(eid, {"retryOf": run["runId"]}),
            ]
        for answer in answers:
            assert answer.status_code == 409, (says, answer.text)
            detail = answer.json()["detail"]
            assert detail["code"] == "EXPERIMENT_RECORD_DAMAGED", (says, detail)
            assert "is not the record the run was registered with" in detail["message"]
            assert says in detail["message"], (says, detail["message"])
        assert designed == [] and _stored(stack) == before and _work(stack) == []
        run_file.write_bytes(kept)
    assert stack.run(eid, run["runId"]).json() == run
    assert stack.client.get(export_url, params={"format": "csv"}).status_code == 200
    # -- the FINAL record alone is edited: a difference, the status, the counts --- #
    final_file = run_file.parent / "final.json"
    ended = final_file.read_bytes()

    def edit_the_end(raw: dict[str, Any]) -> None:
        raw["cases"][1]["difference"].update(planningNpv=123456789.0)
        raw["status"] = "PARTIAL"
        raw["counts"].update(available=1, executionErrors=1)

    _rewrite(final_file, edit_the_end)
    with _counted(DesignWorkshop, "design") as designed:
        looked = stack.run(eid, run["runId"])
        as_csv = stack.client.get(export_url, params={"format": "csv"})
        as_json = stack.client.get(export_url, params={"format": "json"})
        retry = stack.start(eid, {"retryOf": run["runId"]})
    for answer in (looked, as_csv, as_json, retry):
        assert answer.status_code == 409, answer.text
        assert answer.json()["detail"]["code"] == "EXPERIMENT_RECORD_DAMAGED"
    said = looked.json()["detail"]["message"]
    assert "does not say what the published cases of that run say" in said
    assert "of case 2" in said and "ended PARTIAL" in said and "counts other results" in said
    assert designed == [] and "123456789" not in looked.text + as_csv.text + as_json.text
    final_file.write_bytes(ended)
    assert stack.run(eid, run["runId"]).json() == run
    # -- a stored result that is not the result that was published: no number --- #
    case_dir = run_file.parent / "cases"
    target = sorted(case_dir.iterdir())[0]
    published = target.read_bytes()
    _rewrite(target, lambda raw: raw["outcome"].update(planningNpv=1.0))
    shown_run = stack.run(eid, run["runId"]).json()
    assert shown_run["cases"][0]["execution"] == "DAMAGED"
    assert shown_run["cases"][0]["outcome"] is None and shown_run["cases"][0]["stages"] is None
    assert shown_run["cases"][1]["difference"] is None  # no difference against a damaged baseline
    rows = _rows(
        stack.client.get(
            f"/api/v1/experiments/{eid}/runs/{run['runId']}/export", params={"format": "csv"}
        ).text
    )
    assert rows[0]["execution"] == "DAMAGED" and rows[0]["planningNpv"] == ""
    assert rows[0]["problem"] != "" and rows[1]["difference.planningNpv"] == ""
    # the row that kept its numbers says why it has no difference beside them
    assert rows[1]["planningNpv"] != "" and rows[1]["difference.reason"] == (
        "the stored result of the baseline is damaged; no difference is shown"
    )
    target.write_bytes(published)
    assert stack.run(eid, run["runId"]).json() == run
    stack.close()
    assert state(first) == shared["before"]


def test_c05_a_scenario_id_rewritten_into_a_path_designs_nothing_and_writes_nothing(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """The capture record and the experiment record rewritten CONSISTENTLY —
    the scenario id replaced by a path from a private root back to the mine,
    the digest recomputed (a plain SHA-256: no secret is needed). Every
    identifier and every digest then says "one experiment"; a design run
    would restore the kept files INTO THE MINE. It is no experiment, it is
    not run, and the workshop itself — asked past every record check — makes
    no directory of that name."""
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    a, b = _pair(_listing(stack, mine.sid))
    experiment = _define(stack, mine.sid, [a, b], a)
    eid, snapshot_id = experiment["experimentId"], experiment["snapshot"]["snapshotId"]
    # the mine moves on after the capture: kept bytes written into it would be seen
    config = mine.client.get(mine.url("/analysis/economics-config")).json()["config"]
    config["initialCapitalCost"] = float(config["initialCapitalCost"]) * 3.0
    assert mine.client.put(mine.url("/analysis/economics-config"), json=config).status_code == 200
    before = state(mine)
    work = stack.service.workspace.root
    inside = work / ("0" * 16) / "0001-00000000" / "scenarios"
    path = os.path.relpath(mine.root, inside)
    assert path.startswith("..") and (inside / path).resolve() == mine.root.resolve()
    _rewrite(
        stack.root / "snapshots" / f"{snapshot_id}.json", lambda raw: raw.update(scenarioId=path)
    )
    rewritten = stack.store.read_snapshot(snapshot_id)
    assert isinstance(rewritten, DesignCaptureRecord) and rewritten.scenario_id == path
    _rewrite(
        stack.root / "experiments" / eid / "experiment.json",
        lambda raw: raw.update(scenarioId=path, snapshotDigest=snapshot_digest(rewritten)),
    )
    shown = stack.experiment(eid).json()
    assert shown["integrity"]["state"] == "DAMAGED"
    assert "is not the name of a scenario" in "; ".join(shown["integrity"]["problems"])
    assert shown["newRuns"]["allowed"] is False
    assert shown["newRuns"]["code"] == "EXPERIMENT_RECORD_DAMAGED"
    stored = _stored(stack)
    with _counted(DesignWorkshop, "design") as designed:
        refused = stack.start(eid)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "EXPERIMENT_RECORD_DAMAGED"
    assert designed == [] and _stored(stack) == stored and _work(stack) == []
    assert state(mine) == before
    # asked directly, past the records: the kept inputs are no design inputs …
    definition = DesignDefinition.model_validate(experiment["definition"])
    workshop = DesignWorkshop(rewritten, definition, stack.store.read_blob, stack.service.workspace)
    with pytest.raises(ExperimentInputsDamagedError, match="not the name of a scenario"):
        workshop.verify_inputs()
    # … and a design makes no directory of that name: nothing is restored anywhere
    with pytest.raises(ExperimentInputsDamagedError, match="not the name of a scenario"):
        workshop.design(
            "0" * 16,
            definition.cases[0],
            budget=EvaluationBudget(limit=20_000),
            stop=lambda: False,
            stage=lambda _stage: None,
        )
    assert state(mine) == before and _work(stack) == []
    stack.close()
    mine.close()


# --------------------------------------------------------------------------- #
# C06 — the mine is used while its candidates are designed; every write watched
# --------------------------------------------------------------------------- #
def test_c06_the_mine_is_used_while_its_candidates_are_designed_and_stays_what_it_was(
    shared: dict[str, Any], tmp_path: Path
) -> None:
    mine, a, b = shared["mine"], shared["a"], shared["b"]
    area = tmp_path / "all-writes"
    gate = Gate("stage_PRODUCTION", 1)
    answers: dict[str, int] = {}
    live_before = mine.client.post(mine.url("/analysis/what-if"), json={}).json()
    with WrittenPaths() as written:
        stack = ExperimentStack(mine.store, area / "experiments", checkpoint=gate)
        experiment = _define(stack, mine.sid, [a, b], a, key="life-1")
        eid = experiment["experimentId"]
        started = stack.start(eid, None, "life-run")
        gate.wait()
        # the candidate is half designed in its private root; the mine answers as ever
        for name, call in (
            ("scene", lambda: mine.client.get(mine.url("/scene"))),
            ("analysis", lambda: mine.client.get(mine.url("/analysis"))),
            ("layout", lambda: mine.client.get(mine.url("/design/layout-v2"))),
            ("selected", lambda: mine.client.get(mine.url("/design/layout-v2/selected"))),
            ("levels", lambda: mine.client.get(mine.url("/design/levels"))),
            ("timeline", lambda: mine.client.get(mine.url("/design/timeline"))),
            ("what-if", lambda: mine.client.post(mine.url("/analysis/what-if"), json={})),
            ("comparison", lambda: mine.client.get(mine.url("/analysis/layout-comparison"))),
        ):
            answers[name] = call().status_code
        assert mine.client.post(mine.url("/analysis/what-if"), json={}).json() == live_before
        assert _mine_facts(mine) == shared["facts"]  # its selection is ITS selection
        private = [p for p in _work(stack) if p.endswith("layout_v2_selected.json")]
        assert len(private) == 1  # the candidate's selection lives in the private root only
        # the mine's own list of scenarios does not know the private mine
        assert [s["id"] for s in mine.client.get("/api/v1/scenarios").json()] == [mine.sid]
        gate.open()
        run = stack.wait(eid, started.json()["runId"])
        assert run["status"] == "SUCCEEDED"
        # a whole life beside it: a retry, a cancellation of what has ended, a restart
        again = stack.restart()
        assert again.run(eid, run["runId"]).json() == run
        retried = again.finished(eid, {"retryOf": run["runId"]})
        assert [c["outcome"] for c in retried["cases"]] == [c["outcome"] for c in run["cases"]]
        for fmt in ("json", "csv"):
            exported = again.client.get(
                f"/api/v1/experiments/{eid}/runs/{run['runId']}/export", params={"format": fmt}
            )
            assert exported.status_code == 200
        again.close()
    assert answers == dict.fromkeys(answers, 200), answers
    # every write of that life: below the experiment store or the work directory
    assert written.paths and written.outside(area) == []
    inside = {Path(p).relative_to(area).parts[0] for p in written.paths if p != str(area)}
    assert inside == {"experiments", "experiments-work"}
    assert state(mine) == shared["before"] == state(mine)
    assert _mine_facts(mine) == shared["facts"]
    # and what the candidates worked in is gone: the work directory is empty
    assert sorted(p.name for p in area.iterdir()) == ["experiments", "experiments-work"]
    assert not any((area / "experiments-work").iterdir())


def test_c06_a_write_of_a_design_aimed_at_the_mine_is_seen_by_the_watch(
    evaluation_mines: Mines, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control of the test above: the SAME watch and the same state
    comparison, with a workshop that — against its contract — also touches
    the mine it was captured from. Both notice."""
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    before = state(mine)
    area = tmp_path / "all-writes"
    real = DesignWorkshop._restore

    def leaking(self: Any, scenario_dir: Path) -> None:
        (mine.root / "a-design-was-here.txt").write_bytes(b"x")
        real(self, scenario_dir)

    monkeypatch.setattr(DesignWorkshop, "_restore", leaking)
    with WrittenPaths() as written:
        stack = ExperimentStack(mine.store, area / "experiments")
        a, b = _pair(_listing(stack, mine.sid))
        stack.finished(_define(stack, mine.sid, [a, b], a)["experimentId"])
        stack.close()
    assert written.outside(area) == [str(mine.root / "a-design-was-here.txt")]
    assert sorted(set(state(mine)) - set(before)) == ["a-design-was-here.txt"]
    mine.close()

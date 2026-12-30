"""Phase 24 (rules 237 · 238) — the PR #70 review, in the FAST tier and for
BOTH kinds of experiment.

70-01  what a run record says of its INPUTS — the capture, the scenario, the
       content — is what its experiment and the capture that names say (or,
       when the experiment's own record does not hold, what the capture the
       run names says). A record that says otherwise is not the record that
       was registered: the run is not shown, not exported (JSON or CSV) and
       not retried
70-02  the run a retry names is a run of the SAME experiment on the same kept
       inputs and definition — never the run itself, never a run that
       experiment does not have, never one of its own descendants

Which record changed decides what is refused. A run whose EXPERIMENT changed
since, or whose capture record is gone, is still the run it was (PR #69,
unchanged here): it is shown from its own records with that said. A run whose
OWN record changed is refused.

Two stores, both without a mine:

* ``WHAT_IF`` — the store PR #69's code wrote (``fixtures/phase24/pr69``),
  copied: the records of then, read by the code of today;
* ``LAYOUT_CANDIDATE`` — design runs stored through the real store and the
  real runner with the in-memory workshop of ``test_experiment_design``.

Every edit is one the store's own checks accept (valid JSON of the right
shape, the identifiers of its path). The same on real mines:
``test_experiment_records_api.py`` and ``test_experiment_design_api.py``.
"""

from __future__ import annotations

import csv
import io
import itertools
import json
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import minegen.experiments.runner as runner_module
from minegen.experiments.integrity import (
    definition_digest,
    experiment_problems,
    run_inputs_problems,
    run_parent_problems,
    run_problems,
    run_record_problems,
    run_request_digest,
    snapshot_digest,
)
from minegen.experiments.records import Capture, ExperimentRecord, RunRecord
from minegen.experiments.runner import RunExecution
from minegen.services.experiment_design import DesignWorkshop
from minegen.services.experiment_store import ExperimentStore
from minegen.services.scenario_service import ScenarioStore
from tests.experiment_support import ExperimentStack, experiment_record, run_record
from tests.test_evaluation_snapshot import _counted
from tests.test_experiment_design import Workshop, _capture, _defined, _design_experiment
from tests.test_experiment_store import _snapshot_record

FIXTURE = Path(__file__).parent / "fixtures" / "phase24" / "pr69"
VIEWS = json.loads((FIXTURE / "views.json").read_text(encoding="utf-8"))
DAMAGED = "EXPERIMENT_RECORD_DAMAGED"
NOT_AS_REGISTERED = "is not the record the run was registered with"
KINDS = ("WHAT_IF", "LAYOUT_CANDIDATE")


# --------------------------------------------------------------------------- #
# the two stores
# --------------------------------------------------------------------------- #
@dataclass
class Stored:
    kind: str
    stack: ExperimentStack
    #: an ended run that retries nothing, and the capture it was registered on
    eid: str
    rid: str
    snapshot_id: str
    #: a run of ANOTHER experiment of the same store, and that one's capture
    other_eid: str
    other_rid: str
    other_snapshot_id: str
    #: a NEW ended run that retries the run it is given, as the service
    #: registers one; its id
    retry: Callable[[str], str]

    @property
    def root(self) -> Path:
        return self.stack.root

    def run_file(self, rid: str | None = None, eid: str | None = None) -> Path:
        return (
            self.root / "experiments" / (eid or self.eid) / "runs" / (rid or self.rid) / "run.json"
        )

    def experiment_file(self) -> Path:
        return self.root / "experiments" / self.eid / "experiment.json"

    def capture_file(self, snapshot_id: str | None = None) -> Path:
        return self.root / "snapshots" / f"{snapshot_id or self.snapshot_id}.json"

    def export(self, fmt: str, rid: str | None = None) -> Any:
        url = f"/api/v1/experiments/{self.eid}/runs/{rid or self.rid}/export"
        return self.stack.client.get(url, params={"format": fmt})


def _what_if_store(root: Path) -> Stored:
    shutil.copytree(FIXTURE / "store", root / "experiments")
    stack = ExperimentStack(ScenarioStore(root / "scenarios"), root / "experiments")
    stack.service.start()
    eid, rid = VIEWS["order"]["succeeded"]
    other_eid, other_rid = VIEWS["order"]["partial"]

    def retry(parent: str) -> str:
        view = stack.finished(eid, {"retryOf": parent})
        assert view["status"] == "SUCCEEDED" and view["parentRunId"] == parent
        return str(view["runId"])

    return Stored(
        "WHAT_IF",
        stack,
        eid,
        rid,
        stack.store.read_experiment(eid).snapshot_id,
        other_eid,
        other_rid,
        stack.store.read_experiment(other_eid).snapshot_id,
        retry,
    )


_DESIGN_FILES = (
    ("SCENARIO", "scenario.json"),
    ("ARRAYS", "arrays.npz"),
    ("WORLD_RECORD", "derived/world.json"),
    ("CATALOGUE", "derived/layout_v2.json"),
    ("ECONOMICS", "economics.json"),
)


def _kept_design_capture(store: ExperimentStore, snapshot_id: str, captured_at: str) -> Capture:
    """A design capture whose five files ARE kept: the record lists bytes
    the store holds, so the kept inputs read OK."""
    files = []
    for n, (kind, name) in enumerate(_DESIGN_FILES, start=1):
        data = f"kept bytes of {name}".encode()
        sha256, _new = store.put_blob(data)
        files.append(
            {
                "name": name,
                "kind": kind,
                "present": True,
                "revision": f"{n:016x}",
                "mtimeNs": 1_700_000_000_000_000_000 + n,
                "size": len(data),
                "sha256": sha256,
            }
        )
    capture = _capture(
        snapshotId=snapshot_id,
        capturedAt=captured_at,
        files=files,
        totalBytes=sum(f["size"] for f in files),
    )
    store.publish_snapshot(capture)
    return capture


def _stored_design_run(
    store: ExperimentStore, experiment: ExperimentRecord, run_id: str, parent: str | None = None
) -> str:
    """A design run as the service registers and the runner ends one — every
    record written by the real store; the candidates designed in memory."""
    run = run_record(experiment, run_id, parent_run_id=parent)
    execution = RunExecution(run, store, owner="test")
    store.create_run(run, execution.progress())
    assert execution.execute(lambda: Workshop()).status == "SUCCEEDED"  # type: ignore[arg-type, return-value]
    return run_id


def _design_store(root: Path) -> Stored:
    store = ExperimentStore(root / "experiments")
    experiments = []
    for experiment_id, snapshot_id, at, baseline in (
        ("e" * 16, "5" * 16, "2026-01-01T00:00:00.000Z", "SPIRAL-A"),
        # the same two candidates with the other one the baseline: another
        # definition, on another capture of the same content
        ("f" * 16, "6" * 16, "2026-01-02T00:00:00.000Z", "SPIRAL-C"),
    ):
        capture = _kept_design_capture(store, snapshot_id, at)
        base = _design_experiment(_defined(["SPIRAL-A", "SPIRAL-C"], baseline))
        experiment = base.model_copy(
            update={
                "experiment_id": experiment_id,
                "snapshot_id": snapshot_id,
                "snapshot_digest": snapshot_digest(capture),
                "limits": base.limits.model_copy(update={"input_bytes": capture.total_bytes}),
            }
        )
        assert experiment_problems(experiment, capture) == []
        store.publish_experiment(experiment)
        experiments.append(experiment)
    one, two = experiments
    rid = _stored_design_run(store, one, "a1" * 8)
    other_rid = _stored_design_run(store, two, "b2" * 8)
    stack = ExperimentStack(ScenarioStore(root / "scenarios"), root / "experiments")
    stack.service.start()
    made = iter(f"{n:016x}" for n in range(0xC0, 0xFF))

    def retry(parent: str) -> str:
        return _stored_design_run(store, one, next(made), parent)

    return Stored(
        "LAYOUT_CANDIDATE",
        stack,
        one.experiment_id,
        rid,
        one.snapshot_id,
        two.experiment_id,
        other_rid,
        two.snapshot_id,
        retry,
    )


@pytest.fixture(params=KINDS)
def stored(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Stored]:
    built = (_what_if_store if request.param == "WHAT_IF" else _design_store)(tmp_path)
    yield built
    built.stack.close()


# --------------------------------------------------------------------------- #
# editing a record, and what a refusal is
# --------------------------------------------------------------------------- #
def _rewrite(path: Path, change: Callable[[dict[str, Any]], Any]) -> None:
    """Change ONE record as an editor would: valid JSON of the right shape
    afterwards, at the same place (the reviewer's serialization)."""
    document = json.loads(path.read_bytes())
    change(document)
    path.write_text(json.dumps(document, separators=(",", ":"), sort_keys=True), encoding="utf-8")


def _parent(run_id: str | None, *, recomputed: bool) -> Callable[[dict[str, Any]], None]:
    """Name another parent — and, ``recomputed``, make the request digest
    agree with it (a plain SHA-256: no secret is needed)."""

    def change(raw: dict[str, Any]) -> None:
        raw["parentRunId"] = run_id
        if recomputed:
            raw["request"]["requestDigest"] = run_request_digest(raw["experimentId"], run_id)

    return change


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text, newline="")))


@contextmanager
def _nothing_computed_or_written(stored: Stored) -> Iterator[None]:
    """While the block runs no case is evaluated, no candidate designed and
    no file of the store appears or changes."""
    before = stored.stack.files()
    with (
        _counted(runner_module, "evaluate_case") as evaluated,
        _counted(DesignWorkshop, "design") as designed,
    ):
        yield
        assert evaluated == [] and designed == [], "a refused run record was computed on"
    assert stored.stack.files() == before, "a refused run record made the store change"


def _refusals(answers: dict[str, Any], says: str) -> str:
    said = ""
    for how, answer in answers.items():
        assert answer.status_code == 409, (how, answer.status_code, answer.text[:300])
        detail = answer.json()["detail"]
        assert detail["code"] == DAMAGED, (how, detail)
        assert NOT_AS_REGISTERED in detail["message"] and says in detail["message"], (how, detail)
        assert any(says in problem for problem in detail["problems"]), (how, detail)
        said = detail["message"]
    return said


def _not_read(stored: Stored, says: str, rid: str | None = None) -> str:
    """The run is not shown and not exported — JSON or CSV — as one damaged
    record, with what is wrong; nothing is computed, nothing written."""
    rid = rid or stored.rid
    with _nothing_computed_or_written(stored):
        answers = {
            "looked at": stored.stack.run(stored.eid, rid),
            "json": stored.export("json", rid),
            "csv": stored.export("csv", rid),
        }
    return _refusals(answers, says)


def _refused(stored: Stored, says: str, rid: str | None = None) -> str:
    """The run is refused EVERYWHERE it is read from its record — looked at,
    exported as JSON and as CSV, retried — and its experiment, which still
    answers, does not list it as one of its runs. Returns what was said."""
    rid = rid or stored.rid
    said = _not_read(stored, says, rid)
    with _nothing_computed_or_written(stored):
        retry = stored.stack.start(stored.eid, {"retryOf": rid})
        listed = stored.stack.experiment(stored.eid)
    assert _refusals({"retried": retry}, says) == said
    assert listed.status_code == 200
    assert rid not in [run["runId"] for run in listed.json()["runs"]]
    return said


# --------------------------------------------------------------------------- #
# the stores as they are stored
# --------------------------------------------------------------------------- #
def test_70_what_is_stored_reads_as_it_did_and_every_run_is_as_registered(stored: Stored) -> None:
    store = stored.stack.store
    for experiment_id in store.list_experiment_ids():
        experiment = store.read_experiment(experiment_id)
        capture = store.read_snapshot(experiment.snapshot_id)
        assert experiment_problems(experiment, capture) == []
        for run_id in store.list_run_ids(experiment_id):
            run = store.read_run(experiment_id, run_id)
            assert run.definition.kind == stored.kind
            assert run_record_problems(run) == [] and run_problems(experiment, run) == []
            assert (
                run_inputs_problems(run, capture, experiment, experiment_capture_holds=True) == []
            )
            assert run_parent_problems(run, None) == []
            # the request digest every record holds is the one of its experiment and parent
            assert run.request.request_digest == run_request_digest(experiment_id, None)
    shown = stored.stack.run(stored.eid, stored.rid)
    assert shown.status_code == 200 and shown.json()["warnings"] == []
    if stored.kind == "WHAT_IF":
        # the same document, key for key, that PR #69's code answered
        assert shown.json() == VIEWS["runs"][stored.rid]
    document = stored.export("json")
    assert document.status_code == 200 and document.json()["observation"]["warnings"] == []
    run = store.read_run(stored.eid, stored.rid)
    assert document.json()["inputs"]["scenarioId"] == run.scenario_id
    assert document.json()["inputs"]["contentId"] == run.content_id
    rows = _rows(stored.export("csv").text)
    assert {row["scenarioId"] for row in rows} == {run.scenario_id}
    assert {row["contentId"] for row in rows} == {run.content_id}
    assert {row["parentRunId"] for row in rows} == {""} and {r["kind"] for r in rows} == {
        stored.kind
    }


# --------------------------------------------------------------------------- #
# 70-01 — the inputs a run record names
# --------------------------------------------------------------------------- #
def test_70_01_a_run_record_that_names_another_scenario_or_content_is_refused(
    stored: Stored,
) -> None:
    """The reviewer's two edits — ``scenarioId`` of ``run.json`` set to another
    mine, ``contentId`` to another content — and the ways of making them
    harder to see. Before the fix both exports answered 200 with the edited
    value in every row, under one warning."""
    sound = stored.run_file().read_bytes()
    before = stored.stack.run(stored.eid, stored.rid).json()
    registered = stored.stack.store.read_run(stored.eid, stored.rid)

    def edited(change: Callable[[dict[str, Any]], Any], says: str) -> str:
        stored.run_file().write_bytes(sound)
        _rewrite(stored.run_file(), change)
        return _refused(stored, says)

    said = edited(lambda raw: raw.update(scenarioId="e1-c1-cut-fill"), "inputs of the run: ")
    assert "the record says scenario 'e1-c1-cut-fill'" in said
    assert f"say '{registered.scenario_id}'" in said
    # (a design run names the inputs its own definition was made on: its record alone says no)
    other_content = (
        "names other content than its experiment"
        if stored.kind == "WHAT_IF"
        else "names other content than the design inputs its own definition was made on"
    )
    edited(lambda raw: raw.update(contentId="a" * 64), other_content)

    # ---- with the reference to the capture changed too, in part or as a whole:
    # the experiment and ITS capture are intact, and they are not what the run names
    another = "its experiment, whose own capture is intact, is of capture"
    edited(lambda raw: raw.update(scenarioId="e1-c1-cut-fill", snapshotDigest="0" * 64), another)
    edited(
        lambda raw: raw.update(contentId="a" * 64, snapshotDigest="0" * 64),
        another if stored.kind == "WHAT_IF" else other_content,
    )
    edited(lambda raw: raw.update(snapshotDigest="0" * 64), another)
    edited(lambda raw: raw.update(snapshotId=stored.other_snapshot_id), another)
    other = stored.stack.store.read_snapshot(stored.other_snapshot_id)

    def whole_other_capture(raw: dict[str, Any]) -> None:
        # every field a run holds of its inputs, consistently another capture's
        raw.update(
            snapshotId=other.snapshot_id,
            snapshotDigest=snapshot_digest(other),
            scenarioId=other.scenario_id,
            contentId=other.content_id,
        )

    edited(whole_other_capture, another)

    # ---- the edit, and the capture record taken away: the experiment still
    # says what that capture was — the two cannot both be right
    capture = stored.capture_file().read_bytes()
    stored.run_file().write_bytes(sound)
    _rewrite(stored.run_file(), lambda raw: raw.update(scenarioId="e1-c1-cut-fill"))
    stored.capture_file().unlink()
    _not_read(stored, "the record of that capture cannot settle it")
    stored.capture_file().write_bytes(capture)

    # ---- the edit, and an experiment record that cannot say (it names the
    # capture of another experiment, or cannot be read): the capture the run
    # was registered on still does
    experiment = stored.experiment_file().read_bytes()
    its_own = f"capture {stored.snapshot_id}, which it was registered on, is of scenario"
    _rewrite(stored.experiment_file(), lambda raw: raw.update(snapshotId=stored.other_snapshot_id))
    _not_read(stored, its_own)
    stored.experiment_file().write_text("{", encoding="utf-8")
    _not_read(stored, its_own)
    stored.experiment_file().write_bytes(experiment)

    # ---- the record back as it was: the run is what it was, byte for byte
    stored.run_file().write_bytes(sound)
    assert stored.stack.run(stored.eid, stored.rid).json() == before
    assert stored.export("json").status_code == stored.export("csv").status_code == 200
    # ---- the record back as it was: the run is what it was, byte for byte
    stored.run_file().write_bytes(sound)
    assert stored.stack.run(stored.eid, stored.rid).json() == before
    assert stored.export("json").status_code == stored.export("csv").status_code == 200


def test_70_01_a_run_stays_what_it_was_when_another_record_changed(stored: Stored) -> None:
    """PR #69, unchanged: the record of the experiment, or of the capture, is
    what changed — the run's own record is what was registered. It is shown
    and exported from its own records, with that said, and not computed
    again."""
    before = stored.stack.run(stored.eid, stored.rid).json()
    run = stored.stack.store.read_run(stored.eid, stored.rid)

    def still_its_own(told: str, *, inputs: bool) -> None:
        shown = stored.stack.run(stored.eid, stored.rid)
        assert shown.status_code == 200, shown.text
        assert {**shown.json(), "warnings": []} == before
        assert len(shown.json()["warnings"]) == 1 and told in shown.json()["warnings"][0]
        document = stored.export("json")
        assert document.status_code == 200
        assert (document.json()["inputs"] is not None) is inputs
        assert any(told in w for w in document.json()["observation"]["warnings"])
        rows = _rows(stored.export("csv").text)
        assert {row["scenarioId"] for row in rows} == {run.scenario_id}
        assert {row["contentId"] for row in rows} == {run.content_id}
        assert {row["snapshotId"] for row in rows} == {run.snapshot_id}
        # what is stored is shown; it is not computed again here
        with _nothing_computed_or_written(stored):
            retry = stored.stack.start(stored.eid, {"retryOf": stored.rid})
        assert retry.status_code == 409 and retry.json()["detail"]["code"] == DAMAGED

    # ---- the capture record is gone, or is another record under that id
    capture = stored.capture_file().read_bytes()
    stored.capture_file().unlink()
    still_its_own("the record of the kept inputs of this experiment cannot be read", inputs=False)
    stored.capture_file().write_bytes(capture)
    _rewrite(stored.capture_file(), lambda raw: raw.update(capturedAt="2027-01-01T00:00:00.000Z"))
    still_its_own("the records of this experiment do not belong together", inputs=False)
    stored.capture_file().write_bytes(capture)

    # ---- the experiment names the capture of another experiment
    experiment = stored.experiment_file().read_bytes()
    _rewrite(stored.experiment_file(), lambda raw: raw.update(snapshotId=stored.other_snapshot_id))
    still_its_own("the records of this experiment do not belong together", inputs=True)
    # ---- … or says another scenario than the capture it names
    stored.experiment_file().write_bytes(experiment)
    _rewrite(stored.experiment_file(), lambda raw: raw.update(scenarioId="e1-c1-cut-fill"))
    still_its_own("the records of this experiment do not belong together", inputs=True)
    stored.experiment_file().write_bytes(experiment)

    # ---- the record of the experiment cannot be read at all: the run answers for itself
    stored.experiment_file().write_text("{", encoding="utf-8")
    shown = stored.stack.run(stored.eid, stored.rid)
    assert shown.status_code == 200 and {**shown.json(), "warnings": []} == before
    assert "the record of the experiment this run belongs to cannot be read" in "".join(
        shown.json()["warnings"]
    )
    assert stored.export("csv").status_code == 200
    stored.experiment_file().write_bytes(experiment)
    assert stored.stack.run(stored.eid, stored.rid).json() == before


# --------------------------------------------------------------------------- #
# 70-02 — the run a retry names
# --------------------------------------------------------------------------- #
def test_70_02_a_run_that_retries_itself_or_a_run_its_experiment_does_not_have(
    stored: Stored,
) -> None:
    """The reviewer's two edits — ``parentRunId`` of ``run.json`` set to the
    run itself, and to a run of another experiment. Before the fix both
    exports answered 200 with that parent in every row, and a retry of the
    run was registered and SUCCEEDED."""
    sound = stored.run_file().read_bytes()
    before = stored.stack.run(stored.eid, stored.rid).json()

    def edited(parent: str | None, *, recomputed: bool, says: str) -> None:
        stored.run_file().write_bytes(sound)
        _rewrite(stored.run_file(), _parent(parent, recomputed=recomputed))
        _refused(stored, says)

    # ---- the parent alone: the request the run was registered by says otherwise
    another_request = "the request it was registered by was another"
    for parent in (stored.rid, stored.other_rid, "9" * 16):
        edited(parent, recomputed=False, says=another_request)
    # ---- the digest of the request made to agree: the records still do not
    edited(stored.rid, recomputed=True, says="a run does not retry itself")
    no_such_run = f"experiment '{stored.eid}' has no such run"
    edited(stored.other_rid, recomputed=True, says=no_such_run)
    edited("9" * 16, recomputed=True, says=no_such_run)
    edited("../" + stored.rid, recomputed=True, says=no_such_run)  # no identifier at all

    stored.run_file().write_bytes(sound)
    assert stored.stack.run(stored.eid, stored.rid).json() == before


def test_70_02_a_retry_and_the_run_it_names_are_runs_of_one_experiment(stored: Stored) -> None:
    child = stored.retry(stored.rid)
    shown = stored.stack.run(stored.eid, child)
    assert shown.status_code == 200 and shown.json()["parentRunId"] == stored.rid
    rows = _rows(stored.export("csv", child).text)
    assert {row["parentRunId"] for row in rows} == {stored.rid}
    sound_child = stored.run_file(child).read_bytes()
    sound_parent = stored.run_file().read_bytes()
    was = {rid: stored.stack.run(stored.eid, rid).json() for rid in (stored.rid, child)}

    # ---- a retry that says it retries nothing, or another run: its request says otherwise
    for parent in (None, child, stored.other_rid):
        stored.run_file(child).write_bytes(sound_child)
        _rewrite(stored.run_file(child), _parent(parent, recomputed=False))
        _refused(stored, "the request it was registered by was another", child)
    stored.run_file(child).write_bytes(sound_child)

    # ---- the run it names made a retry of ITS retry: no run is its own ancestor
    _rewrite(stored.run_file(), _parent(child, recomputed=True))
    for rid in (stored.rid, child):
        _refused(stored, "the runs it retries lead back to one another", rid)
    stored.run_file().write_bytes(sound_parent)

    # ---- the record of the run it names changed: every field of its inputs is
    # another capture's, consistently. While the experiment can say, THAT
    # record is the one refused; what the retry says is not contradicted — it
    # is shown from its own records, and told
    other = stored.stack.store.read_snapshot(stored.other_snapshot_id)

    def whole_other_capture(raw: dict[str, Any]) -> None:
        raw.update(
            snapshotId=other.snapshot_id,
            snapshotDigest=snapshot_digest(other),
            scenarioId=other.scenario_id,
            contentId=other.content_id,
        )

    _rewrite(stored.run_file(), whole_other_capture)
    answer = stored.stack.run(stored.eid, stored.rid)
    assert answer.status_code == 409 and answer.json()["detail"]["code"] == DAMAGED
    shown = stored.stack.run(stored.eid, child)
    assert shown.status_code == 200, shown.text
    assert {**shown.json(), "warnings": []} == {**was[child], "warnings": []}
    told = (
        f"the record of run {stored.rid}, which this run retries, is not the record that run "
        "was registered with"
    )
    assert any(told in warning for warning in shown.json()["warnings"])
    assert stored.export("csv", child).status_code == 200
    # … and when the experiment cannot say (its record cannot be read), a run
    # answers by the capture IT names. By that the parent is a run — of
    # another capture: the two are not runs on the same kept inputs, and the
    # retry is not the retry of that run
    experiment = stored.experiment_file().read_bytes()
    stored.experiment_file().write_text("{", encoding="utf-8")
    assert stored.stack.run(stored.eid, stored.rid).status_code == 200
    with _nothing_computed_or_written(stored):
        answer = stored.stack.run(stored.eid, child)
    assert answer.status_code == 409 and answer.json()["detail"]["code"] == DAMAGED
    assert "was registered on other kept inputs" in answer.json()["detail"]["message"]
    stored.experiment_file().write_bytes(experiment)
    stored.run_file().write_bytes(sound_parent)

    # ---- the record of the run it names cannot be read: that contradicts
    # nothing — the retry is shown from its own records, and it is said
    stored.run_file().write_text("{", encoding="utf-8")
    shown = stored.stack.run(stored.eid, child)
    assert shown.status_code == 200 and {**shown.json(), "warnings": []} == {
        **was[child],
        "warnings": [],
    }
    told = f"the record of run {stored.rid}, which this run retries, cannot be read"
    assert any(told in warning for warning in shown.json()["warnings"])
    assert stored.export("json", child).status_code == 200
    stored.run_file().write_bytes(sound_parent)

    for rid, view in was.items():
        assert stored.stack.run(stored.eid, rid).json() == view
    listed = [run["runId"] for run in stored.stack.experiment(stored.eid).json()["runs"]]
    assert sorted(listed) == sorted([stored.rid, child])


def test_70_02_a_chain_of_retries_is_read_once_per_request(stored: Stored) -> None:
    """Every run of a chain is held against the run it retries; a request
    for the experiment reads each run record once however long the chain."""
    chain = [stored.rid]
    for _ in range(4):
        chain.append(stored.retry(chain[-1]))
    with _counted(type(stored.stack.store), "read_run") as reads:
        view = stored.stack.experiment(stored.eid)
    assert view.status_code == 200
    assert sorted(run["runId"] for run in view.json()["runs"]) == sorted(chain)
    read = [args[2] for args, _kwargs in reads]  # (the store, experiment id, run id)
    assert sorted(read) == sorted(chain), "a run record was read more than once"
    # each is the retry of the one before it
    for parent, child in itertools.pairwise(chain):
        assert stored.stack.run(stored.eid, child).json()["parentRunId"] == parent


# --------------------------------------------------------------------------- #
# the reviewer's reproduction, as it was written
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "change", ["control", "definition", "scenarioId", "contentId", "selfParent", "foreignParent"]
)
def test_70_the_conditions_of_the_review_on_the_store_of_pr69(change: str, tmp_path: Path) -> None:
    """``MineGen_AI_PR70_Probes.py``: one edit of ``run.json`` of the
    SUCCEEDED run of the PR #69 store per condition. The control exports and
    is retried; every edit is refused three times — JSON, CSV and retry."""
    stored = _what_if_store(tmp_path)
    try:
        path = stored.run_file()
        data = json.loads(path.read_bytes())
        assert data["request"]["requestDigest"] == run_request_digest(
            stored.eid, data["parentRunId"]
        )
        if change == "scenarioId":
            data["scenarioId"] = "e1-c1-cut-fill"
        elif change == "contentId":
            data["contentId"] = "a" * 64
        elif change == "selfParent":
            data["parentRunId"] = stored.rid
        elif change == "foreignParent":
            data["parentRunId"] = stored.other_rid
        elif change == "definition":
            data["definition"]["cases"][0]["label"] = "changed"
        if change != "control":
            path.write_text(
                json.dumps(data, separators=(",", ":"), sort_keys=True), encoding="utf-8"
            )
        document, as_csv = stored.export("json"), stored.export("csv")
        retry = stored.stack.start(stored.eid, {"retryOf": stored.rid})
        answered = (document.status_code, as_csv.status_code, retry.status_code)
        if change == "control":
            assert answered == (200, 200, 202)
            ended = stored.stack.service.wait(stored.eid, retry.json()["runId"])
            assert ended.status == "SUCCEEDED"
            row = _rows(as_csv.text)[0]
            assert (row["scenarioId"], row["parentRunId"]) == (data["scenarioId"], "")
        else:
            assert answered == (409, 409, 409)
            for answer in (document, as_csv, retry):
                assert answer.json()["detail"]["code"] == DAMAGED
    finally:
        stored.stack.close()


# --------------------------------------------------------------------------- #
# the decisions themselves, from records alone
# --------------------------------------------------------------------------- #
def _records(kind: str) -> tuple[ExperimentRecord, Capture, RunRecord]:
    """An experiment, the record of ITS capture and a run of it, in memory."""
    if kind == "WHAT_IF":
        capture: Capture = _snapshot_record()
        experiment = experiment_record(
            {"cases": [{"factors": {}}, {"factors": {"miningCost": 1.1}}]}
        )
        experiment = experiment.model_copy(
            update={
                "snapshot_digest": snapshot_digest(capture),
                "content_id": capture.content_id,
                "scenario_id": capture.scenario_id,
                "units": experiment.units.model_copy(update={"currency": capture.currency_code}),
            }
        )
    else:
        capture = _capture()
        experiment = _design_experiment()
    assert experiment_problems(experiment, capture) == []
    return experiment, capture, run_record(experiment)


def _changed(run: RunRecord, *, recomputed: bool = True, **update: Any) -> RunRecord:
    """A run record with fields changed — and, unless told otherwise, the
    digest of its request made to agree with what it now says."""
    changed = run.model_copy(update=update)
    if recomputed:
        request = changed.request.model_copy(
            update={
                "request_digest": run_request_digest(changed.experiment_id, changed.parent_run_id)
            }
        )
        changed = changed.model_copy(update={"request": request})
    return changed


@pytest.mark.parametrize("kind", KINDS)
def test_70_02_a_run_record_is_held_against_the_request_it_was_registered_by(kind: str) -> None:
    experiment, _capture_record, run = _records(kind)
    assert run_record_problems(run) == []
    assert run.request.request_digest == run_request_digest(run.experiment_id, None)
    # the value PR #69's code wrote: SHA-256 of the canonical request
    of_then = FIXTURE / "store" / "experiments" / "107697d3fd8d885a" / "runs" / "8da24456c9134e58"
    assert (
        run_request_digest("107697d3fd8d885a", None)
        == json.loads((of_then / "run.json").read_bytes())["request"]["requestDigest"]
    )
    another = "the request it was registered by was another"
    for update in (
        {"parent_run_id": "b" * 16},
        {"parent_run_id": run.run_id},
        {"experiment_id": "b" * 16},
    ):
        problems = run_record_problems(_changed(run, recomputed=False, **update))
        assert any(another in p for p in problems), (update, problems)
    # the digest made to agree: a retry of another run is a record of its own …
    assert run_record_problems(_changed(run, parent_run_id="b" * 16)) == []
    # … a retry of itself is not
    assert run_record_problems(_changed(run, parent_run_id=run.run_id)) == [
        "parent of the run: a run does not retry itself"
    ]
    # the retry the service registers is sound, and says whom it retries
    retry = run_record(experiment, "b" * 16, parent_run_id=run.run_id)
    assert run_record_problems(retry) == [] and retry.parent_run_id == run.run_id


@pytest.mark.parametrize("kind", KINDS)
def test_70_01_what_a_run_says_of_its_inputs_is_what_its_capture_says(kind: str) -> None:
    experiment, capture, run = _records(kind)

    def problems(
        changed: RunRecord,
        named: Capture | None = capture,
        of: ExperimentRecord | None = experiment,
        holds: bool = True,
    ) -> str:
        return "; ".join(run_inputs_problems(changed, named, of, experiment_capture_holds=holds))

    assert problems(run) == ""
    other_kind = _records(KINDS[1 - KINDS.index(kind)])[1]

    # ---- the experiment and its capture are one: they say what the inputs of a run are
    its_experiment = "its experiment, whose own capture is intact, is of capture"
    said = problems(_changed(run, scenario_id="other"))
    assert "the record says scenario 'other'; its experiment" in said and its_experiment not in said
    assert "names other content than its experiment" in problems(_changed(run, content_id="0" * 64))
    assert its_experiment in problems(_changed(run, snapshot_digest="0" * 64))
    assert its_experiment in problems(_changed(run, snapshot_id="9" * 16), named=None)
    # … every field of the inputs made another capture's, consistently: still not its experiment's
    crossed = _changed(
        run,
        snapshot_id=other_kind.snapshot_id,
        snapshot_digest=snapshot_digest(other_kind),
        scenario_id=other_kind.scenario_id,
        content_id=other_kind.content_id,
    )
    assert its_experiment in problems(crossed, named=other_kind)

    # ---- the experiment cannot say (it cannot be read, or its own capture
    # reference does not hold): the capture the RUN was registered on decides
    cannot_say: tuple[tuple[ExperimentRecord | None, bool], ...] = (
        (None, False),
        (experiment.model_copy(update={"snapshot_id": "9" * 16}), False),
        (experiment.model_copy(update={"scenario_id": "other"}), False),
    )
    for of, holds in cannot_say:
        assert problems(run, of=of, holds=holds) == ""
        said = problems(_changed(run, scenario_id="other"), of=of, holds=holds)
        assert "which it was registered on, is of scenario" in said, (of, said)
        said = problems(_changed(run, content_id="0" * 64), of=of, holds=holds)
        assert "names other content than capture" in said, (of, said)
    # … the capture of another kind of experiment under the run's reference
    assert "is the capture of another kind of experiment" in problems(
        crossed, named=other_kind, of=None, holds=False
    )

    # ---- that capture is missing, or another record under its identifier
    unsettled = "the record of that capture cannot settle it"
    moved = _changed(run, snapshot_digest="0" * 64)
    same = experiment.model_copy(update={"snapshot_digest": "0" * 64})
    for named in (None, capture):
        # … the experiment names the same capture: the capture record is what changed
        assert problems(moved, named, same, holds=False) == ""
        assert unsettled in problems(_changed(moved, scenario_id="other"), named, same, holds=False)
        assert unsettled in problems(_changed(moved, content_id="0" * 64), named, same, holds=False)
        # … nothing readable says otherwise: nothing is charged to the run
        assert problems(moved, named, None, holds=False) == ""
        assert problems(moved, named, experiment, holds=False) == ""


def test_70_01_a_design_run_is_registered_on_the_inputs_its_definition_was_made_on() -> None:
    _experiment, capture, run = _records("LAYOUT_CANDIDATE")
    assert run_record_problems(run) == []
    # the content a design run names IS the design inputs of its own definition
    changed = _changed(run, content_id="0" * 64)
    assert run_record_problems(changed) == [
        "inputs of the run: it names other content than the design inputs its own definition "
        "was made on"
    ]
    # a definition made on other inputs, or on another catalogue, than the capture keeps
    other_inputs = _capture(contentId="2e" * 32)
    moved = _changed(run, snapshot_digest=snapshot_digest(other_inputs))
    said = "; ".join(run_inputs_problems(moved, other_inputs, None, experiment_capture_holds=False))
    assert "names other content than capture" in said and "other design inputs" in said
    catalogue = capture.catalogue.model_copy(update={"sha256": "cb" * 32})  # type: ignore[union-attr]
    other_catalogue = _capture(catalogue=catalogue.model_dump(by_alias=True))
    moved = _changed(run, snapshot_digest=snapshot_digest(other_catalogue))
    assert "another catalogue" in "; ".join(
        run_inputs_problems(moved, other_catalogue, None, experiment_capture_holds=False)
    )
    # a what-if run has no such tie: its content is its capture's alone
    _e, _c, what_if = _records("WHAT_IF")
    assert run_record_problems(_changed(what_if, content_id="0" * 64)) == []


@pytest.mark.parametrize("kind", KINDS)
def test_70_02_the_run_a_retry_names_is_a_run_it_can_be_the_retry_of(kind: str) -> None:
    experiment, _capture_record, parent = _records(kind)
    retry = run_record(experiment, "b" * 16, parent_run_id=parent.run_id)
    assert run_parent_problems(parent, None) == []  # it retries nothing
    assert run_parent_problems(retry, parent) == []
    assert run_parent_problems(retry, None) == [
        f"parent of the run: the record says it retries run '{parent.run_id}'; experiment "
        f"'{experiment.experiment_id}' has no such run"
    ]
    assert run_parent_problems(_changed(retry, parent_run_id=retry.run_id), retry) == [
        "parent of the run: a run does not retry itself"
    ]
    cases = {
        "another experiment": ({"experiment_id": "b" * 16}, "is a run of experiment"),
        "another scenario": ({"scenario_id": "other"}, "registered on other kept inputs"),
        "another capture": ({"snapshot_id": "9" * 16}, "registered on other kept inputs"),
        "another capture record": ({"snapshot_digest": "0" * 64}, "other kept inputs"),
        "other content": ({"content_id": "0" * 64}, "registered on other kept inputs"),
        "another definition": ({"definition_digest": "0" * 64}, "with another definition"),
    }
    for what, (update, said) in cases.items():
        problems = run_parent_problems(retry, parent.model_copy(update=update))
        assert len(problems) == 1 and said in problems[0], (what, problems)
    assert definition_digest(parent.definition) == retry.definition_digest

"""Phase 24C (rule 238) — the records PR #69 wrote are still the records.

``fixtures/phase24/pr69/`` is an experiment store written by the code of the
merged PR #69 (main ``580023c``, recorded in ``views.json``) on the small
Longhole test mine: three WHAT_IF experiments, one run each — SUCCEEDED,
CANCELLED after two of nine cases, PARTIAL (one case refused by the budget) —
with the kept inputs, and beside it what THAT code answered for them and a
manifest of every file. The mine itself is not part of the fixture: it is
gone, as far as this test is concerned.

C04  every record reads, and writes back, byte for byte — no field was added
     to a what-if record, so every digest is what it was;
     the code of today answers for them what the code of then answered;
     a run is retried (a NEW run, on the kept inputs alone) and exported, and
     not one byte of what was there is rewritten.

FAST tier: no mine is built — that is the point.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from minegen.experiments.definitions import ExperimentDefinition
from minegen.experiments.export import COLUMNS
from minegen.experiments.integrity import (
    definition_digest,
    experiment_problems,
    result_problem,
    run_problems,
    run_record_problems,
    snapshot_digest,
)
from minegen.experiments.records import (
    CaseResult,
    ExperimentRecord,
    RunFinal,
    RunRecord,
    SnapshotRecord,
)
from minegen.services.experiment_store import ExperimentStore, _document
from minegen.services.scenario_service import ScenarioStore
from tests.experiment_support import ExperimentStack

FIXTURE = Path(__file__).parent / "fixtures" / "phase24" / "pr69"
VIEWS: dict[str, Any] = json.loads((FIXTURE / "views.json").read_text())
MANIFEST: dict[str, dict[str, Any]] = json.loads((FIXTURE / "manifest.json").read_text())
BASE_SHA = "580023cc5891379121f674cb28877dde8ea4c8d5"


def _files(root: Path) -> dict[str, dict[str, Any]]:
    return {
        path.relative_to(root).as_posix(): {
            "size": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name != ".owner.lock"
    }


@pytest.fixture
def stack(tmp_path: Path) -> Any:
    """The fixture store, copied, under the application of TODAY — and a
    scenario store that holds no mine at all."""
    shutil.copytree(FIXTURE / "store", tmp_path / "experiments")
    built = ExperimentStack(ScenarioStore(tmp_path / "scenarios"), tmp_path / "experiments")
    built.service.start()
    yield built
    built.close()


def test_the_fixture_is_the_store_the_base_commit_wrote() -> None:
    assert VIEWS["baseSha"] == BASE_SHA
    assert _files(FIXTURE / "store") == MANIFEST and len(MANIFEST) == 32
    statuses = sorted(run["status"] for run in VIEWS["runs"].values())
    assert statuses == ["CANCELLED", "PARTIAL", "SUCCEEDED"]
    for run in VIEWS["runs"].values():
        assert run["contracts"] == {
            "storeFormat": "experiment-store-v1",
            "evaluationContract": "evaluation-v1",
            "engineSha": BASE_SHA,
        }


def test_c04_every_record_of_pr69_reads_and_writes_back_byte_for_byte() -> None:
    """A what-if record has exactly the fields it had: validating one and
    writing it again gives the bytes that are on disk. Nothing was added with
    a default, nothing renamed — so every digest is the digest it was."""
    root = FIXTURE / "store"
    store = ExperimentStore(root)
    seen = {"experiment": 0, "run": 0, "final": 0, "case": 0, "snapshot": 0}
    for experiment_id in store.list_experiment_ids():
        path = root / "experiments" / experiment_id
        experiment = store.read_experiment(experiment_id)
        assert isinstance(experiment, ExperimentRecord)
        assert type(experiment.definition) is ExperimentDefinition  # no design definition
        assert _document(experiment) == (path / "experiment.json").read_bytes()
        assert definition_digest(experiment.definition) == experiment.definition_digest
        snapshot = store.read_snapshot(experiment.snapshot_id)
        assert type(snapshot) is SnapshotRecord
        assert (
            _document(snapshot)
            == (root / "snapshots" / f"{experiment.snapshot_id}.json").read_bytes()
        )
        assert snapshot_digest(snapshot) == experiment.snapshot_digest
        assert experiment_problems(experiment, snapshot) == []
        seen["experiment"] += 1
        seen["snapshot"] += 1
        for run_id in store.list_run_ids(experiment_id):
            run = store.read_run(experiment_id, run_id)
            assert isinstance(run, RunRecord)
            assert _document(run) == (path / "runs" / run_id / "run.json").read_bytes()
            assert run_record_problems(run) == [] and run_problems(experiment, run) == []
            final = store.read_final(experiment_id, run_id)
            assert isinstance(final, RunFinal)
            assert _document(final) == (path / "runs" / run_id / "final.json").read_bytes()
            results, damaged = store.read_cases(experiment_id, run_id, final)
            assert damaged == {}
            for result, file in results.values():
                assert type(result) is CaseResult
                assert _document(result) == (path / "runs" / run_id / file.file).read_bytes()
                assert result_problem(run, result) is None
                seen["case"] += 1
            seen["run"] += 1
            seen["final"] += 1
    assert seen == {"experiment": 3, "run": 3, "final": 3, "case": 6, "snapshot": 3}


def _without_now(view: dict[str, Any]) -> dict[str, Any]:
    """An experiment as it is answered, without the one part that is about
    the mine NOW (it was there when the fixture was made, and is not here)."""
    return {key: value for key, value in view.items() if key != "source"}


def test_c04_the_code_of_today_answers_what_the_code_of_then_answered(stack: Any) -> None:
    before = stack.files()
    listing = stack.client.get("/api/v1/experiments")
    assert listing.status_code == 200 and listing.json() == VIEWS["list"]
    assert {item["kind"] for item in listing.json()["items"]} == {"WHAT_IF"}
    for experiment_id, then in VIEWS["experiments"].items():
        r = stack.experiment(experiment_id)
        assert r.status_code == 200, r.text
        now = r.json()
        assert _without_now(now) == _without_now(then)
        # the mine was there then; it is gone, and that is ALL that changed
        assert then["source"]["relation"] == "SAME"
        assert now["source"]["relation"] == "DELETED" and now["source"]["differences"] == []
        assert now["integrity"] == {"state": "OK", "problems": []}
        assert now["inputs"]["state"] == "OK" and now["newRuns"]["allowed"] is True
    for run_id, then in VIEWS["runs"].items():
        r = stack.run(then["experimentId"], run_id)
        assert r.status_code == 200, r.text
        # the same document, key for key: a what-if run gained no field
        assert r.json() == then
    assert stack.files() == before, "looking at the records wrote something"


def _rows(text: str) -> list[dict[str, str]]:
    rows = list(csv.reader(io.StringIO(text, newline="")))
    assert rows[0] == list(COLUMNS)
    return [dict(zip(rows[0], row, strict=True)) for row in rows[1:]]


def test_c04_a_run_of_pr69_is_retried_and_exported_and_nothing_old_is_rewritten(
    stack: Any, tmp_path: Path
) -> None:
    before = stack.files()
    order = VIEWS["order"]
    # -- export: each of the three ends, from what is stored ----------------- #
    expected = {"succeeded": 2, "cancelled": 9, "partial": 2}
    for name, (experiment_id, run_id) in order.items():
        then = VIEWS["runs"][run_id]
        url = f"/api/v1/experiments/{experiment_id}/runs/{run_id}/export"
        as_json = stack.client.get(url)  # the default is the whole document
        assert as_json.status_code == 200, as_json.text
        assert as_json.headers["content-type"] == "application/json"
        assert (
            f'filename="experiment-{experiment_id}-run-{run_id}.json"'
            in (as_json.headers["content-disposition"])
        )
        document = as_json.json()
        assert document["run"]["status"] == then["status"]
        assert document["contracts"]["engineSha"] == BASE_SHA
        assert [c["ordinal"] for c in document["cases"]] == list(range(1, expected[name] + 1))
        assert [c["outcome"] for c in document["cases"]] == [c["outcome"] for c in then["cases"]]
        assert [c["difference"] for c in document["cases"]] == [
            c["difference"] for c in then["cases"]
        ]
        assert document["units"]["currency"] == "USD" and document["inputs"] is not None
        assert document["inputs"]["scenarioId"] == VIEWS["scenarioId"]
        as_csv = stack.client.get(url, params={"format": "csv"})
        assert as_csv.status_code == 200 and as_csv.headers["content-type"].startswith("text/csv")
        rows = _rows(as_csv.content.decode("utf-8"))
        assert [r["execution"] for r in rows] == [c["execution"] for c in then["cases"]]
        for row, case in zip(rows, document["cases"], strict=True):
            stored = case["outcome"]
            assert row["planningNpv"] == ("" if stored is None else repr(stored["planningNpv"]))
            assert row["caseId"] == case["caseId"] and row["kind"] == "WHAT_IF"
            assert row["candidateId"] == "" and row["designProcedure"] == ""
    cancelled = _rows(
        stack.client.get(
            "/api/v1/experiments/{}/runs/{}/export".format(*order["cancelled"]),
            params={"format": "csv"},
        ).text
    )
    assert [r["execution"] for r in cancelled].count("NOT_RUN") == 7
    assert cancelled[0]["runStatus"] == "CANCELLED" and cancelled[4]["baseline"] == "true"
    partial = _rows(
        stack.client.get(
            "/api/v1/experiments/{}/runs/{}/export".format(*order["partial"]),
            params={"format": "csv"},
        ).text
    )
    assert (partial[1]["errorCode"], partial[1]["errorStage"]) == (
        "EVALUATION_BUDGET_EXCEEDED",
        "BUDGET",
    )
    assert stack.files() == before, "an export wrote something"

    # -- retry: a NEW run on the kept inputs alone (there is no mine here) --- #
    experiment_id, run_id = order["succeeded"]
    retried = stack.finished(experiment_id, {"retryOf": run_id})
    then = VIEWS["runs"][run_id]
    assert retried["runId"] != run_id and retried["parentRunId"] == run_id
    assert retried["status"] == "SUCCEEDED"
    assert [c["outcome"] for c in retried["cases"]] == [c["outcome"] for c in then["cases"]]
    assert [c["caseId"] for c in retried["cases"]] == [c["caseId"] for c in then["cases"]]
    assert retried["contracts"]["engineSha"] is None  # the commit of THIS run: not known here
    assert any(BASE_SHA in warning for warning in retried["warnings"])  # and it is said
    # the run that was cancelled is run in full, the one the budget cut is not cut now
    for name, cases in (("cancelled", 9), ("partial", 2)):
        experiment_id, run_id = order[name]
        again = stack.finished(experiment_id, {"retryOf": run_id})
        assert again["status"] == "SUCCEEDED" and again["counts"]["available"] == cases
        old = {c["caseId"]: c["outcome"] for c in VIEWS["runs"][run_id]["cases"] if c["outcome"]}
        new = {c["caseId"]: c["outcome"] for c in again["cases"]}
        assert all(new[case_id] == outcome for case_id, outcome in old.items())
    # the three old runs answer what they answered, and their files are the same files
    for run_id, then in VIEWS["runs"].items():
        assert stack.run(then["experimentId"], run_id).json() == then
    after = stack.files()
    assert {name: after[name] for name in before} == before, "an old record was rewritten"
    assert _files(tmp_path / "experiments").items() >= MANIFEST.items()
    new_files = sorted(set(after) - set(before))
    assert new_files and all("/runs/" in name for name in new_files)
    # and nothing was made anywhere else: no mine, no work directory
    assert not (tmp_path / "experiments-work").exists()
    assert not any((tmp_path / "scenarios").rglob("*.json"))

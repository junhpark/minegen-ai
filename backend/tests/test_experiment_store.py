"""Phase 24 (rule 237) — the experiment store: the one writer of the
experiment root, and of nothing else (FAST tier).

A05 (the running half): every path it writes is below its root, whatever an
identifier says and whatever link is planted inside; a record is published
whole or not at all, once; and what is read back is checked before it is
believed.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest

import minegen.services.experiment_store as store_module
from minegen.experiments.errors import (
    ExperimentInputsDamagedError,
    ExperimentNotFoundError,
    ExperimentRecordDamagedError,
    ExperimentRunNotFoundError,
    ExperimentStorageError,
)
from minegen.experiments.records import (
    CaseResult,
    RunFinal,
    RunProgress,
    SnapshotRecord,
)
from minegen.experiments.runner import build_final
from minegen.services.experiment_service import engine_revision
from minegen.services.experiment_store import ExperimentStore, KeyClaim, new_id
from tests.experiment_support import WrittenPaths, experiment_record, run_record
from tests.test_experiment_runner import ECONOMIC_GRID

EXPERIMENT = experiment_record(ECONOMIC_GRID)
RUN = run_record(EXPERIMENT)
EID, RID = EXPERIMENT.experiment_id, RUN.run_id
QUEUED = RunProgress(
    status="QUEUED",
    started_at=None,
    cancel_requested_at=None,
    completed=0,
    current_ordinal=None,
    updated_at="2026-01-01T00:00:01.000Z",
    owner="test",
)


def _result(number: int, **over: Any) -> CaseResult:
    case = EXPERIMENT.definition.cases[number - 1]
    return CaseResult.model_validate(
        {
            "experimentId": EID,
            "runId": RID,
            "caseId": case.case_id,
            "ordinal": case.ordinal,
            "label": case.label,
            "factors": case.factors,
            "baseline": case.baseline,
            "execution": "ERROR",
            "outcome": None,
            "error": {"code": "RuntimeError", "stage": "EVALUATION"},
            "startedAt": "2026-01-01T00:00:02.000Z",
            "finishedAt": "2026-01-01T00:00:03.000Z",
            "seconds": 1.0,
            **over,
        }
    )


def _snapshot_record(snapshot_id: str = "5" * 16) -> SnapshotRecord:
    return SnapshotRecord.model_validate(
        {
            "snapshotId": snapshot_id,
            "capturedAt": "2026-01-01T00:00:00.000Z",
            "scenarioId": "mine",
            "contentId": "c" * 64,
            "inputsDigest": "d" * 64,
            "totalBytes": 0,
            "provenance": {
                "scenarioId": "mine",
                "scenarioRevision": "r",
                "arraysRevision": None,
                "worldRecord": {"name": "world.json", "present": False, "revision": None},
                "files": [],
                "economicsFileRevision": None,
                "economicsRevision": None,
                "worldGenerated": False,
                "activeRampSource": None,
            },
            "sources": {
                "scenarioRevision": "r",
                "networkRevision": None,
                "productionRevision": None,
                "timelineRevision": None,
                "economicsRevision": None,
            },
            "scenario": {
                "name": None,
                "seed": None,
                "schemaVersion": None,
                "miningMethod": None,
                "fillCycleMode": None,
            },
            "currencyCode": None,
            "files": [],
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> ExperimentStore:
    return ExperimentStore(tmp_path / "experiments")


@pytest.fixture
def with_run(store: ExperimentStore) -> ExperimentStore:
    store.publish_experiment(EXPERIMENT)
    store.create_run(RUN, QUEUED)
    return store


def _tree(root: Path) -> dict[str, tuple[int, int, str]]:
    return {
        p.relative_to(root).as_posix(): (
            p.stat().st_size,
            p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# --------------------------------------------------------------------------- #
# the layout, and that every write is below the root
# --------------------------------------------------------------------------- #
def test_a05_every_write_of_a_whole_life_is_below_the_root(tmp_path: Path) -> None:
    outside = tmp_path / "scenarios" / "mine"
    outside.mkdir(parents=True)
    (outside / "scenario.json").write_text("{}", encoding="utf-8")
    before = _tree(tmp_path / "scenarios")
    store = ExperimentStore(tmp_path / "experiments")
    with WrittenPaths() as written:
        assert store.acquire_ownership()
        digest, wrote = store.put_blob(b"kept bytes")
        store.publish_snapshot(_snapshot_record())
        store.claim_key("scenario:mine", "key", KeyClaim("d" * 64, EID, "now"))
        store.publish_experiment(EXPERIMENT)
        store.create_run(RUN, QUEUED)
        store.write_progress(EID, RID, QUEUED.model_copy(update={"status": "RUNNING"}))
        files = {r.case_id: (r, store.publish_case(r)) for r in (_result(1), _result(2))}
        store.publish_final(
            build_final(
                EXPERIMENT,
                RUN,
                files,
                started_at=None,
                finished_at="t",
                cancel_requested_at="t",
                interruption=None,
                evaluations=2,
            )
        )
        store.release_ownership()
    assert wrote and written.paths, "nothing was recorded: the watch is not watching"
    assert written.outside(store.root) == []
    assert _tree(tmp_path / "scenarios") == before
    assert sorted(_tree(store.root)) == [
        ".owner.lock",
        f"blobs/{digest[:2]}/{digest}",
        f"experiments/{EID}/experiment.json",
        f"experiments/{EID}/runs/{RID}/cases/0001-{EXPERIMENT.definition.cases[0].case_id}.json",
        f"experiments/{EID}/runs/{RID}/cases/0002-{EXPERIMENT.definition.cases[1].case_id}.json",
        f"experiments/{EID}/runs/{RID}/final.json",
        f"experiments/{EID}/runs/{RID}/progress.json",
        f"experiments/{EID}/runs/{RID}/run.json",
        f"keys/{ExperimentStore.key_digest('scenario:mine', 'key')}.json",
        "snapshots/5555555555555555.json",
    ]
    # nothing is left of a temp file or directory
    assert [p.name for p in store.root.rglob("*") if p.name.startswith(".tmp-")] == []
    assert [p.name for p in store.root.rglob("*.tmp")] == []


@pytest.mark.parametrize(
    "identifier",
    [
        "../../scenarios/mine",
        "..",
        ".",
        "",
        "/etc/passwd",
        "a" * 15,
        "a" * 17,
        "A" * 16,
        "g" * 16,
        "aaaaaaaaaaaaaaa/",
        "aaaaaaaa\x00aaaaaaa",
        "%2e%2e%2fscenarios",
    ],
)
def test_a05_an_identifier_that_is_not_one_names_nothing(
    with_run: ExperimentStore, tmp_path: Path, identifier: str
) -> None:
    """A path is never composed from what a caller sends: an identifier is 16
    hex digits or it is no experiment, no run and no snapshot."""
    store = with_run
    before = _tree(tmp_path)
    with WrittenPaths() as written:
        for call in (
            lambda: store.read_experiment(identifier),
            lambda: store.has_experiment(identifier),
            lambda: store.list_run_ids(identifier),
            lambda: store.read_snapshot(identifier),
            lambda: store.publish_experiment(
                EXPERIMENT.model_copy(update={"experiment_id": identifier})
            ),
            lambda: store.publish_snapshot(
                _snapshot_record().model_copy(update={"snapshot_id": identifier})
            ),
            lambda: store.create_run(RUN.model_copy(update={"experiment_id": identifier}), QUEUED),
        ):
            with pytest.raises(ExperimentNotFoundError):
                call()
        for call in (
            lambda: store.read_run(EID, identifier),
            lambda: store.read_progress(EID, identifier),
            lambda: store.read_final(EID, identifier),
            lambda: store.write_progress(EID, identifier, QUEUED),
            lambda: store.create_run(RUN.model_copy(update={"run_id": identifier}), QUEUED),
            lambda: store.publish_case(_result(1, runId=identifier)),
        ):
            with pytest.raises(ExperimentRunNotFoundError):
                call()
    assert written.paths == [] and _tree(tmp_path) == before
    with pytest.raises(ExperimentInputsDamagedError):
        store.read_blob(identifier, 1, "timeline.json")
    # and below the identifier check, a path is made of plain names only
    if identifier in ("", ".", "..") or "/" in identifier or "\0" in identifier:
        with pytest.raises(ExperimentStorageError, match="not inside the store"):
            store._path("experiments", identifier)


def test_a05_a_case_result_goes_under_the_run_it_names_or_nowhere(
    with_run: ExperimentStore, tmp_path: Path
) -> None:
    store = with_run
    other_experiment = EXPERIMENT.model_copy(update={"experiment_id": "b" * 16})
    store.publish_experiment(other_experiment)
    before = _tree(tmp_path)
    for bad in (
        _result(1, experimentId="b" * 16),  # that experiment has no such run
        _result(1, runId="f" * 16),  # no such run
        _result(1, experimentId="0" * 16),  # no such experiment
        _result(1, caseId="../../../x"),
        _result(1, caseId="case_zzzzzzzzzzzzzzzz"),
        _result(1, ordinal=0),
        _result(1, ordinal=10000),
    ):
        with pytest.raises((ExperimentStorageError, ExperimentNotFoundError)):
            store.publish_case(bad)
    assert _tree(tmp_path) == before
    # a final record of a run that is not registered is refused too
    with pytest.raises(ExperimentStorageError, match="is not registered"):
        store.publish_final(_final(run_id="f" * 16))


def _final(**over: Any) -> RunFinal:
    final = build_final(
        EXPERIMENT,
        RUN,
        {},
        started_at=None,
        finished_at="t",
        cancel_requested_at="t",
        interruption=None,
        evaluations=0,
    )
    return final.model_copy(update=over)


# --------------------------------------------------------------------------- #
# A05 — links planted inside the root
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "planted",
    ["experiments", f"experiments/{EID}", f"experiments/{EID}/runs", "blobs", "snapshots", "keys"],
)
def test_a05_a_symbolic_link_inside_the_store_is_refused_not_followed(
    tmp_path: Path, planted: str
) -> None:
    """A directory of the store replaced by a link to somewhere else — a
    scenario, say — must not turn a publication into a write over there."""
    elsewhere = tmp_path / "scenarios" / "mine" / "derived"
    elsewhere.mkdir(parents=True)
    (elsewhere / "timeline.json").write_text('{"real": true}', encoding="utf-8")
    store = ExperimentStore(tmp_path / "experiments")
    if planted.startswith(f"experiments/{EID}"):
        store.publish_experiment(EXPERIMENT)
        if planted.endswith("runs"):
            (store.root / planted).rmdir()
        else:
            import shutil

            shutil.rmtree(store.root / planted)
    link = store.root / planted
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(elsewhere, target_is_directory=True)
    before = _tree(tmp_path / "scenarios")
    with WrittenPaths() as written:
        for call in (
            lambda: store.publish_experiment(EXPERIMENT),
            lambda: store.create_run(RUN, QUEUED),
            lambda: store.put_blob(b"bytes"),
            lambda: store.publish_snapshot(_snapshot_record()),
            lambda: store.claim_key("scope", "key", KeyClaim("d" * 64, EID, "now")),
            lambda: store.write_progress(EID, RID, QUEUED),
            lambda: store.publish_case(_result(1)),
            lambda: store.publish_final(_final()),
        ):
            with contextlib.suppress(
                ExperimentStorageError, ExperimentNotFoundError, ExperimentRunNotFoundError
            ):
                call()
    assert _tree(tmp_path / "scenarios") == before, "something was written through the link"
    assert written.outside(store.root) == []
    with pytest.raises(ExperimentStorageError, match="symbolic link"):
        store._path(*planted.split("/"), "x")


def test_a05_a_record_file_that_is_a_link_is_not_written_through(
    with_run: ExperimentStore, tmp_path: Path
) -> None:
    store = with_run
    target = tmp_path / "scenario.json"
    target.write_text('{"the": "mine"}', encoding="utf-8")
    progress = store.root / "experiments" / EID / "runs" / RID / "progress.json"
    progress.unlink()
    progress.symlink_to(target)
    final = progress.with_name("final.json")
    final.symlink_to(target)
    for call in (
        lambda: store.write_progress(EID, RID, QUEUED),
        lambda: store.publish_final(_final()),
    ):
        with pytest.raises(ExperimentStorageError):
            call()
    assert target.read_text(encoding="utf-8") == '{"the": "mine"}'


def test_a05_a_hard_link_to_a_file_outside_is_never_written_through(
    with_run: ExperimentStore, tmp_path: Path
) -> None:
    """A publication installs a NEW file (temp + atomic replace): the other
    name of the old inode keeps its bytes."""
    store = with_run
    mine = tmp_path / "economics.json"
    mine.write_bytes(b'{"the": "assumptions of the mine"}')
    stat = (mine.stat().st_size, mine.stat().st_mtime_ns, mine.read_bytes())
    # the progress record of the run is made the same file as the mine's
    progress = store.root / "experiments" / EID / "runs" / RID / "progress.json"
    progress.unlink()
    os.link(mine, progress)
    assert os.stat(progress).st_ino == os.stat(mine).st_ino
    store.write_progress(EID, RID, QUEUED.model_copy(update={"completed": 3}))
    assert (mine.stat().st_size, mine.stat().st_mtime_ns, mine.read_bytes()) == stat
    assert os.stat(progress).st_ino != os.stat(mine).st_ino
    assert store.read_progress(EID, RID) is not None
    # a kept file whose name is linked to the mine's file, with other bytes:
    # the right bytes are published as a new file, the mine's file stays
    data = b"the bytes that are kept"
    digest = hashlib.sha256(data).hexdigest()
    blob = store.root / "blobs" / digest[:2] / digest
    blob.parent.mkdir(parents=True)
    os.link(mine, blob)
    assert store.put_blob(data) == (digest, True)
    assert (mine.stat().st_size, mine.stat().st_mtime_ns, mine.read_bytes()) == stat
    assert store.read_blob(digest, len(data), "x") == data


def test_a05_a_record_that_is_a_link_is_not_read_through(
    with_run: ExperimentStore, tmp_path: Path
) -> None:
    """A symbolic link is not a record of the store — even when the file it
    points at WOULD validate. Bytes of another place are never served as a
    final record, a progress record or a case result."""
    store = with_run
    run_dir = store.root / "experiments" / EID / "runs" / RID
    outside = tmp_path / "outside"
    outside.mkdir()

    # a case result that is right in every field, but lives elsewhere
    result = _result(1)
    published = store.publish_case(result)
    real = run_dir / published.file
    elsewhere = outside / real.name
    elsewhere.write_bytes(real.read_bytes())
    real.unlink()
    real.symlink_to(elsewhere)
    results, damaged = store.read_cases(EID, RID, None)
    assert results == {} and damaged == {result.case_id: "the stored result is unreadable"}

    # a final record and a progress record that would validate, linked in
    final = _final()
    (outside / "final.json").write_bytes(store_module._document(final))
    (run_dir / "final.json").symlink_to(outside / "final.json")
    with pytest.raises(ExperimentRecordDamagedError, match="missing or unreadable"):
        store.read_final(EID, RID)
    progress = run_dir / "progress.json"
    (outside / "progress.json").write_bytes(progress.read_bytes())
    progress.unlink()
    progress.symlink_to(outside / "progress.json")
    with pytest.raises(ExperimentRecordDamagedError, match="missing or unreadable"):
        store.read_progress(EID, RID)
    # the one raw read says why, and reads a regular file as before
    with pytest.raises(OSError) as refused:
        store._bytes(progress)
    assert refused.value.errno == errno.ELOOP
    assert store._bytes(outside / "progress.json") == (outside / "progress.json").read_bytes()


# --------------------------------------------------------------------------- #
# once, whole, or not at all
# --------------------------------------------------------------------------- #
def test_a_result_and_a_final_record_are_published_once(with_run: ExperimentStore) -> None:
    store = with_run
    first = store.publish_case(_result(1))
    kept = _tree(store.root)
    with pytest.raises(ExperimentStorageError, match="already published"):
        store.publish_case(_result(1, seconds=99.0))
    assert _tree(store.root) == kept
    data = (store.root / "experiments" / EID / "runs" / RID / first.file).read_bytes()
    assert first.size == len(data) and first.sha256 == hashlib.sha256(data).hexdigest()
    final = _final()
    store.publish_final(final)
    with pytest.raises(ExperimentStorageError, match="already published"):
        store.publish_final(final.model_copy(update={"status": "SUCCEEDED"}))
    assert store.read_final(EID, RID) == final
    # a run that has ended takes no result
    with pytest.raises(ExperimentStorageError, match="has ended"):
        store.publish_case(_result(2))
    for again in (
        lambda: store.publish_experiment(EXPERIMENT),
        lambda: store.create_run(RUN, QUEUED),
    ):
        with pytest.raises(ExperimentStorageError, match="is not replaced"):
            again()
    store.publish_snapshot(_snapshot_record())
    with pytest.raises(ExperimentStorageError, match="already published"):
        store.publish_snapshot(_snapshot_record())


def test_b06_a_publication_that_fails_leaves_nothing_half_written(
    store: ExperimentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(_path: Path, _data: bytes) -> str:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(store_module, "publish_bytes", full)
    for call in (
        lambda: store.publish_experiment(EXPERIMENT),
        lambda: store.put_blob(b"bytes"),
        lambda: store.publish_snapshot(_snapshot_record()),
        lambda: store.claim_key("scope", "key", KeyClaim("d" * 64, EID, "now")),
    ):
        with pytest.raises(ExperimentStorageError) as refused:
            call()
        assert refused.value.http_status == 500
        assert "errno 28" in refused.value.message
        assert str(store.root) not in refused.value.message  # no path of this machine
    assert _tree(store.root) == {}
    assert [p for p in store.root.rglob("*") if p.name.startswith(".tmp-")] == []
    assert store.list_experiment_ids() == [] and not store.has_experiment(EID)
    monkeypatch.undo()

    # the rename that makes a directory appear fails: there is no directory
    real_rename = os.rename
    monkeypatch.setattr(os, "rename", lambda *_a: (_ for _ in ()).throw(OSError(errno.EIO, "io")))
    with pytest.raises(ExperimentStorageError):
        store.publish_experiment(EXPERIMENT)
    monkeypatch.setattr(os, "rename", real_rename)
    assert store.list_experiment_ids() == []
    assert [p.name for p in (store.root / "experiments").iterdir()] == []
    store.publish_experiment(EXPERIMENT)  # and the same publication works afterwards
    assert store.read_experiment(EID) == EXPERIMENT


def test_b05_a_temp_file_of_an_interrupted_publication_is_not_a_result(
    with_run: ExperimentStore,
) -> None:
    store = with_run
    store.publish_case(_result(1))
    cases = store.root / "experiments" / EID / "runs" / RID / "cases"
    second = EXPERIMENT.definition.cases[1].case_id
    # what a process that died inside a publication leaves: a hidden temp sibling
    (cases / f".0002-{second}.json.1a2b3c4d.tmp").write_bytes(b'{"half": ')
    (cases / "notes.txt").write_text("not a result", encoding="utf-8")
    (cases / f"0002-{second}.json.bak").write_bytes(b"{}")
    results, damaged = store.read_cases(EID, RID, None)
    assert sorted(results) == [EXPERIMENT.definition.cases[0].case_id] and damaged == {}


# --------------------------------------------------------------------------- #
# READ ≠ TRUST
# --------------------------------------------------------------------------- #
def test_a04_kept_bytes_are_handed_out_only_while_they_are_the_kept_bytes(
    store: ExperimentStore,
) -> None:
    data = b'{"tasks": [1, 2, 3]}'
    digest, wrote = store.put_blob(data)
    assert wrote and digest == hashlib.sha256(data).hexdigest()
    path = store.root / "blobs" / digest[:2] / digest
    stamp = path.stat().st_mtime_ns
    # the same bytes again: verified and shared — nothing is written
    with WrittenPaths() as written:
        assert store.put_blob(data) == (digest, False)
    assert written.paths == [] and path.stat().st_mtime_ns == stamp
    assert store.has_blob(digest, len(data)) and store.read_blob(digest, len(data), "x") == data
    assert not store.has_blob(digest, len(data) + 1)

    path.write_bytes(b'{"tasks": [1, 2, 4]}')  # another content of the same size
    assert store.has_blob(digest, len(data))  # a stat cannot tell …
    with pytest.raises(ExperimentInputsDamagedError, match="not the bytes that were kept"):
        store.read_blob(digest, len(data), "timeline.json")  # … the read does
    path.write_bytes(data[:-1])
    assert not store.has_blob(digest, len(data))
    with pytest.raises(ExperimentInputsDamagedError) as damaged:
        store.read_blob(digest, len(data), "timeline.json")
    assert damaged.value.http_status == 409 and damaged.value.details == {"file": "timeline.json"}
    path.unlink()
    with pytest.raises(ExperimentInputsDamagedError, match="missing or unreadable"):
        store.read_blob(digest, len(data), "timeline.json")
    # keeping the bytes again puts the right bytes back under their name
    assert store.put_blob(data) == (digest, True)
    assert store.read_blob(digest, len(data), "x") == data
    path.write_bytes(b"garbage of another size")
    assert store.put_blob(data) == (digest, True) and path.read_bytes() == data


def test_a_record_that_is_not_what_it_claims_is_damaged_not_served(
    with_run: ExperimentStore,
) -> None:
    store = with_run
    experiment = store.root / "experiments" / EID / "experiment.json"
    good = experiment.read_bytes()
    assert store.read_experiment(EID) == EXPERIMENT
    cases = {
        "not JSON": b'{"experimentId": ',
        "not an object": b"[1, 2, 3]",
        "a field missing": json.dumps(
            {k: v for k, v in json.loads(good).items() if k != "definition"}
        ).encode(),
        "another experiment": good.replace(EID.encode(), b"b" * 16),
        "a field nobody knows": good.replace(b'"scenarioId"', b'"stray":1,"scenarioId"'),
    }
    for what, data in cases.items():
        experiment.write_bytes(data)
        with pytest.raises(ExperimentRecordDamagedError) as damaged:
            store.read_experiment(EID)
        assert damaged.value.http_status == 409, what
        assert str(store.root) not in damaged.value.message, what
    experiment.unlink()
    with pytest.raises(ExperimentRecordDamagedError, match="missing or unreadable"):
        store.read_experiment(EID)
    # a format this build does not know is reported and left as it is
    newer = good.replace(b'"experiment-store-v1"', b'"experiment-store-v9"')
    experiment.write_bytes(newer)
    with pytest.raises(ExperimentRecordDamagedError) as unknown:
        store.read_experiment(EID)
    assert "experiment-store-v9" in unknown.value.message
    assert unknown.value.details == {"format": "experiment-store-v9"}
    assert experiment.read_bytes() == newer
    # no experiment at all is another answer
    with pytest.raises(ExperimentNotFoundError):
        store.read_experiment("0" * 16)
    with pytest.raises(ExperimentRunNotFoundError):
        store.read_run(EID, "0" * 16)
    experiment.write_bytes(good)
    run = experiment.parent / "runs" / RID / "run.json"
    run.write_bytes(run.read_bytes().replace(RID.encode(), b"0" * 16))
    with pytest.raises(ExperimentRecordDamagedError, match="names run"):
        store.read_run(EID, RID)


def test_a_stored_result_is_held_against_the_final_record(with_run: ExperimentStore) -> None:
    store = with_run
    files = {r.case_id: (r, store.publish_case(r)) for r in (_result(1), _result(2), _result(3))}
    final = build_final(
        EXPERIMENT,
        RUN,
        files,
        started_at=None,
        finished_at="t",
        cancel_requested_at="t",
        interruption=None,
        evaluations=3,
    )
    store.publish_final(final)
    results, damaged = store.read_cases(EID, RID, store.read_final(EID, RID))
    assert sorted(results) == sorted(files) and damaged == {}
    assert {k: v[1] for k, v in results.items()} == {k: v[1] for k, v in files.items()}
    ids = [c.case_id for c in EXPERIMENT.definition.cases]
    directory = store.root / "experiments" / EID / "runs" / RID
    first = directory / files[ids[0]][1].file
    # a number changed inside a result that still validates
    first.write_bytes(first.read_bytes().replace(b'"seconds":1.0', b'"seconds":2.0'))
    (directory / files[ids[1]][1].file).unlink()
    third = directory / files[ids[2]][1].file
    third.write_bytes(b"{}")
    results, damaged = store.read_cases(EID, RID, final)
    assert results == {}
    assert damaged[ids[0]].startswith("the stored result is not the result that was published")
    assert damaged[ids[1]] == "the stored result is missing"
    assert damaged[ids[2]].startswith("the stored result is not the result that was published")
    # a result that appears after the run ended is not part of the run
    (directory / "cases" / f"0004-{ids[3]}.json").write_bytes(first.read_bytes())
    results, damaged = store.read_cases(EID, RID, final)
    assert ids[3] not in results and ids[3] not in damaged
    # without a final record a result is believed when it validates and names
    # the case, the run and the experiment of its place
    other = store.root / "experiments" / EID / "runs"
    again = RUN.model_copy(update={"run_id": "c" * 16})
    store.create_run(again, QUEUED)
    wrong = other / ("c" * 16) / "cases" / f"0001-{ids[0]}.json"
    wrong.write_bytes(store_module._document(_result(1)))  # it names run aaaa…, not cccc…
    (wrong.parent / f"0002-{ids[1]}.json").write_bytes(b"not json")
    results, damaged = store.read_cases(EID, "c" * 16, None)
    assert results == {}
    assert damaged == {
        ids[0]: "the stored result names another case or run",
        ids[1]: "the stored result does not validate",
    }


# --------------------------------------------------------------------------- #
# request keys, and who owns the store
# --------------------------------------------------------------------------- #
def test_b02_a_request_key_is_claimed_once_per_scope(store: ExperimentStore) -> None:
    assert store.read_key("scenario:m", "k") is None
    claim = KeyClaim("d" * 64, EID, "2026-01-01T00:00:00.000Z")
    store.claim_key("scenario:m", "k", claim)
    assert store.read_key("scenario:m", "k") == claim
    with pytest.raises(ExperimentStorageError, match="already published"):
        store.claim_key("scenario:m", "k", KeyClaim("e" * 64, "b" * 16, "later"))
    assert store.read_key("scenario:m", "k") == claim
    # the same key in another scope is another key; the key itself is not stored
    assert store.read_key("scenario:n", "k") is None and store.read_key("scenario:m", "K") is None
    store.claim_key("scenario:n", "k", KeyClaim("e" * 64, "b" * 16, "later"))
    names = sorted(p.name for p in (store.root / "keys").iterdir())
    assert names == sorted(
        f"{ExperimentStore.key_digest(scope, 'k')}.json" for scope in ("scenario:m", "scenario:n")
    )
    assert all(b'"k"' not in p.read_bytes() for p in (store.root / "keys").iterdir())
    # a key that would walk out of the store is hashed like any other
    store.claim_key("scenario:m", "../../x", claim)
    assert sorted(p.parent.name for p in store.root.rglob("*.json")) == ["keys"] * 3
    (store.root / "keys" / names[0]).write_bytes(b"{")
    with pytest.raises(ExperimentRecordDamagedError, match="the key is not reused"):
        store.read_key(
            "scenario:m"
            if names[0].startswith(ExperimentStore.key_digest("scenario:m", "k"))
            else "scenario:n",
            "k",
        )


def test_b05_one_process_owns_the_store_until_it_ends_however_it_ends(tmp_path: Path) -> None:
    root = tmp_path / "experiments"
    first, second = ExperimentStore(root), ExperimentStore(root)
    assert not first.owned and first.acquire_ownership() and first.owned
    assert first.acquire_ownership()  # again: still the owner
    assert not second.acquire_ownership() and not second.owned
    first.release_ownership()
    assert not first.owned and second.acquire_ownership()
    second.release_ownership()

    # another PROCESS holds it — and is killed without a chance to let go
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            textwrap.dedent(
                f"""
                import sys, time
                from pathlib import Path
                from minegen.services.experiment_store import ExperimentStore
                store = ExperimentStore(Path({str(root)!r}))
                print("owner" if store.acquire_ownership() else "refused", flush=True)
                time.sleep(120)
                """
            ),
        ],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path(store_module.__file__).parents[2])},
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "owner"
        assert not first.acquire_ownership(), "two processes own the store"
        holder.send_signal(signal.SIGKILL)
        holder.wait(10)
        deadline = time.monotonic() + 5.0
        while not first.acquire_ownership():
            assert time.monotonic() < deadline, "the lock of a dead process was not released"
            time.sleep(0.02)
        assert first.owned
    finally:
        holder.kill()
        first.release_ownership()


def test_b05_a_lock_that_cannot_be_asked_for_is_an_error_not_somebody_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review finding 13: "another process owns the store" is ONE answer of
    the lock. A file system without advisory locks, or a platform without
    them, is an error — never that answer, and never ownership without a
    lock."""
    import fcntl

    store = ExperimentStore(tmp_path / "experiments")

    def unsupported(_fd: int, _operation: int) -> None:
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(fcntl, "flock", unsupported)
    with pytest.raises(ExperimentStorageError, match="could not be taken"):
        store.acquire_ownership()
    assert not store.owned
    monkeypatch.undo()
    monkeypatch.setitem(sys.modules, "fcntl", None)  # a platform without the module
    with pytest.raises(ExperimentStorageError, match="no advisory file lock"):
        store.acquire_ownership()
    assert not store.owned
    monkeypatch.undo()
    # the cause is gone: the SAME store object takes the store
    assert store.acquire_ownership() and store.owned
    # … and "held by another" is still the plain answer False
    assert ExperimentStore(tmp_path / "experiments").acquire_ownership() is False
    store.release_ownership()


def test_the_case_limit_is_bounded_by_the_name_of_a_case_file() -> None:
    """Review finding 12: a result is stored under its four-digit ordinal."""
    from pydantic import ValidationError

    from minegen.config import Settings

    assert Settings(experiments_max_cases=9999).experiments_max_cases == 9999
    for too_many in (10_000, 0):
        with pytest.raises(ValidationError):
            Settings(experiments_max_cases=too_many)


def test_the_commit_of_the_code_is_recorded_only_while_the_code_is_that_commit(
    tmp_path: Path,
) -> None:
    """``contracts.engineSha``: the deployment's word, or the commit of a
    checkout that is exactly that commit — never a commit the running code
    has moved away from, and never a guess."""
    assert engine_revision("deployed-sha") == "deployed-sha"
    assert engine_revision(package=tmp_path) is None  # not a checkout at all
    package = tmp_path / "repo" / "src" / "minegen"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "module.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "repo" / "notes.md").write_text("notes\n", encoding="utf-8")

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=tmp_path / "repo",
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    git("init", "-q")
    git("add", "-A")
    git("-c", "commit.gpgsign=false", "commit", "-q", "-m", "one")
    head = git("rev-parse", "HEAD")
    assert engine_revision(package=package) == head
    # a change OUTSIDE the package is not a change of the engine
    (tmp_path / "repo" / "notes.md").write_text("other notes\n", encoding="utf-8")
    assert engine_revision(package=package) == head
    # a modified, a new and a staged file under the package each are
    (package / "module.py").write_text("x = 2\n", encoding="utf-8")
    assert engine_revision(package=package) is None
    git("checkout", "-q", "--", "src/minegen/module.py")
    assert engine_revision(package=package) == head
    (package / "new_module.py").write_text("y = 1\n", encoding="utf-8")
    assert engine_revision(package=package) is None
    git("add", "src/minegen/new_module.py")
    assert engine_revision(package=package) is None
    assert engine_revision("deployed-sha", package=package) == "deployed-sha"

    # Review finding 7 — a package INSTALLED below another checkout (ignored
    # there, so that checkout's status is clean for it) is not that code …
    git("reset", "-q", "--hard")
    (package / "new_module.py").unlink(missing_ok=True)
    assert engine_revision(package=package) == head
    (tmp_path / "repo" / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    git("add", ".gitignore")
    git("-c", "commit.gpgsign=false", "commit", "-q", "-m", "ignore the environment")
    installed = tmp_path / "repo" / ".venv" / "site-packages" / "minegen"
    installed.mkdir(parents=True)
    (installed / "__init__.py").write_text("", encoding="utf-8")
    assert git("status", "--porcelain") == ""
    assert engine_revision(package=installed) is None
    # … and asking does not write: the index of the checkout is left as it is
    # even when a tracked file was touched (plain ``git status`` refreshes it)
    index = tmp_path / "repo" / ".git" / "index"
    os.utime(package / "module.py", ns=(1, 1))
    before = (index.read_bytes(), index.stat().st_mtime_ns)
    assert engine_revision(package=package) == git("rev-parse", "HEAD")
    assert (index.read_bytes(), index.stat().st_mtime_ns) == before
    assert not (tmp_path / "repo" / ".git" / "index.lock").exists()


def test_identifiers_are_sixteen_hex_digits_and_do_not_repeat() -> None:
    made = {new_id() for _ in range(2000)}
    assert len(made) == 2000
    assert all(len(i) == 16 and set(i) <= set("0123456789abcdef") for i in made)

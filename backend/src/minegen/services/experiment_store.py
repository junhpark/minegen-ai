"""The experiment store (Phase 24, rule 237): the ONE writer of the experiment
root, and nothing but that root.

    <data>/experiments/
        .owner.lock                       held by the server process that owns the store
        blobs/<aa>/<sha256>               kept input bytes, by content — shared, immutable
        snapshots/<snapshotId>.json       ONE capture: where each file came from, what is kept
                                          (of a what-if, or the design inputs of a design
                                          experiment — the record says which)
        keys/<sha256>.json                a request key and the request it was first used for
        experiments/<experimentId>/
            experiment.json               the definition on one snapshot
            runs/<runId>/
                run.json                  the run as registered
                progress.json             where it is, while it has not ended (replaced)
                cases/<nnnn>-<caseId>.json    one case result, published once
                final.json                how it ended — published LAST

It never touches a scenario: not ``data/scenarios``, not a demo, not a path a
record names. Every path is built here from identifiers that are checked
first (16 hex digits, a SHA-256), below the root, and no component of it may
be a symbolic link — an identifier cannot walk out of the root and a link
planted inside it is refused, not followed.

Publication is the shared primitive (``core/publication.py``: temp sibling,
fsync, atomic replace), so a reader sees a whole record or none; a directory
(an experiment, a run) appears by ONE rename with its first records inside.
A record is never rewritten in place — a replace installs a new file, so a
hard link to a file outside the root is not written through. Results and
final records are published once and refused a second time.

READ ≠ TRUST: a record that does not parse, does not validate or names
another identifier than its path is damaged (``ExperimentRecordDamagedError``);
kept input bytes are handed out only when they still hash to their name
(``ExperimentInputsDamagedError``). A damaged record is never repaired from a
mine.

The private roots design runs work in (Phase 24C) are NOT here: they live
in a directory of their own beside this root and are made and removed by
``services/experiment_design.py``. This store keeps records, and only those.

No record is deleted here. A crash can leave a ``.tmp-*`` directory or a blob
nothing refers to; neither is ever read (no listing matches them).
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from pydantic import ValidationError

from minegen.core.models import ApiModel
from minegen.core.publication import _fsync_directory, publish_bytes
from minegen.experiments.design import DESIGN_KIND
from minegen.experiments.errors import (
    ExperimentInputsDamagedError,
    ExperimentNotFoundError,
    ExperimentRecordDamagedError,
    ExperimentRunNotFoundError,
    ExperimentStorageError,
)
from minegen.experiments.ports import PublishedFile
from minegen.experiments.records import (
    STORE_FORMAT,
    AnyCaseResult,
    CandidateCaseResult,
    Capture,
    CaseResult,
    DesignCaptureRecord,
    ExperimentRecord,
    RunFinal,
    RunProgress,
    RunRecord,
    SnapshotRecord,
)

__all__ = ["ExperimentStore", "KeyClaim", "new_id"]

BLOBS, SNAPSHOTS, KEYS, EXPERIMENTS, RUNS, CASES = (
    "blobs",
    "snapshots",
    "keys",
    "experiments",
    "runs",
    "cases",
)
EXPERIMENT_FILE, RUN_FILE, PROGRESS_FILE, FINAL_FILE = (
    "experiment.json",
    "run.json",
    "progress.json",
    "final.json",
)
OWNER_LOCK = ".owner.lock"
_ID = re.compile(r"^[0-9a-f]{16}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_CASE_ID = re.compile(r"^case_[0-9a-f]{16}$")
_CASE_FILE = re.compile(r"^(\d{4})-(case_[0-9a-f]{16})\.json$")

Record = TypeVar("Record", bound=ApiModel)


def new_id() -> str:
    """An identifier of an experiment, a run or a snapshot: 16 hex digits."""
    return secrets.token_hex(8)


def _document(record: ApiModel) -> bytes:
    """A record as its bytes: sorted keys, compact, UTF-8 — the same record
    is the same bytes."""
    return json.dumps(
        record.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


@dataclass(frozen=True)
class KeyClaim:
    """A request key as it was first used: for which request, and for which
    resource."""

    request_digest: str
    resource_id: str
    created_at: str


class ExperimentStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._owner_fd: int | None = None

    # -- paths ----------------------------------------------------------------- #

    def _path(self, *parts: str) -> Path:
        """``root/parts…`` — every part ONE plain name, and nothing on the way
        a symbolic link. Anything else is refused before a byte is read or
        written."""
        current = self.root
        for part in parts:
            if not part or part in (".", "..") or "/" in part or "\\" in part or "\0" in part:
                raise ExperimentStorageError("a record path that is not inside the store")
            current = current / part
            if current.is_symlink():
                raise ExperimentStorageError(
                    f"'{'/'.join(parts)}' passes a symbolic link inside the experiment store"
                )
        return current

    @staticmethod
    def _id(value: str, what: str) -> str:
        if not _ID.match(value):
            # an identifier that is not one names nothing
            if what == "run":
                raise ExperimentRunNotFoundError(f"run {value!r} does not exist")
            raise ExperimentNotFoundError(f"{what} {value!r} does not exist")
        return value

    def _experiment_dir(self, experiment_id: str) -> Path:
        return self._path(EXPERIMENTS, self._id(experiment_id, "experiment"))

    def _run_dir(self, experiment_id: str, run_id: str) -> Path:
        return self._path(
            EXPERIMENTS, self._id(experiment_id, "experiment"), RUNS, self._id(run_id, "run")
        )

    def _blob(self, sha256: str) -> Path:
        if not _SHA.match(sha256):
            raise ExperimentInputsDamagedError("a kept file is recorded under no valid digest")
        return self._path(BLOBS, sha256[:2], sha256)

    # -- the two write primitives ---------------------------------------------- #

    def _mkdir(self, *parts: str) -> Path:
        path = self._path(*parts)
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            raise ExperimentStorageError(
                f"could not create a directory of the experiment store ({type(err).__name__})"
            ) from err
        return path

    def _publish(self, path: Path, data: bytes, what: str, *, once: bool) -> None:
        """ONE record, atomically. ``once``: refused when the record is there
        already — a result is never published over another."""
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ExperimentStorageError(f"{what}: its place in the store is not a regular file")
        if once and path.exists():
            raise ExperimentStorageError(f"{what} is already published; it is not replaced")
        try:
            publish_bytes(path, data)
        except OSError as err:
            raise ExperimentStorageError(
                f"could not publish {what} ({type(err).__name__}: errno {err.errno})"
            ) from err

    def _appear(
        self, final: Path, files: dict[str, bytes], subdirectories: tuple[str, ...]
    ) -> None:
        """A directory with its first records, by ONE rename: it is either
        completely there or not there."""
        parent = final.parent
        temp = parent / f".tmp-{final.name}-{secrets.token_hex(4)}"
        try:
            temp.mkdir()
            for name, data in files.items():
                publish_bytes(temp / name, data)
            for name in subdirectories:
                (temp / name).mkdir()
            _fsync_directory(temp)
            os.rename(temp, final)
            _fsync_directory(parent)
        except OSError as err:
            with contextlib.suppress(OSError):
                shutil.rmtree(temp, ignore_errors=True)
            raise ExperimentStorageError(
                f"could not publish a record directory ({type(err).__name__}: errno {err.errno})"
            ) from err

    # -- ownership -------------------------------------------------------------- #

    def acquire_ownership(self) -> bool:
        """Become the ONE server process that starts and changes runs in this
        store. An advisory lock on ``.owner.lock``, held until the process
        ends — however it ends — or :meth:`release_ownership`. ``False`` when
        another process holds it — and only then: a lock that cannot be asked
        for at all (no advisory locks on this platform or this file system, a
        lock file that cannot be opened) is an ``ExperimentStorageError``,
        never "somebody else has it" and never ownership without a lock."""
        if self._owner_fd is not None:
            return True
        try:
            import fcntl
        except ImportError as err:  # no advisory file locks here
            raise ExperimentStorageError(
                "this platform has no advisory file lock; the experiment store cannot be "
                "owned safely and is read-only here"
            ) from err
        self._mkdir()
        path = self._path(OWNER_LOCK)
        try:
            fd = self._open_owner_lock(path)
        except OSError as err:
            raise ExperimentStorageError(
                f"could not open the owner lock of the experiment store ({type(err).__name__})"
            ) from err
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            os.close(fd)
            if err.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                return False  # held by another process
            raise ExperimentStorageError(
                "the owner lock of the experiment store could not be taken "
                f"({type(err).__name__}: errno {err.errno})"
            ) from err
        self._owner_fd = fd
        return True

    @staticmethod
    def _open_owner_lock(path: Path) -> int:
        """The descriptor the owner lock is taken on. The file holds no byte
        and is never read or written: it exists so that there is something to
        lock. The ONE ``open`` of this module — everything that is kept is
        written by ``core/publication.py`` and read by :meth:`_bytes`."""
        return os.open(path, os.O_RDWR | os.O_CREAT, 0o644)

    def release_ownership(self) -> None:
        if self._owner_fd is not None:
            with contextlib.suppress(OSError):
                os.close(self._owner_fd)  # closing the descriptor drops the lock
            self._owner_fd = None

    @property
    def owned(self) -> bool:
        return self._owner_fd is not None

    def free_bytes(self) -> int:
        self._mkdir()
        return shutil.disk_usage(self.root).free

    # -- the one raw read ------------------------------------------------------- #

    @staticmethod
    def _bytes(path: Path) -> bytes:
        """The bytes of ONE regular file of the store. Every read of this
        module goes through here, so there is one place that decides what may
        be read: a symbolic link is not a record of the store, wherever it
        points, and is refused like a file that is not there."""
        if path.is_symlink():
            raise OSError(errno.ELOOP, "a symbolic link is not a record of the store")
        return path.read_bytes()

    # -- kept input bytes ------------------------------------------------------- #

    def has_blob(self, sha256: str, size: int) -> bool:
        """The bytes are there with the recorded size (a stat; no read)."""
        path = self._blob(sha256)
        try:
            return path.is_file() and path.stat().st_size == size
        except OSError:
            return False

    def put_blob(self, data: bytes) -> tuple[str, bool]:
        """Keep ``data`` under its SHA-256. Bytes that are kept already are
        VERIFIED and reused — the first publication stands; a file under that
        name that is not those bytes is replaced by them (the name says what
        the content is). Returns the digest and whether bytes were written."""
        digest = hashlib.sha256(data).hexdigest()
        path = self._blob(digest)
        if path.is_file():
            try:
                kept = self._bytes(path)
            except OSError:
                kept = None
            if kept is not None and hashlib.sha256(kept).hexdigest() == digest:
                return digest, False
        self._mkdir(BLOBS, digest[:2])
        self._publish(path, data, "a kept input file", once=False)
        return digest, True

    def read_blob(self, sha256: str, size: int, name: str) -> bytes:
        """The kept bytes of ``name`` — only when they are still the bytes
        that were kept."""
        path = self._blob(sha256)
        try:
            data = self._bytes(path)
        except OSError as err:
            raise ExperimentInputsDamagedError(
                f"the kept bytes of {name} are missing or unreadable", file=name
            ) from err
        if len(data) != size or hashlib.sha256(data).hexdigest() != sha256:
            raise ExperimentInputsDamagedError(
                f"the kept bytes of {name} are not the bytes that were kept "
                "(size or SHA-256 differs)",
                file=name,
            )
        return data

    # -- reading a record ------------------------------------------------------- #

    @classmethod
    def _raw(cls, path: Path, what: str) -> Any:
        """The JSON document of a record of THIS store format, not yet held
        against a schema."""
        try:
            data = cls._bytes(path)
        except OSError as err:
            raise ExperimentRecordDamagedError(f"{what} is missing or unreadable") from err
        try:
            raw: Any = json.loads(data)
        except ValueError as err:
            raise ExperimentRecordDamagedError(f"{what} is not valid JSON") from err
        if isinstance(raw, dict) and raw.get("formatVersion") not in (None, STORE_FORMAT):
            raise ExperimentRecordDamagedError(
                f"{what} is of format {raw.get('formatVersion')!r}; this build reads "
                f"{STORE_FORMAT!r} and rewrites nothing it does not know",
                format=str(raw.get("formatVersion")),
            )
        return raw

    @classmethod
    def _read(cls, path: Path, model: type[Record], what: str) -> Record:
        return cls._validated(cls._raw(path, what), model, what)

    @staticmethod
    def _validated(raw: Any, model: type[Record], what: str) -> Record:
        try:
            return model.model_validate(raw)
        except ValidationError as err:
            first = err.errors()[0]
            raise ExperimentRecordDamagedError(
                f"{what} does not validate: {first['msg']} at {list(first['loc'])}"
            ) from err

    # -- snapshots ---------------------------------------------------------------- #

    def publish_snapshot(self, record: Capture) -> None:
        name = f"{self._id(record.snapshot_id, 'snapshot')}.json"  # checked before anything is made
        self._mkdir(SNAPSHOTS)
        self._publish(
            self._path(SNAPSHOTS, name), _document(record), "a snapshot record", once=True
        )

    def read_snapshot(self, snapshot_id: str) -> Capture:
        """The record of ONE capture — of the kind the record itself says it
        is: the design inputs of a design experiment carry their ``kind``, a
        what-if capture (as PR #69 wrote it) carries none."""
        path = self._path(SNAPSHOTS, f"{self._id(snapshot_id, 'snapshot')}.json")
        what = f"the record of snapshot {snapshot_id}"
        raw = self._raw(path, what)
        record: Capture
        if isinstance(raw, dict) and raw.get("kind") == DESIGN_KIND:
            record = self._validated(raw, DesignCaptureRecord, what)
        else:
            record = self._validated(raw, SnapshotRecord, what)
        if record.snapshot_id != snapshot_id:
            raise ExperimentRecordDamagedError(
                f"the record of snapshot {snapshot_id} names snapshot {record.snapshot_id!r}"
            )
        return record

    # -- request keys --------------------------------------------------------------- #

    def _key_path(self, scope: str, key: str) -> Path:
        digest = hashlib.sha256(f"{scope}\n{key}".encode()).hexdigest()
        return self._path(KEYS, f"{digest}.json")

    @staticmethod
    def key_digest(scope: str, key: str) -> str:
        return hashlib.sha256(f"{scope}\n{key}".encode()).hexdigest()

    def read_key(self, scope: str, key: str) -> KeyClaim | None:
        path = self._key_path(scope, key)
        if not path.is_file():
            return None
        try:
            raw = json.loads(self._bytes(path))
            return KeyClaim(
                request_digest=str(raw["requestDigest"]),
                resource_id=str(raw["resourceId"]),
                created_at=str(raw["createdAt"]),
            )
        except (OSError, ValueError, KeyError, TypeError) as err:
            raise ExperimentRecordDamagedError(
                "the record of this request key cannot be read; the key is not reused"
            ) from err

    def claim_key(self, scope: str, key: str, claim: KeyClaim) -> None:
        """Record what ``key`` stands for — BEFORE the resource is made, so a
        request that is repeated finds the claim whatever happened in
        between."""
        self._mkdir(KEYS)
        data = json.dumps(
            {
                "formatVersion": STORE_FORMAT,
                "scope": scope,
                "requestDigest": claim.request_digest,
                "resourceId": claim.resource_id,
                "createdAt": claim.created_at,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        self._publish(self._key_path(scope, key), data, "a request key", once=True)

    # -- experiments ---------------------------------------------------------------- #

    def publish_experiment(self, record: ExperimentRecord) -> None:
        final = self._experiment_dir(record.experiment_id)  # checked before anything is made
        self._mkdir(EXPERIMENTS)
        if final.exists():
            raise ExperimentStorageError(
                f"experiment {record.experiment_id} exists; it is not replaced"
            )
        self._appear(final, {EXPERIMENT_FILE: _document(record)}, (RUNS,))

    def has_experiment(self, experiment_id: str) -> bool:
        return (self._experiment_dir(experiment_id) / EXPERIMENT_FILE).is_file()

    def read_experiment(self, experiment_id: str) -> ExperimentRecord:
        directory = self._experiment_dir(experiment_id)
        if not directory.is_dir():
            raise ExperimentNotFoundError(f"experiment {experiment_id!r} does not exist")
        record = self._read(
            self._path(EXPERIMENTS, experiment_id, EXPERIMENT_FILE),
            ExperimentRecord,
            f"the record of experiment {experiment_id}",
        )
        if record.experiment_id != experiment_id:
            raise ExperimentRecordDamagedError(
                f"the record of experiment {experiment_id} names experiment "
                f"{record.experiment_id!r}"
            )
        return record

    def list_experiment_ids(self) -> list[str]:
        root = self._path(EXPERIMENTS)
        if not root.is_dir():
            return []
        return sorted(p.name for p in root.iterdir() if _ID.match(p.name) and p.is_dir())

    # -- runs ------------------------------------------------------------------------ #

    def create_run(self, run: RunRecord, progress: RunProgress) -> None:
        """A registered run: its record and its first progress, there at once."""
        if not self.has_experiment(run.experiment_id):
            raise ExperimentNotFoundError(f"experiment {run.experiment_id!r} does not exist")
        final = self._run_dir(run.experiment_id, run.run_id)
        if final.exists():
            raise ExperimentStorageError(f"run {run.run_id} exists; it is not replaced")
        self._appear(
            final, {RUN_FILE: _document(run), PROGRESS_FILE: _document(progress)}, (CASES,)
        )

    def list_run_ids(self, experiment_id: str) -> list[str]:
        root = self._path(EXPERIMENTS, self._id(experiment_id, "experiment"), RUNS)
        if not root.is_dir():
            return []
        return sorted(p.name for p in root.iterdir() if _ID.match(p.name) and p.is_dir())

    def read_run(self, experiment_id: str, run_id: str) -> RunRecord:
        directory = self._run_dir(experiment_id, run_id)
        if not directory.is_dir():
            raise ExperimentRunNotFoundError(
                f"run {run_id!r} of experiment {experiment_id!r} does not exist"
            )
        record = self._read(directory / RUN_FILE, RunRecord, f"the record of run {run_id}")
        if record.run_id != run_id or record.experiment_id != experiment_id:
            raise ExperimentRecordDamagedError(
                f"the record of run {run_id} names run {record.run_id!r} of experiment "
                f"{record.experiment_id!r}"
            )
        return record

    def read_progress(self, experiment_id: str, run_id: str) -> RunProgress | None:
        path = self._run_dir(experiment_id, run_id) / PROGRESS_FILE
        if not path.is_file():
            return None
        return self._read(path, RunProgress, f"the progress of run {run_id}")

    def write_progress(self, experiment_id: str, run_id: str, progress: RunProgress) -> None:
        directory = self._run_dir(experiment_id, run_id)
        self._publish(
            directory / PROGRESS_FILE, _document(progress), "the progress of a run", once=False
        )

    def publish_case(self, result: AnyCaseResult) -> PublishedFile:
        """One case result of one run — under the run its record names, never
        under a path a caller composed."""
        if not _CASE_ID.match(result.case_id) or not (1 <= result.ordinal <= 9999):
            raise ExperimentStorageError("a case result with no valid case identity")
        directory = self._run_dir(result.experiment_id, result.run_id)
        if not (directory / RUN_FILE).is_file():
            raise ExperimentStorageError(
                f"run {result.run_id} of experiment {result.experiment_id} is not registered"
            )
        if (directory / FINAL_FILE).exists():
            raise ExperimentStorageError(f"run {result.run_id} has ended; it takes no result")
        name = f"{result.ordinal:04d}-{result.case_id}.json"
        data = _document(result)
        self._publish(
            self._path(EXPERIMENTS, result.experiment_id, RUNS, result.run_id, CASES, name),
            data,
            f"the result of case {result.ordinal}",
            once=True,
        )
        return PublishedFile(
            file=f"{CASES}/{name}", size=len(data), sha256=hashlib.sha256(data).hexdigest()
        )

    def read_cases(
        self, experiment_id: str, run_id: str, final: RunFinal | None
    ) -> tuple[dict[str, tuple[AnyCaseResult, PublishedFile]], dict[str, str]]:
        """The published case results of a run, and the ones that cannot be
        read as published (case id → what is wrong). With the final record,
        each result is held against the size and SHA-256 that record names;
        a temp file of an interrupted publication is not a result."""
        directory = self._path(EXPERIMENTS, experiment_id, RUNS, run_id, CASES)
        expected = (
            {} if final is None else {c.case_id: c for c in final.cases if c.file is not None}
        )
        results: dict[str, tuple[AnyCaseResult, PublishedFile]] = {}
        damaged: dict[str, str] = {}
        names = sorted(p.name for p in directory.iterdir()) if directory.is_dir() else []
        for name in names:
            match = _CASE_FILE.match(name)
            if match is None:
                continue
            case_id = match.group(2)
            if final is not None and case_id not in expected:
                continue  # published after the final record was decided: not part of the run
            try:
                data = self._bytes(directory / name)
            except OSError:
                damaged[case_id] = "the stored result is unreadable"
                continue
            file = PublishedFile(f"{CASES}/{name}", len(data), hashlib.sha256(data).hexdigest())
            recorded = expected.get(case_id)
            if recorded is not None and (
                recorded.file != file.file
                or recorded.size != file.size
                or recorded.sha256 != file.sha256
            ):
                damaged[case_id] = (
                    "the stored result is not the result that was published "
                    "(size or SHA-256 differs from the final record)"
                )
                continue
            try:
                document: Any = json.loads(data)
                # a result says of which kind it is: a candidate's carries its
                # ``kind``, a what-if result (as PR #69 wrote it) carries none.
                # It is read as it is WRITTEN (rule 239 (c)): a number is a JSON
                # number. Read leniently, ``"697172.98"`` was 697172.98 and
                # ``true`` was 1 — a value the record does not hold as a number,
                # shown, exported and compared as one. Such a result is not a
                # result that was published: the row is DAMAGED, like one whose
                # bytes are not the bytes the final record names
                result: AnyCaseResult
                if isinstance(document, dict) and document.get("kind") == DESIGN_KIND:
                    result = CandidateCaseResult.model_validate_json(data, strict=True)
                else:
                    result = CaseResult.model_validate_json(data, strict=True)
            except (ValueError, ValidationError):
                damaged[case_id] = "the stored result does not validate"
                continue
            if (
                result.case_id != case_id
                or result.run_id != run_id
                or result.experiment_id != experiment_id
                or result.ordinal != int(match.group(1))
            ):
                damaged[case_id] = "the stored result names another case or run"
                continue
            results[case_id] = (result, file)
        for case_id in expected:
            if case_id not in results and case_id not in damaged:
                damaged[case_id] = "the stored result is missing"
        return results, damaged

    def publish_final(self, final: RunFinal) -> None:
        directory = self._run_dir(final.experiment_id, final.run_id)
        if not (directory / RUN_FILE).is_file():
            raise ExperimentStorageError(f"run {final.run_id} is not registered")
        self._publish(
            directory / FINAL_FILE, _document(final), "the final record of a run", once=True
        )

    def read_final(self, experiment_id: str, run_id: str) -> RunFinal | None:
        path = self._run_dir(experiment_id, run_id) / FINAL_FILE
        if not path.is_file():
            return None
        record = self._read(path, RunFinal, f"the final record of run {run_id}")
        if record.run_id != run_id or record.experiment_id != experiment_id:
            raise ExperimentRecordDamagedError(
                f"the final record of run {run_id} names run {record.run_id!r}"
            )
        return record

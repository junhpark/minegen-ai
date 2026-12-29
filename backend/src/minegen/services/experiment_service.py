"""Experiments over kept inputs (Phase 24, rule 237): capture a mine ONCE,
keep what was captured, run cases on it, and answer for both another day.

Who does what:

* ``minegen.experiments`` decides what an experiment IS (the normalized
  definition), what a run does and in which order, and what is recorded;
* ``services/experiment_store.py`` is the one writer of the experiment root;
* THIS service connects them to a mine: it captures through
  ``AnalysisService.capture_evaluation_record`` (the read that cannot write),
  keeps the observation byte for byte, restores it through
  ``AnalysisService.restore_evaluation`` (the capture's own checks, on the
  kept bytes) and hands the snapshot to the run.

What the ORIGINAL mine sees of all this: one capture when an experiment is
created (stat + read under the store's own lock, as any analysis request) and
a stat of its files when an experiment is looked at. Nothing of it is ever
written, no job slot of it is taken, and a run holds none of its locks: a run
reads the experiment store and nothing else.

One process owns the store (``ExperimentStore.acquire_ownership``). The owner
ends, when it takes the store, every run a dead process left without a final
record — FAILED / PROCESS_INTERRUPTED with the cases that were published;
nothing is resumed and nothing is run twice. A process that is not the owner
reads, and refuses to create, start or cancel — and asks for the store again
at its next such request, so it takes over once the owner is gone. A store
that cannot be taken at all (a file-system error) is an error of THAT request
and is tried again by the next one; it never stops the application.

Runs execute one at a time on a worker thread of this process, in the order
they were registered. A run is registered on disk BEFORE it is accepted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from minegen.analysis.evaluation import EVALUATION_CONTRACT, EvaluationSnapshot
from minegen.core.artifacts import ARRAYS_FILE, SCENARIO_FILE
from minegen.experiments.definitions import ExperimentRequest, normalize, request_digest
from minegen.experiments.errors import (
    ExperimentError,
    ExperimentInputsDamagedError,
    ExperimentQueueFullError,
    ExperimentRequestKeyConflictError,
    ExperimentRunNotFinishedError,
    ExperimentRunNotFoundError,
    ExperimentScenarioUpgradeRequiredError,
    ExperimentStorageError,
    ExperimentStorageInsufficientError,
    ExperimentStoreUnavailableError,
)
from minegen.experiments.records import (
    STORE_FORMAT,
    Contracts,
    ExperimentPage,
    ExperimentRecord,
    ExperimentSummary,
    ExperimentView,
    FileRevision,
    InputFile,
    InputsState,
    Limits,
    RequestIdentity,
    RunFinal,
    RunProgress,
    RunRecord,
    RunRequest,
    RunSummary,
    RunView,
    ScenarioFacts,
    SnapshotRecord,
    SourceDifference,
    SourceRelation,
    SourceRevisions,
    Units,
    provenance_record,
)
from minegen.experiments.runner import (
    Checkpoint,
    Clock,
    RunExecution,
    build_final,
    timestamp,
    utc_now,
)
from minegen.experiments.views import run_summary, run_view
from minegen.services.analysis_service import (
    AnalysisService,
    CapturedEvaluation,
    EvaluationObservation,
)
from minegen.services.artifact_errors import ReadSnapshotChangedError
from minegen.services.artifact_reader import FileObservation
from minegen.services.experiment_store import ExperimentStore, KeyClaim, new_id
from minegen.services.scenario_service import ScenarioUpgradeRequiredError

__all__ = ["ECONOMICS_NAME", "ExperimentService", "engine_revision"]

#: the assumption document, as a kept file is named
ECONOMICS_NAME = "economics.json"
#: a published case result is about 1.5 KiB; a bound for the estimate
CASE_RESULT_BYTES = 4096
RUN_RECORD_BYTES = 16384


def engine_revision(configured: str | None = None, *, package: Path | None = None) -> str | None:
    """The commit of the running code, recorded beside every result:
    ``MINEGEN_ENGINE_SHA`` when the deployment says so; else the commit of
    the checkout the package runs from — only while the package IS that
    commit: its files are TRACKED by that checkout (a package merely
    installed somewhere below another repository is not that repository's
    code) and none of them is modified, staged or untracked; else ``None``
    (not known — a result never claims a commit it cannot name).

    Asking writes nothing: ``--no-optional-locks`` keeps ``git status`` from
    refreshing the index of the checkout. In a development checkout the commit
    is read when the experiment service is first built — a deployment that
    wants the commit of the process pins it with ``MINEGEN_ENGINE_SHA``."""
    if configured:
        return configured
    where = package or Path(__file__).resolve().parents[1]

    def git(*args: str) -> str | None:
        try:
            out = subprocess.run(
                ["git", "--no-optional-locks", *args],
                cwd=where,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return out.stdout.strip() if out.returncode == 0 else None

    sha = git("rev-parse", "HEAD")
    if sha is None or len(sha) != 40:
        return None
    if git("ls-files", "--error-unmatch", "--", "__init__.py") is None:
        return None  # the package is not a tracked part of that checkout
    return sha if git("status", "--porcelain", "--untracked-files=all", "--", ".") == "" else None


#: ``<createdAt>|<experimentId>`` as ``list`` hands it out
_CURSOR = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z\|[0-9a-f]{16}$")


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ExperimentService:
    def __init__(
        self,
        analysis: AnalysisService,
        store: ExperimentStore,
        *,
        max_cases: int = 100,
        max_pending_runs: int = 8,
        min_free_bytes: int = 64 * 1024 * 1024,
        engine_sha: str | None = None,
        clock: Clock | None = None,
        checkpoint: Checkpoint | None = None,
    ) -> None:
        self.analysis = analysis
        self.store = store
        self.max_cases = max_cases
        self.max_pending_runs = max_pending_runs
        self.min_free_bytes = min_free_bytes
        self._clock: Clock = clock or utc_now
        self._checkpoint: Checkpoint = checkpoint or (lambda _name, _ordinal: None)
        self._contracts = Contracts(
            store_format=STORE_FORMAT,
            evaluation_contract=EVALUATION_CONTRACT,
            engine_sha=engine_sha,
        )
        self._token = f"{os.getpid()}-{new_id()}"
        self._lock = threading.RLock()
        self._create_lock = threading.Lock()
        #: the runs this process holds: registered and not yet ended on disk
        self._executions: dict[str, RunExecution] = {}
        self._pool: ThreadPoolExecutor | None = None
        #: every run a dead process left has been looked at (a file-system
        #: error on the way leaves this False and the next start tries again)
        self._recovered = False
        self._closed = False

    # -- life cycle ------------------------------------------------------------- #

    def start(self) -> bool:
        """Take the store if it is free, and end what a dead process left.
        Returns whether this process owns the store. Idempotent. The
        application calls it at start-up; a request that CHANGES something
        (create, run, cancel) calls it too — a process that does not own the
        store asks again each time, so it takes over when the owner is gone.
        A request that only reads never does: looking at an experiment writes
        nothing. A store that cannot be taken raises (and is tried again by
        the next call); a service that was closed stays closed."""
        with self._lock:
            if self._closed:
                return False
            if not self.store.owned and self.store.acquire_ownership():
                self._pool = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="minegen-experiment"
                )
                self._recovered = False
            if self.store.owned and not self._recovered:
                self._recovered = self._recover()
            return self.store.owned

    def close(self) -> None:
        """Stop: a run that has not started ends now, the running one before
        its next case (FAILED / SERVER_STOPPED, with what it published); a
        final record that could not be published is offered once more; the
        store is released — after a create that is under way has finished its
        publications."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            executions = list(self._executions.values())
            pool, self._pool = self._pool, None
        for execution in executions:
            execution.request_stop()
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=False)
        self._settle()
        with self._create_lock:
            self.store.release_ownership()

    def _unavailable(self) -> ExperimentStoreUnavailableError:
        return ExperimentStoreUnavailableError(
            "this server process does not own the experiment store (another process "
            "does, or this one is stopping); experiments are readable, nothing is "
            "created, started or cancelled here"
        )

    def _owner(self) -> None:
        if not self.start():
            raise self._unavailable()

    def _recover(self) -> bool:
        """Every run on disk without a final record that THIS process does
        not hold was held by a process that is gone (this one owns the store
        now): end it as interrupted, with the cases that are published.
        Nothing is evaluated. Returns whether every such run was looked at —
        a damaged record is (it is reported when it is asked for), a
        file-system error is not (the next start tries again)."""
        complete = True
        try:
            experiment_ids = self.store.list_experiment_ids()
        except OSError:
            return False
        for experiment_id in experiment_ids:
            try:
                experiment = self.store.read_experiment(experiment_id)
                run_ids = self.store.list_run_ids(experiment_id)
            except ExperimentError:
                continue
            except OSError:
                complete = False
                continue
            for run_id in run_ids:
                if run_id in self._executions:
                    continue  # alive, here
                try:
                    if self.store.read_final(experiment_id, run_id) is not None:
                        continue
                    run = self.store.read_run(experiment_id, run_id)
                    try:
                        progress = self.store.read_progress(experiment_id, run_id)
                    except ExperimentError:
                        # only two optional time stamps are read from it: a
                        # progress record that cannot be read does not keep a
                        # dead run from being ended
                        progress = None
                    published, _damaged = self.store.read_cases(experiment_id, run_id, None)
                    self.store.publish_final(
                        build_final(
                            experiment,
                            run,
                            published,
                            started_at=None if progress is None else progress.started_at,
                            finished_at=timestamp(self._clock),
                            cancel_requested_at=(
                                None if progress is None else progress.cancel_requested_at
                            ),
                            interruption="PROCESS_INTERRUPTED",
                            evaluations=None,
                        )
                    )
                except ExperimentError as err:
                    if isinstance(err, ExperimentStorageError):
                        complete = False  # the final record could not be written
                    continue
                except OSError:
                    complete = False
        return complete

    def _settle(self) -> None:
        """Final records that could not be published: offered to the store
        once more — after a run, before this process changes anything else
        and when it stops; never because an experiment is looked at. A record
        that IS on disk is the final record and is adopted."""
        with self._lock:
            held = list(self._executions.values())
        for execution in held:
            _progress, final, _published, on_disk = execution.state()
            if final is None or on_disk:
                continue
            try:
                existing = self.store.read_final(execution.run.experiment_id, execution.run.run_id)
            except (ExperimentError, OSError):
                continue
            if execution.settle(existing):
                with self._lock:
                    self._executions.pop(execution.run.run_id, None)

    # -- create ------------------------------------------------------------------- #

    def create(
        self, scenario_id: str, request: ExperimentRequest, key: str | None = None
    ) -> tuple[ExperimentView, bool]:
        """Check the definition, capture the mine once, keep what was
        captured, record the experiment. Returns the experiment and whether
        THIS call created it (``False``: the request key named one that
        exists — it is returned as it is, and nothing is captured).

        In this order, so that a refusal leaves nothing behind: the definition
        (no mine involved); the capture (it never writes; a mine that moved, or
        is not at the expected revision, is refused here); the space the kept
        inputs need; the request key; the kept bytes; the snapshot record; and
        the experiment record LAST."""
        definition = normalize(request, max_cases=self.max_cases)
        scope = f"scenario:{scenario_id}"
        digest = request_digest(scope, request, definition)
        self._owner()
        self._settle()
        with self._create_lock:
            if self._closed:  # stopped since: nothing more is written here
                raise self._unavailable()
            claimed: str | None = None
            if key is not None:
                claim = self.store.read_key(scope, key)
                if claim is not None:
                    if claim.request_digest != digest:
                        raise ExperimentRequestKeyConflictError(
                            "this request key was used for another request on this scenario"
                        )
                    if self.store.has_experiment(claim.resource_id):
                        return self.get(claim.resource_id), False
                    claimed = claim.resource_id  # the first attempt did not get this far
            captured = self._capture(scenario_id, request)
            members = self._members(captured.observation)
            self._require_space(
                sum(
                    len(data)
                    for _kind, _name, _present, _revision, data in members
                    if data is not None
                    and not self.store.has_blob(hashlib.sha256(data).hexdigest(), len(data))
                )
                + RUN_RECORD_BYTES
                + CASE_RESULT_BYTES * len(definition.cases)
            )
            experiment_id = claimed or new_id()
            now = timestamp(self._clock)
            if key is not None and claimed is None:
                self.store.claim_key(scope, key, KeyClaim(digest, experiment_id, now))
            snapshot = self._keep(captured, members, now)
            self.store.publish_snapshot(snapshot)
            self._checkpoint("snapshot_published", None)
            record = ExperimentRecord(
                experiment_id=experiment_id,
                scenario_id=scenario_id,
                snapshot_id=snapshot.snapshot_id,
                content_id=snapshot.content_id,
                created_at=now,
                definition=definition,
                units=Units(currency=snapshot.currency_code),
                limits=Limits(
                    max_cases=self.max_cases,
                    case_count=len(definition.cases),
                    input_bytes=snapshot.total_bytes,
                    estimated_run_bytes=RUN_RECORD_BYTES
                    + CASE_RESULT_BYTES * len(definition.cases),
                ),
                contracts=self._contracts,
                request=RequestIdentity(
                    key_digest=None if key is None else self.store.key_digest(scope, key),
                    request_digest=digest,
                ),
            )
            self.store.publish_experiment(record)
        return self._view(record, snapshot), True

    def _capture(self, scenario_id: str, request: ExperimentRequest) -> CapturedEvaluation:
        try:
            captured = self.analysis.capture_evaluation_record(
                scenario_id, request.expected_scenario_revision
            )
        except ScenarioUpgradeRequiredError as err:
            # the capture never migrates; only this route says so on the wire
            raise ExperimentScenarioUpgradeRequiredError(
                str(err), foundVersion=err.found_version, currentVersion=err.current_version
            ) from err
        if request.expected_sources is not None:
            sources = captured.snapshot.sources
            for field in sorted(request.expected_sources.model_fields_set):
                expected = getattr(request.expected_sources, field)
                found = getattr(sources, field)
                if expected != found:
                    raise ReadSnapshotChangedError(
                        scenario_id,
                        f"{field.replace('_', ' ')} is {found!r}, not the expected {expected!r}",
                    )
        return captured

    @staticmethod
    def _members(
        obs: EvaluationObservation,
    ) -> list[tuple[str, str, bool, str | None, bytes | None]]:
        """Every observed file: (kind, name, present, revision, bytes)."""
        world = obs.world_record
        return [
            ("SCENARIO", SCENARIO_FILE, True, obs.scenario_revision, obs.scenario_data),
            ("WORLD_RECORD", world.name, world.present, world.revision, world.data),
            *(("DERIVED", f.name, f.present, f.revision, f.data) for f in obs.files),
            (
                "ECONOMICS",
                ECONOMICS_NAME,
                obs.economics_file_revision is not None,
                obs.economics_file_revision,
                obs.economics_data,
            ),
        ]

    def _require_space(self, needed: int) -> None:
        free = self.store.free_bytes()
        if free - needed < self.min_free_bytes:
            raise ExperimentStorageInsufficientError(
                f"the experiment store has {free} bytes free; this request keeps about "
                f"{needed} and {self.min_free_bytes} stay in reserve",
                freeBytes=free,
                neededBytes=needed,
                reserveBytes=self.min_free_bytes,
            )

    def _keep(
        self,
        captured: CapturedEvaluation,
        members: list[tuple[str, str, bool, str | None, bytes | None]],
        now: str,
    ) -> SnapshotRecord:
        """Keep the observed bytes (by content: bytes that are kept already
        are verified and shared) and build the record of this capture."""
        files: list[InputFile] = []
        for kind, name, present, revision, data in members:
            digest = None if data is None else self.store.put_blob(data)[0]
            files.append(
                InputFile.model_validate(
                    {
                        "name": name,
                        "kind": kind,
                        "present": present,
                        "revision": revision,
                        "size": None if data is None else len(data),
                        "sha256": digest,
                    }
                )
            )
        obs = captured.observation
        document: Any = json.loads(obs.scenario_data)
        mining = document.get("mining") or {}
        fill = (mining.get("methodParameters") or {}).get("fillCycle") or {}
        economics: Any = {} if obs.economics_data is None else json.loads(obs.economics_data)
        sources = captured.snapshot.sources
        return SnapshotRecord(
            snapshot_id=new_id(),
            captured_at=now,
            scenario_id=obs.scenario_id,
            content_id=captured.snapshot.content_id(),
            inputs_digest=_digest(
                [[f.name, f.present, f.size, f.sha256] for f in sorted(files, key=lambda f: f.name)]
            ),
            total_bytes=sum(f.size or 0 for f in files),
            provenance=provenance_record(captured.snapshot.provenance),
            sources=SourceRevisions(
                scenario_revision=sources.scenario_revision,
                network_revision=sources.network_revision,
                production_revision=sources.production_revision,
                timeline_revision=sources.timeline_revision,
                economics_revision=sources.economics_revision,
            ),
            scenario=ScenarioFacts(
                name=document.get("name"),
                seed=document.get("seed"),
                schema_version=document.get("schemaVersion"),
                mining_method=mining.get("method"),
                fill_cycle_mode=fill.get("mode"),
            ),
            currency_code=economics.get("currencyCode"),
            files=files,
        )

    # -- restore -------------------------------------------------------------------- #

    def restore(self, record: SnapshotRecord) -> EvaluationSnapshot:
        """The snapshot of a kept capture — from the kept bytes alone, each
        held against its SHA-256, through the capture's own checks; and it is
        the content and the provenance that were recorded, or it is refused.
        No mine is read. ``ExperimentInputsDamagedError`` says what is wrong."""
        kept: dict[str, bytes | None] = {}
        for f in record.files:
            if f.sha256 is None or f.size is None:
                kept[f.name] = None
            else:
                kept[f.name] = self.store.read_blob(f.sha256, f.size, f.name)
        by_kind: dict[str, list[InputFile]] = {}
        for f in record.files:
            by_kind.setdefault(f.kind, []).append(f)
        scenario = by_kind.get("SCENARIO", [])
        world = by_kind.get("WORLD_RECORD", [])
        economics = by_kind.get("ECONOMICS", [])
        if len(scenario) != 1 or len(world) != 1 or len(economics) != 1:
            raise ExperimentInputsDamagedError(
                "the record of the kept inputs does not hold exactly one scenario document, "
                "one world record and one assumption entry"
            )
        scenario_data = kept[scenario[0].name]
        if scenario_data is None:
            raise ExperimentInputsDamagedError("the kept inputs hold no scenario document")
        p = record.provenance
        observation = EvaluationObservation(
            scenario_id=record.scenario_id,
            scenario_revision=p.scenario_revision,
            scenario_data=scenario_data,
            arrays_revision=p.arrays_revision,
            world_record=FileObservation(
                world[0].name, world[0].present, world[0].revision, kept[world[0].name]
            ),
            files=tuple(
                FileObservation(f.name, f.present, f.revision, kept[f.name])
                for f in sorted(by_kind.get("DERIVED", []), key=lambda f: f.name)
            ),
            economics_data=kept[economics[0].name],
            economics_file_revision=p.economics_file_revision,
        )
        try:
            snapshot = self.analysis.restore_evaluation(observation)
        except Exception as err:
            raise ExperimentInputsDamagedError(
                "the kept inputs do not pass the checks of a capture any more "
                f"({getattr(err, 'code', type(err).__name__)})",
                cause=type(err).__name__,
            ) from err
        if snapshot.content_id() != record.content_id:
            raise ExperimentInputsDamagedError(
                "the kept inputs restore to another content than the one that was captured"
            )
        if provenance_record(snapshot.provenance) != record.provenance:
            raise ExperimentInputsDamagedError(
                "the kept inputs restore to another provenance than the one that was recorded"
            )
        return snapshot

    def _inputs_state(self, record: SnapshotRecord) -> InputsState:
        problems = [
            f"the kept bytes of {f.name} are missing or of another size"
            for f in record.files
            if f.sha256 is not None
            and f.size is not None
            and not self.store.has_blob(f.sha256, f.size)
        ]
        return InputsState(state="DAMAGED" if problems else "OK", problems=problems)

    # -- the mine, now ------------------------------------------------------------ #

    def _relation(self, record: SnapshotRecord) -> SourceRelation:
        p = record.provenance
        now = timestamp(self._clock)
        try:
            state = self.analysis.observe_evaluation_sources(
                record.scenario_id, [f.name for f in p.files]
            )
        except Exception as err:
            return SourceRelation(
                relation="UNKNOWN",
                differences=[],
                reason=f"the scenario could not be observed ({type(err).__name__})",
                observed_at=now,
            )
        if state is None:
            return SourceRelation(
                relation="DELETED",
                differences=[],
                reason=f"scenario '{record.scenario_id}' does not exist any more",
                observed_at=now,
            )
        current = {f.name: (f.present, f.revision) for f in state.files}
        pairs: list[tuple[str, tuple[bool, str | None], tuple[bool, str | None]]] = [
            (SCENARIO_FILE, (True, p.scenario_revision), (True, state.scenario_revision)),
            (
                ARRAYS_FILE,
                (p.arrays_revision is not None, p.arrays_revision),
                (state.arrays_revision is not None, state.arrays_revision),
            ),
            (
                p.world_record.name,
                (p.world_record.present, p.world_record.revision),
                (state.world_record.present, state.world_record.revision),
            ),
            *(
                (f.name, (f.present, f.revision), current.get(f.name, (False, None)))
                for f in p.files
            ),
            (
                ECONOMICS_NAME,
                (p.economics_file_revision is not None, p.economics_file_revision),
                (state.economics_file_revision is not None, state.economics_file_revision),
            ),
        ]
        differences = [
            SourceDifference(
                file=name,
                recorded=FileRevision(name=name, present=was[0], revision=was[1]),
                current=FileRevision(name=name, present=is_[0], revision=is_[1]),
            )
            for name, was, is_ in pairs
            if was != is_
        ]
        return SourceRelation(
            relation="CHANGED" if differences else "SAME",
            differences=differences,
            reason=None,
            observed_at=now,
        )

    # -- read ------------------------------------------------------------------------ #

    def _run_state(
        self, experiment: ExperimentRecord, run: RunRecord
    ) -> tuple[RunProgress | None, RunFinal | None, dict[str, Any], dict[str, str], list[str]]:
        """Where a run is: from the process that holds it while it runs, from
        the store once it has ended (or is held by nobody here)."""
        warnings: list[str] = []
        with self._lock:
            execution = self._executions.get(run.run_id)
        if execution is not None:
            held_progress, held_final, held_results, on_disk = execution.state()
            if held_final is None:
                return held_progress, None, held_results, {}, warnings
            if not on_disk:
                warnings.append(
                    "the final record of this run could not be published: the run is "
                    "FAILED / STORAGE_FAILED here with its published cases, the record is "
                    "offered to the store again before the next change, and if the server "
                    "ends first the run is ended as interrupted when it starts again"
                )
                return None, held_final, held_results, {}, warnings
        final = self.store.read_final(run.experiment_id, run.run_id)
        progress = (
            None if final is not None else self.store.read_progress(run.experiment_id, run.run_id)
        )
        published, damaged = self.store.read_cases(run.experiment_id, run.run_id, final)
        if final is None and progress is not None:
            warnings.append(
                "this run is not held by this server process: it belongs to another process, "
                "or to one that ended — the process that owns the store ends such a run as "
                "interrupted when it starts"
                if progress.owner != self._token
                else "this run is no longer held by this server process: its worker stopped "
                "without ending it — it is ended as interrupted when the server starts again"
            )
        return (
            progress,
            final,
            {case_id: result for case_id, (result, _file) in published.items()},
            damaged,
            warnings,
        )

    def _summaries(self, experiment: ExperimentRecord) -> list[RunSummary]:
        out: list[RunSummary] = []
        for run_id in self.store.list_run_ids(experiment.experiment_id):
            try:
                run = self.store.read_run(experiment.experiment_id, run_id)
                progress, final, results, _damaged, _warnings = self._run_state(experiment, run)
            except ExperimentError:
                continue  # a damaged run is reported when it is asked for by id
            out.append(run_summary(experiment, run, progress, final, results))
        return sorted(out, key=lambda s: (s.created_at, s.run_id))

    def _view(self, record: ExperimentRecord, snapshot: SnapshotRecord) -> ExperimentView:
        return ExperimentView(
            experiment_id=record.experiment_id,
            scenario_id=record.scenario_id,
            created_at=record.created_at,
            definition=record.definition,
            units=record.units,
            limits=record.limits,
            contracts=record.contracts,
            snapshot=snapshot,
            source=self._relation(snapshot),
            inputs=self._inputs_state(snapshot),
            runs=self._summaries(record),
        )

    def get(self, experiment_id: str) -> ExperimentView:
        """An experiment as it was recorded, its runs, whether its kept inputs
        are still there, and how the mine it came from compares NOW. Reads
        the store and stats the mine; evaluates nothing and writes nothing."""
        record = self.store.read_experiment(experiment_id)
        return self._view(record, self.store.read_snapshot(record.snapshot_id))

    def list(
        self, *, scenario_id: str | None = None, limit: int = 20, cursor: str | None = None
    ) -> ExperimentPage:
        """Newest first, ``limit`` at a time. ``cursor`` is the ``nextCursor``
        of the page before. Reads only."""
        records: list[ExperimentRecord] = []
        for experiment_id in self.store.list_experiment_ids():
            try:
                record = self.store.read_experiment(experiment_id)
            except ExperimentError:
                continue
            if scenario_id is None or record.scenario_id == scenario_id:
                records.append(record)
        records.sort(key=lambda r: (r.created_at, r.experiment_id), reverse=True)
        if cursor is not None:
            # a cursor is a POSITION in (createdAt, id) order — what comes
            # after it is listed whether the record it was taken from is still
            # readable or not; one that is no position at all lists nothing
            created, bar, identifier = cursor.partition("|")
            records = (
                [r for r in records if (r.created_at, r.experiment_id) < (created, identifier)]
                if bar and _CURSOR.match(cursor)
                else []
            )
        page = records[:limit]
        items = []
        for record in page:
            runs = self._summaries(record)
            items.append(
                ExperimentSummary(
                    experiment_id=record.experiment_id,
                    scenario_id=record.scenario_id,
                    name=record.definition.name,
                    kind=record.definition.kind,
                    created_at=record.created_at,
                    case_count=len(record.definition.cases),
                    snapshot_id=record.snapshot_id,
                    content_id=record.content_id,
                    latest_run=runs[-1] if runs else None,
                )
            )
        more = len(records) > limit and bool(page)
        return ExperimentPage(
            items=items,
            next_cursor=f"{page[-1].created_at}|{page[-1].experiment_id}" if more else None,
        )

    def get_run(self, experiment_id: str, run_id: str) -> RunView:
        """A run of THIS experiment: its state, and every case with what is
        stored for it. Nothing is evaluated — and nothing written — because a
        run is looked at."""
        experiment = self.store.read_experiment(experiment_id)
        run = self.store.read_run(experiment_id, run_id)
        progress, final, results, damaged, warnings = self._run_state(experiment, run)
        # sound results beside inputs that are gone are still results: they
        # are shown with the warning, and what is refused is a new run
        try:
            inputs = self._inputs_state(self.store.read_snapshot(experiment.snapshot_id))
            if inputs.state != "OK":
                warnings.append(
                    "the kept inputs of this experiment are damaged: the results below are "
                    "what was stored, and they cannot be computed again"
                )
        except ExperimentError:
            warnings.append(
                "the record of the kept inputs of this experiment cannot be read: the results "
                "below are what was stored, and they cannot be computed again"
            )
        return run_view(experiment, run, progress, final, results, damaged, warnings)

    # -- run -------------------------------------------------------------------------- #

    def start_run(
        self, experiment_id: str, request: RunRequest | None = None, key: str | None = None
    ) -> tuple[RunView, bool]:
        """Register a run on disk, then hand it to the worker. Returns the run
        and whether THIS call registered it (``False``: the request key named
        a run that exists — whatever state it is in, it is not run again).

        A retry (``retryOf``) is a NEW run of every case on the SAME kept
        inputs and definition; the run it names must have ended and stays as
        it is. The mine as it is today is not involved."""
        request = request or RunRequest()
        self._owner()
        self._settle()
        experiment = self.store.read_experiment(experiment_id)
        snapshot = self.store.read_snapshot(experiment.snapshot_id)
        scope = f"experiment:{experiment_id}"
        digest = _digest({"experimentId": experiment_id, "retryOf": request.retry_of})
        with self._lock:
            pool = self._pool
            if self._closed or pool is None:
                # stopped between the check above and here: nothing is
                # registered by a process that is giving the store up
                raise self._unavailable()
            claimed: str | None = None
            if key is not None:
                claim = self.store.read_key(scope, key)
                if claim is not None:
                    if claim.request_digest != digest:
                        raise ExperimentRequestKeyConflictError(
                            "this request key was used for another run request of this experiment"
                        )
                    if claim.resource_id in self.store.list_run_ids(experiment_id):
                        return self.get_run(experiment_id, claim.resource_id), False
                    claimed = claim.resource_id
            if request.retry_of is not None:
                parent = self.store.read_run(experiment_id, request.retry_of)
                _progress, final, _results, _damaged, _warnings = self._run_state(
                    experiment, parent
                )
                if final is None:
                    raise ExperimentRunNotFinishedError(
                        f"run {request.retry_of} has not ended; a retry names a run that has"
                    )
            state = self._inputs_state(snapshot)
            if state.state != "OK":
                raise ExperimentInputsDamagedError(
                    "the kept inputs of this experiment are damaged; its stored results stay "
                    "readable, a new run is refused — " + "; ".join(state.problems)
                )
            pending = sum(1 for e in self._executions.values() if e.final is None)
            if pending >= self.max_pending_runs:
                raise ExperimentQueueFullError(
                    f"{pending} runs are waiting or running; the limit is {self.max_pending_runs}",
                    pending=pending,
                    limit=self.max_pending_runs,
                )
            self._require_space(experiment.limits.estimated_run_bytes)
            run_id = claimed or new_id()
            now = timestamp(self._clock)
            if key is not None and claimed is None:
                self.store.claim_key(scope, key, KeyClaim(digest, run_id, now))
            run = RunRecord(
                run_id=run_id,
                experiment_id=experiment_id,
                snapshot_id=experiment.snapshot_id,
                parent_run_id=request.retry_of,
                created_at=now,
                case_count=len(experiment.definition.cases),
                contracts=self._contracts,
                request=RequestIdentity(
                    key_digest=None if key is None else self.store.key_digest(scope, key),
                    request_digest=digest,
                ),
            )
            execution = RunExecution(
                experiment,
                run,
                self.store,
                owner=self._token,
                clock=self._clock,
                checkpoint=self._checkpoint,
            )
            self.store.create_run(run, execution.progress())
            self._executions[run_id] = execution
            self._checkpoint("run_registered", None)
            pool.submit(self._work, execution, snapshot)
        return self.get_run(experiment_id, run_id), True

    def _work(self, execution: RunExecution, snapshot: SnapshotRecord) -> None:
        restore: Callable[[], EvaluationSnapshot] = lambda: self.restore(snapshot)  # noqa: E731
        try:
            execution.execute(restore)
        finally:
            _progress, final, _published, on_disk = execution.state()
            with self._lock:
                if final is None or on_disk:
                    # ended and on disk — or, by a defect, not ended at all:
                    # either way this process holds the run no longer (a run
                    # without a final record is ended as interrupted by the
                    # next owner of the store, and takes no place in the queue)
                    self._executions.pop(execution.run.run_id, None)
            self._settle()

    def cancel_run(self, experiment_id: str, run_id: str) -> RunView:
        """Ask a run to stop. Safe to repeat. A run that has ended is returned
        as it ended — a cancellation never changes a final record."""
        self._owner()
        self._settle()
        self.store.read_experiment(experiment_id)
        run = self.store.read_run(experiment_id, run_id)
        with self._lock:
            execution = self._executions.get(run.run_id)
        if execution is not None:
            if execution.run.experiment_id != experiment_id:
                raise ExperimentRunNotFoundError(
                    f"run {run_id!r} of experiment {experiment_id!r} does not exist"
                )
            execution.request_cancel()
            with self._lock:
                if execution.final_is_published:
                    self._executions.pop(run_id, None)
        return self.get_run(experiment_id, run_id)

    def wait(self, experiment_id: str, run_id: str, timeout: float = 120.0) -> RunView:
        """Block until the run has ended (tests, scripts)."""
        import time

        deadline = time.monotonic() + timeout
        while True:
            view = self.get_run(experiment_id, run_id)
            if view.status not in ("QUEUED", "RUNNING"):
                return view
            if time.monotonic() > deadline:
                raise TimeoutError(f"run {run_id} did not end within {timeout} s")
            time.sleep(0.02)

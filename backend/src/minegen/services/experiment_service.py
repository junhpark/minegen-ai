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

A DESIGN experiment (Phase 24C, rule 238) goes the same way with its own
capture and its own source of numbers (``services/experiment_design.py``):
``DesignInputs`` observes the five design input files of the mine once — and
never writes them — and a run is handed a ``DesignWorkshop`` that designs
each candidate again in a private root below the work directory
(``<data>/experiments-work/``), beside the scenarios and the experiment
store. Everything else — the request key, the order of publication, the one
path that decides which records belong together, the owner of the store, the
worker — is shared with the what-if, unchanged.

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

Which records belong together is decided in ONE path (``_bound`` →
``experiments/integrity.py``; PR #69 review 69-02 / 69-03 / 69-04), and every
request goes through it: the experiment, its definition and the capture it
names are one experiment or they are not. When they are not, the experiment
is shown as it is stored with ``integrity: DAMAGED``, nothing is derived from
it, and a run or a retry is refused BEFORE it is registered — no evaluation.
A run is read from its OWN records (the copy of the definition it was
registered with), so an old run stays readable, with a warning, whatever
happened to the record of its experiment. An experiment or a retry parent
recorded under an evaluation contract this build does not evaluate is
read-only. Nothing is ever repaired.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from dataclasses import field as record_field
from pathlib import Path
from typing import Any, Literal

from minegen.analysis.evaluation import EVALUATION_CONTRACT, EvaluationSnapshot
from minegen.core.artifacts import ARRAYS_FILE, LAYOUT_V2_ARTIFACT, SCENARIO_FILE
from minegen.experiments.definitions import ExperimentRequest, normalize, request_digest
from minegen.experiments.design import (
    CANDIDATE_COUNT,
    DESIGN_KIND,
    DesignDefinition,
    DesignExperimentRequest,
    check_design_request,
    design_request_digest,
    normalize_design,
)
from minegen.experiments.errors import (
    ExperimentContractUnsupportedError,
    ExperimentDesignDisabledError,
    ExperimentDesignUnsupportedError,
    ExperimentError,
    ExperimentInputsDamagedError,
    ExperimentNotFoundError,
    ExperimentObjectivesUnavailableError,
    ExperimentQueueFullError,
    ExperimentRecordDamagedError,
    ExperimentRequestKeyConflictError,
    ExperimentRunNotFinishedError,
    ExperimentRunNotFoundError,
    ExperimentScenarioUpgradeRequiredError,
    ExperimentStorageError,
    ExperimentStorageInsufficientError,
    ExperimentStoreUnavailableError,
)
from minegen.experiments.export import export_csv, export_document, export_rows
from minegen.experiments.integrity import (
    capture_problems,
    contract_problem,
    definition_digest,
    definition_problems,
    final_content_problems,
    final_problems,
    procedure_problem,
    result_problem,
    run_inputs_problems,
    run_parent_problems,
    run_problems,
    run_record_problems,
    run_request_digest,
    snapshot_digest,
)
from minegen.experiments.objectives import (
    ObjectivesQuery,
    ObjectivesView,
    cases_of,
    objectives_view,
    stores_an_amount,
)
from minegen.experiments.ports import CandidateWorkshop, PublishedFile
from minegen.experiments.records import (
    STORE_FORMAT,
    TERMINAL_STATUSES,
    AnyCaseResult,
    Capture,
    Contracts,
    DesignCandidatesView,
    DesignCaptureRecord,
    ExperimentPage,
    ExperimentRecord,
    ExperimentSummary,
    ExperimentView,
    FileRevision,
    InputFile,
    InputsState,
    IntegrityState,
    Limits,
    NewRuns,
    RequestIdentity,
    RunBudget,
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
from minegen.services.experiment_design import (
    CATALOGUE_NAME,
    WORLD_NAME,
    DesignInputs,
    DesignWorkshop,
    DesignWorkspace,
    capture_record,
    record_problems,
    work_bytes_bound,
)
from minegen.services.experiment_store import ExperimentStore, KeyClaim, new_id
from minegen.services.scenario_service import ScenarioUpgradeRequiredError

__all__ = ["ECONOMICS_NAME", "ExperimentService", "ExportFile", "engine_revision"]

#: the assumption document, as a kept file is named
ECONOMICS_NAME = "economics.json"
#: a published case result is about 1.5 KiB; a bound for the estimate
CASE_RESULT_BYTES = 4096
RUN_RECORD_BYTES = 16384
#: a run keeps a copy of the definition it was registered with: one case of
#: it (identifier, position, a label of at most 120 characters, nine factors)
CASE_DEFINITION_BYTES = 1024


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


@dataclass(frozen=True)
class ExportFile:
    """A run that has ended, as a file to hand out."""

    filename: str
    media_type: str
    data: bytes


@dataclass
class _Reads:
    """What ONE request has read while its runs are held against the records
    they name — each record once, however many runs name it."""

    #: the capture record under an identifier (``None``: it cannot be read)
    captures: dict[str, Capture | None] = record_field(default_factory=dict)
    #: the run record under an identifier, as the store holds it — or why it
    #: is not read (``ExperimentRunNotFoundError``: the experiment has no such
    #: run; any other: the record cannot be read)
    runs: dict[str, RunRecord | ExperimentError] = record_field(default_factory=dict)


@dataclass(frozen=True)
class _Bound:
    """An experiment as the store holds it NOW, held against itself: the
    record, the record of the capture it names (``None``: that record cannot
    be read — ``unreadable`` says why) and what is wrong between them."""

    experiment: ExperimentRecord
    snapshot: Capture | None
    unreadable: ExperimentError | None
    #: the stored definition is not the definition that was recorded
    definition: list[str]
    #: the capture it names is not the capture it was defined on
    capture: list[str]
    #: why this build does not evaluate it (``None``: it does)
    contract: str | None

    @property
    def problems(self) -> list[str]:
        return [*self.definition, *self.capture]


class ExperimentService:
    def __init__(
        self,
        analysis: AnalysisService,
        store: ExperimentStore,
        *,
        max_cases: int = 100,
        max_pending_runs: int = 8,
        min_free_bytes: int = 64 * 1024 * 1024,
        case_budget: int = 20_000,
        run_budget: int = 500_000,
        engine_sha: str | None = None,
        clock: Clock | None = None,
        checkpoint: Checkpoint | None = None,
        work_root: Path | None = None,
        design_enabled: bool = True,
    ) -> None:
        self.analysis = analysis
        self.store = store
        #: the switch of design experiments: off, none is defined and no
        #: candidate is designed again; reading what is stored is untouched
        self.design_enabled = design_enabled
        #: the ORIGINAL mine, for a design experiment: observed, never written
        self.design_inputs = DesignInputs(analysis.store, analysis)
        #: where the candidates of design runs are designed again — beside
        #: the experiment store, never inside a scenario
        self.workspace = DesignWorkspace(
            work_root or store.root.with_name(store.root.name + "-work"),
            min_free_bytes=min_free_bytes,
        )
        self.max_cases = max_cases
        self.max_pending_runs = max_pending_runs
        self.min_free_bytes = min_free_bytes
        #: what a run registered by this process may compute (cashflow
        #: buckets per case, and per run) — recorded with the run
        self.budget = RunBudget(per_case=case_budget, per_run=run_budget)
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
                if self._recovered:
                    # every run a dead process left is ended now: what such
                    # a run was working in is nobody's any more. A directory
                    # that cannot be removed stays — nothing else is touched
                    with contextlib.suppress(OSError):
                        self.workspace.sweep(keep=list(self._executions))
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
            # a run is ended from its OWN records: what the record of its
            # experiment says, or whether it can be read, does not matter
            try:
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
                    run = self._own_run(experiment_id, run_id)
                    try:
                        progress = self.store.read_progress(experiment_id, run_id)
                    except ExperimentError:
                        # only two optional time stamps are read from it: a
                        # progress record that cannot be read does not keep a
                        # dead run from being ended
                        progress = None
                    published, _damaged = self._cases(run, None)
                    self.store.publish_final(
                        build_final(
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
        self,
        scenario_id: str,
        request: ExperimentRequest | DesignExperimentRequest,
        key: str | None = None,
    ) -> tuple[ExperimentView, bool]:
        """Check the definition, capture the mine once, keep what was
        captured, record the experiment. Returns the experiment and whether
        THIS call created it (``False``: the request key named one that
        exists — it is returned as it is, and nothing is captured).

        In this order, so that a refusal leaves nothing behind: the definition
        (no mine involved); the capture (it never writes; a mine that moved, or
        is not at the expected revision, is refused here); the space the kept
        inputs need; the request key; the kept bytes; the snapshot record; and
        the experiment record LAST.

        A design experiment (``kind: LAYOUT_CANDIDATE``) goes the same way
        with its own capture (:meth:`_create_design`)."""
        if isinstance(request, DesignExperimentRequest):
            return self._create_design(scenario_id, request, key)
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
                + self._run_bytes(len(definition.cases))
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
                snapshot_digest=snapshot_digest(snapshot),
                content_id=snapshot.content_id,
                created_at=now,
                definition=definition,
                definition_digest=definition_digest(definition),
                units=Units(currency=snapshot.currency_code),
                limits=Limits(
                    max_cases=self.max_cases,
                    case_count=len(definition.cases),
                    input_bytes=snapshot.total_bytes,
                    estimated_run_bytes=self._run_bytes(len(definition.cases)),
                ),
                contracts=self._contracts,
                request=RequestIdentity(
                    key_digest=None if key is None else self.store.key_digest(scope, key),
                    request_digest=digest,
                ),
            )
            self.store.publish_experiment(record)
        return self._view(self._hold(record, snapshot, None)), True

    @staticmethod
    def _run_bytes(cases: int) -> int:
        """A bound for what one run adds: its record (with the copy of the
        definition), its results and its final record."""
        return RUN_RECORD_BYTES + (CASE_RESULT_BYTES + CASE_DEFINITION_BYTES) * cases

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

    # -- create: a design experiment ------------------------------------------------ #

    def _create_design(
        self, scenario_id: str, request: DesignExperimentRequest, key: str | None
    ) -> tuple[ExperimentView, bool]:
        """Define a design experiment (rule 238): the two candidates and the
        baseline are checked as far as a request can be checked WITHOUT a
        mine; the design inputs are observed once, at the two expected
        revisions, and held against their rules; the candidates are held
        against the captured catalogue; the files are observed AGAIN; and only
        then is anything kept. A refusal leaves nothing behind: the request
        key, the kept bytes, the capture record and the experiment record —
        LAST — are written in that order.

        The mine is read and never written. No candidate is designed here."""
        check_design_request(request)
        if not self.design_enabled:
            raise self._design_disabled()
        scope = f"scenario:{scenario_id}"
        digest = design_request_digest(scope, request)
        self._owner()
        self._settle()
        with self._create_lock:
            if self._closed:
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
                    claimed = claim.resource_id
            try:
                captured = self.design_inputs.capture(
                    scenario_id,
                    request.expected_scenario_revision,
                    request.expected_layout_revision,
                )
            except ScenarioUpgradeRequiredError as err:
                raise ExperimentScenarioUpgradeRequiredError(
                    str(err), foundVersion=err.found_version, currentVersion=err.current_version
                ) from err
            if captured.unsupported:
                raise ExperimentDesignUnsupportedError(
                    "a layout candidate of this mine cannot be designed again here: "
                    + "; ".join(captured.unsupported),
                    reasons=captured.unsupported,
                )
            definition = normalize_design(
                request,
                facts=captured.candidates,
                design_inputs_id=captured.content_id,
                catalogue=captured.catalogue,
            )
            # everything that was observed, observed again: the LAST thing
            # before what was captured is kept
            self.design_inputs.verify_unmoved(captured)
            kept = [(obs.name, obs.data) for _kind, obs in captured.files if obs.data is not None]
            self._require_space(
                sum(
                    len(data)
                    for name, data in kept
                    if not self.store.has_blob(captured.digests[name], len(data))
                )
                + self._run_bytes(len(definition.cases))
            )
            experiment_id = claimed or new_id()
            now = timestamp(self._clock)
            if key is not None and claimed is None:
                self.store.claim_key(scope, key, KeyClaim(digest, experiment_id, now))
            for _name, data in kept:
                self.store.put_blob(data)
            snapshot = capture_record(captured, snapshot_id=new_id(), captured_at=now)
            self.store.publish_snapshot(snapshot)
            self._checkpoint("snapshot_published", None)
            record = ExperimentRecord(
                experiment_id=experiment_id,
                scenario_id=scenario_id,
                snapshot_id=snapshot.snapshot_id,
                snapshot_digest=snapshot_digest(snapshot),
                content_id=snapshot.content_id,
                created_at=now,
                definition=definition,
                definition_digest=definition_digest(definition),
                units=Units(currency=snapshot.currency_code),
                limits=Limits(
                    max_cases=CANDIDATE_COUNT,
                    case_count=len(definition.cases),
                    input_bytes=snapshot.total_bytes,
                    estimated_run_bytes=self._run_bytes(len(definition.cases)),
                ),
                contracts=self._contracts,
                request=RequestIdentity(
                    key_digest=None if key is None else self.store.key_digest(scope, key),
                    request_digest=digest,
                ),
            )
            self.store.publish_experiment(record)
        return self._view(self._hold(record, snapshot, None)), True

    def design_candidates(self, scenario_id: str) -> DesignCandidatesView:
        """What a design experiment could be defined on, for this mine NOW:
        the two revisions a request names, whether a candidate of it can be
        designed again here, and its catalogue's candidates with the reason a
        candidate is not one of them. Reads the mine and writes nothing."""
        try:
            view = self.design_inputs.candidates(scenario_id, self.budget)
        except ScenarioUpgradeRequiredError as err:
            raise ExperimentScenarioUpgradeRequiredError(
                str(err), foundVersion=err.found_version, currentVersion=err.current_version
            ) from err
        if self.design_enabled:
            return view
        # the mine is described as it is; that nothing can be defined on it
        # HERE is said first, with the reason a request would be refused with
        return view.model_copy(
            update={
                "supported": False,
                "reasons": [ExperimentDesignDisabledError.code, *view.reasons],
            }
        )

    @staticmethod
    def _design_disabled() -> ExperimentDesignDisabledError:
        return ExperimentDesignDisabledError(
            "design experiments are switched off in this server "
            "(MINEGEN_EXPERIMENTS_DESIGN_ENABLED): no new one is defined and no candidate "
            "is designed again; what is stored stays readable"
        )

    def _design_relation(self, record: DesignCaptureRecord) -> SourceRelation:
        """The five design input files of the mine NOW against the capture:
        stat identities only — no document of the mine is read."""
        now = timestamp(self._clock)
        try:
            state = self.analysis.observe_evaluation_sources(
                record.scenario_id, [LAYOUT_V2_ARTIFACT]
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
        current: dict[str, str | None] = {
            SCENARIO_FILE: state.scenario_revision,
            ARRAYS_FILE: state.arrays_revision,
            WORLD_NAME: state.world_record.revision,
            CATALOGUE_NAME: state.files[0].revision,
            ECONOMICS_NAME: state.economics_file_revision,
        }
        differences = [
            SourceDifference(
                file=f.name,
                recorded=FileRevision(name=f.name, present=f.present, revision=f.revision),
                current=FileRevision(
                    name=f.name,
                    present=current.get(f.name) is not None,
                    revision=current.get(f.name),
                ),
            )
            for f in record.files
            if (f.present, f.revision) != (current.get(f.name) is not None, current.get(f.name))
        ]
        return SourceRelation(
            relation="CHANGED" if differences else "SAME",
            differences=differences,
            reason=None,
            observed_at=now,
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

    def _inputs_state(self, record: Capture) -> InputsState:
        problems = record_problems(record) if isinstance(record, DesignCaptureRecord) else []
        problems += [
            f"the kept bytes of {f.name} are missing or of another size"
            for f in record.files
            if f.sha256 is not None
            and f.size is not None
            and not self.store.has_blob(f.sha256, f.size)
        ]
        return InputsState(state="DAMAGED" if problems else "OK", problems=problems)

    # -- the mine, now ------------------------------------------------------------ #

    def _relation(self, record: Capture) -> SourceRelation:
        if isinstance(record, DesignCaptureRecord):
            return self._design_relation(record)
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

    # -- which records belong together ------------------------------------------------ #

    @staticmethod
    def _hold(
        experiment: ExperimentRecord,
        snapshot: Capture | None,
        unreadable: ExperimentError | None,
    ) -> _Bound:
        return _Bound(
            experiment=experiment,
            snapshot=snapshot,
            unreadable=unreadable,
            definition=definition_problems(experiment),
            capture=capture_problems(experiment, snapshot),
            # the evaluation contract and, for a design, the procedure its
            # candidates are designed again by
            contract=contract_problem(experiment.contracts)
            or procedure_problem(experiment.definition),
        )

    def _bound_record(self, experiment: ExperimentRecord) -> _Bound:
        try:
            snapshot: Capture | None = self.store.read_snapshot(experiment.snapshot_id)
            unreadable: ExperimentError | None = None
        except (ExperimentRecordDamagedError, ExperimentNotFoundError) as err:
            # no such record, or one that does not read: the experiment names
            # a capture that cannot be held against it
            snapshot, unreadable = None, err
        return self._hold(experiment, snapshot, unreadable)

    def _listed(self, record: ExperimentRecord) -> tuple[_Bound | None, Literal["OK", "DAMAGED"]]:
        """For a listing: an experiment held against itself, and whether its
        records still belong together. What cannot be established is not
        OK."""
        try:
            bound = self._bound_record(record)
        except ExperimentError:
            return None, "DAMAGED"
        return bound, "DAMAGED" if bound.problems else "OK"

    def _bound(self, experiment_id: str) -> _Bound:
        """THE read of an experiment: its record, the record of the capture
        it names, and whether the two — and the definition — are still what
        was recorded together. Every request about an experiment starts
        here; nothing else decides what belongs to it."""
        return self._bound_record(self.store.read_experiment(experiment_id))

    def _require_runnable(self, bound: _Bound) -> Capture:
        """Refuse a run BEFORE anything of it exists — no run record, no
        place in the queue, no evaluation: on records that do not belong
        together (409 ``EXPERIMENT_RECORD_DAMAGED``, with what is wrong), and
        on an experiment recorded under a contract this build does not
        evaluate (409 ``EXPERIMENT_CONTRACT_UNSUPPORTED``). Returns the record
        of the capture the run will restore."""
        if bound.problems or bound.snapshot is None:
            problems = bound.problems
            raise ExperimentRecordDamagedError(
                "the records of this experiment do not belong together; its stored runs "
                "stay readable, a new run or a retry is refused — " + "; ".join(problems),
                problems=problems,
            )
        if bound.contract is not None:
            raise ExperimentContractUnsupportedError(
                f"this experiment is read-only here: {bound.contract}. What is stored stays "
                "readable; a new run or a retry is refused",
                evaluationContract=bound.experiment.contracts.evaluation_contract,
                storeFormat=bound.experiment.contracts.store_format,
            )
        if not self.design_enabled and bound.experiment.definition.kind == DESIGN_KIND:
            raise self._design_disabled()
        return bound.snapshot

    @staticmethod
    def _not_as_registered(run_id: str, problems: list[str]) -> ExperimentRecordDamagedError:
        return ExperimentRecordDamagedError(
            f"the record of run {run_id} is not the record the run was registered with — "
            + "; ".join(problems),
            problems=problems,
        )

    def _stored_run(
        self, experiment_id: str, run_id: str, reads: _Reads
    ) -> RunRecord | ExperimentError:
        """A run record as the store holds it, or why it is not read — once
        per request, however many runs name it."""
        if run_id not in reads.runs:
            try:
                reads.runs[run_id] = self.store.read_run(experiment_id, run_id)
            except ExperimentError as err:
                reads.runs[run_id] = err
        return reads.runs[run_id]

    def _own_run(self, experiment_id: str, run_id: str, reads: _Reads | None = None) -> RunRecord:
        """The record of a run held against ITSELF: the copy of the definition
        it carries is a definition and the one its digest names, and the
        request it was registered by is the request for its experiment and
        its parent. No other record is read."""
        run = self._stored_run(experiment_id, run_id, reads if reads is not None else _Reads())
        if isinstance(run, ExperimentError):
            raise run
        problems = run_record_problems(run)
        if problems:
            raise self._not_as_registered(run_id, problems)
        return run

    def _named_capture(self, run: RunRecord, bound: _Bound | None, reads: _Reads) -> Capture | None:
        """The capture record stored under the identifier a run names
        (``None``: it cannot be read) — read once per request, and not again
        when it is the one the experiment was just read with."""
        identifier = run.snapshot_id
        if identifier not in reads.captures:
            if (
                bound is not None
                and bound.snapshot is not None
                and bound.experiment.snapshot_id == identifier
            ):
                reads.captures[identifier] = bound.snapshot
            else:
                try:
                    reads.captures[identifier] = self.store.read_snapshot(identifier)
                except ExperimentError:
                    reads.captures[identifier] = None
        return reads.captures[identifier]

    def _inputs_problems(self, run: RunRecord, bound: _Bound | None, reads: _Reads) -> list[str]:
        """What a run record says of its inputs, held against its experiment
        as it was read for this request and against the capture it names."""
        return run_inputs_problems(
            run,
            self._named_capture(run, bound, reads),
            None if bound is None else bound.experiment,
            experiment_capture_holds=(
                bound is not None and bound.snapshot is not None and not bound.capture
            ),
        )

    def _lineage_problems(self, run: RunRecord, bound: _Bound | None, reads: _Reads) -> list[str]:
        """Why the run a retry names is not a run it can be the retry of: the
        run its record names, held against it, and then the chain of retries
        followed up — no run is its own ancestor.

        Only what the RETRY's record gets wrong is charged to it. A parent
        that exists and cannot be read, or whose own record is not the record
        it was registered as (its definition, its request, its inputs),
        contradicts nothing the retry says: that is the parent's, and it is
        said where the retry is shown."""
        if run.parent_run_id is None:
            return []
        parent = self._stored_run(run.experiment_id, run.parent_run_id, reads)
        if isinstance(parent, ExperimentRunNotFoundError):
            return run_parent_problems(run, None)
        if isinstance(parent, ExperimentError):
            return []
        if run_record_problems(parent) or self._inputs_problems(parent, bound, reads):
            return []
        problems = run_parent_problems(run, parent)
        if problems:
            return problems
        seen = {run.run_id, parent.run_id}
        cursor = parent.parent_run_id
        while cursor is not None:
            if cursor in seen:
                return ["parent of the run: the runs it retries lead back to one another"]
            seen.add(cursor)
            ancestor = self._stored_run(run.experiment_id, cursor, reads)
            if not isinstance(ancestor, RunRecord):
                break
            cursor = ancestor.parent_run_id
        return []

    def _read_run(
        self,
        experiment_id: str,
        run_id: str,
        bound: _Bound | None,
        reads: _Reads | None = None,
    ) -> RunRecord:
        """THE read of a run that is shown, exported or retried: its record
        is still the record it was registered as — by itself (``_own_run``),
        against the inputs it was registered on (the capture, the scenario
        and the content of its experiment — or, when the experiment's own
        record does not hold, of the capture the run names) and against the
        run it retries (a run of this experiment on the same kept inputs and
        definition). ``bound`` is the experiment as it was read for this
        request (``None``: its record cannot be read). What the DEFINITION of
        the experiment is today is never charged to the run."""
        reads = reads if reads is not None else _Reads()
        run = self._own_run(experiment_id, run_id, reads)
        problems = [
            *self._inputs_problems(run, bound, reads),
            *self._lineage_problems(run, bound, reads),
        ]
        if problems:
            raise self._not_as_registered(run_id, problems)
        return run

    def _cases(
        self, run: RunRecord, final: RunFinal | None
    ) -> tuple[dict[str, tuple[AnyCaseResult, PublishedFile]], dict[str, str]]:
        """The stored results of a run that ARE results of its cases — each
        held against the definition the run was registered with (its case,
        its position, its factors, the factors its outcome was computed
        with) — and the ones that are not, with what is wrong."""
        published, damaged = self.store.read_cases(run.experiment_id, run.run_id, final)
        sound: dict[str, tuple[AnyCaseResult, PublishedFile]] = {}
        for case_id, (result, file) in published.items():
            problem = result_problem(run, result)
            if problem is None:
                sound[case_id] = (result, file)
            else:
                damaged[case_id] = problem
        return sound, damaged

    # -- read ------------------------------------------------------------------------ #

    def _run_state(
        self, run: RunRecord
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
        if final is not None:
            problems = final_problems(run, final)
            if problems:
                raise ExperimentRecordDamagedError(
                    f"the final record of run {run.run_id} is not the end of that run — "
                    + "; ".join(problems),
                    problems=problems,
                )
        progress = (
            None if final is not None else self.store.read_progress(run.experiment_id, run.run_id)
        )
        published, damaged = self._cases(run, final)
        if final is not None:
            # what the final record DERIVES (how each case ended, each
            # difference, the counts, how the run ended) is what its
            # published cases say — or the record is not shown as the run
            problems = final_content_problems(run, final, published, damaged)
            if problems:
                raise ExperimentRecordDamagedError(
                    f"the final record of run {run.run_id} does not say what the published "
                    "cases of that run say — " + "; ".join(problems),
                    problems=problems,
                )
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

    def _summaries(self, experiment_id: str, bound: _Bound | None) -> list[RunSummary]:
        out: list[RunSummary] = []
        reads = _Reads()
        for run_id in self.store.list_run_ids(experiment_id):
            try:
                run = self._read_run(experiment_id, run_id, bound, reads)
                progress, final, results, _damaged, _warnings = self._run_state(run)
            except ExperimentError:
                continue  # a damaged run is reported when it is asked for by id
            out.append(run_summary(run, progress, final, results))
        return sorted(out, key=lambda s: (s.created_at, s.run_id))

    def _new_runs(self, bound: _Bound, inputs: InputsState) -> NewRuns:
        """What ``start_run`` would answer for this experiment NOW, as far as
        the records decide it (a full queue or a full disk is decided when a
        run is asked for)."""
        code: str | None = None
        reasons: list[str] = []
        if bound.problems:
            code, reasons = ExperimentRecordDamagedError.code, bound.problems
        elif bound.contract is not None:
            code, reasons = ExperimentContractUnsupportedError.code, [bound.contract]
        elif not self.design_enabled and bound.experiment.definition.kind == DESIGN_KIND:
            code, reasons = ExperimentDesignDisabledError.code, [str(self._design_disabled())]
        elif inputs.state != "OK":
            code, reasons = ExperimentInputsDamagedError.code, inputs.problems
        return NewRuns(allowed=code is None, code=code, reasons=reasons, budget=self.budget)

    def _view(self, bound: _Bound) -> ExperimentView:
        record, snapshot = bound.experiment, bound.snapshot
        if snapshot is None:
            cause = bound.unreadable
            if isinstance(cause, ExperimentRecordDamagedError):
                raise cause
            raise ExperimentRecordDamagedError(
                f"the record of the capture experiment {record.experiment_id} names cannot be read"
            )
        if bound.capture:
            # the capture that is named is not established as this
            # experiment's: nothing is DERIVED from it — a comparison with
            # "its" mine, or a check of "its" kept bytes, would be a statement
            # about another experiment's inputs
            not_established = (
                "the capture this experiment names is not established as the capture it "
                "was defined on (see integrity)"
            )
            source = SourceRelation(
                relation="UNKNOWN",
                differences=[],
                reason=f"not compared: {not_established}",
                observed_at=timestamp(self._clock),
            )
            inputs = InputsState(state="UNKNOWN", problems=[f"not checked: {not_established}"])
        else:
            source = self._relation(snapshot)
            inputs = self._inputs_state(snapshot)
        return ExperimentView(
            experiment_id=record.experiment_id,
            scenario_id=record.scenario_id,
            created_at=record.created_at,
            definition=record.definition,
            units=record.units,
            limits=record.limits,
            contracts=record.contracts,
            snapshot=snapshot,
            integrity=IntegrityState(
                state="DAMAGED" if bound.problems else "OK", problems=bound.problems
            ),
            source=source,
            inputs=inputs,
            new_runs=self._new_runs(bound, inputs),
            runs=self._summaries(record.experiment_id, bound),
        )

    def get(self, experiment_id: str) -> ExperimentView:
        """An experiment as it is recorded, whether its records still belong
        together (``integrity``), its runs, whether its kept inputs are still
        there, how the mine it came from compares NOW, and whether a run
        would be registered (``newRuns``). Reads the store and stats the
        mine; evaluates nothing and writes nothing."""
        return self._view(self._bound(experiment_id))

    def _run_warnings(self, bound: _Bound | None, run: RunRecord) -> list[str]:
        """What a reader of a stored run has to know about the experiment it
        belongs to AS THAT IS RECORDED NOW. The run itself is shown from its
        own records either way."""
        own = (
            "the results below are this run's own (the definition it was registered with, "
            f"capture {run.snapshot_id} of scenario '{run.scenario_id}')"
        )
        if bound is None:
            return [
                f"the record of the experiment this run belongs to cannot be read: {own}, "
                "and they cannot be computed again here"
            ]
        warnings: list[str] = []
        apart = run_problems(bound.experiment, run)
        if bound.snapshot is None and not bound.definition:
            warnings.append(
                "the record of the kept inputs of this experiment cannot be read: the results "
                "below are what was stored, and they cannot be computed again"
            )
        elif bound.problems:
            warnings.append(
                "the records of this experiment do not belong together any more ("
                + "; ".join(bound.problems)
                + f"): {own}, and they cannot be computed again here"
            )
        elif apart:
            warnings.append(
                "this run is not a run of the experiment as it is recorded now ("
                + "; ".join(apart)
                + f"): {own}"
            )
        elif bound.snapshot is not None and self._inputs_state(bound.snapshot).state != "OK":
            # sound results beside inputs that are gone are still results:
            # they are shown with the warning, and what is refused is a new run
            warnings.append(
                "the kept inputs of this experiment are damaged: the results below are "
                "what was stored, and they cannot be computed again"
            )
        if bound.contract is not None:
            warnings.append(
                f"this experiment is read-only here: {bound.contract}. The results below are "
                "what was stored; a new run or a retry is refused"
            )
        mine = contract_problem(run.contracts)
        if mine is not None:
            warnings.append(
                f"this run: {mine}. Its numbers are shown as they were stored and are not "
                "numbers of this build's evaluation"
            )
        if run.parent_run_id is not None:
            try:
                parent = self.store.read_run(run.experiment_id, run.parent_run_id)
            except ExperimentError:
                # (a parent the experiment does not HAVE never gets here: such
                # a run record is refused where it is read)
                parent = None
                warnings.append(
                    f"the record of run {run.parent_run_id}, which this run retries, cannot be "
                    "read: that this run is a retry of it is what this run's own record says"
                )
            if parent is not None:
                try:
                    self._read_run(run.experiment_id, parent.run_id, bound)
                except ExperimentRecordDamagedError:
                    warnings.append(
                        f"the record of run {parent.run_id}, which this run retries, is not the "
                        "record that run was registered with: that this run is a retry of it is "
                        "what this run's own record says"
                    )
            if parent is not None and parent.contracts.engine_sha != run.contracts.engine_sha:
                # the same evaluation contract computed by another commit is
                # the same evaluation — and a reader comparing the two is told
                warnings.append(
                    f"this run retries run {parent.run_id}, which was computed by engine commit "
                    f"{parent.contracts.engine_sha or 'not recorded'}; this one by "
                    f"{run.contracts.engine_sha or 'not recorded'} — the same evaluation "
                    "contract, another commit of the code"
                )
        return warnings

    def get_run(self, experiment_id: str, run_id: str) -> RunView:
        """A run of THIS experiment: its state, and every case with what is
        stored for it — from the run's OWN records, so the factors beside a
        number are the factors it was computed with. What the record of the
        experiment says today is told as a warning, never mixed in. Nothing
        is evaluated — and nothing written — because a run is looked at."""
        return self._shown(experiment_id, run_id)[1]

    def _shown(self, experiment_id: str, run_id: str) -> tuple[RunRecord, RunView]:
        """A run as it is shown, with the record it was shown from."""
        try:
            bound: _Bound | None = self._bound(experiment_id)
        except ExperimentRecordDamagedError:
            bound = None  # the run answers for itself
        run = self._read_run(experiment_id, run_id, bound)
        progress, final, results, damaged, warnings = self._run_state(run)
        warnings.extend(self._run_warnings(bound, run))
        with self._lock:
            held = self._executions.get(run.run_id)
        current = held.current() if held is not None else (None, None)
        return run, run_view(run, progress, final, results, damaged, warnings, current)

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
            bound, integrity = self._listed(record)
            runs = self._summaries(record.experiment_id, bound)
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
                    integrity=integrity,
                    latest_run=runs[-1] if runs else None,
                )
            )
        more = len(records) > limit and bool(page)
        return ExperimentPage(
            items=items,
            next_cursor=f"{page[-1].created_at}|{page[-1].experiment_id}" if more else None,
        )

    # -- run -------------------------------------------------------------------------- #

    def start_run(
        self, experiment_id: str, request: RunRequest | None = None, key: str | None = None
    ) -> tuple[RunView, bool]:
        """Register a run on disk, then hand it to the worker. Returns the run
        and whether THIS call registered it (``False``: the request key named
        a run that exists — whatever state it is in, it is not run again).

        A retry (``retryOf``) is a NEW run of every case on the SAME kept
        inputs and definition; the run it names must have ended and stays as
        it is. The mine as it is today is not involved.

        Refused BEFORE anything is registered (no run record, no evaluation):
        records that do not belong together, an experiment or a retry parent
        recorded under a contract this build does not evaluate, a retry of a
        run that is not a run of this experiment as it is recorded now — or
        whose own record is not the record it was registered as (its inputs,
        or the run IT retries: PR #70 review 70-01, 70-02)."""
        request = request or RunRequest()
        self._owner()
        self._settle()
        bound = self._bound(experiment_id)
        experiment = bound.experiment
        scope = f"experiment:{experiment_id}"
        digest = run_request_digest(experiment_id, request.retry_of)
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
            snapshot = self._require_runnable(bound)
            if request.retry_of is not None:
                parent = self._read_run(experiment_id, request.retry_of, bound)
                apart = run_problems(experiment, parent)
                if apart:
                    raise ExperimentRecordDamagedError(
                        f"run {request.retry_of} is not a run of this experiment as it is "
                        "recorded now; it stays readable and is not retried — " + "; ".join(apart),
                        problems=apart,
                    )
                unsupported = contract_problem(parent.contracts)
                if unsupported is not None:
                    raise ExperimentContractUnsupportedError(
                        f"run {request.retry_of} is not retried here: {unsupported}. It stays "
                        "readable as it was stored",
                        evaluationContract=parent.contracts.evaluation_contract,
                        storeFormat=parent.contracts.store_format,
                    )
                _progress, final, _results, _damaged, _warnings = self._run_state(parent)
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
            self._require_space(self._run_bytes(len(experiment.definition.cases)))
            if isinstance(snapshot, DesignCaptureRecord):
                # one candidate at a time works in a private root: room for
                # ONE is asked for here, and again before each candidate
                self.workspace.require_space(work_bytes_bound(snapshot.total_bytes))
            run_id = claimed or new_id()
            now = timestamp(self._clock)
            if key is not None and claimed is None:
                self.store.claim_key(scope, key, KeyClaim(digest, run_id, now))
            run = RunRecord(
                run_id=run_id,
                experiment_id=experiment_id,
                scenario_id=experiment.scenario_id,
                snapshot_id=experiment.snapshot_id,
                snapshot_digest=experiment.snapshot_digest,
                content_id=experiment.content_id,
                parent_run_id=request.retry_of,
                created_at=now,
                case_count=len(experiment.definition.cases),
                # a COPY: the run is these cases, whatever is stored under the
                # experiment afterwards
                definition=experiment.definition.model_copy(deep=True),
                definition_digest=experiment.definition_digest,
                budget=self.budget,
                contracts=self._contracts,
                request=RequestIdentity(
                    key_digest=None if key is None else self.store.key_digest(scope, key),
                    request_digest=digest,
                ),
            )
            execution = RunExecution(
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

    def _source(self, run: RunRecord, capture: Capture) -> EvaluationSnapshot | CandidateWorkshop:
        """What the cases of a run are computed FROM, from the kept bytes
        alone: the snapshot of a what-if capture, or the workshop over the
        kept design inputs — every kept file held against its SHA-256
        before the first case. No mine is read."""
        if isinstance(capture, DesignCaptureRecord):
            definition = run.definition
            if not isinstance(definition, DesignDefinition):
                raise ExperimentInputsDamagedError(
                    "the kept inputs are design inputs; the run is no design run"
                )
            workshop = DesignWorkshop(
                capture,
                definition,
                self.store.read_blob,
                self.workspace,
                checkpoint=self._checkpoint,
            )
            workshop.verify_inputs()
            return workshop
        return self.restore(capture)

    def _work(self, execution: RunExecution, snapshot: Capture) -> None:
        # ``snapshot`` is the record that was held against the experiment when
        # the run was registered — the worker reads no record again
        restore: Callable[[], EvaluationSnapshot | CandidateWorkshop] = (  # noqa: E731
            lambda: self._source(execution.run, snapshot)
        )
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
        as it ended — a cancellation never changes a final record. A run is
        cancelled from its own record: a damaged record of its experiment
        does not keep a run from being stopped."""
        self._owner()
        self._settle()
        with contextlib.suppress(ExperimentRecordDamagedError):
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

    # -- export ----------------------------------------------------------------------- #

    def _capture_of(self, run: RunRecord) -> Capture | None:
        """The record of the capture a RUN names — only when it is that very
        capture (its digest is the one the run was registered on). A run
        answers for itself, whatever the record of its experiment says."""
        try:
            capture = self.store.read_snapshot(run.snapshot_id)
        except ExperimentError:
            return None
        return capture if snapshot_digest(capture) == run.snapshot_digest else None

    def export_run(
        self, experiment_id: str, run_id: str, fmt: Literal["json", "csv"]
    ) -> ExportFile:
        """A run that has ENDED as one file: every case of the definition the
        run was registered with, in its recorded order — the cases that were
        never run included — from the stored records alone. Nothing is
        evaluated, the mine is not read, and a run that has not ended is
        refused (409 ``EXPERIMENT_RUN_NOT_FINISHED``): what it would say
        could still change. A run record that is not the record it was
        registered as — by itself, against the capture it names or against
        the run it retries — is refused like every read of it (409
        ``EXPERIMENT_RECORD_DAMAGED``): a file never states a scenario, a
        content or a parent that the records it names do not bear out."""
        run, view = self._shown(experiment_id, run_id)
        if view.status not in TERMINAL_STATUSES:
            raise ExperimentRunNotFinishedError(
                f"run {run_id} has not ended; an export is of a run that has"
            )
        document = export_document(
            run,
            view,
            self._capture_of(run),
            experiment_name=run.definition.name,
            exported_at=timestamp(self._clock),
        )
        stem = f"experiment-{experiment_id}-run-{run_id}"
        if fmt == "csv":
            return ExportFile(
                f"{stem}.csv",
                "text/csv; charset=utf-8",
                export_csv(export_rows(document)).encode("utf-8"),
            )
        return ExportFile(
            f"{stem}.json",
            "application/json",
            json.dumps(document, ensure_ascii=False, indent=1).encode("utf-8"),
        )

    # -- objectives ------------------------------------------------------------------- #

    def objectives(self, experiment_id: str, run_id: str, query: ObjectivesQuery) -> ObjectivesView:
        """Two objectives over ONE run that has ENDED (rule 239): which of
        its cases can be compared, which are outside the conditions of the
        question and which are not dominated — from the stored records
        alone. The run is read the way every shown or exported run is
        (``_shown``): its record is the record it was registered as, its
        final record is the end of that run and says what its published
        cases say, and a result that does not read as published is a DAMAGED
        row without a number. Nothing is evaluated, no mine is read and
        nothing is written because the question is asked.

        Refused: a run that has not ended (409 ``EXPERIMENT_RUN_NOT_FINISHED``
        — what it would say could still change); a run record that is not
        the record it was registered as (409 ``EXPERIMENT_RECORD_DAMAGED``,
        like every read of it); and — the comparison ONLY, the run stays
        readable and exportable — a run of a contract this build does not
        read, one whose currency is not established, and a question that
        names an AMOUNT of a run whose capture holds no economic assumptions
        (409 ``EXPERIMENT_OBJECTIVES_UNAVAILABLE`` with ``reasonCode``). What
        is decided is never read out of a warning: each of these is a check
        of the records themselves.

        The unit of an amount is the currency of the capture, and an answer
        never states an amount — or a bound on one — without it. A capture
        that reads and names no currency was taken of a mine without
        economic assumptions: its runs store no amount. A question of such a
        run that names none (two schedule objectives, a bound in days, a
        rate of return — which answers ``NOT_CONFIGURED`` row by row, as it
        was stored) is answered; one that names an amount is refused with
        ``ECONOMICS_NOT_CONFIGURED`` and the names (``amounts``), never
        answered as cases that merely lack a value under a bound that has no
        unit."""
        run, view = self._shown(experiment_id, run_id)
        if view.status not in TERMINAL_STATUSES:
            raise ExperimentRunNotFinishedError(
                f"run {run_id} has not ended; its objectives are compared once it has"
            )
        unsupported = contract_problem(run.contracts)
        if unsupported is not None:
            raise ExperimentObjectivesUnavailableError(
                f"the objectives of run {run_id} are not compared here: {unsupported}. "
                "The run is shown and exported as it was stored",
                reasonCode="CONTRACT_UNSUPPORTED",
                storeFormat=run.contracts.store_format,
                evaluationContract=run.contracts.evaluation_contract,
            )
        capture = self._capture_of(run)
        if capture is None:
            raise ExperimentObjectivesUnavailableError(
                f"the objectives of run {run_id} are not compared here: the record of capture "
                f"{run.snapshot_id}, which the run names, cannot be read as that capture, so the "
                "currency of its amounts is not established. The run is shown and exported as "
                "it was stored",
                reasonCode="CURRENCY_NOT_ESTABLISHED",
                snapshotId=run.snapshot_id,
            )
        if capture.currency_code is None:
            if stores_an_amount(cases_of(view)):
                raise ExperimentObjectivesUnavailableError(
                    f"the objectives of run {run_id} are not compared here: capture "
                    f"{run.snapshot_id}, which the run was registered on, names no currency "
                    "while results of the run hold amounts, so the currency of those amounts "
                    "is not established. The run is shown and exported as it was stored",
                    reasonCode="CURRENCY_NOT_ESTABLISHED",
                    snapshotId=run.snapshot_id,
                )
            amounts = query.amounts()
            if amounts:
                raise ExperimentObjectivesUnavailableError(
                    f"this question is not answered for run {run_id}: capture "
                    f"{run.snapshot_id}, which the run was registered on, holds no economic "
                    "assumptions, so the run stores no amount and has no currency — and the "
                    f"question names {', '.join(amounts)}. A question without an amount (two "
                    "schedule objectives, a bound in days) is answered; the run is shown and "
                    "exported as it was stored",
                    reasonCode="ECONOMICS_NOT_CONFIGURED",
                    snapshotId=run.snapshot_id,
                    amounts=list(amounts),
                )
        return objectives_view(run, view, currency=capture.currency_code, query=query)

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

"""Design experiments against a mine (Phase 24C, rule 238): what is captured
of it, and how ONE candidate is designed again from what was kept.

Two things live here, and they never meet a mine at the same time.

:class:`DesignInputs` reads the ORIGINAL mine — and only reads it. One
lock-held observation of the five files a candidate is designed from:

    scenario.json            the document
    arrays.npz               the world arrays
    derived/world.json       the commit record that binds the two
    derived/layout_v2.json   the validated catalogue, with its certifications
    economics.json           the assumptions (when there are any)

each with the stat identity it had (size, modification time) and its bytes,
held against the rules every read of them is held against: the document is
the current schema (nothing is migrated), the world record names these very
revisions, the catalogue passes the artifact reader. Nothing downstream of
the catalogue is captured — a candidate's levels, network, production and
schedule are DESIGNED, never copied from the mine.

:class:`DesignWorkshop` never reads the original mine. For each candidate it
makes a private root, installs the kept bytes there WITH the modification
times they had (so every revision the files hold each other to is the
revision it was — the existing world guard and catalogue checks pass or
refuse exactly as they would in the mine), builds its OWN scenario store,
world, design and analysis services on that root, and calls the existing
operations in the order their dependency graph requires:

    activate → levels → network → capability → production → timeline
             → capture (rule 236) → evaluate at every factor 1

No request is sent to this server, no formula is repeated here, no setting
of the process is switched and nothing of the original is linked to: the
private root holds copies and is removed when the case ends. Between two
stages the run is asked whether it should stop.

A stage that fails is the ANSWER for that candidate (its stage and the code
of the refusal) and the other candidate is still designed. Kept bytes that
are not the bytes that were kept are not a candidate's failure: the run
stops (``ExperimentInputsDamagedError``) — both candidates share them.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import shutil
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError

from minegen.analysis.economics import EconomicsConfig
from minegen.analysis.evaluation import (
    EvaluationBudget,
    EvaluationBudgetExceededError,
    WhatIfFactors,
    WhatIfOutcome,
    evaluate_case,
)
from minegen.core.artifacts import (
    ARRAYS_FILE,
    LAYOUT_V2_ARTIFACT,
    LAYOUT_V2_SELECTED_ARTIFACT,
    SCENARIO_FILE,
)
from minegen.core.models import Scenario
from minegen.core.publication import publish_bytes
from minegen.core.revision import file_revision
from minegen.core.world_record import WORLD_RECORD_FILE
from minegen.experiments.design import (
    CANDIDATE_COUNT,
    DESIGN_KIND,
    CandidateCaseDefinition,
    CandidateFacts,
    CatalogueIdentity,
    DesignDefinition,
    Stage,
    eligibility_problems,
    is_directory_name,
)
from minegen.experiments.errors import (
    ExperimentInputsDamagedError,
    ExperimentStorageError,
    ExperimentStorageInsufficientError,
)
from minegen.experiments.ports import CandidateEvaluation
from minegen.experiments.records import (
    CandidateError,
    CandidateOption,
    CandidateProvenance,
    DesignCandidatesView,
    DesignCaptureRecord,
    DesignInputFile,
    ProducedArtifact,
    RunBudget,
    ScenarioFacts,
    StageRecord,
)
from minegen.services.analysis_service import AnalysisService
from minegen.services.artifact_errors import (
    ArtifactMalformedError,
    LayoutV2NotGeneratedError,
    ReadSnapshotChangedError,
)
from minegen.services.artifact_reader import (
    ArtifactReader,
    ArtifactSnapshot,
    FileObservation,
    StatObservation,
)
from minegen.services.design_service import DesignService
from minegen.services.scenario_service import ScenarioStore
from minegen.services.world_service import WorldService

__all__ = [
    "DESIGN_FILES",
    "CapturedDesign",
    "DesignInputs",
    "DesignWorkshop",
    "DesignWorkspace",
    "work_bytes_bound",
]

ECONOMICS_NAME: Final = "economics.json"
WORLD_NAME: Final = f"derived/{WORLD_RECORD_FILE}"
CATALOGUE_NAME: Final = f"derived/{LAYOUT_V2_ARTIFACT}"
#: the kept design inputs: (kind, place below the scenario directory)
DESIGN_FILES: Final[tuple[tuple[str, str], ...]] = (
    ("SCENARIO", SCENARIO_FILE),
    ("ARRAYS", ARRAYS_FILE),
    ("WORLD_RECORD", WORLD_NAME),
    ("CATALOGUE", CATALOGUE_NAME),
    ("ECONOMICS", ECONOMICS_NAME),
)
#: a candidate's private root holds the kept inputs and what its design
#: produces (measured on the reference Longhole mine: 13.0 MB of inputs, 16.1 MB
#: at the end). The bound leaves room for a design that produces more.
WORK_MARGIN_BYTES: Final = 32 * 1024 * 1024

Checkpoint = Callable[[str, int | None], None]


def work_bytes_bound(input_bytes: int) -> int:
    """A bound for the private working space ONE candidate needs."""
    return input_bytes + max(input_bytes // 2, WORK_MARGIN_BYTES)


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _code(err: BaseException) -> str:
    """What a refusal IS, for a record: the wire code the existing operation
    carries, else the name of the exception. Never its message — a message
    may hold a path of this machine."""
    code = getattr(err, "code", None)
    return code if isinstance(code, str) and code else type(err).__name__


# --------------------------------------------------------------------------- #
# the original mine: one observation, read only
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class CapturedDesign:
    """ONE observation of a mine's design inputs, validated."""

    scenario_id: str
    scenario_revision: str
    layout_revision: str
    #: (kind, observation) in the order of :data:`DESIGN_FILES`
    files: tuple[tuple[str, StatObservation], ...]
    #: SHA-256 of each present file's bytes, by name
    digests: dict[str, str]
    #: the kept bytes as one value: names, presence, sizes, SHA-256
    content_id: str
    total_bytes: int
    scenario: ScenarioFacts
    currency_code: str | None
    catalogue: CatalogueIdentity
    candidates: dict[str, CandidateFacts]
    winner_id: str | None
    #: why no candidate of this mine can be designed again here (empty: one can)
    unsupported: list[str]


class DesignInputs:
    """The design inputs of a mine, observed — never written."""

    def __init__(self, store: ScenarioStore, analysis: AnalysisService) -> None:
        self.store = store
        self.analysis = analysis
        self._reader = ArtifactReader(store)

    def capture(
        self,
        scenario_id: str,
        expected_scenario_revision: str | None = None,
        expected_layout_revision: str | None = None,
        *,
        with_arrays: bool = True,
    ) -> CapturedDesign:
        """Observe the five files under one lock hold and hold them against
        their rules. In this order, so that a refusal is the one a reader of
        the mine would get: the bound document read (404 / an older schema is
        refused, never migrated); the expected document revision; ONE
        observation of the files; the world guard on that observation; the
        catalogue through the artifact reader; the expected catalogue
        revision; the assumptions. ``with_arrays=False`` observes the world
        arrays by their identity only (a listing keeps nothing)."""
        scenario, revision = self.store.read_bound(scenario_id)
        if expected_scenario_revision is not None and revision != expected_scenario_revision:
            raise ReadSnapshotChangedError(
                scenario_id,
                f"scenario.json is at revision {revision}, "
                f"not the expected {expected_scenario_revision}",
            )
        names = [name for _kind, name in DESIGN_FILES]
        observed = self._reader.observe_with_stat(
            scenario_id, names, stat_only=() if with_arrays else (ARRAYS_FILE,)
        )
        by_name = dict(zip(names, observed, strict=True))
        document = by_name[SCENARIO_FILE]
        if document.revision != revision or document.data is None:
            raise ReadSnapshotChangedError(
                scenario_id, "scenario.json changed while the design inputs were captured"
            )
        if Scenario.model_validate(json.loads(document.data)) != scenario:
            raise ReadSnapshotChangedError(
                scenario_id, "scenario.json changed while the design inputs were captured"
            )
        world = by_name[WORLD_NAME]
        catalogue = by_name[CATALOGUE_NAME]
        snapshot = ArtifactSnapshot(
            scenario_id=scenario_id,
            scenario_revision=document.revision,
            arrays_revision=by_name[ARRAYS_FILE].revision,
            world_record=FileObservation(
                WORLD_RECORD_FILE, world.present, world.revision, world.data
            ),
            files={
                LAYOUT_V2_ARTIFACT: FileObservation(
                    LAYOUT_V2_ARTIFACT, catalogue.present, catalogue.revision, catalogue.data
                )
            },
        )
        # the SAME guard every read of a derived artifact passes: the world
        # is the committed generation of this very document
        self._reader.require_world(snapshot)
        read = self._reader.read(snapshot, LAYOUT_V2_ARTIFACT)
        if read.state == "ABSENT" or catalogue.revision is None or catalogue.data is None:
            raise LayoutV2NotGeneratedError(scenario_id)
        if read.error is not None:
            raise read.error
        assert read.raw is not None
        if expected_layout_revision is not None and catalogue.revision != expected_layout_revision:
            raise ReadSnapshotChangedError(
                scenario_id,
                f"layout_v2.json is at revision {catalogue.revision}, "
                f"not the expected {expected_layout_revision}",
            )
        economics = by_name[ECONOMICS_NAME]
        currency: str | None = None
        if economics.present:
            try:
                config = EconomicsConfig.model_validate(json.loads(economics.data or b""))
            except (ValueError, ValidationError) as err:
                raise ArtifactMalformedError(
                    ECONOMICS_NAME, "the assumptions do not validate"
                ) from err
            currency = config.currency_code
        digests = {
            name: hashlib.sha256(obs.data).hexdigest()
            for name, obs in by_name.items()
            if obs.data is not None
        }
        raw_document: Any = json.loads(document.data)
        mining = raw_document.get("mining") or {}
        fill = (mining.get("methodParameters") or {}).get("fillCycle") or {}
        candidates = _candidate_facts(read.raw)
        unsupported: list[str] = []
        if scenario.shafts.specs:
            unsupported.append(
                f"the scenario declares {len(scenario.shafts.specs)} shaft(s); a candidate's "
                "shaft stations and their network are not designed again here "
                "(SHAFTS_DECLARED)"
            )
        if read.raw.get("status") != "SUCCESS":
            unsupported.append(
                f"the catalogue's own status is {read.raw.get('status')!r} (CATALOGUE_NOT_SUCCESS)"
            )
        return CapturedDesign(
            scenario_id=scenario_id,
            scenario_revision=revision,
            layout_revision=catalogue.revision,
            files=tuple((kind, by_name[name]) for kind, name in DESIGN_FILES),
            digests=digests,
            content_id=_digest(
                [
                    [name, by_name[name].present, by_name[name].size, digests.get(name)]
                    for name in sorted(names)
                ]
            ),
            total_bytes=sum(obs.size or 0 for obs in observed if obs.present),
            scenario=ScenarioFacts(
                name=raw_document.get("name"),
                seed=raw_document.get("seed"),
                schema_version=raw_document.get("schemaVersion"),
                mining_method=mining.get("method"),
                fill_cycle_mode=fill.get("mode"),
            ),
            currency_code=currency,
            catalogue=CatalogueIdentity(
                layout_revision=catalogue.revision,
                sha256=digests[CATALOGUE_NAME],
                size=catalogue.size or 0,
                candidate_count=len(candidates),
                feasible_count=sum(1 for c in candidates.values() if c.status == "FEASIBLE"),
                winner_id=_text(read.raw.get("winnerId")),
            ),
            candidates=candidates,
            winner_id=_text(read.raw.get("winnerId")),
            unsupported=unsupported,
        )

    def verify_unmoved(self, captured: CapturedDesign) -> None:
        """Every observed file observed AGAIN, as the last thing before what
        was captured is recorded: a file that was written, removed or created
        since is ``ReadSnapshotChangedError`` and nothing is recorded."""
        state = self.analysis.observe_evaluation_sources(captured.scenario_id, [LAYOUT_V2_ARTIFACT])
        if state is None:
            raise ReadSnapshotChangedError(
                captured.scenario_id, "the scenario was removed while it was captured"
            )
        now = {
            SCENARIO_FILE: state.scenario_revision,
            ARRAYS_FILE: state.arrays_revision,
            WORLD_NAME: state.world_record.revision,
            CATALOGUE_NAME: state.files[0].revision,
            ECONOMICS_NAME: state.economics_file_revision,
        }
        for _kind, obs in captured.files:
            if now[obs.name] != obs.revision:
                raise ReadSnapshotChangedError(
                    captured.scenario_id,
                    f"{obs.name} changed while the design inputs were captured",
                )

    def selected_candidate(self, scenario_id: str) -> str | None:
        """The candidate selected in the mine NOW (``None``: none, or a
        selection that does not read as valid). A fact for a listing."""
        try:
            read = self._reader.optional(scenario_id, LAYOUT_V2_SELECTED_ARTIFACT)
        except Exception:
            return None
        if read is None or read.raw is None:
            return None
        return _text(read.raw.get("candidateId"))

    def candidates(self, scenario_id: str, budget: RunBudget) -> DesignCandidatesView:
        """What a design experiment could be defined on, for this mine now."""
        captured = self.capture(scenario_id, with_arrays=False)
        selected = self.selected_candidate(scenario_id)
        options = [
            CandidateOption(
                candidate_id=facts.candidate_id,
                status=facts.status,
                rank=facts.rank,
                family=facts.family,
                target_gradient=facts.target_gradient,
                eligible=not eligibility_problems(facts),
                reasons=eligibility_problems(facts),
                selected_in_source=facts.candidate_id == selected,
            )
            for facts in captured.candidates.values()
        ]
        # the catalogue's own order: its ranked candidates first, by rank
        options.sort(key=lambda o: (o.rank is None, o.rank or 0, o.candidate_id))
        reasons = list(captured.unsupported)
        if sum(1 for o in options if o.eligible) < CANDIDATE_COUNT:
            reasons.append(
                f"the catalogue holds fewer than {CANDIDATE_COUNT} candidates that are feasible, "
                "ranked and certified (TOO_FEW_CANDIDATES)"
            )
        return DesignCandidatesView(
            scenario_id=scenario_id,
            scenario_revision=captured.scenario_revision,
            layout_revision=captured.layout_revision,
            supported=not reasons,
            reasons=reasons,
            candidate_count=CANDIDATE_COUNT,
            winner_id=captured.winner_id,
            selected_candidate_id=selected,
            currency_code=captured.currency_code,
            input_bytes=captured.total_bytes,
            work_bytes_per_candidate=work_bytes_bound(captured.total_bytes),
            budget=budget,
            candidates=options,
        )


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _number(value: object) -> float | None:
    """A finite JSON number of a document, or nothing."""
    if type(value) not in (int, float):
        return None
    number = float(value)  # type: ignore[arg-type]
    return number if number == number and abs(number) != float("inf") else None


def _candidate_facts(catalogue: dict[str, Any]) -> dict[str, CandidateFacts]:
    """The candidates of a VALID catalogue document, as it records them —
    nothing is judged again: the status, the rank, the family, the gradient
    it was generated for, and whether its clearance record is there and
    satisfied."""
    out: dict[str, CandidateFacts] = {}
    rows = catalogue.get("candidates")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        candidate_id = _text(row.get("candidateId"))
        if candidate_id is None:
            continue
        parameters = row.get("parameters")
        gradient = parameters.get("targetGradient") if isinstance(parameters, dict) else None
        clearance = row.get("clearance")
        rank = row.get("rank")
        reasons = row.get("failureReasons")
        out[candidate_id] = CandidateFacts(
            candidate_id=candidate_id,
            status=str(row.get("status")),
            rank=rank if type(rank) is int else None,
            family=_text(row.get("family")),
            target_gradient=_number(gradient),
            certified=isinstance(clearance, dict) and clearance.get("satisfied") is True,
            failure_reasons=[str(r) for r in reasons] if isinstance(reasons, list) else [],
        )
    return out


def capture_record(
    captured: CapturedDesign, *, snapshot_id: str, captured_at: str
) -> DesignCaptureRecord:
    """The record of ONE capture: where each file came from (its revision and
    modification time in the mine, then) and what is kept of it."""
    files = [
        DesignInputFile.model_validate(
            {
                "name": obs.name,
                "kind": kind,
                "present": obs.present,
                "revision": obs.revision,
                "mtimeNs": obs.mtime_ns,
                "size": obs.size,
                "sha256": captured.digests.get(obs.name),
            }
        )
        for kind, obs in captured.files
    ]
    return DesignCaptureRecord(
        kind=DESIGN_KIND,
        snapshot_id=snapshot_id,
        captured_at=captured_at,
        scenario_id=captured.scenario_id,
        content_id=captured.content_id,
        total_bytes=captured.total_bytes,
        scenario=captured.scenario,
        currency_code=captured.currency_code,
        catalogue=captured.catalogue,
        files=files,
    )


def record_problems(record: DesignCaptureRecord) -> list[str]:
    """Why the files a capture record lists are not design inputs: exactly
    one of each kind under its own name, the three a design cannot do without
    present, and every present one kept with its identity."""
    problems: list[str] = []
    if not is_directory_name(record.scenario_id):
        # the id names the directory a candidate is designed in, below a
        # private root: an id with a separator would name a place outside it
        problems.append(f"the scenario id {record.scenario_id!r} is not the name of a scenario")
        return problems
    listed = [(f.kind, f.name) for f in record.files]
    if sorted(listed) != sorted(DESIGN_FILES):
        problems.append("the record does not list exactly the five design input files")
        return problems
    for f in record.files:
        if f.kind != "ECONOMICS" and not f.present:
            problems.append(f"{f.name} was not there when the inputs were captured")
        if f.present and (
            f.sha256 is None or f.size is None or f.mtime_ns is None or f.revision is None
        ):
            problems.append(f"{f.name} is recorded without its kept bytes or its identity")
    return problems


# --------------------------------------------------------------------------- #
# the private roots of design runs
# --------------------------------------------------------------------------- #
class DesignWorkspace:
    """The directory design runs work in: ``<root>/<runId>/<nnnn>-<token>/`` —
    one private root per case, made when the case starts and removed when it
    ends. It holds copies only; no record lives here and nothing of a mine.

    It never touches anything outside ``root``: every path is built from a
    checked run identifier and an ordinal below it, and ``root`` itself may
    not be a symbolic link."""

    def __init__(self, root: Path, *, min_free_bytes: int = 0) -> None:
        self.root = root
        self.min_free_bytes = min_free_bytes

    def _run_dir(self, run_id: str) -> Path:
        if len(run_id) != 16 or any(c not in "0123456789abcdef" for c in run_id):
            raise ValueError("a work directory is named by a run identifier")
        if self.root.is_symlink():
            raise OSError("the work root of design runs is a symbolic link")
        return self.root / run_id

    def free_bytes(self) -> int:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            return shutil.disk_usage(self.root).free
        except OSError as err:
            # not a directory, not writable, gone: the same typed failure the
            # experiment store answers for a directory of its own
            raise ExperimentStorageError(
                f"the work directory of design runs cannot be used ({type(err).__name__})"
            ) from err

    def require_space(self, needed: int) -> None:
        """Enough room for ``needed`` bytes beside the reserve, or the typed
        refusal — decided BEFORE a case writes anything."""
        free = self.free_bytes()
        if free - needed < self.min_free_bytes:
            raise ExperimentStorageInsufficientError(
                f"the work directory of design runs has {free} bytes free; a candidate needs "
                f"about {needed} and {self.min_free_bytes} stay in reserve",
                freeBytes=free,
                neededBytes=needed,
                reserveBytes=self.min_free_bytes,
            )

    def make(self, run_id: str, ordinal: int) -> Path:
        """A NEW private root for one case of one run."""
        parent = self._run_dir(run_id)
        parent.mkdir(parents=True, exist_ok=True)
        path = parent / f"{ordinal:04d}-{secrets.token_hex(4)}"
        path.mkdir()
        return path

    def remove(self, path: Path) -> bool:
        """Remove one private root (and the run's directory once it is
        empty). Returns whether it is gone. A root that cannot be removed is
        left where it is — nothing else is touched for it."""
        if path.parent.parent != self.root or path.is_symlink():
            return False
        shutil.rmtree(path, ignore_errors=True)
        with contextlib.suppress(OSError):
            path.parent.rmdir()  # only when empty
        return not path.exists()

    def sweep(self, keep: Sequence[str] = ()) -> list[str]:
        """Remove what runs that are OVER left behind — every run directory
        but those of ``keep`` (the runs this process holds). Called only by
        the process that owns the experiment store, after it has ended the
        runs a dead process left: nobody else is working in what it removes.
        Returns the run identifiers whose directory could not be removed."""
        left: list[str] = []
        if self.root.is_symlink() or not self.root.is_dir():
            return left
        for entry in sorted(self.root.iterdir()):
            if entry.name in keep or entry.is_symlink() or not entry.is_dir():
                continue
            shutil.rmtree(entry, ignore_errors=True)
            if entry.exists():
                left.append(entry.name)
        return left


# --------------------------------------------------------------------------- #
# one candidate, designed again
# --------------------------------------------------------------------------- #
class _StageFailedError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _succeeded(payload: Any, stage: str) -> Any:
    """A generated payload that is a SUCCESS — a persisted ``FAILED`` payload
    is a legitimate answer of the operation and is not designed further on."""
    status = getattr(payload, "status", None)
    if status not in (None, "SUCCESS"):
        raise _StageFailedError(f"{stage}_{status}")
    return payload


class DesignWorkshop:
    """Designs the candidates of ONE design experiment again, each in a
    private root, from the kept inputs of that experiment."""

    def __init__(
        self,
        record: DesignCaptureRecord,
        definition: DesignDefinition,
        read_blob: Callable[[str, int, str], bytes],
        workspace: DesignWorkspace,
        *,
        checkpoint: Checkpoint | None = None,
    ) -> None:
        self.record = record
        self.definition = definition
        self._read_blob = read_blob
        self.workspace = workspace
        self._checkpoint: Checkpoint = checkpoint or (lambda _name, _ordinal: None)

    def verify_inputs(self) -> None:
        """Every kept file is still the bytes that were kept — asked ONCE,
        before the first candidate: damaged inputs end the run, they are not
        a candidate's failure."""
        problems = record_problems(self.record)
        if problems:
            raise ExperimentInputsDamagedError(
                "the record of the kept design inputs is not one: " + "; ".join(problems)
            )
        for f in self.record.files:
            if f.present and f.sha256 is not None and f.size is not None:
                self._read_blob(f.sha256, f.size, f.name)

    # -- the stages ------------------------------------------------------------ #

    def _restore(self, scenario_dir: Path) -> None:
        """The kept bytes, each under its name and with the modification time
        it had in the mine — so each IS the revision it was, and the files
        hold each other to those revisions exactly as they did. Every file
        is written INSIDE ``scenario_dir`` (a name of the record is never a
        way out of it)."""
        inside = scenario_dir.resolve()
        for f in self.record.files:
            if not f.present or f.sha256 is None or f.size is None or f.mtime_ns is None:
                continue
            data = self._read_blob(f.sha256, f.size, f.name)
            path = scenario_dir.joinpath(*f.name.split("/"))
            if not path.resolve().is_relative_to(inside):
                raise ExperimentInputsDamagedError(
                    f"the kept design inputs name {f.name!r}, which is no file of a scenario"
                )
            path.parent.mkdir(parents=True, exist_ok=True)
            publish_bytes(path, data)
            os.utime(path, ns=(f.mtime_ns, f.mtime_ns))
            if file_revision(path) != f.revision:
                raise _StageFailedError("WORK_ROOT_KEEPS_NO_MODIFICATION_TIME")

    def design(
        self,
        run_id: str,
        case: CandidateCaseDefinition,
        *,
        budget: EvaluationBudget,
        stop: Callable[[], bool],
        stage: Callable[[Stage], None],
    ) -> CandidateEvaluation:
        scenario_id = self.record.scenario_id
        stages: list[StageRecord] = []
        outcome: WhatIfOutcome | None = None
        error: CandidateError | None = None
        content_id: str | None = None
        stopped = False
        root: Path | None = None
        reader: ArtifactReader | None = None
        produced: list[ProducedArtifact] = []
        work_bytes: int | None = None
        removed = True

        def run(name: Stage, call: Callable[[], Any]) -> Any:
            stage(name)
            self._checkpoint(f"stage_{name}", case.ordinal)
            t0 = time.perf_counter()
            try:
                value = call()
            except BaseException:
                stages.append(
                    StageRecord(
                        stage=name, status="FAILED", seconds=round(time.perf_counter() - t0, 6)
                    )
                )
                raise
            stages.append(
                StageRecord(
                    stage=name, status="COMPLETED", seconds=round(time.perf_counter() - t0, 6)
                )
            )
            return value

        at: Stage = "RESTORE"
        try:
            self.workspace.require_space(work_bytes_bound(self.record.total_bytes))
            root = self.workspace.make(run_id, case.ordinal)
            scenarios = root / "scenarios"
            # the scenario is a directory of its own name DIRECTLY below the
            # private root's store — never a path that leads out of it (the
            # id is a stored value: it is checked here, where it becomes a path)
            if not is_directory_name(scenario_id) or (scenarios / scenario_id).parent != scenarios:
                raise ExperimentInputsDamagedError(
                    f"the kept design inputs name scenario {scenario_id!r}, which is not the "
                    "name of a scenario"
                )
            store = ScenarioStore(scenarios)
            reader = ArtifactReader(store)
            worlds = WorldService(store)
            design = DesignService(store, worlds)
            analysis = AnalysisService(store)
            candidate_id = case.candidate_id

            def activate() -> None:
                design.activate_layout_candidate(scenario_id, candidate_id)
                # what was activated IS this candidate, and nothing else is active
                selected = design.layout_selected(scenario_id)
                source = design.ramp_source(scenario_id)
                design.level_accesses(scenario_id)  # the co-published half, validated
                if (
                    selected.get("candidateId") != candidate_id
                    or source.get("activeSource") != "LAYOUT_V2"
                    or source.get("available") is not True
                ):
                    raise _StageFailedError("CANDIDATE_NOT_ACTIVE")

            steps: tuple[tuple[Stage, Callable[[], Any]], ...] = (
                ("RESTORE", lambda: self._restore(scenarios / scenario_id)),
                ("ACTIVATE", activate),
                ("LEVELS", lambda: _succeeded(design.generate_levels(scenario_id), "LEVELS")),
                ("NETWORK", lambda: _succeeded(design.generate_network(scenario_id), "NETWORK")),
                (
                    "CAPABILITY",
                    lambda: _succeeded(design.generate_capability_graph(scenario_id), "CAPABILITY"),
                ),
                (
                    "PRODUCTION",
                    lambda: _succeeded(design.generate_production(scenario_id), "PRODUCTION"),
                ),
                (
                    "TIMELINE",
                    lambda: _succeeded(design.generate_timeline(scenario_id), "TIMELINE"),
                ),
            )
            for name, call in steps:
                if stop():
                    stopped = True
                    break
                at = name
                run(name, call)
            if not stopped and not stop():
                at = "CAPTURE"
                snapshot = run("CAPTURE", lambda: analysis.capture_evaluation(scenario_id))
                content_id = snapshot.content_id()
                at = "EVALUATE"
                outcome = run(
                    "EVALUATE", lambda: evaluate_case(snapshot, WhatIfFactors(), budget=budget)
                )
            elif not stopped:
                stopped = True
        except ExperimentInputsDamagedError:
            raise  # the kept inputs are both candidates': the run stops
        except EvaluationBudgetExceededError as err:
            error = CandidateError(
                code="EVALUATION_BUDGET_EXCEEDED",
                stage="BUDGET",
                needed=err.needed,
                limit=err.limit,
            )
        except _StageFailedError as err:
            error = CandidateError(code=err.code, stage=at)
        except Exception as err:
            error = CandidateError(code=_code(err), stage=at)
        finally:
            if root is not None:
                if reader is not None:
                    with contextlib.suppress(Exception):
                        produced, work_bytes = _produced(
                            reader, scenario_id, self.record.total_bytes
                        )
                self._checkpoint("before_cleanup", case.ordinal)
                removed = self.workspace.remove(root)
        return CandidateEvaluation(
            outcome=None if stopped else outcome,
            error=None if stopped else error,
            stages=tuple(stages),
            provenance=CandidateProvenance(
                design_inputs_id=self.definition.design_inputs_id,
                catalogue_sha256=self.definition.catalogue.sha256,
                procedure=self.definition.procedure,
                evaluation_content_id=content_id,
                timeline_built_in_design=any(
                    s.stage == "TIMELINE" and s.status == "COMPLETED" for s in stages
                ),
                artifacts=produced,
                work_bytes=work_bytes,
                work_root_removed=removed,
            ),
            stopped=stopped,
        )


def _produced(
    reader: ArtifactReader, scenario_id: str, input_bytes: int
) -> tuple[list[ProducedArtifact], int]:
    """What a candidate's design left in its private root: the derived files
    the design PRODUCED (every registered artifact that is there, but the
    restored catalogue), observed by the reader of that private store — the
    one reader of derived files — and the bytes the root holds with them."""
    restored = {name.rpartition("/")[2] for _kind, name in DESIGN_FILES}
    produced: list[ProducedArtifact] = []
    total = input_bytes
    snapshot = reader.snapshot(scenario_id)
    for name in sorted(snapshot.files):
        observed = snapshot.files[name]
        if not observed.present or observed.data is None or name in restored:
            continue
        total += len(observed.data)
        produced.append(
            ProducedArtifact(
                name=f"derived/{name}",
                size=len(observed.data),
                sha256=hashlib.sha256(observed.data).hexdigest(),
            )
        )
    return produced, total

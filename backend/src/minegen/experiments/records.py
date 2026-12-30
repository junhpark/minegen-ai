"""What an experiment keeps, and what a request for it answers (Phase 24,
rule 237). Documents only — nothing here reads or writes one.

Kept (each carries ``formatVersion``; a record of another format is not read
as this one):

* :class:`SnapshotRecord` — ONE capture of a mine: where every observed file
  came from (its revision in the mine, then), what was kept of it (size and
  SHA-256 of the kept bytes) and the identity of the captured content. Two
  captures of the same content are two records over the same kept bytes: the
  CONTENT identifier says what was evaluated, the record says where and when
  it was observed;
* :class:`ExperimentRecord` — the normalized definition on one snapshot;
* :class:`RunRecord` — a run as it was registered (never changed afterwards),
  :class:`RunProgress` — where a run that has not ended is (replaced as it
  moves), :class:`CaseResult` — one case as it came out (published once),
  :class:`RunFinal` — how a run ended (published LAST; a run is over exactly
  when this record exists).

A record NAMES the records it belongs with, and an identifier alone is not
proof of that (PR #69 review 69-02 / 69-03): an experiment carries the digest
of the capture record it was defined on and of its own definition, and a run
carries a COPY of the definition it was registered with beside the capture,
the content and the scenario it was registered on — what a run computed is
read from the run, never from a definition that may have changed since.
``experiments/integrity.py`` is the one place that holds them against each
other.

Phase 24C (rule 238) added a SECOND KIND of experiment beside the what-if:
a design experiment (``LAYOUT_CANDIDATE``), whose cases are two candidates of
one layout catalogue, each designed again from kept design inputs. It has its
own definition (``design.DesignDefinition``), its own capture record
(:class:`DesignCaptureRecord` — five files, each with the modification time
it had in the mine) and its own case result (:class:`CandidateCaseResult` —
the candidate, its stages, what it was computed from). The records of a
WHAT-IF are exactly what PR #69 wrote: no field was added to any of them, so
a what-if record written then reads, and writes back, byte for byte, and
every digest is the digest it was. A record says of which kind it is
(``definition.kind``; a capture and a result carry ``kind`` only when they
are a design's), and a reader that does not know a kind reads nothing of it.

Three kinds of status are kept apart everywhere: the status of a RUN
(``RunStatus``), whether a CASE was executed (``COMPLETED`` — there is an
outcome; ``ERROR`` — the run failed to produce one; ``NOT_RUN``), and the
status of an EVALUATION, which is the outcome's own (``AVAILABLE`` /
``NOT_AVAILABLE`` / ``FAILED``) and is never rewritten here.
"""

from __future__ import annotations

from typing import Annotated, Final, Literal

from pydantic import Field

from minegen.analysis.evaluation import (
    EvaluationProvenance,
    ObservedFile,
    WhatIfOutcome,
)
from minegen.core.models import ApiModel
from minegen.experiments.definitions import ExperimentDefinition
from minegen.experiments.design import (
    DESIGN_INPUTS_FORMAT,
    CatalogueIdentity,
    DesignDefinition,
    Stage,
)

__all__ = [
    "STORE_FORMAT",
    "TERMINAL_STATUSES",
    "AnyCaseResult",
    "BaselineDifference",
    "CandidateCaseResult",
    "CandidateCaseView",
    "CandidateError",
    "CandidateOption",
    "CandidateProvenance",
    "Capture",
    "CaseError",
    "CaseResult",
    "CaseView",
    "Contracts",
    "Counts",
    "Definition",
    "DesignCandidatesView",
    "DesignCaptureRecord",
    "DesignInputFile",
    "DesignRunFacts",
    "DesignRunView",
    "ExperimentPage",
    "ExperimentRecord",
    "ExperimentSummary",
    "ExperimentView",
    "FileRevision",
    "FinalCase",
    "InputFile",
    "InputsState",
    "IntegrityState",
    "Limits",
    "NewRuns",
    "ProducedArtifact",
    "ProvenanceRecord",
    "RequestIdentity",
    "RunBudget",
    "RunCurrent",
    "RunFinal",
    "RunProgress",
    "RunRecord",
    "RunRequest",
    "RunSummary",
    "RunView",
    "ScenarioFacts",
    "SnapshotRecord",
    "SourceDifference",
    "SourceRelation",
    "SourceRevisions",
    "StageRecord",
    "Units",
    "provenance_of",
    "provenance_record",
]

STORE_FORMAT: Final = "experiment-store-v1"
Format = Literal["experiment-store-v1"]

RunStatus = Literal["QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"]
FinalStatus = Literal["SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"]
TERMINAL_STATUSES: Final[frozenset[str]] = frozenset(
    {"SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"}
)
#: why a run ended as it did, beside what its cases say
ReasonCode = Literal[
    "CANCELLED_BY_REQUEST",
    "NO_VALID_RESULT",
    "INPUTS_DAMAGED",
    "PROCESS_INTERRUPTED",
    "SERVER_STOPPED",
    "STORAGE_FAILED",
    "INTERNAL_ERROR",
]
EvaluationStatus = Literal["AVAILABLE", "NOT_AVAILABLE", "FAILED"]


#: a definition of either kind; a record says which by its ``kind``. A what-if
#: definition is exactly the record PR #69 wrote — nothing is added to it
Definition = Annotated[ExperimentDefinition | DesignDefinition, Field(discriminator="kind")]


# --------------------------------------------------------------------------- #
# the captured inputs
# --------------------------------------------------------------------------- #
class FileRevision(ApiModel):
    name: str
    present: bool
    revision: str | None


class ProvenanceRecord(ApiModel):
    """``EvaluationProvenance`` as a document: where a snapshot came from."""

    scenario_id: str
    scenario_revision: str
    arrays_revision: str | None
    world_record: FileRevision
    files: list[FileRevision]
    economics_file_revision: str | None
    economics_revision: str | None
    world_generated: bool
    active_ramp_source: str | None


def provenance_record(p: EvaluationProvenance) -> ProvenanceRecord:
    return ProvenanceRecord(
        scenario_id=p.scenario_id,
        scenario_revision=p.scenario_revision,
        arrays_revision=p.arrays_revision,
        world_record=FileRevision(
            name=p.world_record.name,
            present=p.world_record.present,
            revision=p.world_record.revision,
        ),
        files=[FileRevision(name=f.name, present=f.present, revision=f.revision) for f in p.files],
        economics_file_revision=p.economics_file_revision,
        economics_revision=p.economics_revision,
        world_generated=p.world_generated,
        active_ramp_source=p.active_ramp_source,
    )


def provenance_of(record: ProvenanceRecord) -> EvaluationProvenance:
    return EvaluationProvenance(
        scenario_id=record.scenario_id,
        scenario_revision=record.scenario_revision,
        arrays_revision=record.arrays_revision,
        world_record=ObservedFile(
            record.world_record.name, record.world_record.present, record.world_record.revision
        ),
        files=tuple(ObservedFile(f.name, f.present, f.revision) for f in record.files),
        economics_file_revision=record.economics_file_revision,
        economics_revision=record.economics_revision,
        world_generated=record.world_generated,
        active_ramp_source=record.active_ramp_source,
    )


class InputFile(ApiModel):
    """One observed file: where it came from, and what is kept of it."""

    name: str
    kind: Literal["SCENARIO", "WORLD_RECORD", "DERIVED", "ECONOMICS"]
    #: whether the file was there when the mine was captured
    present: bool
    #: its revision in the mine at that moment (``None``: not there)
    revision: str | None
    #: the kept bytes — ``None`` when nothing is kept (not there, or there and
    #: unreadable at the capture)
    size: int | None
    sha256: str | None


class SourceRevisions(ApiModel):
    """The five revisions a what-if response shows as its ``sources``."""

    scenario_revision: str
    network_revision: str | None
    production_revision: str | None
    timeline_revision: str | None
    economics_revision: str | None


class ScenarioFacts(ApiModel):
    """What the captured scenario document says about itself (for a reader of
    the record; the document itself is among the kept files)."""

    name: str | None
    seed: int | None
    schema_version: int | None
    mining_method: str | None
    fill_cycle_mode: str | None


class SnapshotRecord(ApiModel):
    format_version: Format = STORE_FORMAT
    snapshot_id: str
    captured_at: str
    #: the id the scenario was captured under
    scenario_id: str
    #: what was captured, whatever file, time or place it was read from
    #: (``EvaluationSnapshot.content_id()``)
    content_id: str
    #: the kept bytes as one value: name, presence, size and SHA-256 of every
    #: file. Equal for two records exactly when they keep the same bytes
    inputs_digest: str
    total_bytes: int
    provenance: ProvenanceRecord
    sources: SourceRevisions
    scenario: ScenarioFacts
    currency_code: str | None
    files: list[InputFile]


class DesignInputFile(ApiModel):
    """One file of the kept DESIGN inputs: where it came from, the stat
    identity it had there, and what is kept of it."""

    #: its place below the scenario directory (``derived/…`` for the two
    #: derived ones)
    name: str
    kind: Literal["SCENARIO", "ARRAYS", "WORLD_RECORD", "CATALOGUE", "ECONOMICS"]
    present: bool
    #: its revision in the mine at the capture (``None``: not there)
    revision: str | None
    #: its modification time in the mine, in nanoseconds — a restore installs
    #: the kept bytes with THIS time, so every revision the kept files hold
    #: each other to (the world record names the document's and the arrays')
    #: is the revision it was
    mtime_ns: int | None
    size: int | None
    sha256: str | None


class DesignCaptureRecord(ApiModel):
    """ONE capture of the inputs a layout candidate is designed again from
    (rule 238): the scenario document, the world arrays and their commit
    record, the Layout V2 catalogue with its certifications, and the
    assumptions — nothing downstream of the catalogue. ``contentId`` is the
    kept bytes as one value (names, presence, sizes, SHA-256): two captures
    of the same inputs share the kept bytes and each is its own record."""

    format_version: Format = STORE_FORMAT
    kind: Literal["LAYOUT_CANDIDATE"]
    inputs_format: Literal["design-inputs-v1"] = DESIGN_INPUTS_FORMAT
    snapshot_id: str
    captured_at: str
    scenario_id: str
    content_id: str
    total_bytes: int
    scenario: ScenarioFacts
    currency_code: str | None
    catalogue: CatalogueIdentity
    files: list[DesignInputFile]


#: the record of a capture of either kind
Capture = SnapshotRecord | DesignCaptureRecord


# --------------------------------------------------------------------------- #
# the experiment
# --------------------------------------------------------------------------- #
class Contracts(ApiModel):
    """Three versions that move for three different reasons: how records are
    stored, what an evaluation MEANS, and which code computed it."""

    store_format: str
    evaluation_contract: str
    #: the commit of the code (``None``: not known to this build)
    engine_sha: str | None


class RequestIdentity(ApiModel):
    #: SHA-256 of the request key in its scope (``None``: no key was sent)
    key_digest: str | None
    #: SHA-256 of the normalized request
    request_digest: str


class Units(ApiModel):
    time: Literal["d"] = "d"
    #: ISO 4217 code of the assumptions (``None``: no assumptions captured)
    currency: str | None
    irr: Literal["FRACTION_PER_YEAR"] = "FRACTION_PER_YEAR"
    factor: Literal["MULTIPLIER"] = "MULTIPLIER"


class Limits(ApiModel):
    max_cases: int
    case_count: int
    #: the kept input bytes this experiment refers to
    input_bytes: int
    #: what one run is expected to add (a bound, from the case count)
    estimated_run_bytes: int


class ExperimentRecord(ApiModel):
    format_version: Format = STORE_FORMAT
    experiment_id: str
    scenario_id: str
    snapshot_id: str
    #: SHA-256 of the canonical record of THAT capture: the capture this
    #: experiment was defined on is that record and no other — not another
    #: mine's, not this mine's at another revision, not a second capture
    snapshot_digest: str
    #: the content identifier of that snapshot (repeated here for a listing)
    content_id: str
    created_at: str
    definition: Definition
    #: SHA-256 of the canonical definition, as it was normalized
    definition_digest: str
    units: Units
    limits: Limits
    contracts: Contracts
    request: RequestIdentity


# --------------------------------------------------------------------------- #
# a run
# --------------------------------------------------------------------------- #
class RunRequest(ApiModel):
    #: a run that has ENDED, to be run again in full as a new run
    retry_of: str | None = None


class RunBudget(ApiModel):
    """How much a run may compute, decided when it is registered.

    The unit is the CASHFLOW BUCKET — the one quantity of an evaluation that
    grows without bound with a schedule-rate factor, and known before the
    ledger is built. A case that needs more than ``perCase``, or more than is
    left of ``perRun``, is not evaluated: it is an ERROR with the reason
    (``EVALUATION_BUDGET_EXCEEDED``) and the run goes on with the next case.
    The factor range of a what-if — (0, 10] — is not narrowed by it."""

    unit: Literal["CASHFLOW_BUCKETS"] = "CASHFLOW_BUCKETS"
    per_case: int
    per_run: int


class RunRecord(ApiModel):
    format_version: Format = STORE_FORMAT
    run_id: str
    experiment_id: str
    #: what the run was registered ON: the scenario, the capture (its
    #: identifier and the digest of its record) and the captured content
    scenario_id: str
    snapshot_id: str
    snapshot_digest: str
    content_id: str
    parent_run_id: str | None
    created_at: str
    case_count: int
    #: the definition the run was registered WITH — a copy, never a reference:
    #: every result of this run is a result of one of THESE cases
    definition: Definition
    definition_digest: str
    budget: RunBudget
    contracts: Contracts
    request: RequestIdentity


class RunProgress(ApiModel):
    format_version: Format = STORE_FORMAT
    status: Literal["QUEUED", "RUNNING"]
    started_at: str | None
    cancel_requested_at: str | None
    #: cases whose result is published
    completed: int
    #: the case being evaluated now
    current_ordinal: int | None
    updated_at: str
    #: the server process that holds the run
    owner: str


class CaseError(ApiModel):
    """Why the RUN produced no outcome for a case — a code and a stage, never
    a message of the exception (it may hold a path) and never a traceback."""

    code: str
    #: BUDGET: the case was not evaluated because it needs more than the run
    #: may compute (``code`` is ``EVALUATION_BUDGET_EXCEEDED``)
    stage: Literal["EVALUATION", "BUDGET"]
    #: BUDGET only: what the case needs and what it was allowed, in the unit
    #: of the run's budget, and which of the two limits refused it
    needed: int | None = None
    limit: int | None = None
    scope: Literal["CASE", "RUN"] | None = None


class CaseResult(ApiModel):
    format_version: Format = STORE_FORMAT
    experiment_id: str
    run_id: str
    case_id: str
    ordinal: int
    label: str | None
    factors: dict[str, float]
    baseline: bool
    execution: Literal["COMPLETED", "ERROR"]
    #: what the evaluation answered, as it answered it (``None`` on ERROR)
    outcome: WhatIfOutcome | None
    error: CaseError | None
    #: what the case computed, in the unit of the run's budget (0: it built
    #: no cashflow ledger — no assumptions, or it was refused before)
    work_units: int
    started_at: str
    finished_at: str
    seconds: float


class StageRecord(ApiModel):
    """One stage of one candidate, as it went."""

    stage: Stage
    status: Literal["COMPLETED", "FAILED"]
    seconds: float


class CandidateError(ApiModel):
    """Why the RUN produced no outcome for a candidate: the stage it stopped
    at and a code — the code of the refusal the existing operation answered
    (or the name of its exception), never its message and never a traceback."""

    code: str
    #: BUDGET: the evaluation was refused by the run's budget; WORKSPACE: the
    #: private root of the case could not be made
    stage: Stage | Literal["BUDGET", "WORKSPACE"]
    needed: int | None = None
    limit: int | None = None
    scope: Literal["CASE", "RUN"] | None = None


class ProducedArtifact(ApiModel):
    """A file a candidate's design produced in its private root — gone with
    that root; the name, size and SHA-256 say what it was."""

    name: str
    size: int
    sha256: str


class CandidateProvenance(ApiModel):
    """What one candidate's numbers were computed FROM: the kept design
    inputs and catalogue (the same for both candidates of an experiment) and
    the mine that was designed from them for THIS candidate."""

    design_inputs_id: str
    catalogue_sha256: str
    procedure: str
    #: ``EvaluationSnapshot.content_id()`` of the regenerated mine — what the
    #: evaluation read, whatever file or time it was read from (``None``: the
    #: design did not get that far)
    evaluation_content_id: str | None
    #: the schedule was built in the design stage of this candidate. The
    #: outcome's ``scheduleRebuilt: false`` says only that the evaluation at
    #: every factor 1 built none AGAIN
    timeline_built_in_design: bool
    artifacts: list[ProducedArtifact]
    #: the bytes of the private root when the case ended
    work_bytes: int | None
    #: the private root is gone. ``False``: it could not be removed (said in
    #: a warning of the run; nothing of a mine or a record is touched for it)
    work_root_removed: bool


class CandidateCaseResult(ApiModel):
    format_version: Format = STORE_FORMAT
    kind: Literal["LAYOUT_CANDIDATE"]
    experiment_id: str
    run_id: str
    case_id: str
    ordinal: int
    label: str | None
    candidate_id: str
    baseline: bool
    execution: Literal["COMPLETED", "ERROR"]
    #: the evaluation of the regenerated mine at every factor 1, as it
    #: answered (``None`` on ERROR)
    outcome: WhatIfOutcome | None
    error: CandidateError | None
    work_units: int
    stages: list[StageRecord]
    provenance: CandidateProvenance
    started_at: str
    finished_at: str
    seconds: float


#: the stored result of a case of either kind
AnyCaseResult = CaseResult | CandidateCaseResult


class BaselineDifference(ApiModel):
    """A case against the baseline OF THE SAME RUN: plain subtraction
    (case − baseline) of two stored numbers. ``None`` where either side has
    no number, with the reason once."""

    baseline_case_id: str
    basis: Literal["CASE_MINUS_BASELINE"] = "CASE_MINUS_BASELINE"
    planning_npv: float | None
    undiscounted_net_cashflow: float | None
    mine_duration_days: float | None
    first_production_day: float | None
    end_day: float | None
    planning_irr_annual_rate: float | None
    #: why every difference is ``None`` (``None`` when at least the inputs of
    #: a difference exist on both sides)
    reason: str | None


class FinalCase(ApiModel):
    case_id: str
    ordinal: int
    execution: Literal["COMPLETED", "ERROR", "NOT_RUN"]
    evaluation_status: EvaluationStatus | None
    #: the published result: its name inside the run, size and SHA-256
    file: str | None
    size: int | None
    sha256: str | None
    difference: BaselineDifference | None


class Counts(ApiModel):
    """``total`` is the sum of the other five, always."""

    total: int
    available: int
    not_available: int
    evaluation_failed: int
    execution_errors: int
    not_run: int


class RunFinal(ApiModel):
    format_version: Format = STORE_FORMAT
    experiment_id: str
    run_id: str
    status: FinalStatus
    reason_code: ReasonCode | None
    reason: str | None
    started_at: str | None
    finished_at: str
    cancel_requested_at: str | None
    #: how often the evaluation was called by this run (``None``: the process
    #: that ran it ended before it could say)
    evaluations: int | None
    #: what the published cases computed together, in the unit of the budget
    work_units: int
    counts: Counts
    baseline_case_id: str
    cases: list[FinalCase]


# --------------------------------------------------------------------------- #
# what a request answers
# --------------------------------------------------------------------------- #
class CaseView(ApiModel):
    case_id: str
    ordinal: int
    label: str | None
    factors: dict[str, float]
    baseline: bool
    #: PENDING: the run has not come to it; DAMAGED: its stored result cannot
    #: be read as what was published — no number of it is shown
    execution: Literal["COMPLETED", "ERROR", "NOT_RUN", "PENDING", "DAMAGED"]
    outcome: WhatIfOutcome | None
    error: CaseError | None
    difference: BaselineDifference | None
    #: what the case computed, in the unit of the run's budget
    work_units: int | None
    started_at: str | None
    finished_at: str | None
    #: what is wrong with a DAMAGED result
    problem: str | None = None


class CandidateCaseView(ApiModel):
    case_id: str
    ordinal: int
    label: str | None
    candidate_id: str
    #: the catalogue's rank, family and gradient of the candidate, as they
    #: were when the run was registered
    rank: int | None
    family: str | None
    target_gradient: float | None
    baseline: bool
    execution: Literal["COMPLETED", "ERROR", "NOT_RUN", "PENDING", "DAMAGED"]
    outcome: WhatIfOutcome | None
    error: CandidateError | None
    difference: BaselineDifference | None
    work_units: int | None
    stages: list[StageRecord] | None
    provenance: CandidateProvenance | None
    started_at: str | None
    finished_at: str | None
    problem: str | None = None


class RunSummary(ApiModel):
    run_id: str
    status: RunStatus
    reason_code: ReasonCode | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    parent_run_id: str | None
    counts: Counts


class RunView(ApiModel):
    experiment_id: str
    run_id: str
    #: what THIS RUN was registered on — from the record of the run, whatever
    #: the record of the experiment says today
    scenario_id: str
    snapshot_id: str
    content_id: str
    status: RunStatus
    reason_code: ReasonCode | None
    reason: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    cancel_requested: bool
    cancel_requested_at: str | None
    parent_run_id: str | None
    #: while a run has not ended, ``notRun`` counts the cases still ahead
    counts: Counts
    evaluations: int | None
    budget: RunBudget
    #: what the published cases computed together so far
    work_units: int
    baseline_case_id: str
    contracts: Contracts
    cases: list[CaseView]
    #: what a reader has to know before trusting the numbers above
    warnings: list[str]


class RunCurrent(ApiModel):
    """The case a run that has not ended is working on NOW, as the process
    that holds the run says it — never stored, and absent when no process
    here holds the run."""

    ordinal: int
    case_id: str
    candidate_id: str
    stage: Stage | None


class DesignRunFacts(ApiModel):
    design_inputs_id: str
    catalogue: CatalogueIdentity
    procedure: str


class DesignRunView(RunView):
    """A run of a design experiment: everything a run answers, and beside it
    the candidate of each case, its stages and what it was computed from."""

    kind: Literal["LAYOUT_CANDIDATE"] = "LAYOUT_CANDIDATE"
    cases: list[CandidateCaseView]  # type: ignore[assignment]
    current: RunCurrent | None
    design: DesignRunFacts


class SourceDifference(ApiModel):
    file: str
    recorded: FileRevision
    current: FileRevision


class SourceRelation(ApiModel):
    """The mine an experiment was captured from, compared with that mine NOW.
    Never stored: computed when asked, and it changes nothing that is stored.

    SAME: every observed file is the file that was captured. CHANGED: at
    least one was written, removed or created since. DELETED: there is no
    such scenario any more. UNKNOWN: the mine could not be observed (the
    reason says why) — which is not a statement about the mine."""

    relation: Literal["SAME", "CHANGED", "DELETED", "UNKNOWN"]
    differences: list[SourceDifference]
    reason: str | None
    observed_at: str


class InputsState(ApiModel):
    """Whether the kept inputs are still there to be evaluated again. A
    request checks presence and size; the bytes are held against their
    SHA-256 when a run restores them. UNKNOWN: not checked — the capture the
    experiment names is not established as its own (``integrity``), so
    whatever is kept under it says nothing about this experiment."""

    state: Literal["OK", "DAMAGED", "UNKNOWN"]
    checked: Literal["PRESENCE_AND_SIZE"] = "PRESENCE_AND_SIZE"
    problems: list[str]


class IntegrityState(ApiModel):
    """Whether the records of an experiment are still ONE experiment: the
    definition is the one that was recorded, and the capture it names is the
    capture it was defined on. DAMAGED: the record is shown as it is stored,
    nothing is derived from it (no comparison with a mine, no check of kept
    inputs) and no run is registered on it."""

    state: Literal["OK", "DAMAGED"]
    problems: list[str]


class NewRuns(ApiModel):
    """Whether ``POST …/runs`` would register a run NOW, the refusal it would
    answer otherwise (its error code and why), and the budget a run that is
    registered now gets."""

    allowed: bool
    code: str | None
    reasons: list[str]
    budget: RunBudget


class ExperimentSummary(ApiModel):
    experiment_id: str
    scenario_id: str
    name: str | None
    kind: str
    created_at: str
    case_count: int
    snapshot_id: str
    content_id: str
    integrity: Literal["OK", "DAMAGED"]
    latest_run: RunSummary | None


class ExperimentPage(ApiModel):
    items: list[ExperimentSummary]
    #: pass as ``cursor`` for the next page; ``None`` on the last one
    next_cursor: str | None


class ExperimentView(ApiModel):
    experiment_id: str
    scenario_id: str
    created_at: str
    definition: Definition
    units: Units
    limits: Limits
    contracts: Contracts
    snapshot: Capture
    integrity: IntegrityState
    source: SourceRelation
    inputs: InputsState
    new_runs: NewRuns
    runs: list[RunSummary]


class CandidateOption(ApiModel):
    """One candidate of a mine's catalogue, as a design experiment may take
    it — or the reasons it may not. The catalogue's own verdict."""

    candidate_id: str
    status: str
    rank: int | None
    family: str | None
    target_gradient: float | None
    eligible: bool
    reasons: list[str]
    #: it is the candidate selected in the mine NOW. That is a fact about the
    #: mine: an experiment neither needs it nor changes it
    selected_in_source: bool


class DesignCandidatesView(ApiModel):
    """What a design experiment could be defined on, for THIS mine as it is
    now: the two revisions a request has to name, whether the mine is one a
    candidate can be designed again for (and why not), and the candidates of
    its catalogue. Reads only; never stored."""

    scenario_id: str
    scenario_revision: str
    layout_revision: str
    supported: bool
    reasons: list[str]
    #: how many candidates one design experiment takes
    candidate_count: int
    winner_id: str | None
    selected_candidate_id: str | None
    currency_code: str | None
    #: the bytes a capture of these inputs keeps
    input_bytes: int
    #: a bound for the private working space ONE candidate needs while it runs
    work_bytes_per_candidate: int
    budget: RunBudget
    candidates: list[CandidateOption]

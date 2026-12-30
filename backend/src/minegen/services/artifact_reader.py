"""Validated read authority for every persisted derived artifact (AC-01F).

READ ≠ TRUST. One generic read ALGORITHM over a per-artifact SPEC TABLE
(:data:`READ_SPECS`): existence → one lock-held snapshot of bytes + stats →
parse → payload model / first-level shape precondition → provenance agreement
with the OTHER observations of the SAME snapshot → a typed read state.

    ABSENT     the fingerprint file does not exist. Expected and quiet: the
               artifact's own ``*_NOT_GENERATED`` code on its route, ``null``
               in the scene. ``ramp_source.json`` is the ONE artifact with a
               documented absent DEFAULT (``LEGACY``, rule 150).
    VALID      exists, parses to a JSON object, satisfies its model / shape,
               satisfies every provenance check of the same snapshot. A
               ``status: "FAILED"`` payload is VALID — a legitimately
               persisted result.
    STALE      well-shaped, but a persisted provenance field disagrees with
               the live revision of the upstream file it names, or a
               co-published pair disagrees. Never served, never ``null``.
    MALFORMED  present but not a usable document (unreadable bytes, not a
               JSON object, a failed model / shape precondition, an
               incomplete two-file unit, GLB bytes ≠ the report's content
               hash). Never served, never ``null``.

The scenario document is part of the observation where an artifact was
generated FOR something the scenario declares (rule 233): a snapshot that
observes ``stopes.json`` captures the bytes of ``scenario.json`` under the
SAME lock hold (``ArtifactSnapshot.scenario_data``), and the production /
timeline checks compare the declared Cut & Fill fill cycle with the persisted
plan as a pure function of that snapshot — never a second look at the file.

Scope and non-goals, stated because they are contract (AC-01F A12 / §10.2):

* **No new revision semantics.** Every freshness comparison uses
  :func:`minegen.core.revision.file_revision` — the frozen rule-60 stat
  identity — against the relations that EXIST on disk today:
  ``layout_v2_selected.layoutRevision`` ↔ ``layout_v2.json``,
  ``shafts.levelsRevision`` ↔ ``levels.json``,
  ``capabilityGraph.networkRevision`` ↔ ``network.json`` (plus its recorded
  ``networkSourceRevision`` against the network payload's own
  ``sourceRevision``), the selection ↔ level-access agreement, and
  ``development_mesh.sources.rampSource`` against the resolved active source.
* **``sourceRevision`` is NOT a freshness token** and is never compared to a
  recomputed fingerprint (A12): the Effective Ramp fingerprint group expands
  to the INACTIVE owner's files, so a persisted-vs-recomputed mismatch is a
  NORMAL state of a correct artifact. Where persisted evidence cannot prove
  freshness, this reader says nothing about freshness.
* **No read-side mutation**: no repair, no migration, no regeneration, no
  cache. ``ScenarioStore.get``'s Phase 18 migration-on-read is the one
  existing exception to "a read must not write" and is NOT moved here.
* **In-process scope**: ``ScenarioStore.lock`` is a ``threading.RLock``; a
  second process over the same ``data/scenarios`` tree is an unsupported
  deployment and is unchanged by this module.

Layering: this module imports the registry (names, ``files``,
``derived_artifacts``), ``core.artifacts``, ``core.revision``, the eight
``ApiModel`` payloads, ``layout.certification`` and the read-state
exceptions. It imports NOTHING from ``design_service``, ``world_service`` or
``effective_ramp`` — those consume it.
"""

from __future__ import annotations

import hashlib
import json
import stat
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from minegen.capability.models import CapabilityGraphPayload
from minegen.core.artifact_registry import derived_artifacts, invalidated_by, spec
from minegen.core.artifacts import (
    CAPABILITY_GRAPH_ARTIFACT,
    COMMUNICATION_ARTIFACT,
    DECLINE_ARTIFACT,
    DEVELOPMENT_MESH_ARTIFACT,
    DEVELOPMENT_MESH_GLB,
    LAYOUT_V2_ARTIFACT,
    LAYOUT_V2_SELECTED_ARTIFACT,
    LEGACY_RAMP_ARTIFACT,
    LEVEL_ACCESSES_ARTIFACT,
    LEVELS_ARTIFACT,
    NETWORK_ARTIFACT,
    RAMP_SOURCE_FILE,
    SENSORS_ARTIFACT,
    SHAFT_MESH_ARTIFACT,
    SHAFT_MESH_GLB,
    SHAFTS_ARTIFACT,
    STOPES_ARTIFACT,
    TARGETS_ARTIFACT,
    TIMELINE_ARTIFACT,
    TUNNEL_MESH_ARTIFACT,
    TUNNEL_MESH_GLB,
    RampSource,
)
from minegen.core.mesh_record import mesh_commit_name, mesh_commit_rejection
from minegen.core.models import ApiModel
from minegen.core.revision import file_revision, revision_of_stat
from minegen.core.world_record import WORLD_RECORD_FILE, record_rejection
from minegen.infrastructure.models import CommunicationPayload, SensorPayload
from minegen.layout.certification import (
    CandidateCertification,
    ClearancePolicyReconstructionError,
)
from minegen.legacy.pr53_cut_fill import validate_pr53_cut_fill
from minegen.legacy.pr53_levels import validate_pr53_levels
from minegen.levels.models import LevelsPayload
from minegen.mining.methods.fill_cycle_contract import verify_fill_cycle_timeline
from minegen.mining.methods.fill_cycles import (
    FillCyclePlanError,
    declared_fill_cycle_of,
    fill_cycle_declaration_mismatch,
)
from minegen.mining.models import CUT_FILL_MODEL_VERSION, parse_production_payload
from minegen.network.models import NetworkPayload
from minegen.scheduling.integrity import timeline_summary_failure
from minegen.scheduling.models import TimelinePayload
from minegen.services.artifact_errors import (
    ArtifactMalformedError,
    ArtifactStaleError,
    CapabilityGraphNotGeneratedError,
    CapabilityGraphStaleError,
    CommunicationNotGeneratedError,
    CutFillLegacyArtifactError,
    DeclineNotGeneratedError,
    DevelopmentMeshNotGeneratedError,
    LayoutSelectionStaleError,
    LayoutV2NotGeneratedError,
    LayoutV2NotSelectedError,
    LevelAccessesNotGeneratedError,
    LevelsNotGeneratedError,
    NetworkNotFoundError,
    ReadSnapshotChangedError,
    SensorsNotGeneratedError,
    ShaftMeshNotGeneratedError,
    ShaftMeshStaleError,
    ShaftsNotGeneratedError,
    ShaftsStaleError,
    SmoothedNotGeneratedError,
    StopesNotGeneratedError,
    TargetsNotGeneratedError,
    TimelineNotGeneratedError,
    TunnelNotGeneratedError,
    WorldNotGeneratedError,
    WorldPublicationStaleError,
)
from minegen.services.scenario_service import ScenarioNotFoundError, ScenarioStore
from minegen.shafts.models import ShaftsPayload

__all__ = [
    "CUT_FILL_LEGACY_ARTIFACTS",
    "LEGACY_DOWNSTREAM_FILES",
    "READ_SPECS",
    "ArtifactRead",
    "ArtifactReader",
    "ArtifactSnapshot",
    "FileObservation",
    "ReadSpec",
    "ReadState",
    "StatObservation",
]

ReadState = Literal["ABSENT", "VALID", "STALE", "MALFORMED", "LEGACY"]

STATE_ABSENT: ReadState = "ABSENT"
STATE_VALID: ReadState = "VALID"
STATE_STALE: ReadState = "STALE"
STATE_MALFORMED: ReadState = "MALFORMED"
#: PR #54 review B2: a present, well-formed artifact of a RECOGNIZED earlier
#: model version (today: the PR #53 Cut & Fill shape). Neither MALFORMED nor
#: STALE — it is never served, and the scene read migrates it explicitly.
STATE_LEGACY: ReadState = "LEGACY"

RAMP_SOURCES: tuple[RampSource, ...] = ("LEGACY", "LAYOUT_V2")


# --------------------------------------------------------------------------- #
# Observation DTOs
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FileObservation:
    """ONE stat (+ bytes) observation of one file, taken under the store lock."""

    name: str
    present: bool
    #: ``file_revision(path)``: the rule-60 stat identity, formula unchanged
    revision: str | None
    #: the bytes at that instant (``None`` when absent, and for a GLB unless
    #: the snapshot was asked for GLB bytes)
    data: bytes | None


@dataclass(frozen=True)
class StatObservation:
    """ONE file as it was at one instant, with the stat identity it had there
    — its size and modification time, the two numbers a revision is made of —
    AND its bytes (:meth:`ArtifactReader.observe_with_stat`). What a copy of
    the file has to be given to BE that revision somewhere else."""

    #: its place below the scenario directory (``derived/<file>`` or ``<file>``)
    name: str
    present: bool
    revision: str | None
    size: int | None
    mtime_ns: int | None
    data: bytes | None


@dataclass(frozen=True)
class ArtifactSnapshot:
    """Everything a caller asked for, observed under ONE lock hold."""

    scenario_id: str
    #: ``file_revision(scenario.json)`` — ``None`` ⇒ the scenario does not exist
    scenario_revision: str | None
    #: ``file_revision(arrays.npz)`` — ``None`` ⇒ no generated world
    arrays_revision: str | None
    #: the WORLD COMMIT RECORD file (``derived/world.json``), observed with its
    #: BYTES beside the two revisions above and under the SAME lock hold. It is
    #: a THIRD special file, never an entry of ``files``: ``world.json`` is
    #: unregistered (no fingerprint, no cascade, not a ``READ_SPECS`` row) and
    #: only :meth:`ArtifactReader.require_world` interprets it
    world_record: FileObservation
    files: Mapping[str, FileObservation]
    #: the BYTES of ``scenario.json`` at that same instant — captured under
    #: the SAME lock hold as ``scenario_revision`` and the files, and only by
    #: a snapshot that observes the production artifact (PR #65 review B1:
    #: what a production artifact was generated FOR is declared by the
    #: scenario, so the two are judged as ONE observation and no check opens
    #: a file a second time). ``None`` when not observed, absent or unreadable
    scenario_data: bytes | None = None

    def observation(self, file_name: str) -> FileObservation | None:
        return self.files.get(file_name)

    def revision_of(self, file_name: str) -> str:
        """The live revision of an upstream file as the persisted provenance
        fields compare it: ``file_revision(path) or ""`` (an absent file is
        the empty revision — ``DesignService.shafts_if_present`` /
        ``DesignService.capability_graph`` / ``DesignService._selection_snapshot``)."""
        obs = self.files.get(file_name)
        return (obs.revision or "") if obs is not None and obs.present else ""


@dataclass(frozen=True)
class ArtifactRead:
    """The typed outcome of reading ONE artifact out of ONE snapshot."""

    name: str
    state: ReadState
    #: the parsed JSON object (VALID only) — what the scene projects
    raw: dict[str, Any] | None = None
    #: the typed payload (VALID only, for the specs that declare a model)
    model: ApiModel | None = None
    #: the file revision the read was taken at
    revision: str | None = None
    #: the typed read-state exception for STALE / MALFORMED. ``read()`` never
    #: raises it; ``require()`` does.
    error: Exception | None = None


# --------------------------------------------------------------------------- #
# The per-artifact read specification — the ONLY artifact-specific knowledge
# --------------------------------------------------------------------------- #

#: a first-level shape precondition: the defect description, or ``None``
ShapeCheck = Callable[[dict[str, Any]], str | None]
#: an ordered check over the parsed document and the rest of the snapshot:
#: ``(state, exception)`` on failure, ``None`` when it passes
Check = Callable[[dict[str, Any], ArtifactSnapshot], tuple[ReadState, Exception] | None]


@dataclass(frozen=True)
class ReadSpec:
    """What one artifact needs beyond the generic algorithm."""

    name: str
    #: the exception a ``require`` raises when the artifact is ABSENT;
    #: ``None`` only for ``ramp_source.json`` (it has an absent DEFAULT)
    absent_error: Callable[[str], Exception] | None
    #: typed payload model (the eight ``ApiModel`` artifacts)
    model: type[ApiModel] | None = None
    #: Phase 21B/C: a typed PARSER for an artifact whose payload class depends
    #: on the document itself (the active production artifact — the payload
    #: union is discriminated by its ``method``). Structural validation only
    #: (READ ≠ TRUST); it decides nothing about method support. Exclusive
    #: with ``model``; a ``ValueError`` / ``ValidationError`` is MALFORMED.
    parser: Callable[[dict[str, Any]], ApiModel] | None = None
    #: first-level structural precondition of a dict-only artifact — the very
    #: subscript its consumers perform today, never a new schema
    shape: ShapeCheck | None = None
    #: ORDERED artifact-specific checks, run after parse + model/shape
    checks: tuple[Check, ...] = ()
    #: PR #54 review B2: ORDERED checks run on the parsed JSON object BEFORE
    #: the model / parser is applied — a recognized EARLIER model version of
    #: the artifact (the PR #53 Cut & Fill shape fails today's parser) is
    #: classified LEGACY here, never MALFORMED
    pre_checks: tuple[Check, ...] = ()
    #: UPSTREAM artifacts whose live revision this one records — a registry
    #: DEPENDENCY link (``invalidated_by`` closes over it), observed in the
    #: same snapshot
    provenance_inputs: tuple[str, ...] = ()
    #: CO-PUBLISHED artifacts this one must agree with — not a dependency but
    #: one registry capture (identical ordered ``inputs`` and ramp-source
    #: gate), e.g. the selection ↔ level-access pair of rule 157
    agreement_inputs: tuple[str, ...] = ()
    #: the documented value an ABSENT artifact resolves to (rule 150)
    absent_default: str | None = None
    #: the INTERNAL publication sidecar this artifact commits itself with
    #: (AC-01F.2 correction B3, the two mesh sweeps). UNREGISTERED — it is
    #: publication provenance, not a dependency (A12) — so it is observed
    #: because this table declares it, never because the registry lists it
    commit_record: str | None = None


def _is_dict_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, dict) for v in value)


def _shape_any_document(_: dict[str, Any]) -> str | None:
    """No first-level precondition beyond "is a JSON object"."""
    return None


def _shape_decline(data: dict[str, Any]) -> str | None:
    # design/smoothing.py:806 subscripts payload["levels"] ELEMENTS
    # (``lv.get("selectedCandidateId")``), so the precondition is the
    # subscript the consumer performs (Stage D B2): a list of non-objects used
    # to be VALID and made ``POST …/design/decline/smooth`` a bare 500
    if not _is_dict_list(data.get("levels")):
        return "'levels' is not a list of objects"
    return None


def _shape_smoothed(data: dict[str, Any]) -> str | None:
    # effective_ramp.py legacy_adapter, tunnel_mesh.py, network/builder.py and
    # levels/builder.py all iterate payload["segments"] as dicts
    if not _is_dict_list(data.get("segments")):
        return "'segments' is not a list of objects"
    return None


def _shape_catalogue(data: dict[str, Any]) -> str | None:
    # world_service._layout_summary (``for k, v in c.items()``) and
    # certification.candidate_points_from_catalogue subscript the ELEMENTS
    # (Stage D B2: a list of non-objects made ``GET …/scene`` a bare 500)
    if not _is_dict_list(data.get("candidates")):
        return "'candidates' is not a list of objects"
    return None


def _shape_ramp_source(data: dict[str, Any]) -> str | None:
    source = data.get("activeSource")
    if source not in RAMP_SOURCES:
        return "'activeSource' is not one of LEGACY / LAYOUT_V2"
    return None


def _shape_mesh_report(data: dict[str, Any]) -> str | None:
    status = data.get("status")
    if status not in ("SUCCESS", "FAILED"):
        return "'status' is not one of SUCCESS / FAILED"
    if status == "SUCCESS":
        revision = data.get("artifactRevision")
        if not isinstance(revision, str) or len(revision) != 64:
            return "a SUCCESS report carries no 64-hex 'artifactRevision'"
        try:
            int(revision, 16)
        except ValueError:
            return "a SUCCESS report carries no 64-hex 'artifactRevision'"
        if not isinstance(data.get("meshUrl"), str):
            return "a SUCCESS report carries no 'meshUrl'"
    return None


def _shape_development_mesh_report(data: dict[str, Any]) -> str | None:
    defect = _shape_mesh_report(data)
    if defect is not None:
        return defect
    sources = data.get("sources")
    if not isinstance(sources, dict) or not isinstance(sources.get("rampSource"), str):
        return "'sources.rampSource' is missing"
    return None


def _shape_shaft_mesh_report(data: dict[str, Any]) -> str | None:
    """Hardening PR-2 H2-SH: the mesh-report shape plus the persisted
    ``shaftsRevision`` the freshness check compares (a report that cannot
    say which shafts it swept is malformed, never trusted)."""
    defect = _shape_mesh_report(data)
    if defect is not None:
        return defect
    if not isinstance(data.get("shaftsRevision"), str):
        return "'shaftsRevision' is missing"
    return None


def _mesh_commit_check(report_name: str, glb_name: str, commit_name: str) -> Check:
    """The report and its GLB belong to the SAME publication generation
    (AC-01F.2 correction B3).

    ``artifactRevision`` is a content hash and can only be verified where the
    snapshot captured the GLB BYTES — the binary route alone. Worse, a mesh
    rebuild is DETERMINISTIC, so a republication that dies between the GLB and
    its report installs IDENTICAL bytes and the content hash AGREES: it cannot
    see that mixture on any route. The discriminator is the publication
    identity, and it lives in an INTERNAL sidecar (``core/mesh_record``) so the
    report and the scene keep their public success shape unchanged.

    The sidecar is published LAST, so a crash anywhere in the pair leaves it
    naming the PREVIOUS generation and every surface refuses typed. Registered
    AFTER :func:`_glb_check`, so where the bytes ARE in hand a hash mismatch
    keeps its more specific ``ARTIFACT_MALFORMED`` (A1) and every pinned
    binary-route expectation is unchanged. ``ARTIFACT_STALE`` is used because
    no mesh-specific stale code exists."""

    def check(
        data: dict[str, Any], snapshot: ArtifactSnapshot
    ) -> tuple[ReadState, Exception] | None:
        report = snapshot.observation(report_name)
        sidecar = snapshot.observation(commit_name)
        if report is None or sidecar is None:
            return None  # the caller did not ask for the unit
        glb = snapshot.observation(glb_name)
        record: object = None
        if sidecar.present and sidecar.data is not None:
            try:
                record = json.loads(sidecar.data)
            except (ValueError, RecursionError):
                record = None
        rejection = mesh_commit_rejection(
            record,
            report_name=report_name,
            report_revision=report.revision or "",
            glb_name=glb_name,
            glb_revision=(glb.revision if glb is not None and glb.present else None),
            expects_glb=data.get("status") == "SUCCESS",
        )
        if rejection is None:
            return None
        return (STATE_STALE, ArtifactStaleError(report_name, rejection))

    return check


def _glb_check(report_name: str, glb_name: str) -> Check:
    """Two-file unit (rule: ``ArtifactSpec.files``): a SUCCESS report requires
    its GLB, and where the snapshot captured the GLB bytes they must hash to
    the report's own ``artifactRevision`` (the existing content hash,
    ``DesignService.generate_tunnel`` / ``DesignService.generate_development_mesh``
    — not a new revision semantic)."""

    def check(
        data: dict[str, Any], snapshot: ArtifactSnapshot
    ) -> tuple[ReadState, Exception] | None:
        if data.get("status") != "SUCCESS":
            return None
        obs = snapshot.observation(glb_name)
        if obs is None:
            return None  # the caller did not ask for the GLB half
        if not obs.present:
            return (
                STATE_MALFORMED,
                ArtifactMalformedError(
                    report_name, f"the report is SUCCESS but '{glb_name}' is missing"
                ),
            )
        if obs.data is not None:
            digest = hashlib.sha256(obs.data).hexdigest()
            if digest != data.get("artifactRevision"):
                return (
                    STATE_MALFORMED,
                    ArtifactMalformedError(
                        report_name,
                        f"the bytes of '{glb_name}' do not hash to the report's 'artifactRevision'",
                    ),
                )
        return None

    return check


def _upstream_revision_check(
    artifact: str, field: str, upstream_file: str, error: Callable[[str], Exception]
) -> Check:
    """A persisted upstream FILE revision compared to the live one — the one
    freshness relation that exists on disk, expressed once per artifact."""

    def check(
        data: dict[str, Any], snapshot: ArtifactSnapshot
    ) -> tuple[ReadState, Exception] | None:
        recorded = data.get(field)
        if recorded != snapshot.revision_of(upstream_file):
            return (STATE_STALE, error(snapshot.scenario_id))
        return None

    return check


def _selection_revision_check(
    data: dict[str, Any], snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """A1, fixed order: a parsed selection bound to ANOTHER catalogue revision
    is ``LAYOUT_V2_SELECTION_STALE`` BEFORE any certification check — exactly
    ``DesignService._selection_snapshot``
    (``selected.get("layoutRevision") != layout_rev``, a missing
    ``layoutRevision`` counts as a mismatch)."""
    if data.get("layoutRevision") != snapshot.revision_of(LAYOUT_V2_ARTIFACT):
        return (STATE_STALE, LayoutSelectionStaleError(snapshot.scenario_id))
    return None


def _selection_certification_check(
    data: dict[str, Any], _: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """A13: every defect of the persisted ``clearance`` block stays the pinned
    ``LAYOUT_V2_CLEARANCE_MISMATCH`` (``CandidateCertification.from_selection``);
    the generic ``ARTIFACT_MALFORMED`` never overwrites it."""
    try:
        CandidateCertification.from_selection(data)
    except ClearancePolicyReconstructionError as err:
        return (STATE_MALFORMED, err)
    return None


def _selection_segments_check(
    data: dict[str, Any], _: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    if not _is_dict_list(data.get("segments")):
        return (
            STATE_MALFORMED,
            ArtifactMalformedError(
                LAYOUT_V2_SELECTED_ARTIFACT, "'segments' is not a list of objects"
            ),
        )
    return None


def _certification_disagreement(
    mine: CandidateCertification,
    theirs: CandidateCertification,
    this_file: str,
    other_file: str,
) -> tuple[ReadState, Exception] | None:
    """The VALUE agreement of the rule-157 co-published pair, in whichever
    direction it is read: candidate identity, then the clearance RECIPE —
    ``provenance_key`` (basis + refinement provenance), the recorded error
    bound AND the recorded required clearance (the fourth key
    ``CandidateCertification`` parses; Stage-B checkpoint decision C6).

    Both are A1's third row, "candidate identity / clearance recipe defect" →
    ``ClearancePolicyReconstructionError`` (``LAYOUT_V2_CLEARANCE_MISMATCH``),
    read state STALE: two parseable halves that disagree are a residue of one
    interrupted publish, not a defect of either document's own block (C6 —
    an OWN block defect is MALFORMED, and it is reported one check earlier)."""
    if mine.candidate_id != theirs.candidate_id:
        return (
            STATE_STALE,
            ClearancePolicyReconstructionError(
                mine.candidate_id,
                f"{this_file} and {other_file} disagree on 'candidateId' "
                f"('{theirs.candidate_id}' is the co-published one)",
            ),
        )
    if (
        mine.provenance_key != theirs.provenance_key
        or mine.error_bound != theirs.error_bound
        or mine.required_clearance != theirs.required_clearance
    ):
        return (
            STATE_STALE,
            ClearancePolicyReconstructionError(
                mine.candidate_id,
                f"{this_file} and {other_file} disagree on the recorded clearance certification",
            ),
        )
    return None


def _selection_pair_check(
    data: dict[str, Any], snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """The SELECTION half of the co-published pair (Stage-B checkpoint
    decision C5, raised by the Stage D A-1 architecture question).

    ``select_layout_candidate`` writes ``layout_v2_selected.json`` FIRST and
    ``level_accesses.json`` second under ONE lock hold, and catalogue
    regeneration deletes both, so "selection present, accesses absent or
    unusable" is never a legitimate state — only residue of that two-write
    window. Until C5 only the accesses → selection direction was checked, and
    the unchecked direction was exactly the one the crash window produces:
    Stage D measured ``GET …/design/ramp-source`` **200 available:true**,
    ``GET …/design/ramp`` **200** and ``GET …/scene`` **200** over a deleted
    ``level_accesses.json`` that every builder refused with 409.

    Order (after revision → certification → segments, so the AC-01D pinned
    codes are decided before this runs):

    * accesses ABSENT, unreadable or not a JSON object →
      ``LayoutSelectionStaleError`` (``LAYOUT_V2_SELECTION_STALE``), STALE:
      the pair is incomplete, which is a freshness fact;
    * accesses parseable → the SAME agreement rules as C1 in the other
      direction (``sourceRevision`` / ``layoutRevision`` →
      ``LAYOUT_V2_SELECTION_STALE``; candidate identity / clearance recipe →
      ``LAYOUT_V2_CLEARANCE_MISMATCH``), so the C1 asymmetry disappears: a
      value-tampered selection is now 409 on its OWN ``GET`` too.

    C6: this row never carries the OTHER half's message. A defect of the
    accesses' own certification block is that artifact's MALFORMED report;
    here it only says that the co-published half is not usable.

    A caller that does not ASK for the accesses half does not run this check:
    ``DesignService._selection_snapshot`` observes only the catalogue and the
    selection, because its job is the certification restore, and the AC-01D
    pinned tamper codes are decided there by ``_selection_revision_check`` /
    ``_selection_certification_check`` and the rebuilt-policy ``verify`` —
    unchanged."""
    obs = snapshot.observation(LEVEL_ACCESSES_ARTIFACT)
    if obs is None:
        return None  # the caller did not ask for the accesses half
    accesses: Any = None
    if obs.present and obs.data is not None:
        try:
            accesses = json.loads(obs.data)
        except ValueError:
            accesses = None
    if not isinstance(accesses, dict):
        return (
            STATE_STALE,
            LayoutSelectionStaleError(
                snapshot.scenario_id,
                f"its co-published {LEVEL_ACCESSES_ARTIFACT} is missing / not usable",
            ),
        )
    for field in ("sourceRevision", "layoutRevision"):
        if data.get(field) != accesses.get(field):
            return (
                STATE_STALE,
                LayoutSelectionStaleError(
                    snapshot.scenario_id,
                    f"{LAYOUT_V2_SELECTED_ARTIFACT} and {LEVEL_ACCESSES_ARTIFACT} "
                    f"disagree on '{field}'",
                ),
            )
    try:
        mine = CandidateCertification.from_selection(data)
    except ClearancePolicyReconstructionError as err:  # pragma: no cover - ordered before
        return (STATE_MALFORMED, err)
    try:
        theirs = CandidateCertification.from_level_accesses(accesses)
    except ClearancePolicyReconstructionError:
        return (
            STATE_STALE,
            ClearancePolicyReconstructionError(
                mine.candidate_id,
                f"its co-published {LEVEL_ACCESSES_ARTIFACT} carries a defective "
                "clearance certification",
            ),
        )
    return _certification_disagreement(
        mine, theirs, LAYOUT_V2_SELECTED_ARTIFACT, LEVEL_ACCESSES_ARTIFACT
    )


def _accesses_revision_check(
    data: dict[str, Any], snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """A1's fixed SELECTION order, mirrored for the co-published half: a
    document bound to ANOTHER catalogue revision (a missing ``layoutRevision``
    counts as a mismatch, exactly as ``DesignService._selection_snapshot``
    reads the selection) is ``LAYOUT_V2_SELECTION_STALE`` BEFORE any
    certification, shape or pair check."""
    if data.get("layoutRevision") != snapshot.revision_of(LAYOUT_V2_ARTIFACT):
        return (
            STATE_STALE,
            LayoutSelectionStaleError(
                snapshot.scenario_id,
                f"{LEVEL_ACCESSES_ARTIFACT} belongs to another catalogue revision",
            ),
        )
    return None


def _accesses_certification_check(
    data: dict[str, Any], _: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """``CandidateCertification.from_level_accesses`` — the typed reader the
    AC-01D contract already declares for this document (tests-only until
    AC-01F wires it)."""
    try:
        CandidateCertification.from_level_accesses(data)
    except ClearancePolicyReconstructionError as err:
        return (STATE_MALFORMED, err)
    return None


def _accesses_shape_check(
    data: dict[str, Any], _: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    # levels/builder.py:115 subscripts the ELEMENTS (``acc.get("status")``),
    # so the precondition is that subscript (Stage D B2: a list of non-objects
    # used to be VALID and made ``POST …/design/levels`` a bare 500)
    if not _is_dict_list(data.get("accesses")):
        return (
            STATE_MALFORMED,
            ArtifactMalformedError(LEVEL_ACCESSES_ARTIFACT, "'accesses' is not a list of objects"),
        )
    for field in ("layoutRevision", "sourceRevision"):
        if not isinstance(data.get(field), str):
            return (
                STATE_MALFORMED,
                ArtifactMalformedError(LEVEL_ACCESSES_ARTIFACT, f"'{field}' is not a string"),
            )
    return None


def _accesses_pair_check(
    data: dict[str, Any], snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """The co-published pair (rule 157): ``level_accesses.json`` is written
    with ``layout_v2_selected.json`` under ONE capture, so an orphaned or
    disagreeing half is a crash residue, never a legitimate state (Stage A
    §7.4 reproduced it and every existing reader served it). The comparison
    is the persisted identity both halves carry — candidate, selection
    revision, catalogue revision and the certification provenance key + error
    bound — never a recomputed fingerprint (A12). The catalogue-revision half
    runs BEFORE this one (:func:`_accesses_revision_check`).

    The disagreement is classified by A1's third row, applied literally
    (Stage-B checkpoint decision C1), because the two kinds of disagreement
    are different defects:

    * ``candidateId``, or the certification ``provenance_key`` / error bound
      → a "candidate identity / clearance recipe defect":
      ``ClearancePolicyReconstructionError`` (``LAYOUT_V2_CLEARANCE_MISMATCH``,
      the AC-01D pinned code), state STALE. The AC-01D tamper matrix mutates
      exactly these fields of the SELECTION (``bump_bound``,
      ``unknown_candidate`` are shape-valid and revision-valid) and pins that
      code on the policy POSTs; the read of the co-published half must not
      reclassify them (A13).
    * ``sourceRevision`` / ``layoutRevision``, or an orphaned / unparseable
      selection half → ``LayoutSelectionStaleError``
      (``LAYOUT_V2_SELECTION_STALE``): the pair belongs to different
      captures, which is a freshness fact, not a certification defect.

    C1's accepted asymmetry — a shape-valid but value-tampered selection
    answering 200 on its OWN GET while the accesses GET, the scene and every
    accesses-reading builder answered 409 — is GONE: C5 gives the selection
    the symmetric :func:`_selection_pair_check`, so the pair is one read unit
    in both directions."""
    obs = snapshot.observation(LAYOUT_V2_SELECTED_ARTIFACT)
    if obs is None:
        return None  # the caller did not ask for the selection half
    if not obs.present or obs.data is None:
        return (
            STATE_STALE,
            LayoutSelectionStaleError(
                snapshot.scenario_id,
                f"{LEVEL_ACCESSES_ARTIFACT} has no {LAYOUT_V2_SELECTED_ARTIFACT} beside it",
            ),
        )
    try:
        selection = json.loads(obs.data)
    except ValueError:
        selection = None
    if not isinstance(selection, dict):
        return (
            STATE_STALE,
            LayoutSelectionStaleError(
                snapshot.scenario_id,
                f"{LAYOUT_V2_SELECTED_ARTIFACT} is not a usable document",
            ),
        )
    for field in ("sourceRevision", "layoutRevision"):
        if data.get(field) != selection.get(field):
            return (
                STATE_STALE,
                LayoutSelectionStaleError(
                    snapshot.scenario_id,
                    f"{LEVEL_ACCESSES_ARTIFACT} and {LAYOUT_V2_SELECTED_ARTIFACT} "
                    f"disagree on '{field}'",
                ),
            )
    try:
        mine = CandidateCertification.from_level_accesses(data)
    except ClearancePolicyReconstructionError as err:  # pragma: no cover - ordered before
        return (STATE_MALFORMED, err)
    try:
        theirs = CandidateCertification.from_selection(selection)
    except ClearancePolicyReconstructionError:
        # C6 / S14: a defect of the SELECTION's own ``clearance`` block is the
        # SELECTION's MALFORMED report. This row says only that its
        # co-published half is not usable — one artifact never reports
        # another's defect, and a co-published-half defect is STALE, not a
        # failed shape precondition of THIS document.
        return (
            STATE_STALE,
            ClearancePolicyReconstructionError(
                mine.candidate_id,
                f"its co-published {LAYOUT_V2_SELECTED_ARTIFACT} carries a defective "
                "clearance certification",
            ),
        )
    return _certification_disagreement(
        mine, theirs, LEVEL_ACCESSES_ARTIFACT, LAYOUT_V2_SELECTED_ARTIFACT
    )


def _capability_network_source_check(
    data: dict[str, Any], snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """``capabilityGraph.networkSourceRevision`` is the network payload's own
    ``sourceRevision`` recorded at build time (``capability/models.py:126``,
    "recorded, cross-checked" — cross-checked by nobody today). It is
    compared to the PERSISTED field of the network document in the same
    snapshot, never to a recomputed fingerprint (A12)."""
    obs = snapshot.observation(NETWORK_ARTIFACT)
    if obs is None or not obs.present or obs.data is None:
        return None  # the network half is not in this snapshot / not present
    try:
        network = json.loads(obs.data)
    except ValueError:
        return None  # the network's own read reports its MALFORMED state
    if not isinstance(network, dict) or "sourceRevision" not in network:
        return None
    if data.get("networkSourceRevision") != network.get("sourceRevision"):
        return (STATE_STALE, CapabilityGraphStaleError(snapshot.scenario_id))
    return None


def _development_mesh_source_check(
    data: dict[str, Any], snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """``development_mesh.sources.rampSource`` was recorded at build time
    (``DesignService.generate_development_mesh``) and is re-checked against
    the resolved active source: a switch would have DELETED the mesh
    (rule 151), so a mismatch is residue. No rule-named stale code exists for
    it → ``ARTIFACT_STALE``.

    Stage D S1: when the active source cannot be resolved AT ALL, the check
    does not DEFER. ``ramp_source.json`` present but unreadable (an I/O or
    permission failure on its bytes — ``obs.present`` with ``obs.data is
    None``) used to ``return None``, so the provenance check was silently
    skipped and ``GET …/design/development-mesh`` answered **200** (and the
    GLB route 200) for a mesh whose own writer refused the same state with
    409, while ``GET …/design/ramp-source`` answered 409 ARTIFACT_MALFORMED on
    the very same observation. Unreadable and unparseable are ONE outcome now,
    and it names the file the defect belongs to (``ramp_source.json``, not the
    mesh — "one artifact never reports another's defect"); the MISMATCH below
    stays the mesh's own ``ARTIFACT_STALE``."""
    obs = snapshot.observation(RAMP_SOURCE_FILE)
    if obs is None:
        return None  # the caller did not ask for the ramp source
    active: str | None
    if not obs.present:
        active = "LEGACY"  # rule 150: the documented absent default
    else:
        document: Any = None
        if obs.data is not None:
            try:
                document = json.loads(obs.data)
            except ValueError:
                document = None
        active = document.get("activeSource") if isinstance(document, dict) else None
        if active not in RAMP_SOURCES:
            return (
                STATE_MALFORMED,
                ArtifactMalformedError(
                    RAMP_SOURCE_FILE,
                    "it is not usable, so the active ramp source the development mesh "
                    "records cannot be checked",
                ),
            )
    sources = data.get("sources")
    recorded = sources.get("rampSource") if isinstance(sources, dict) else None
    if recorded != active:
        return (
            STATE_STALE,
            ArtifactStaleError(
                DEVELOPMENT_MESH_ARTIFACT,
                f"it was swept under ramp source '{recorded}' while '{active}' is active",
            ),
        )
    return None


def _cut_fill_version_of(block: Any, key: str) -> int | None:
    value = block.get(key) if isinstance(block, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _stopes_cut_fill_legacy_check(
    document: dict[str, Any], _snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """PR #54 review B2 (round 2): a CUT_AND_FILL production document without
    the current ``cutFillModelVersion`` is LEGACY only when it VALIDATES as
    the frozen PR #53 ``CutFillPayload`` (``minegen/legacy/pr53_cut_fill.py``
    — every field typed, no stray key). Decided on the raw document BEFORE
    ``parse_production_payload`` would refuse it as MALFORMED. A document of
    any other shape — a Longhole-shaped payload claiming CUT_AND_FILL, the
    PR #53 keys over corrupt values, an explicit version this code never
    wrote — falls through to the parser and stays MALFORMED, so a method
    name or key presence never earns a migration. Every other method is
    untouched."""
    if document.get("method") != "CUT_AND_FILL":
        return None
    if "cutFillModelVersion" in document:
        return None  # the current version → the parser; any other → MALFORMED there
    if validate_pr53_cut_fill(document) is None:
        return None
    return (
        STATE_LEGACY,
        CutFillLegacyArtifactError(STOPES_ARTIFACT, None, CUT_FILL_MODEL_VERSION),
    )


def _levels_cut_fill_legacy_check(
    document: dict[str, Any], _snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """PR #54 review B2 (round 2): a level development whose
    ``productionDevelopment`` is CUT_AND_FILL without ``modelVersion`` is
    LEGACY only when the WHOLE document validates as the frozen PR #53
    ``LevelsPayload`` (``minegen/legacy/pr53_levels.py``). A legacy-looking
    block over a corrupt document falls through to the current model and
    stays MALFORMED. Longhole / Room & Pillar blocks carry no version and
    are never affected."""
    block = document.get("productionDevelopment")
    if not isinstance(block, dict) or block.get("method") != "CUT_AND_FILL":
        return None
    if "modelVersion" in block:
        return None  # judged after the parse by _levels_cut_fill_version_check
    if validate_pr53_levels(document) is None:
        return None
    return (
        STATE_LEGACY,
        CutFillLegacyArtifactError(LEVELS_ARTIFACT, None, CUT_FILL_MODEL_VERSION),
    )


def _levels_cut_fill_version_check(
    document: dict[str, Any], _snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """After the parse: a CUT_AND_FILL level development carrying a
    ``modelVersion`` this code never wrote is MALFORMED (never served, never
    LEGACY — the only recognized earlier shape is the version-less PR #53
    one). The current version passes."""
    block = document.get("productionDevelopment")
    if not isinstance(block, dict) or block.get("method") != "CUT_AND_FILL":
        return None
    found = _cut_fill_version_of(block, "modelVersion")
    if found == CUT_FILL_MODEL_VERSION:
        return None
    return (
        STATE_MALFORMED,
        ArtifactMalformedError(
            LEVELS_ARTIFACT,
            f"productionDevelopment.modelVersion {block.get('modelVersion')!r} is not the "
            f"current Cut & Fill model version {CUT_FILL_MODEL_VERSION}",
        ),
    )


#: the production key that persists a fill-cycle plan, as it appears in the
#: bytes of ``stopes.json`` — a cheap way to know that a per-cut production
#: need not be parsed a second time for its timeline (the production's own
#: read always judges the PARSED document)
_FILL_CYCLE_PLAN_KEY = b'"fillCyclePlan"'


@dataclass(frozen=True)
class _FillCycleDeclaration:
    """What the scenario document of a snapshot declares about the fill cycle."""

    #: the document was read and its method is Cut & Fill. ``False`` leaves
    #: the judgement to whoever owns it: the scenario's own read for a
    #: document that cannot be read, the method check for another method
    judged: bool
    #: the raw ``fillCycle`` block; ``None`` = PER_CUT_V1
    block: Mapping[str, Any] | None = None
    #: the block is present but cannot be read as a declaration
    failure: str | None = None

    @property
    def panel_lift(self) -> bool:
        return self.judged and (self.block is not None or self.failure is not None)


def _fill_cycle_declaration(snapshot: ArtifactSnapshot) -> _FillCycleDeclaration:
    """Parsed from ``snapshot.scenario_data`` — the bytes captured under the
    lock hold that captured the artifacts. Nothing is opened here."""
    data = snapshot.scenario_data
    if data is None:
        return _FillCycleDeclaration(judged=False)
    try:
        document = json.loads(data)
    except (ValueError, RecursionError):
        return _FillCycleDeclaration(judged=False)
    if not isinstance(document, dict):
        return _FillCycleDeclaration(judged=False)
    mining = document.get("mining")
    if not isinstance(mining, dict) or mining.get("method") != "CUT_AND_FILL":
        return _FillCycleDeclaration(judged=False)
    try:
        return _FillCycleDeclaration(judged=True, block=declared_fill_cycle_of(document))
    except FillCyclePlanError as err:
        return _FillCycleDeclaration(judged=True, failure=str(err))


def _production_fill_cycle_failure(
    production: Mapping[str, Any], snapshot: ArtifactSnapshot
) -> str | None:
    """PR #65 review B1 — the SCENARIO ↔ PRODUCTION boundary of the fill
    cycle, on the ONE observation of both (``snapshot.scenario_data`` was
    captured under the lock hold that captured ``stopes.json``; nothing is
    re-opened here).

    A SUCCESS Cut & Fill production artifact must have been generated under
    the fill cycle its scenario declares: the same mode, preparation days and
    strike-length limit (``fill_cycle_declaration_mismatch`` — the comparison
    the schedule, the analysis and MineExchange use). A PANEL_LIFT_V2 scenario
    beside a production without a plan is refused even when NOTHING beside it
    names a fill cycle any more; a per-cut scenario beside a PANEL_LIFT_V2
    plan is refused too.

    Not judged here, on purpose: a FAILED production (its failure reason is
    what the user must see), another method's payload or a scenario of
    another method (the service's ``PRODUCTION_METHOD_MISMATCH``), a legacy
    artifact (its LEGACY pre-check ran first) and a scenario document that
    cannot be read (the scenario's own read reports that)."""
    if production.get("method") != "CUT_AND_FILL" or production.get("status") != "SUCCESS":
        return None
    declaration = _fill_cycle_declaration(snapshot)
    if not declaration.judged:
        return None
    if declaration.failure is not None:
        return declaration.failure
    return fill_cycle_declaration_mismatch(declaration.block, production)


def _stopes_fill_cycle_check(
    document: dict[str, Any], snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """After the parse: a Cut & Fill production artifact that was not
    generated under the fill cycle of THIS scenario is MALFORMED — never
    served as the scenario's production, never repaired (the user regenerates
    it). See ``_production_fill_cycle_failure``."""
    failure = _production_fill_cycle_failure(document, snapshot)
    if failure is None:
        return None
    return (STATE_MALFORMED, ArtifactMalformedError(STOPES_ARTIFACT, failure))


def _timeline_summary_check(
    document: dict[str, Any], _snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """PR #65 review B2 — every method: the summary of a SUCCESS timeline
    (``startDay`` 0, ``endDay`` = ``metrics.endDay`` = the latest task end,
    the task counts, the first STOPING day) is re-derived from its own task
    list (``scheduling/integrity.py``). A stored ``endDay`` that its tasks do
    not carry used to be served — and priced as fixed operating days."""
    failure = timeline_summary_failure(document)
    if failure is None:
        return None
    return (STATE_MALFORMED, ArtifactMalformedError(TIMELINE_ARTIFACT, failure))


def _timeline_fill_cycle_check(
    document: dict[str, Any], snapshot: ArtifactSnapshot
) -> tuple[ReadState, Exception] | None:
    """E1 (rule 232): a re-read ``timeline.json`` of a Cut & Fill mine is held
    to the fill cycle of its SCENARIO and of the ``stopes.json`` of the SAME
    snapshot, in that order (PR #65 review B1):

    1. scenario ↔ production — ``_production_fill_cycle_failure``: the
       production beside the timeline must be the one of the declared fill
       cycle. A PANEL_LIFT_V2 scenario whose production AND timeline both
       lost every fill-cycle key is refused here; it used to read as a
       per-cut pair.
    2. production ↔ timeline — the fill-cycle contract
       (``mining/methods/fill_cycle_contract.py``: the plan of the artifact's
       own cuts, the 3·N + 2·G task set, PREP / CURE ownership, precedence,
       bases, times, the cuts' state boundaries, the REQUIRED integer
       ``metrics.fillCycleCount`` and ``releaseDay == CURE.endDay``).

    A stored file with a dropped access dependency, an early fill or cure, a
    plain cure on a cemented cycle, a mis-anchored PREP / CURE, a link into
    another cycle, a task swapped for a duplicate, or a fill-cycle result
    present on one side only is MALFORMED — never served, never read as
    PER_CUT_V1.

    The timeline is a file derived from the level development, so every
    snapshot that reads it already observes ``stopes.json`` (``_files_of``)
    and, with it, the scenario document. A PER_CUT_V1 pair of a per-cut
    scenario is recognized without parsing the production document (nothing
    names a fill cycle) and costs nothing. The rates of the scenario are not
    judged here: every task type must use ONE rate; the analysis and
    MineExchange, which hold the typed scenario, check the configured values
    too."""
    if document.get("status") != "SUCCESS":
        return None
    block = document.get("production")
    metrics = document.get("metrics")
    has_result = (
        isinstance(block, dict)
        and (block.get("fillCycles") is not None or block.get("fillCycleMode") is not None)
    ) or (isinstance(metrics, dict) and metrics.get("fillCycleCount") is not None)
    obs = snapshot.observation(STOPES_ARTIFACT)
    if obs is None or not obs.present or obs.data is None:
        return None  # the production artifact's own read reports its state
    if (
        not has_result
        and _FILL_CYCLE_PLAN_KEY not in obs.data
        and not _fill_cycle_declaration(snapshot).panel_lift
    ):
        return None  # PER_CUT_V1, Longhole, Room & Pillar: no fill cycle anywhere
    try:
        production = json.loads(obs.data)
    except ValueError:
        return None  # stopes.json's own read reports MALFORMED
    usable = (
        isinstance(production, dict)
        and production.get("method") == "CUT_AND_FILL"
        and production.get("status") == "SUCCESS"
    )
    if not usable:
        if not has_result:
            return None
        return (
            STATE_MALFORMED,
            ArtifactMalformedError(
                TIMELINE_ARTIFACT,
                "it carries Cut & Fill fill cycles but stopes.json is not a SUCCESS Cut & Fill "
                "production artifact",
            ),
        )
    upstream = _production_fill_cycle_failure(production, snapshot)
    if upstream is not None:
        return (
            STATE_MALFORMED,
            ArtifactMalformedError(
                TIMELINE_ARTIFACT,
                f"the production artifact it was scheduled from is not the production of this "
                f"scenario — {STOPES_ARTIFACT}: {upstream}",
            ),
        )
    failure = verify_fill_cycle_timeline(production, document)
    if failure is None:
        return None
    return (STATE_MALFORMED, ArtifactMalformedError(TIMELINE_ARTIFACT, failure))


#: the artifacts that CARRY the Cut & Fill model version — the LEGACY sources
#: the PR #54 review B2 migration recognizes (the LEVELS stage closure is what
#: it discards, ``services/workflow_stages.py``)
CUT_FILL_LEGACY_ARTIFACTS: tuple[str, ...] = (LEVELS_ARTIFACT, STOPES_ARTIFACT)


def _legacy_downstream_files() -> frozenset[str]:
    """Every file the registry derives from ``levels.json`` (both ramp sources
    — the level development is downstream of every ramp owner, so the two
    closures coincide), minus the version-carrying sources themselves: a
    VALID-looking network / timeline / communication … built on a legacy
    Cut & Fill level development is served by no read."""
    names: set[str] = set()
    for source in RAMP_SOURCES:
        for artifact in invalidated_by((LEVELS_ARTIFACT,), source):
            names.update(f.name for f in artifact.files)
    return frozenset(names) - set(CUT_FILL_LEGACY_ARTIFACTS)


#: the files a LEGACY source makes LEGACY by derivation (PR #54 review B2)
LEGACY_DOWNSTREAM_FILES: frozenset[str] = _legacy_downstream_files()


def _spec(name: str, **kwargs: Any) -> ReadSpec:
    return ReadSpec(name=name, **kwargs)


#: ONE entry per registered derived artifact (``derived_artifacts()``), keyed
#: by its fingerprint file name. Everything artifact-specific is a TABLE ENTRY
#: here, never a branch in the algorithm.
READ_SPECS: Mapping[str, ReadSpec] = {
    # -- legacy Phase 03–05 chain: no persisted upstream revision exists, so
    #    no freshness claim is made (A12 — honest, not a gap)
    TARGETS_ARTIFACT: _spec(
        TARGETS_ARTIFACT,
        absent_error=TargetsNotGeneratedError,
        shape=_shape_any_document,
    ),
    DECLINE_ARTIFACT: _spec(
        DECLINE_ARTIFACT,
        absent_error=DeclineNotGeneratedError,
        shape=_shape_decline,
    ),
    LEGACY_RAMP_ARTIFACT: _spec(
        LEGACY_RAMP_ARTIFACT,
        absent_error=SmoothedNotGeneratedError,
        shape=_shape_smoothed,
    ),
    # -- layout-v2 catalogue, selection, accesses, source switch ------------ #
    LAYOUT_V2_ARTIFACT: _spec(
        LAYOUT_V2_ARTIFACT,
        absent_error=LayoutV2NotGeneratedError,
        shape=_shape_catalogue,
    ),
    LAYOUT_V2_SELECTED_ARTIFACT: _spec(
        LAYOUT_V2_SELECTED_ARTIFACT,
        absent_error=LayoutV2NotSelectedError,
        # A1 fixes the ORDER: revision (STALE) → certification (MISMATCH) →
        # the generic shape precondition → pair agreement with the
        # co-published level accesses (C5 — the pair is ONE read unit in
        # BOTH directions)
        checks=(
            _selection_revision_check,
            _selection_certification_check,
            _selection_segments_check,
            _selection_pair_check,
        ),
        provenance_inputs=(LAYOUT_V2_ARTIFACT,),
        agreement_inputs=(LEVEL_ACCESSES_ARTIFACT,),
    ),
    LEVEL_ACCESSES_ARTIFACT: _spec(
        LEVEL_ACCESSES_ARTIFACT,
        absent_error=LevelAccessesNotGeneratedError,
        # the SAME A1 order as the selection above, mirrored for the
        # co-published half: revision (STALE) → certification (MISMATCH) →
        # shape → pair agreement with the VALID selection (STALE)
        checks=(
            _accesses_revision_check,
            _accesses_certification_check,
            _accesses_shape_check,
            _accesses_pair_check,
        ),
        provenance_inputs=(LAYOUT_V2_ARTIFACT,),
        agreement_inputs=(LAYOUT_V2_SELECTED_ARTIFACT,),
    ),
    RAMP_SOURCE_FILE: _spec(
        RAMP_SOURCE_FILE,
        absent_error=None,  # the ONE documented absent default (rule 150)
        shape=_shape_ramp_source,
        absent_default="LEGACY",
    ),
    # -- sweeps (two-file units) -------------------------------------------- #
    TUNNEL_MESH_ARTIFACT: _spec(
        TUNNEL_MESH_ARTIFACT,
        absent_error=TunnelNotGeneratedError,
        shape=_shape_mesh_report,
        checks=(
            _glb_check(TUNNEL_MESH_ARTIFACT, TUNNEL_MESH_GLB),
            _mesh_commit_check(
                TUNNEL_MESH_ARTIFACT, TUNNEL_MESH_GLB, mesh_commit_name(TUNNEL_MESH_ARTIFACT)
            ),
        ),
        commit_record=mesh_commit_name(TUNNEL_MESH_ARTIFACT),
    ),
    DEVELOPMENT_MESH_ARTIFACT: _spec(
        DEVELOPMENT_MESH_ARTIFACT,
        absent_error=DevelopmentMeshNotGeneratedError,
        shape=_shape_development_mesh_report,
        checks=(
            _glb_check(DEVELOPMENT_MESH_ARTIFACT, DEVELOPMENT_MESH_GLB),
            _mesh_commit_check(
                DEVELOPMENT_MESH_ARTIFACT,
                DEVELOPMENT_MESH_GLB,
                mesh_commit_name(DEVELOPMENT_MESH_ARTIFACT),
            ),
            _development_mesh_source_check,
        ),
        commit_record=mesh_commit_name(DEVELOPMENT_MESH_ARTIFACT),
        provenance_inputs=(RAMP_SOURCE_FILE,),
    ),
    # -- typed payloads ------------------------------------------------------ #
    LEVELS_ARTIFACT: _spec(
        LEVELS_ARTIFACT,
        absent_error=LevelsNotGeneratedError,
        model=LevelsPayload,
        pre_checks=(_levels_cut_fill_legacy_check,),
        checks=(_levels_cut_fill_version_check,),
    ),
    SHAFTS_ARTIFACT: _spec(
        SHAFTS_ARTIFACT,
        absent_error=ShaftsNotGeneratedError,
        model=ShaftsPayload,
        checks=(
            _upstream_revision_check(
                SHAFTS_ARTIFACT, "levelsRevision", LEVELS_ARTIFACT, ShaftsStaleError
            ),
        ),
        provenance_inputs=(LEVELS_ARTIFACT,),
    ),
    # hardening PR-2 H2-SH: the shaft excavation sweep — a two-file mesh unit
    # (GLB hash + publication sidecar, exactly as the two meshes above) bound
    # to the shafts.json revision it swept (SHAFT_MESH_STALE otherwise)
    SHAFT_MESH_ARTIFACT: _spec(
        SHAFT_MESH_ARTIFACT,
        absent_error=ShaftMeshNotGeneratedError,
        shape=_shape_shaft_mesh_report,
        checks=(
            _glb_check(SHAFT_MESH_ARTIFACT, SHAFT_MESH_GLB),
            _mesh_commit_check(
                SHAFT_MESH_ARTIFACT, SHAFT_MESH_GLB, mesh_commit_name(SHAFT_MESH_ARTIFACT)
            ),
            _upstream_revision_check(
                SHAFT_MESH_ARTIFACT, "shaftsRevision", SHAFTS_ARTIFACT, ShaftMeshStaleError
            ),
        ),
        commit_record=mesh_commit_name(SHAFT_MESH_ARTIFACT),
        provenance_inputs=(SHAFTS_ARTIFACT,),
    ),
    # Phase 21B/C: the ACTIVE PRODUCTION artifact — the compatibility path
    # ``stopes.json`` carries the method-specific typed payload union
    STOPES_ARTIFACT: _spec(
        STOPES_ARTIFACT,
        absent_error=StopesNotGeneratedError,
        parser=parse_production_payload,
        pre_checks=(_stopes_cut_fill_legacy_check,),
        # PR #65 review B1: a Cut & Fill production is the production of the
        # fill cycle its scenario declares (same snapshot, same lock hold)
        checks=(_stopes_fill_cycle_check,),
    ),
    TIMELINE_ARTIFACT: _spec(
        TIMELINE_ARTIFACT,
        absent_error=TimelineNotGeneratedError,
        model=TimelinePayload,
        # PR #65 review B2 (every method): the summary is the summary of the
        # document's own tasks. Then E1 (rule 232) / review B1: the fill cycle
        # of the scenario, of the production artifact of the same snapshot and
        # of the timeline are ONE (scenario ↔ production, production ↔ timeline)
        checks=(_timeline_summary_check, _timeline_fill_cycle_check),
    ),
    COMMUNICATION_ARTIFACT: _spec(
        COMMUNICATION_ARTIFACT,
        absent_error=CommunicationNotGeneratedError,
        model=CommunicationPayload,
    ),
    SENSORS_ARTIFACT: _spec(
        SENSORS_ARTIFACT, absent_error=SensorsNotGeneratedError, model=SensorPayload
    ),
    NETWORK_ARTIFACT: _spec(
        NETWORK_ARTIFACT, absent_error=NetworkNotFoundError, model=NetworkPayload
    ),
    CAPABILITY_GRAPH_ARTIFACT: _spec(
        CAPABILITY_GRAPH_ARTIFACT,
        absent_error=CapabilityGraphNotGeneratedError,
        model=CapabilityGraphPayload,
        checks=(
            _upstream_revision_check(
                CAPABILITY_GRAPH_ARTIFACT,
                "networkRevision",
                NETWORK_ARTIFACT,
                CapabilityGraphStaleError,
            ),
            _capability_network_source_check,
        ),
        provenance_inputs=(NETWORK_ARTIFACT,),
    ),
}


# --------------------------------------------------------------------------- #
# The reader
# --------------------------------------------------------------------------- #


class ArtifactReader:
    """The ONE read authority over ``data/scenarios/{id}/derived/``.

    ``snapshot()`` is the ONLY method that touches the file system, and it
    does so inside ``with store.lock(sid)`` — the same per-scenario lock every
    writer holds across its write + cascade. Nothing is parsed, validated or
    constructed inside the lock; ``read()`` is a PURE function of the captured
    bytes."""

    def __init__(self, store: ScenarioStore) -> None:
        self.store = store

    # -- snapshot (the only filesystem access) ----------------------------- #

    def snapshot(
        self,
        scenario_id: str,
        names: Iterable[str] | None = None,
        *,
        expect_scenario_revision: str | None = None,
        expect_arrays_revision: str | None = None,
        glb_bytes: bool = False,
    ) -> ArtifactSnapshot:
        """Observe ``scenario.json``, ``arrays.npz`` and the files of every
        requested ARTIFACT under one lock hold.

        ``names=None`` observes every registered derived artifact
        (``derived_artifacts()``, which includes ``ramp_source.json``), each
        expanded through ``ArtifactSpec.files`` so a two-file unit is one
        observation pair. JSON files are captured with their bytes; a GLB is
        stat-only unless ``glb_bytes`` is set (the GLB route serves the bytes
        anyway and hashes them against the report).

        ``expect_scenario_revision`` / ``expect_arrays_revision`` bind the
        snapshot to an earlier observation of the scenario document / world
        arrays: a mismatch means the inputs moved under the reader and raises
        ``ReadSnapshotChangedError`` (A9) — never ``StaleInputsError``, which
        is a GENERATION whose inputs moved."""
        requested = self._files_of(names)
        observations: dict[str, FileObservation] = {}
        derived = self.store.derived_dir(scenario_id)
        scenario_data: bytes | None = None
        with self.store.lock(scenario_id):
            scenario_path = self.store.scenario_path(scenario_id)
            scenario_revision = file_revision(scenario_path)
            arrays_revision = file_revision(self.store.arrays_path(scenario_id))
            world_record = self._observe_world_record(derived)
            for file_name in requested:
                want_bytes = file_name.endswith(".json") or glb_bytes
                observations[file_name] = self._observe(derived / file_name, want_bytes)
            if STOPES_ARTIFACT in observations and scenario_revision is not None:
                # the document the production artifact was generated FOR, in
                # the same lock hold as the artifact itself (review B1)
                try:
                    scenario_data = scenario_path.read_bytes()
                except OSError:
                    scenario_data = None
        if expect_scenario_revision is not None and scenario_revision != expect_scenario_revision:
            raise ReadSnapshotChangedError(scenario_id, "scenario.json changed")
        if expect_arrays_revision is not None and arrays_revision != expect_arrays_revision:
            raise ReadSnapshotChangedError(scenario_id, "arrays.npz changed")
        return ArtifactSnapshot(
            scenario_id=scenario_id,
            scenario_revision=scenario_revision,
            arrays_revision=arrays_revision,
            world_record=world_record,
            files=observations,
            scenario_data=scenario_data,
        )

    def observe_with_stat(
        self, scenario_id: str, names: Sequence[str], *, stat_only: Sequence[str] = ()
    ) -> tuple[StatObservation, ...]:
        """The named files of ONE scenario under one lock hold, each with its
        stat identity and its bytes (Phase 24C, rule 238: the design inputs
        of an experiment — the document, the world arrays and their commit
        record, the catalogue, the assumptions).

        A name is ``<file>`` (below the scenario directory) or
        ``derived/<file>``; nothing else is a name. Each file is ``stat`` →
        read → ``stat`` again: bytes that are not the bytes OF the observed
        identity are ``ReadSnapshotChangedError``, never half a file. A file
        that is not there is an absent observation; one that is there and is
        no regular file, or cannot be read, is ``ArtifactMalformedError``.
        A name in ``stat_only`` is observed without its bytes (``data`` is
        ``None``): its identity is all a caller needs of it.
        NEVER WRITES, and it validates nothing — the caller holds what it
        observed against the rules of each file."""
        scenario_dir = self.store.scenario_dir(scenario_id)
        derived = self.store.derived_dir(scenario_id)
        out: list[StatObservation] = []
        with self.store.lock(scenario_id):
            for name in names:
                head, _, tail = name.partition("/")
                plain = tail if tail else head
                if (
                    not plain
                    or plain in (".", "..")
                    or "/" in plain
                    or "\\" in plain
                    or (tail and head != "derived")
                ):
                    raise ValueError(f"'{name}' is not a file of a scenario")
                path = (derived if tail else scenario_dir) / plain
                try:
                    before = path.stat()
                except FileNotFoundError:
                    out.append(StatObservation(name, False, None, None, None, None))
                    continue
                except OSError as err:
                    raise ArtifactMalformedError(name, "it could not be observed") from err
                if not stat.S_ISREG(before.st_mode):
                    raise ArtifactMalformedError(name, "is not a regular file")
                data: bytes | None = None
                if name not in stat_only:
                    try:
                        data = path.read_bytes()
                        after = path.stat()
                    except OSError as err:
                        raise ArtifactMalformedError(name, "its bytes could not be read") from err
                    if (after.st_size, after.st_mtime_ns) != (
                        before.st_size,
                        before.st_mtime_ns,
                    ) or len(data) != before.st_size:
                        raise ReadSnapshotChangedError(
                            scenario_id, f"{name} changed while it was read"
                        )
                out.append(
                    StatObservation(
                        name,
                        True,
                        revision_of_stat(path.name, before.st_size, before.st_mtime_ns),
                        before.st_size,
                        before.st_mtime_ns,
                        data,
                    )
                )
        return tuple(out)

    @classmethod
    def _observe_world_record(cls, derived: Path) -> FileObservation:
        """The WORLD COMMIT RECORD observation. An OSError from the STAT — a
        ``derived/`` that is not a directory, a permission or ELOOP failure —
        is an absent record (a typed 409), never an escaping 500: this guard
        is the first thing that made ``GET …/world`` and ``GET …/world/slice``
        touch ``derived/`` at all, and they must keep the robustness they had
        before it."""
        try:
            return cls._observe(derived / WORLD_RECORD_FILE, True)
        except OSError:
            return FileObservation(WORLD_RECORD_FILE, False, None, None)

    @staticmethod
    def _observe(path: Path, want_bytes: bool) -> FileObservation:
        revision = file_revision(path)
        if revision is None:
            return FileObservation(path.name, False, None, None)
        data: bytes | None = None
        if want_bytes:
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                # it vanished between the stat and the read: ABSENT is the
                # honest observation, never half a document
                return FileObservation(path.name, False, None, None)
            except OSError:
                # present but UNREADABLE (permissions, I/O): the file exists,
                # so ABSENT would be a lie — ``read`` reports it MALFORMED
                return FileObservation(path.name, True, revision, None)
        return FileObservation(path.name, True, revision, data)

    @staticmethod
    def _files_of(names: Iterable[str] | None) -> tuple[str, ...]:
        specs = derived_artifacts() if names is None else tuple(spec(n) for n in names)
        files: list[str] = []
        for artifact in specs:
            for file in artifact.files:
                if file.name not in files:
                    files.append(file.name)
            # the INTERNAL publication sidecar this READ_SPEC declares — it is
            # unregistered, so the registry expansion above cannot yield it
            sidecar = READ_SPECS[artifact.name].commit_record
            if sidecar is not None and sidecar not in files:
                files.append(sidecar)
        # PR #54 review B2: a file derived from the level development is read
        # beside the version-carrying sources, so its LEGACY-by-derivation
        # state is decided inside the SAME snapshot (never a second probe)
        if any(name in LEGACY_DOWNSTREAM_FILES for name in files):
            for sentinel in CUT_FILL_LEGACY_ARTIFACTS:
                if sentinel not in files:
                    files.append(sentinel)
        return tuple(files)

    # -- read (pure over the snapshot) -------------------------------------- #

    def read(self, snapshot: ArtifactSnapshot, name: str) -> ArtifactRead:
        """Classify ONE artifact of ``snapshot``. Never touches the file
        system and never raises the read-state exception — it is carried in
        ``ArtifactRead.error`` so a caller (the scene) can collect them all."""
        read_spec = READ_SPECS[name]
        obs = snapshot.observation(name)
        if obs is None:
            raise KeyError(f"'{name}' was not observed by this snapshot")
        if not obs.present:
            return ArtifactRead(name=name, state=STATE_ABSENT)
        if name in LEGACY_DOWNSTREAM_FILES:
            upstream = self._legacy_upstream(snapshot)
            if upstream is not None:
                return ArtifactRead(
                    name=name,
                    state=STATE_LEGACY,
                    revision=obs.revision,
                    error=CutFillLegacyArtifactError(
                        name,
                        upstream.found_version,
                        upstream.required_version,
                        source_artifact=upstream.artifact,
                    ),
                )
        if obs.data is None:
            return self._malformed(name, obs, "its bytes could not be read")
        try:
            document = json.loads(obs.data)
        except ValueError as err:
            return self._malformed(name, obs, f"invalid JSON ({type(err).__name__})")
        if not isinstance(document, dict):
            return self._malformed(
                name, obs, f"not a JSON object (it is a {type(document).__name__})"
            )
        for pre_check in read_spec.pre_checks:
            outcome = pre_check(document, snapshot)
            if outcome is not None:
                state, error = outcome
                return ArtifactRead(name=name, state=state, revision=obs.revision, error=error)
        if read_spec.model is not None:
            try:
                model: ApiModel | None = read_spec.model.model_validate(document)
            except (ValidationError, TypeError) as err:
                return self._malformed(
                    name, obs, f"does not satisfy {read_spec.model.__name__} ({_first_line(err)})"
                )
        elif read_spec.parser is not None:
            try:
                model = read_spec.parser(document)
            except (ValidationError, TypeError, ValueError) as err:
                return self._malformed(
                    name, obs, f"does not satisfy {read_spec.parser.__name__} ({_first_line(err)})"
                )
        else:
            model = None
        if read_spec.shape is not None:
            defect = read_spec.shape(document)
            if defect is not None:
                return self._malformed(name, obs, defect)
        for check in read_spec.checks:
            outcome = check(document, snapshot)
            if outcome is not None:
                state, error = outcome
                return ArtifactRead(name=name, state=state, revision=obs.revision, error=error)
        return ArtifactRead(
            name=name, state=STATE_VALID, raw=document, model=model, revision=obs.revision
        )

    def _legacy_upstream(self, snapshot: ArtifactSnapshot) -> CutFillLegacyArtifactError | None:
        """The typed error of the first version-carrying source of ``snapshot``
        that reads LEGACY (PR #54 review B2), or ``None``. The sources are not
        downstream files themselves, so this never recurses."""
        for sentinel in CUT_FILL_LEGACY_ARTIFACTS:
            obs = snapshot.observation(sentinel)
            if obs is None or not obs.present:
                continue
            read = self.read(snapshot, sentinel)
            if read.state == STATE_LEGACY and isinstance(read.error, CutFillLegacyArtifactError):
                return read.error
        return None

    @staticmethod
    def _malformed(name: str, obs: FileObservation, detail: str) -> ArtifactRead:
        return ArtifactRead(
            name=name,
            state=STATE_MALFORMED,
            revision=obs.revision,
            error=ArtifactMalformedError(name, detail),
        )

    # -- require / optional ------------------------------------------------- #

    def require(self, scenario_id: str, name: str) -> ArtifactRead:
        """The VALID artifact, or the typed refusal. Guard order (A1 / Q-WORLD-
        GUARD): ``ScenarioNotFoundError`` → ``WorldNotGeneratedError`` → the
        artifact's own ABSENT error → MALFORMED → STALE."""
        return self.require_files(scenario_id, name)[0]

    def require_files(
        self, scenario_id: str, name: str, *, glb_bytes: bool = False
    ) -> tuple[ArtifactRead, ArtifactSnapshot]:
        """:meth:`require` plus the snapshot the read was taken from, so a
        caller that serves FILE BYTES (the two GLB routes) serves the very
        bytes the two-file check hashed against the report's own
        ``artifactRevision`` — never a second read that could have been
        rewritten in between (Stage A §7.2)."""
        read, snapshot = self._read_bound(scenario_id, name, glb_bytes=glb_bytes)
        if read.state == STATE_ABSENT:
            raise self._absent_error(scenario_id, name)
        if read.error is not None:
            raise read.error
        return read, snapshot

    def optional(self, scenario_id: str, name: str) -> ArtifactRead | None:
        """``None`` when the artifact is ABSENT (a legitimately optional
        artifact, rule 184), otherwise :meth:`require`'s contract."""
        read, _ = self._read_bound(scenario_id, name)
        if read.state == STATE_ABSENT:
            return None
        if read.error is not None:
            raise read.error
        return read

    # -- the world guard (ONE definition, four enforcement points) ---------- #

    @staticmethod
    def require_world(snapshot: ArtifactSnapshot) -> None:
        """The world guard: the scenario exists, a world was generated, and
        that world is the COMMITTED generation of this document (AC-01F.2
        correction B1). A1 order — ``SCENARIO_NOT_FOUND`` →
        ``WORLD_NOT_GENERATED`` → ``WORLD_PUBLICATION_STALE``. Derived
        artifacts are never trusted without a VALID world.

        A PURE function of the snapshot: the record's bytes were captured
        under the store lock beside the two revisions it is compared against,
        so the three observations are one instant, and nothing is parsed,
        repaired or re-published on a read path. It carries the whole ladder
        rather than asserting a caller's order, so a snapshot with no scenario
        or no world answers the SAME code here as anywhere else (an ``assert``
        would also be stripped by ``python -O``, and the stripped code would
        answer this 409 for a scenario that does not exist).

        The FIVE enforcement points: :meth:`_read_bound` (every direct derived
        read), ``WorldService.load_bound`` (``/world``, ``/world/slice``, the
        scene and every builder that loads the world),
        ``DesignService._ramp_snapshot`` (``/design/ramp``,
        ``/design/ramp-source``), ``DesignService.set_ramp_source`` and the
        ``select_layout_candidate`` idempotency probe."""
        if snapshot.scenario_revision is None:
            raise ScenarioNotFoundError(snapshot.scenario_id)
        if snapshot.arrays_revision is None:
            # derived artifacts are never trusted without a world (A1)
            raise WorldNotGeneratedError(snapshot.scenario_id)
        observation = snapshot.world_record
        record: object = None
        detail: str | None = None
        if observation.present and observation.data is None:
            # present but UNREADABLE — ``_observe`` distinguishes that from
            # ABSENT deliberately, so the message must not say "missing"
            detail = f"{WORLD_RECORD_FILE} is present but its bytes could not be read"
        elif observation.data is not None:
            try:
                record = json.loads(observation.data)
            except (ValueError, RecursionError):
                # RecursionError, not ValueError, is what a deeply nested
                # document raises: without it a degenerate record escapes as
                # an unmapped 500 on every route this guard protects
                record = None
        if detail is None:
            detail = record_rejection(
                record,
                scenario_id=snapshot.scenario_id,
                scenario_revision=snapshot.scenario_revision,
                arrays_revision=snapshot.arrays_revision,
            )
        if detail is not None:
            raise WorldPublicationStaleError(snapshot.scenario_id, detail)

    def _read_bound(
        self, scenario_id: str, name: str, *, glb_bytes: bool = False
    ) -> tuple[ArtifactRead, ArtifactSnapshot]:
        read_spec = READ_SPECS[name]
        names = (name, *read_spec.provenance_inputs, *read_spec.agreement_inputs)
        snapshot = self.snapshot(scenario_id, names, glb_bytes=glb_bytes)
        self.require_world(snapshot)
        return self.read(snapshot, name), snapshot

    @staticmethod
    def _absent_error(scenario_id: str, name: str) -> Exception:
        absent_error = READ_SPECS[name].absent_error
        if absent_error is None:
            raise ValueError(
                f"'{name}' has a documented absent default "
                f"({READ_SPECS[name].absent_default}); read it through resolve_ramp_source"
            )
        return absent_error(scenario_id)

    # -- the one absent DEFAULT (rule 150) ---------------------------------- #

    def resolve_ramp_source(self, snapshot: ArtifactSnapshot) -> RampSource:
        """The active ramp source of a snapshot: ABSENT → ``LEGACY`` (the
        documented rule-150 default — LEGACY IS the absence of the file);
        present but not a usable document → ``ArtifactMalformedError`` (A7:
        never a silent LEGACY)."""
        read = self.read(snapshot, RAMP_SOURCE_FILE)
        if read.state == STATE_ABSENT:
            return "LEGACY"
        if read.error is not None:
            raise read.error
        assert read.raw is not None
        source = read.raw["activeSource"]
        assert source in RAMP_SOURCES
        return source  # type: ignore[no-any-return]


def _first_line(err: Exception) -> str:
    """A one-line, path-free summary of a validation failure: the public
    detail of a read refusal never carries a traceback, a filesystem path or
    an exception repr (A14)."""
    text = str(err).strip().splitlines()
    return text[0] if text else type(err).__name__

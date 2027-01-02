"""Mine analysis service (Phase 22A/B): ONE coherent validated snapshot →
pure projection → ``MineAnalysisPayload``. Read-only — nothing is generated,
persisted or invalidated; ``economics.json`` is the only file this service
ever writes, and it is a user-authored assumption document beside
``scenario.json`` (never a derived artifact, never a fingerprint input).

Evaluation boundary (A2, rule 236): the what-if and the sensitivity are
CAPTURE → EVALUATE → RE-OBSERVE. This service captures (reads, validates,
builds an ``EvaluationSnapshot``) and re-observes the files afterwards; the
evaluation itself is ``minegen.analysis.evaluation`` and reads the snapshot
alone. ``capture_evaluation`` hands the snapshot out for evaluations that are
not a live request, through a read that cannot write.

Keeping a capture (Phase 24, rule 237): ``capture_evaluation_record`` hands
out, beside the snapshot, WHAT THE CAPTURE OBSERVED byte for byte
(:class:`EvaluationObservation` — the scenario document, the world commit
record, every file of the read set with its revision, the validated
assumptions), and ``restore_evaluation`` builds the snapshot again from such
an observation through the SAME pure half of the capture: the same reader,
the same pair / revision / ramp checks, the same consistency checks. Nothing
of a mine is read on the way back — an observation that was kept is evaluated
whatever happened to the mine it came from. ``observe_evaluation_sources``
answers the other question, whether the mine is still what was observed,
from the files' stat identities alone.

Snapshot consistency (directive §10; PR #48 review blocker): the scenario
document is read through the ONE bound read (``ScenarioStore.get_bound``,
stat → get → re-stat) and the artifact snapshot is taken with
``expect_scenario_revision`` = that revision, so the document object and
every observation are ONE ``scenario.json`` revision — a same-id PUT
between the two is ``READ_SNAPSHOT_CHANGED``, never an old document
projected beside new artifacts. The sources actually consumed —
``scenario.json``, ``arrays.npz`` and the world commit record (world
binding), ``network.json``, ``stopes.json``, ``timeline.json`` and
``economics.json`` — are observed under the store lock BEFORE the
projection and re-observed AFTER it; any movement is
``READ_SNAPSHOT_CHANGED``. Ramp / levels / shafts are not read
(the network is the development authority), so they are not part of the
consistency set.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from minegen.analysis.builder import AnalysisInputs, SourceRead, build_analysis
from minegen.analysis.capacity.builder import (
    CapacityEvaluation,
    build_capacity_baseline,
    evaluate_capacity,
)
from minegen.analysis.capacity.models import (
    CapacityBaselinePayload,
    CapacityPayload,
    CapacityRequest,
)
from minegen.analysis.economics import (
    EconomicsConfig,
    EconomicsConfigResponse,
    EconomicsObservation,
    canonical_json,
    config_revision,
    economics_path,
    observe_economics,
    write_economics,
)
from minegen.analysis.evaluation import (
    EvaluationProvenance,
    EvaluationSnapshot,
    ObservedFile,
    evaluate_case,
    evaluate_sensitivity,
)
from minegen.analysis.fill_cycle_comparison import (
    FillCycleChoice,
    FillCycleComparisonPayload,
    compare_fill_cycles,
)
from minegen.analysis.layout_comparison import (
    LayoutComparisonPayload,
    build_layout_comparison,
)
from minegen.analysis.models import MineAnalysisPayload
from minegen.analysis.playback import PlaybackPayload, build_playback
from minegen.analysis.schedule_facts import ScheduleFactsPayload, build_schedule_facts
from minegen.analysis.sensitivity import (
    SensitivityInputs,
    SensitivityPayload,
    WhatIfFactors,
    WhatIfOutcome,
)
from minegen.analysis.timeseries import DEFAULT_BUCKET_DAYS, TimeseriesPayload, build_timeseries
from minegen.assessment.builder import CatalogueShapeError
from minegen.core.artifacts import (
    LAYOUT_V2_ARTIFACT,
    LAYOUT_V2_SELECTED_ARTIFACT,
    LEVEL_ACCESSES_ARTIFACT,
    LEVELS_ARTIFACT,
    NETWORK_ARTIFACT,
    RAMP_SOURCE_FILE,
    SCENARIO_FILE,
    SHAFTS_ARTIFACT,
    STOPES_ARTIFACT,
    TIMELINE_ARTIFACT,
)
from minegen.core.models import SCENARIO_SCHEMA_VERSION, Scenario
from minegen.core.revision import file_revision
from minegen.core.world_record import WORLD_RECORD_FILE
from minegen.services.artifact_errors import (
    ArtifactMalformedError,
    ReadSnapshotChangedError,
    WorldNotGeneratedError,
)
from minegen.services.artifact_reader import (
    STATE_ABSENT,
    ArtifactRead,
    ArtifactReader,
    ArtifactSnapshot,
    FileObservation,
)
from minegen.services.effective_ramp import RAMP_FILES, resolve_effective_ramp
from minegen.services.scenario_service import ScenarioStore
from minegen.services.shared_computation import Checkpoint, Interest, SharedComputations
from minegen.services.world_service import WorldService
from minegen.world.synthetic_world import SyntheticWorld

__all__ = [
    "ANALYSIS_ARTIFACTS",
    "LAYOUT_COMPARISON_ARTIFACTS",
    "SENSITIVITY_ARTIFACTS",
    "AnalysisService",
    "CapturedEvaluation",
    "EvaluationObservation",
    "EvaluationRecordUnsupportedError",
    "EvaluationSourceState",
]

#: the derived artifacts the analysis consumes (development authority,
#: active production artifact, timeline)
ANALYSIS_ARTIFACTS: tuple[str, ...] = (NETWORK_ARTIFACT, STOPES_ARTIFACT, TIMELINE_ARTIFACT)

#: hardening PR-2 H3 §8.3: the sensitivity what-if additionally reads the
#: owning-centerline documents the in-memory reschedule needs (the Effective
#: Ramp resolution files, levels, shafts) — all observed in the ONE snapshot
SENSITIVITY_ARTIFACTS: tuple[str, ...] = tuple(
    dict.fromkeys([*ANALYSIS_ARTIFACTS, *RAMP_FILES, LEVELS_ARTIFACT, SHAFTS_ARTIFACT])
)

#: the sources the Phase 22C layout comparison consumes (directive §9): the
#: catalogue, the selection with its co-published level accesses (the
#: reader's pair unit — observed so a stale / malformed half refuses), and
#: the ramp-source switch; ``economics.json`` is observed beside them
LAYOUT_COMPARISON_ARTIFACTS: tuple[str, ...] = (
    LAYOUT_V2_ARTIFACT,
    LAYOUT_V2_SELECTED_ARTIFACT,
    LEVEL_ACCESSES_ARTIFACT,
    RAMP_SOURCE_FILE,
)


@dataclass(frozen=True)
class EvaluationObservation:
    """What ONE evaluation capture observed, byte for byte — everything the
    pure half of the capture reads, and nothing it does not: no world arrays,
    no mesh. Kept (Phase 24), it is the way back to the snapshot:
    ``AnalysisService.restore_evaluation``.

    The revisions are the ones the capture observed (they say where the bytes
    came from and are what the reader's revision checks compare); the bytes
    are the content. A file that was not there is recorded as absent, one that
    was there and could not be read as present without bytes — each restores
    to exactly what the capture saw."""

    #: the id the scenario was captured under (the world commit record names it)
    scenario_id: str
    scenario_revision: str
    #: ``scenario.json`` at that revision
    scenario_data: bytes
    arrays_revision: str | None
    world_record: FileObservation
    #: every derived file of the read set, sorted by name
    files: tuple[FileObservation, ...]
    #: the validated assumptions in their canonical form (what
    #: ``write_economics`` writes); ``None`` = not configured
    economics_data: bytes | None
    economics_file_revision: str | None


@dataclass(frozen=True)
class CapturedEvaluation:
    """A capture for the record: the snapshot, and what it was built from."""

    snapshot: EvaluationSnapshot
    observation: EvaluationObservation


@dataclass(frozen=True)
class EvaluationSourceState:
    """The files an evaluation capture observes, as they are at ONE instant —
    stat identities only, no document read. ``fingerprint()`` is comparable
    with ``EvaluationProvenance.fingerprint()``: equal exactly when no observed
    file was created, removed or written since that capture."""

    scenario_revision: str
    arrays_revision: str | None
    world_record: ObservedFile
    files: tuple[ObservedFile, ...]
    economics_file_revision: str | None

    def fingerprint(self) -> tuple[Any, ...]:
        return (
            self.scenario_revision,
            self.arrays_revision,
            (self.world_record.present, self.world_record.revision),
            tuple((f.name, f.present, f.revision) for f in self.files),
            self.economics_file_revision,
        )


class EvaluationRecordUnsupportedError(Exception):
    """A kept observation that this build cannot evaluate again: its scenario
    document is of another schema version. Nothing is migrated on the way
    back — the results stored with it stay readable, a new evaluation of it is
    refused. Internal (no route raises it)."""

    def __init__(self, found_version: int, current_version: int) -> None:
        self.found_version = found_version
        self.current_version = current_version
        super().__init__(
            f"the kept scenario document is of schemaVersion {found_version}; this build "
            f"evaluates schemaVersion {current_version} and migrates nothing it kept"
        )


#: Fill-cycle comparisons computed at the same time in this process: the size
#: of the design job pool (``JobService(max_workers=2)``) — the comparison runs
#: the same production and timeline engines, in memory.
FILL_CYCLE_COMPARISONS_AT_ONCE = 2
#: … and of ONE mine: its alternatives are computed one after the other.
FILL_CYCLE_COMPARISONS_PER_MINE = 1
#: … and how many more may wait for their turn before the next one is refused
#: (429 ``FILL_CYCLE_COMPARISON_BUSY``) instead of queueing without end.
FILL_CYCLE_COMPARISONS_WAITING = 8

#: the fill-cycle comparisons being computed in this process — ONE registry
#: whatever number of service objects the requests were handed (PR #73 R3).
#: Follow-up: DIFFERENT alternatives no longer all enter the engines together
#: — they take turns within the three limits above, and a comparison whose
#: every requester went away gives its turn up or stops at its next stage.
FILL_CYCLE_COMPARISONS = SharedComputations(
    limit=FILL_CYCLE_COMPARISONS_AT_ONCE,
    per_group=FILL_CYCLE_COMPARISONS_PER_MINE,
    max_waiting=FILL_CYCLE_COMPARISONS_WAITING,
)


class AnalysisService:
    def __init__(self, store: ScenarioStore) -> None:
        self.store = store
        self._reader = ArtifactReader(store)

    # -- economics config ----------------------------------------------------- #

    def economics_config(self, scenario_id: str) -> EconomicsConfigResponse:
        self.store.get(scenario_id)  # 404 / schema 422 / migration-on-read
        obs = observe_economics(self.store, scenario_id)
        return EconomicsConfigResponse(
            configured=obs.config is not None, revision=obs.revision, config=obs.config
        )

    def put_economics_config(
        self, scenario_id: str, config: EconomicsConfig
    ) -> EconomicsConfigResponse:
        """Validate (the route's 422) → atomic write → revision. Touches no
        mine artifact: no derived deletion, no fingerprint, no cache."""
        self.store.get(scenario_id)
        revision = write_economics(self.store, scenario_id, config)
        return EconomicsConfigResponse(configured=True, revision=revision, config=config)

    # -- analysis ------------------------------------------------------------- #

    def _optional(self, snapshot: ArtifactSnapshot, name: str) -> SourceRead | None:
        read: ArtifactRead = self._reader.read(snapshot, name)
        if read.state == STATE_ABSENT:
            return None
        if read.error is not None:
            raise read.error
        assert read.model is not None and read.raw is not None
        return SourceRead(model=read.model, raw=read.raw, revision=read.revision or "")

    def _optional_read(self, snapshot: ArtifactSnapshot, name: str) -> ArtifactRead | None:
        """ABSENT → ``None``, any read error → raised, VALID → the read (raw
        document; the layout artifacts declare no typed payload model)."""
        read = self._reader.read(snapshot, name)
        if read.state == STATE_ABSENT:
            return None
        if read.error is not None:
            raise read.error
        assert read.raw is not None
        return read

    @staticmethod
    def _fingerprint(snapshot: ArtifactSnapshot, economics: EconomicsObservation) -> Any:
        return (
            snapshot.scenario_revision,
            snapshot.arrays_revision,
            # the world commit record is consumed by ``require_world`` and is
            # therefore part of the coherent set (PR #48 review)
            (snapshot.world_record.present, snapshot.world_record.revision),
            tuple(
                (name, obs.present, obs.revision) for name, obs in sorted(snapshot.files.items())
            ),
            economics.file_revision,
        )

    def _bound_inputs(
        self, scenario_id: str, artifacts: tuple[str, ...] = ANALYSIS_ARTIFACTS
    ) -> tuple[AnalysisInputs, Any, EconomicsObservation]:
        """The ONE bound read + artifact snapshot + economics observation every
        analysis projection starts from (``timeseries`` / the capacity
        comparison; ``analyze`` spells it out)."""
        scenario, scenario_revision = self.store.get_bound(scenario_id)
        return self._inputs_at(scenario_id, scenario, scenario_revision, artifacts)

    def _inputs_at(
        self,
        scenario_id: str,
        scenario: Scenario,
        scenario_revision: str,
        artifacts: tuple[str, ...],
    ) -> tuple[AnalysisInputs, ArtifactSnapshot, EconomicsObservation]:
        """The artifact snapshot AT the revision the document was bound to,
        the economics observation and the three typed sources. The bound read
        is the caller's: ``get_bound`` for a live request, ``read_bound`` for
        a capture that may not write."""
        snapshot = self._reader.snapshot(
            scenario_id, artifacts, expect_scenario_revision=scenario_revision
        )
        economics = observe_economics(self.store, scenario_id)
        inputs = self._inputs_of(scenario, scenario_revision, snapshot, economics)
        return inputs, snapshot, economics

    def _inputs_of(
        self,
        scenario: Scenario,
        scenario_revision: str,
        snapshot: ArtifactSnapshot,
        economics: EconomicsObservation,
    ) -> AnalysisInputs:
        """The three typed sources of ONE observation. PURE: every byte was
        observed before this is called — by the reader under the store lock
        (a capture), or by a capture long ago (a restore)."""
        assert snapshot.scenario_revision == scenario_revision  # bound by the caller
        world_generated = True
        try:
            self._reader.require_world(snapshot)
        except WorldNotGeneratedError:
            world_generated = False
        network = self._optional(snapshot, NETWORK_ARTIFACT) if world_generated else None
        production = self._optional(snapshot, STOPES_ARTIFACT) if world_generated else None
        timeline = self._optional(snapshot, TIMELINE_ARTIFACT) if world_generated else None
        return AnalysisInputs(
            scenario=scenario,
            scenario_revision=scenario_revision,
            world_generated=world_generated,
            network=network,
            production=production,
            timeline=timeline,
            economics=economics.config,
            economics_revision=economics.revision,
        )

    def _verify_unmoved(
        self,
        scenario_id: str,
        snapshot: Any,
        economics: EconomicsObservation,
        what: str,
        artifacts: tuple[str, ...] = ANALYSIS_ARTIFACTS,
    ) -> None:
        self._verify_fingerprint(
            scenario_id,
            self._fingerprint(snapshot, economics),
            f"the {what} was computed",
            artifacts,
        )

    def _verify_fingerprint(
        self, scenario_id: str, fingerprint: Any, while_what: str, artifacts: tuple[str, ...]
    ) -> None:
        """Observe the same files again and compare EVERYTHING that was
        observed — the scenario document, the world arrays and commit record,
        every derived file of ``artifacts`` (present or not, with its
        revision) and the assumption FILE — never the five revisions of a
        response alone."""
        after = self._reader.snapshot(scenario_id, artifacts)
        after_economics = observe_economics(self.store, scenario_id)
        if self._fingerprint(after, after_economics) != fingerprint:
            raise ReadSnapshotChangedError(
                scenario_id, f"analysis sources changed while {while_what}"
            )

    def timeseries(self, scenario_id: str, bucket_days: float | None = None) -> TimeseriesPayload:
        """Hardening PR-2 H3 §6: the READ-ONLY bucketed time series. Same
        bound-snapshot protocol as :meth:`analyze`; ``bucketDays`` defaults
        to the configured ``cashflowBucketDays`` (else the 30-day display
        default). Nothing is persisted or invalidated."""
        inputs, snapshot, economics = self._bound_inputs(scenario_id)
        resolution = (
            bucket_days
            if bucket_days is not None
            else economics.config.cashflow_bucket_days
            if economics.config is not None
            else DEFAULT_BUCKET_DAYS
        )
        payload = build_timeseries(inputs, resolution)
        self._verify_unmoved(scenario_id, snapshot, economics, "time series")
        return payload

    def playback(self, scenario_id: str) -> PlaybackPayload:
        """Acceptance C1: the READ-ONLY point-in-time playback of the stored
        baseline schedule — the same bound-snapshot protocol and the same
        ledger entries as :meth:`timeseries`. Nothing is persisted."""
        inputs, snapshot, economics = self._bound_inputs(scenario_id)
        payload = build_playback(inputs)
        self._verify_unmoved(scenario_id, snapshot, economics, "playback")
        return payload

    def schedule_facts(self, scenario_id: str) -> ScheduleFactsPayload:
        """Acceptance B1: the READ-ONLY facts of the stored baseline schedule
        — milestones, the chain that ends it, and (Cut & Fill) its fill
        cycles — from verified sources. Nothing is persisted."""
        inputs, snapshot, economics = self._bound_inputs(scenario_id)
        payload = build_schedule_facts(inputs)
        self._verify_unmoved(scenario_id, snapshot, economics, "schedule facts")
        return payload

    def fill_cycle_comparison(
        self,
        scenario_id: str,
        choice: FillCycleChoice,
        worlds: WorldService,
        interest: Interest | None = None,
    ) -> FillCycleComparisonPayload:
        """Acceptance B2: the stored Cut & Fill schedule beside the schedule
        of another fill cycle on the SAME mine. READ-ONLY: ONE bound snapshot
        (the analysis sources and the documents the timeline builder reads),
        the stored world at the revisions of that snapshot, the product's own
        generators in memory, and every observed file observed again before
        the answer is handed out (409 ``READ_SNAPSHOT_CHANGED`` when one
        moved). Nothing is persisted, and nothing becomes a baseline.

        ``interest`` is how the request says its client went away
        (``Interest.leave``): a comparison nobody waits for any more gives
        its turn up, or stops at its next stage, and raises
        ``ComputationCancelledError``. Too many comparisons waiting raises
        ``ComputationBusyError`` before anything is queued."""
        scenario, scenario_revision = self.store.get_bound(scenario_id)
        inputs, snapshot, economics = self._inputs_at(
            scenario_id, scenario, scenario_revision, SENSITIVITY_ARTIFACTS
        )
        captured, fingerprint = self._evaluation_of(inputs, snapshot, economics)

        def load_world() -> SyntheticWorld:
            _, world, at_scenario, at_arrays = worlds.load_bound(scenario_id)
            if (at_scenario, at_arrays) != (scenario_revision, snapshot.arrays_revision):
                raise ReadSnapshotChangedError(
                    scenario_id, "the world changed while the fill cycles were compared"
                )
            return world

        def compute(checkpoint: Checkpoint) -> FillCycleComparisonPayload:
            payload = compare_fill_cycles(captured.inputs(), load_world, choice, checkpoint)
            self._verify_fingerprint(
                scenario_id, fingerprint, "the fill cycles were compared", SENSITIVITY_ARTIFACTS
            )
            return payload

        # PR #73 review R3: the SAME question asked again while it is being
        # answered — the same store, mine, observed files (economics included)
        # and alternative — is not computed again: it waits for that answer.
        # Another alternative, or the same one after a file moved, has another
        # key and is computed for itself; nothing is kept once it is answered.
        # Follow-up: it is computed for itself IN ITS TURN — one comparison of
        # a mine at a time, two in the process, a bounded number waiting. What
        # was read above is what it is computed on; a file that moved while it
        # waited is found by the two checks inside ``compute`` (409).
        mine = (str(self.store.root), scenario_id)
        question = (*mine, fingerprint, choice.key())
        return FILL_CYCLE_COMPARISONS.run(question, checked=compute, group=mine, interest=interest)

    # -- evaluation: capture → evaluate → re-observe (A2, rule 236) ----------- #

    def _evaluation_at(
        self, scenario_id: str, scenario: Scenario, scenario_revision: str
    ) -> tuple[EvaluationSnapshot, Any]:
        """Everything a what-if reads, from ONE artifact snapshot at the bound
        revision — the analysis sources plus the owning-centerline documents
        of the in-memory reschedule (the Effective Ramp of the ACTIVE source
        with its pair checks, the levels, the level accesses of a LAYOUT_V2
        ramp, the shafts) — as an :class:`EvaluationSnapshot`, and the
        fingerprint of what was observed. A missing optional document is
        ``None`` (the evaluation answers NOT_AVAILABLE); a present unusable
        one raises its typed read error.

        Every object handed to the snapshot is parsed here, from the bytes
        this call observed, and referenced by nothing else once this returns:
        the snapshot adopts them (no second parse, no copy of the mine)."""
        inputs, snapshot, economics = self._inputs_at(
            scenario_id, scenario, scenario_revision, SENSITIVITY_ARTIFACTS
        )
        return self._evaluation_of(inputs, snapshot, economics)

    def _evaluation_of(
        self, inputs: AnalysisInputs, snapshot: ArtifactSnapshot, economics: EconomicsObservation
    ) -> tuple[EvaluationSnapshot, Any]:
        """The snapshot of ONE observation and the fingerprint of what was
        observed. PURE (see ``_inputs_of``): the reader's pair, revision and
        ramp checks run on the observed bytes and revisions, wherever those
        were observed."""
        scenario, scenario_revision = inputs.scenario, inputs.scenario_revision
        ramp: dict[str, Any] | None = None
        levels: dict[str, Any] | None = None
        accesses: dict[str, Any] | None = None
        shafts: dict[str, Any] | None = None
        active_source: str | None = None
        if inputs.world_generated:
            resolution = resolve_effective_ramp(snapshot, self._reader)
            active_source = resolution.active_source
            ramp = resolution.payload
            levels_read = self._optional_read(snapshot, LEVELS_ARTIFACT)
            levels = None if levels_read is None else levels_read.raw
            if resolution.active_source == "LAYOUT_V2":
                accesses_read = self._optional_read(snapshot, LEVEL_ACCESSES_ARTIFACT)
                accesses = None if accesses_read is None else accesses_read.raw
            shafts_read = self._optional_read(snapshot, SHAFTS_ARTIFACT)
            shafts = None if shafts_read is None else shafts_read.raw
        provenance = EvaluationProvenance(
            # the id the captured DOCUMENT carries: the store keeps a scenario
            # under its own id, and a snapshot refuses a record of another mine
            scenario_id=scenario.id,
            scenario_revision=scenario_revision,
            arrays_revision=snapshot.arrays_revision,
            world_record=ObservedFile(
                WORLD_RECORD_FILE, snapshot.world_record.present, snapshot.world_record.revision
            ),
            files=tuple(
                ObservedFile(name, obs.present, obs.revision)
                for name, obs in sorted(snapshot.files.items())
            ),
            economics_file_revision=economics.file_revision,
            economics_revision=economics.revision,
            world_generated=inputs.world_generated,
            active_ramp_source=active_source,
        )
        fingerprint = self._fingerprint(snapshot, economics)
        assert provenance.fingerprint() == fingerprint  # ONE definition of "moved"
        captured = EvaluationSnapshot.adopting(
            SensitivityInputs(
                analysis=inputs,
                ramp_payload=ramp,
                levels_payload=levels,
                accesses_payload=accesses,
                shafts_payload=shafts,
            ),
            provenance,
        )
        return captured, fingerprint

    def capture_evaluation(
        self, scenario_id: str, expected_scenario_revision: str | None = None
    ) -> EvaluationSnapshot:
        """The fixed inputs of a what-if for evaluations that are NOT a live
        request (``analysis.evaluation.evaluate_case`` /
        ``evaluate_sensitivity``): captured once, evaluated as often as
        needed, unaffected by anything that happens to the mine afterwards.

        NEVER WRITES. The scenario document is read through
        ``ScenarioStore.read_bound``: a document of an earlier schema version
        is refused with ``ScenarioUpgradeRequiredError`` BEFORE anything is
        written — the migration-on-read of the live routes is not performed
        here — and a demo is read in place.

        ``expected_scenario_revision`` is the ``scenario.json`` revision the
        caller means (``sources.scenarioRevision`` of a response it is looking
        at): another revision on disk is ``ReadSnapshotChangedError`` and no
        snapshot is returned.

        In this order: the bound document read; ONE artifact snapshot at that
        revision with the assumptions beside it; every source validated (a
        missing optional source is absent in the snapshot, a present unusable
        one raises its own typed error — never rewritten as a conflict); the
        analysis's consistency checks; and, as the LAST thing before the
        snapshot is handed out, every observed file observed again and
        compared (``ReadSnapshotChangedError`` when one moved)."""
        return self._capture(scenario_id, expected_scenario_revision)[0]

    def _capture(
        self, scenario_id: str, expected_scenario_revision: str | None
    ) -> tuple[EvaluationSnapshot, Scenario, ArtifactSnapshot, EconomicsObservation]:
        scenario, scenario_revision = self.store.read_bound(scenario_id)
        if (
            expected_scenario_revision is not None
            and scenario_revision != expected_scenario_revision
        ):
            raise ReadSnapshotChangedError(
                scenario_id,
                f"scenario.json is at revision {scenario_revision}, "
                f"not the expected {expected_scenario_revision}",
            )
        inputs, observed, economics = self._inputs_at(
            scenario_id, scenario, scenario_revision, SENSITIVITY_ARTIFACTS
        )
        captured, fingerprint = self._evaluation_of(inputs, observed, economics)
        captured.verify()
        self._verify_fingerprint(
            scenario_id, fingerprint, "the evaluation inputs were captured", SENSITIVITY_ARTIFACTS
        )
        return captured, scenario, observed, economics

    def capture_evaluation_record(
        self, scenario_id: str, expected_scenario_revision: str | None = None
    ) -> CapturedEvaluation:
        """:meth:`capture_evaluation`, and beside the snapshot what the
        capture OBSERVED, byte for byte — to be kept and evaluated again
        later (:meth:`restore_evaluation`). The same read that cannot write,
        the same checks, the same refusals; ONE capture of the mine.

        The bytes are the ones the snapshot was built from: the scenario
        document is the observation of the artifact snapshot, taken under the
        same lock hold and at the same revision as the bound read, and it is
        held against the document the snapshot carries before it is handed
        out."""
        captured, scenario, observed, economics = self._capture(
            scenario_id, expected_scenario_revision
        )
        data = observed.scenario_data
        if data is None or observed.scenario_revision is None:
            raise ArtifactMalformedError(SCENARIO_FILE, "its bytes could not be read")
        if self._scenario_of(data) != scenario:
            raise ReadSnapshotChangedError(
                scenario_id, "scenario.json changed while the evaluation inputs were captured"
            )
        return CapturedEvaluation(
            snapshot=captured,
            observation=EvaluationObservation(
                scenario_id=observed.scenario_id,
                scenario_revision=observed.scenario_revision,
                scenario_data=data,
                arrays_revision=observed.arrays_revision,
                world_record=observed.world_record,
                files=tuple(obs for _name, obs in sorted(observed.files.items())),
                economics_data=(
                    None
                    if economics.config is None
                    else canonical_json(economics.config).encode("utf-8")
                ),
                economics_file_revision=economics.file_revision,
            ),
        )

    @staticmethod
    def _scenario_of(data: bytes) -> Scenario:
        """The scenario document of kept bytes, as ``ScenarioStore.read_bound``
        decides it: the current schema version or nothing."""
        raw = json.loads(data.decode("utf-8"))
        if not isinstance(raw, dict):
            raise ArtifactMalformedError(SCENARIO_FILE, "is not a JSON object")
        declared: Any = raw.get("schemaVersion", raw.get("schema_version", 1))
        version = int(declared)
        if version != SCENARIO_SCHEMA_VERSION:
            raise EvaluationRecordUnsupportedError(version, SCENARIO_SCHEMA_VERSION)
        return Scenario.model_validate(raw)

    def restore_evaluation(self, observation: EvaluationObservation) -> EvaluationSnapshot:
        """The snapshot of a KEPT observation — the pure half of the capture
        again, on the bytes and revisions the capture observed.

        READS NO MINE: not the store, not a file. Whatever became of the
        scenario the observation was taken from, the answer is the same; and
        nothing of a mine that exists today is put in the place of something
        the observation lacks. Every check of the capture runs: the document
        and the assumptions are validated, the world record is held against
        the recorded revisions, each source is read by the artifact reader
        (type, shape, the selection / level-access pair, the recorded upstream
        revisions, the Effective Ramp of the recorded active source), the
        snapshot refuses a record that does not describe its inputs, and the
        analysis's consistency checks run before it is handed out. What a
        check raises is raised here; the caller decides what a damaged record
        means."""
        scenario = self._scenario_of(observation.scenario_data)
        config: EconomicsConfig | None = None
        if observation.economics_data is not None:
            try:
                config = EconomicsConfig.model_validate(json.loads(observation.economics_data))
            except (ValueError, ValidationError) as err:
                raise ArtifactMalformedError(
                    "economics.json", "the kept assumptions do not validate"
                ) from err
        economics = EconomicsObservation(
            config,
            None if config is None else config_revision(config),
            observation.economics_file_revision,
        )
        observed = ArtifactSnapshot(
            scenario_id=observation.scenario_id,
            scenario_revision=observation.scenario_revision,
            arrays_revision=observation.arrays_revision,
            world_record=observation.world_record,
            files={obs.name: obs for obs in observation.files},
            scenario_data=observation.scenario_data,
        )
        inputs = self._inputs_of(scenario, observation.scenario_revision, observed, economics)
        captured, _fingerprint = self._evaluation_of(inputs, observed, economics)
        captured.verify()
        return captured

    def observe_evaluation_sources(
        self, scenario_id: str, names: Sequence[str]
    ) -> EvaluationSourceState | None:
        """The stat identities, NOW, of the files an evaluation capture
        observes — the scenario document, the world arrays and commit record,
        the derived files ``names`` (the names a provenance recorded) and the
        assumption file — under one lock hold. ``None`` when there is no
        scenario document. Reads no document and never writes; an error of
        the file system is raised as it is (the caller cannot tell then
        whether the mine moved)."""
        path = self.store.scenario_path(scenario_id)
        if not path.is_file():
            return None
        derived = self.store.derived_dir(scenario_id)
        with self.store.lock(scenario_id):
            scenario_revision = file_revision(path)
            if scenario_revision is None:
                return None
            arrays_revision = file_revision(self.store.arrays_path(scenario_id))
            world = file_revision(derived / WORLD_RECORD_FILE)
            files = tuple(
                ObservedFile(name, revision is not None, revision)
                for name, revision in (
                    (name, file_revision(derived / name)) for name in sorted(names)
                )
            )
            economics = file_revision(economics_path(self.store, scenario_id))
        return EvaluationSourceState(
            scenario_revision=scenario_revision,
            arrays_revision=arrays_revision,
            world_record=ObservedFile(WORLD_RECORD_FILE, world is not None, world),
            files=files,
            economics_file_revision=economics,
        )

    def sensitivity(
        self, scenario_id: str, perturbations_pct: tuple[float, ...] | None = None
    ) -> SensitivityPayload:
        """Hardening PR-2 H3 §8.3: the finite what-if grid (nine declared
        parameters × the perturbations) over the current authoritative
        quantities and timing; schedule parameters rerun the timeline builder
        in memory. Read-only — nothing persisted, nothing invalidated.

        ONE capture for the base and every case; the files are observed again
        after the grid is computed (409 ``READ_SNAPSHOT_CHANGED``)."""
        scenario, scenario_revision = self.store.get_bound(scenario_id)
        captured, fingerprint = self._evaluation_at(scenario_id, scenario, scenario_revision)
        payload = evaluate_sensitivity(captured, perturbations_pct)
        self._verify_fingerprint(
            scenario_id, fingerprint, "the sensitivity was computed", SENSITIVITY_ARTIFACTS
        )
        return payload

    def what_if(self, scenario_id: str, factors: WhatIfFactors) -> WhatIfOutcome:
        """One explicit what-if override (same contract as ``sensitivity``)."""
        scenario, scenario_revision = self.store.get_bound(scenario_id)
        captured, fingerprint = self._evaluation_at(scenario_id, scenario, scenario_revision)
        outcome = evaluate_case(captured, factors)
        self._verify_fingerprint(
            scenario_id, fingerprint, "the what-if was computed", SENSITIVITY_ARTIFACTS
        )
        return outcome

    def capacity_baseline(self, scenario_id: str) -> CapacityBaselinePayload:
        """E2 (rule 234): what a capacity limit would be applied to — the
        verified baseline schedule's method, rates and concurrency. READ-ONLY,
        the bound-snapshot protocol of :meth:`analyze`."""
        inputs, snapshot, economics = self._bound_inputs(scenario_id)
        payload = build_capacity_baseline(inputs)
        self._verify_unmoved(scenario_id, snapshot, economics, "capacity baseline")
        return payload

    def capacity(self, scenario_id: str, request: CapacityRequest) -> CapacityPayload:
        """E2 (rule 234): the production capacity comparison — the verified
        baseline schedule under declared per-operation concurrency limits.
        READ-ONLY, same bound-snapshot protocol as :meth:`analyze`: nothing is
        persisted, nothing invalidated, and the baseline is untouched."""
        return self.capacity_evaluation(scenario_id, request).payload

    def capacity_evaluation(self, scenario_id: str, request: CapacityRequest) -> CapacityEvaluation:
        """:meth:`capacity` with the per-task result it was computed from (the
        reproduction script reads it; the API returns the summary only)."""
        inputs, snapshot, economics = self._bound_inputs(scenario_id)
        evaluation = evaluate_capacity(inputs, request)
        self._verify_unmoved(scenario_id, snapshot, economics, "capacity comparison")
        return evaluation

    def analyze(self, scenario_id: str) -> MineAnalysisPayload:
        # the bound document read and the artifact observation are ONE
        # scenario revision (a PUT in between → READ_SNAPSHOT_CHANGED)
        scenario, scenario_revision = self.store.get_bound(scenario_id)
        snapshot = self._reader.snapshot(
            scenario_id, ANALYSIS_ARTIFACTS, expect_scenario_revision=scenario_revision
        )
        economics = observe_economics(self.store, scenario_id)
        assert snapshot.scenario_revision == scenario_revision  # bound above
        # the world guard decides whether derived artifacts may be read at all
        # (AC-01F: never trusted without a VALID committed world); a missing
        # world is a NORMAL partial analysis here, never a refusal
        world_generated = True
        try:
            self._reader.require_world(snapshot)
        except WorldNotGeneratedError:
            world_generated = False
        network = self._optional(snapshot, NETWORK_ARTIFACT) if world_generated else None
        production = self._optional(snapshot, STOPES_ARTIFACT) if world_generated else None
        timeline = self._optional(snapshot, TIMELINE_ARTIFACT) if world_generated else None
        payload = build_analysis(
            AnalysisInputs(
                scenario=scenario,
                scenario_revision=scenario_revision,
                world_generated=world_generated,
                network=network,
                production=production,
                timeline=timeline,
                economics=economics.config,
                economics_revision=economics.revision,
            )
        )
        after = self._reader.snapshot(scenario_id, ANALYSIS_ARTIFACTS)
        after_economics = observe_economics(self.store, scenario_id)
        if self._fingerprint(after, after_economics) != self._fingerprint(snapshot, economics):
            raise ReadSnapshotChangedError(
                scenario_id, "analysis sources changed while the analysis was computed"
            )
        return payload

    # -- layout comparison (Phase 22C) ---------------------------------------- #

    def layout_comparison(self, scenario_id: str) -> LayoutComparisonPayload:
        """READ-ONLY comparable layout development cost over the persisted
        layout-v2 catalogue (rules 204–206). Same snapshot protocol as
        :meth:`analyze`: bound scenario read, ONE artifact snapshot at that
        revision, ``economics.json`` beside it, re-observation after the
        projection (``READ_SNAPSHOT_CHANGED`` on any movement). Nothing is
        generated, persisted or invalidated; no per-candidate artifact is
        read or imagined. A catalogue that lacks a field THIS consumer reads
        is ``ARTIFACT_MALFORMED`` (409), never a bare 500."""
        _scenario, scenario_revision = self.store.get_bound(scenario_id)
        snapshot = self._reader.snapshot(
            scenario_id, LAYOUT_COMPARISON_ARTIFACTS, expect_scenario_revision=scenario_revision
        )
        economics = observe_economics(self.store, scenario_id)
        assert snapshot.scenario_revision == scenario_revision  # bound above
        world_generated = True
        try:
            self._reader.require_world(snapshot)
        except WorldNotGeneratedError:
            world_generated = False
        catalogue: ArtifactRead | None = None
        selected: ArtifactRead | None = None
        active_source = "LEGACY"
        if world_generated:
            # the active source FIRST, as the assessment does (rule 189); a
            # present-but-unusable switch file refuses (never a silent LEGACY)
            active_source = self._reader.resolve_ramp_source(snapshot)
            catalogue = self._optional_read(snapshot, LAYOUT_V2_ARTIFACT)
            selected = self._optional_read(snapshot, LAYOUT_V2_SELECTED_ARTIFACT)
            # the co-published half is part of the selection's pair unit
            self._optional_read(snapshot, LEVEL_ACCESSES_ARTIFACT)
        try:
            payload = build_layout_comparison(
                catalogue=None if catalogue is None else catalogue.raw,
                selected=None if selected is None else selected.raw,
                active_source=active_source,
                world_generated=world_generated,
                economics=economics.config,
                economics_revision=economics.revision,
                layout_revision=None if catalogue is None else catalogue.revision,
                selection_revision=None if selected is None else selected.revision,
            )
        except CatalogueShapeError as err:
            raise ArtifactMalformedError(LAYOUT_V2_ARTIFACT, str(err)) from err
        after = self._reader.snapshot(scenario_id, LAYOUT_COMPARISON_ARTIFACTS)
        after_economics = observe_economics(self.store, scenario_id)
        if self._fingerprint(after, after_economics) != self._fingerprint(snapshot, economics):
            raise ReadSnapshotChangedError(
                scenario_id, "layout comparison sources changed while the comparison was computed"
            )
        return payload

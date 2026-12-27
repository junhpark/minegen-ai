"""Phase 09 stope typed contract (rules 75–80).

``derived/stopes.json`` is the validated geometry artifact that OWNS planned
stope geometry (rule 75): the analytic ``TabularOrebody`` local frame
``(u = strike, v = down-dip, w = thickness normal)`` is the geometric source
of truth and the backend owns all engineering geometry (rule 80). A stope is
a production VOLUME, not a development — it never becomes a MineNetwork edge;
its two Phase 08 ``STOPE_ACCESS`` anchors are the link to the network
(rule 76). Volumes/tonnages/grades here are deterministic PLANNING
quantities, never reserve or resource estimates.
"""

from __future__ import annotations

from typing import Any, Final, Literal

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer

from minegen.core.enums import MiningMethodType
from minegen.core.models import ApiModel

#: PR #54 review B2 — the Cut & Fill production MODEL VERSION. It pins the
#: SEMANTIC shape of the persisted Cut & Fill artifacts (``stopes.json`` for
#: CUT_AND_FILL and the ``productionDevelopment`` block of ``levels.json``):
#:
#:   (absent)  PR #53 Cut & Fill — one central FixedAccessPattern crosscut per
#:             level, lifts × cuts without blocks / panels / rib pillars /
#:             sill mats
#:   2         hardening PR-2 H2-CF — the panel / block structure of rule 195
#:             (``PanelAccessPattern``, ``blocks[]``, ``panels[]``,
#:             ``ribPillars[]``, cemented sill mats, ``sequencing``)
#:
#: A persisted artifact of another version is LEGACY to the reader
#: (``services/artifact_reader.py``: the typed ``CUT_FILL_LEGACY_ARTIFACT``
#: state, never ARTIFACT_MALFORMED and never reinterpreted); the scene read
#: migrates it explicitly by discarding the Levels closure. The global
#: scenario ``schemaVersion`` stays 2 — the scenario DOCUMENT did not change,
#: only the derived Cut & Fill artifacts did. A new structural change to the
#: Cut & Fill payload bumps this constant (and the ``Literal`` on the payload).
CUT_FILL_MODEL_VERSION: Final[int] = 2


class StopeLocalBounds(ApiModel):
    """Axis-aligned bounds in the analytic orebody local frame."""

    u_min: float
    u_max: float
    v_min: float
    v_max: float
    w_min: float
    w_max: float


class StopeGeometry(ApiModel):
    """World-space (backend ENU) prism mesh: 8 corner vertices as a flat
    ``[x0, y0, z0, …]`` list and 12 outward-wound triangles. The frontend
    only assembles this — it never derives stope geometry (rule 80)."""

    vertices: list[float]  # 24 floats
    triangle_indices: list[int]  # 36 ints


class StopeReport(ApiModel):
    upper_anchor_error: float  # max(face error, |u − stationU|) at the terminal
    lower_anchor_error: float
    hard_invalid_samples: int  # world/terrain/cover/zone violations in the prism
    strike_pillar_clearance: float | None = None  # min gap to strike neighbours
    finite: bool
    valid: bool
    failure_reason: str | None = None


class Stope(ApiModel):
    id: str
    method: Literal["LONGHOLE_OPEN_STOPING"]
    station_index: int
    station_u: float
    upper_level_id: str
    lower_level_id: str
    upper_access_node_id: str
    lower_access_node_id: str
    local_bounds: StopeLocalBounds
    geometry: StopeGeometry
    strike_length: float
    down_dip_span: float
    vertical_height: float
    thickness: float
    geometric_volume_m3: float = Field(alias="geometricVolumeM3")
    tonnes: float
    mean_grade_proxy: float | None  # planning proxy only — NOT a reserve/resource
    report: StopeReport
    planned_state: Literal["PLANNED"] = "PLANNED"  # Phase 10 owns transitions


class StopesMetrics(ApiModel):
    stope_count: int
    level_interval_count: int
    stations_per_interval: int
    total_geometric_volume_m3: float = Field(alias="totalGeometricVolumeM3")
    total_tonnes: float
    geometric_extraction_fraction_of_orebody: float
    weighted_mean_grade_proxy: float | None


class StopesPayload(ApiModel):
    status: Literal["SUCCESS", "FAILED"]
    failure_reason: str | None
    source_revision: str
    method: str  # the REQUESTED scenario method, even when unsupported
    stopes: list[Stope]
    metrics: StopesMetrics | None


# --------------------------------------------------------------------------- #
# Phase 21B/C — method-specific production payloads (ONE active production
# artifact; ``derived/stopes.json`` is the compatibility path, its payload
# is the union below, discriminated by ``method``)
# --------------------------------------------------------------------------- #


class LocalBounds(ApiModel):
    """Axis-aligned bounds in the analytic orebody local frame (u strike,
    v down-dip, w thickness normal) — the Phase 21B/C production frame."""

    u_min: float
    u_max: float
    v_min: float
    v_max: float
    w_min: float
    w_max: float


class SolidGeometry(ApiModel):
    """World-space (backend ENU) closed prism mesh: 8 corner vertices as a flat
    ``[x0, y0, z0, …]`` list and 12 outward-wound triangles. Authoritative
    backend geometry; the frontend assembles it verbatim and MineExchange
    exports it verbatim — never re-derived from the bounds."""

    vertices: list[float]
    triangle_indices: list[int]


class ProductionReport(ApiModel):
    """Hard-QA record of one production solid: independent mesh QA
    (finite / indices / degenerate / manifold / watertight / outward) plus
    the analytic ↔ mesh volume agreement and the hard-evaluator sampling."""

    hard_invalid_samples: int
    mesh_closed_solid: bool
    mesh_volume_m3: float = Field(alias="meshVolumeM3")
    volume_agreement: bool
    finite: bool
    valid: bool
    failure_reason: str | None = None


# -- Cut & Fill (Phase 21B, H2-CF structure) --------------------------------- #


class CutFillSequencing(ApiModel):
    """The resolved sequencing assumptions the geometry was generated under
    (echo of ``CutFillParameters``, persisted so the schedule and every
    consumer read ONE authority) plus the deterministic start orders:
    ``blockOrderIds`` (blocks in start order) and ``panelStartOrder`` (every
    panel id in its deterministic start order: block order, then centre-out
    within a block — ties between the symmetric pair resolved to the lower
    panel index, i.e. the −u side first)."""

    stoping_direction: Literal["OVERHAND", "UNDERHAND"]
    block_order: Literal["SHALLOW_TO_DEEP", "DEEP_TO_SHALLOW"]
    panel_length_m: float = Field(alias="panelLengthM")
    rib_pillar_width_m: float = Field(alias="ribPillarWidthM")
    max_concurrent_panels: int
    sill_mat_cure_days: float = Field(alias="sillMatCureDays")
    block_order_ids: list[str]
    panel_start_order: list[str]


class CutFillBlock(ApiModel):
    """One stope BLOCK = one level interval (its whole strike extent): the
    unit of the block order. Its panels partition the strike extent; its
    lifts partition the down-dip interval. ``startOrder`` is the block's
    rank in the block order (0 first)."""

    id: str
    lower_level_id: str
    upper_level_id: str
    start_order: int
    v_min: float
    v_max: float
    vertical_height: float
    panel_ids: list[str]
    lift_indices: list[int]
    #: True when this block is mined ABOVE an unmined block (SHALLOW_TO_DEEP,
    #: every block but the deepest): its bottom lift is a cemented sill mat
    sill_mat_required: bool


class CutFillPanel(ApiModel):
    """One strike panel of a block: the schedule unit (cuts serial inside
    the panel, lifts bottom → top). ``uMin … uMax`` is the MINED span (rib
    pillars subtracted); ``startOrder`` is the panel's rank in the global
    panel start order (0 first); ``cutIds`` is the panel's mining order."""

    id: str
    block_id: str
    panel_index: int
    lower_level_id: str
    upper_level_id: str
    start_order: int
    u_min: float
    u_max: float
    strike_length: float
    #: the production access CROSSCUT of this panel on the lower level
    access_development_id: str
    cut_ids: list[str]


class CutFillLift(ApiModel):
    """One lift of a block: an equal partition of the down-dip interval
    between two adjacent levels into ≈ ``liftHeightM`` vertical slices.
    ``liftIndex`` is GLOBAL (0 = the deepest lift of the whole body,
    increasing upward in world z); ``liftIndexInBlock`` restarts at 0 for
    every block (0 = the block's bottom lift)."""

    lift_index: int
    block_id: str
    lift_index_in_block: int
    lower_level_id: str
    upper_level_id: str
    v_min: float
    v_max: float
    vertical_height: float
    cut_ids: list[str]


class CutFillCut(ApiModel):
    id: str
    method: Literal["CUT_AND_FILL"]
    block_id: str
    panel_id: str
    panel_index: int
    lift_index: int
    lift_index_in_block: int
    #: mining-order position of the cut inside its panel's lift (snake)
    cut_index: int
    lower_level_id: str
    upper_level_id: str
    #: the production access CROSSCUT this cut is mined from (levels.json id)
    access_development_id: str
    local_bounds: LocalBounds
    geometry: SolidGeometry
    strike_length: float
    down_dip_span: float
    vertical_height: float
    thickness: float
    geometric_volume_m3: float = Field(alias="geometricVolumeM3")
    tonnes: float
    mean_grade_proxy: float | None  # planning proxy only — NOT a reserve/resource
    planned_state: Literal["PLANNED"] = "PLANNED"
    report: ProductionReport


class CutFillBackfill(ApiModel):
    """Backfill of ONE cut: references the cut's void geometry (1:1), never a
    second copy of the vertices. ``cemented`` marks a cemented sill-mat fill
    (the bottom lift of a block that is mined above an unmined block); it
    cures with ``sillMatCureDays`` instead of ``schedule.backfillCureDays``.
    Fill strength, binder content and mechanics are never modelled."""

    id: str
    source_cut_id: str
    volume_m3: float = Field(alias="volumeM3")
    cemented: bool


class CutFillRibPillar(ApiModel):
    """RETAINED in-situ rib pillar between two adjacent panels of one block
    (``ribPillarWidthM > 0``) — never an excavation, never scheduled, never
    planned tonnes, never a geotechnical pillar design. ``tonnesEquivalent``
    is the planning mass proxy of the material left in place."""

    id: str
    block_id: str
    left_panel_id: str
    right_panel_id: str
    local_bounds: LocalBounds
    geometry: SolidGeometry
    geometric_volume_m3: float = Field(alias="geometricVolumeM3")
    tonnes_equivalent: float
    mean_grade_proxy: float | None
    report: ProductionReport


class CutFillMetrics(ApiModel):
    cut_count: int
    backfill_count: int
    lift_count: int
    level_interval_count: int
    block_count: int
    panel_count: int
    rib_pillar_count: int
    cemented_backfill_count: int
    total_geometric_volume_m3: float = Field(alias="totalGeometricVolumeM3")
    total_tonnes: float
    cemented_backfill_volume_m3: float = Field(alias="cementedBackfillVolumeM3")
    total_rib_pillar_volume_m3: float = Field(alias="totalRibPillarVolumeM3")
    total_rib_pillar_tonnes_equivalent: float
    geometric_extraction_fraction_of_orebody: float
    weighted_mean_grade_proxy: float | None
    actual_mean_lift_height: float
    actual_mean_cut_length: float
    actual_mean_panel_length: float


class CutFillCycle(ApiModel):
    """E1 (rule 232) — ONE fill cycle of the ``PANEL_LIFT_V2`` plan: the cuts
    of one panel × one lift, prepared once, stoped and mucked in the panel's
    snake order, filled together and cured once. A cycle OWNS NO GEOMETRY: it
    references its cuts (and their 1:1 backfills) by id; the bounds here are
    the union of the member cuts' local bounds, recorded so the declared
    strike limit can be read against the actual opening.

    ``id`` is built from the block / panel / lift identity only — never from a
    cut count or cut index — so it survives a re-partition of the same panel
    × lift into a different number of cuts. ``prepTaskId`` / ``cureTaskId``
    are the deterministic task identities the schedule creates for the
    cycle (the PREP is anchored on the FIRST cut, the CURE on the LAST)."""

    id: str
    block_id: str
    panel_id: str
    panel_index: int
    lift_index: int
    lift_index_in_block: int
    lower_level_id: str
    upper_level_id: str
    #: the production access CROSSCUT every cut of the cycle is mined from
    access_development_id: str
    #: every backfill of the cycle is a cemented sill-mat fill (True) or
    #: every one is plain (False) — a mixed cycle is refused
    cemented: bool
    #: member cuts in mining order (the panel's snake order inside the lift)
    cut_ids: list[str]
    #: the 1:1 backfill records of ``cutIds``, in the same order
    backfill_ids: list[str]
    local_bounds: LocalBounds
    #: actual opened strike length ``max(uMax) − min(uMin)`` (metres)
    strike_length: float
    down_dip_span: float
    vertical_height: float
    thickness: float
    #: Σ cut volume == Σ backfill volume: the largest void the cycle opens
    geometric_volume_m3: float = Field(alias="geometricVolumeM3")
    tonnes: float
    prep_task_id: str
    cure_task_id: str


class CutFillCyclePlan(ApiModel):
    """E1 (rule 232) — the persisted ``PANEL_LIFT_V2`` fill-cycle plan of a
    Cut & Fill production artifact: the resolved cycle inputs (echo of
    ``CutFillParameters.fillCycle``, the ONE authority the schedule and every
    consumer read) plus every cycle in start order (panel start order, then
    lifts bottom → top). Present ONLY for PANEL_LIFT_V2 — a PER_CUT_V1
    artifact carries no ``fillCyclePlan`` key at all.

    ``maxCycleStrikeM`` is the user-declared assumption the cycles were
    accepted under and ``maxCycleStrikeLength`` the largest ACTUAL one;
    neither is an unsupported span, a stability criterion or any other
    geotechnical value."""

    mode: Literal["PANEL_LIFT_V2"]
    preparation_days_per_cycle: float
    max_cycle_strike_m: float
    cycle_count: int
    cemented_cycle_count: int
    max_cuts_per_cycle: int
    max_cycle_strike_length: float
    max_cycle_volume_m3: float = Field(alias="maxCycleVolumeM3")
    cycles: list[CutFillCycle]


class CutFillPayload(ApiModel):
    status: Literal["SUCCESS", "FAILED"]
    failure_reason: str | None
    source_revision: str
    method: Literal["CUT_AND_FILL"]
    #: ``CUT_FILL_MODEL_VERSION`` — REQUIRED: a document without it (or with
    #: another value) is a pre-H2-CF artifact, detected by the reader BEFORE
    #: this model is applied (``CUT_FILL_LEGACY_ARTIFACT``)
    cut_fill_model_version: Literal[2]
    sequencing: CutFillSequencing | None
    blocks: list[CutFillBlock]
    panels: list[CutFillPanel]
    lifts: list[CutFillLift]
    cuts: list[CutFillCut]
    backfills: list[CutFillBackfill]
    rib_pillars: list[CutFillRibPillar]
    metrics: CutFillMetrics | None
    #: E1 (rule 232): the PANEL_LIFT_V2 fill-cycle plan; ``None`` — and
    #: OMITTED from serialization — for the retained PER_CUT_V1 cycle, whose
    #: document is byte-for-byte the pre-E1 one. ``cutFillModelVersion`` stays
    #: 2: the block is optional and additive, and a version bump would turn
    #: every stored V1 artifact LEGACY
    fill_cycle_plan: CutFillCyclePlan | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_fill_cycle_plan(self, handler: SerializerFunctionWrapHandler) -> Any:
        out = handler(self)
        if isinstance(out, dict):
            for key in ("fillCyclePlan", "fill_cycle_plan"):
                if key in out and out[key] is None:
                    del out[key]
        return out


# -- Room & Pillar (Phase 21C) ----------------------------------------------- #


class PlanBounds(ApiModel):
    """Plan-frame (u, v) bounds of one grid cell."""

    u_min: float
    u_max: float
    v_min: float
    v_max: float


class RoomCell(ApiModel):
    """Semantic parent of the extraction stages of one ROOM grid cell; it owns
    no geometry — the extraction units do."""

    id: str
    row_index: int
    column_index: int
    local_plan_bounds: PlanBounds
    #: the production access CROSSCUT (levels.json id) this room is mined from
    access_development_id: str
    extraction_unit_ids: list[str]


ExtractionStage = Literal["HEADING", "BENCH_1", "BENCH_2"]


class RoomExtractionUnit(ApiModel):
    id: str
    room_id: str
    stage: ExtractionStage
    bench_index: int  # 0 = HEADING, 1 = BENCH_1, 2 = BENCH_2
    local_bounds: LocalBounds
    geometry: SolidGeometry
    geometric_volume_m3: float = Field(alias="geometricVolumeM3")
    tonnes: float
    mean_grade_proxy: float | None
    planned_state: Literal["PLANNED"] = "PLANNED"
    report: ProductionReport


class Pillar(ApiModel):
    """RETAINED in-situ material solid — never an excavation, never a
    MineNetwork edge, never a geotechnical certification. ``tonnesEquivalent``
    is the planning mass proxy of the material left in place, not a
    recoverable reserve."""

    id: str
    row_index: int
    column_index: int
    local_bounds: LocalBounds
    geometry: SolidGeometry
    geometric_volume_m3: float = Field(alias="geometricVolumeM3")
    tonnes_equivalent: float
    mean_grade_proxy: float | None
    report: ProductionReport


class RoomPillarMetrics(ApiModel):
    room_count: int
    extraction_unit_count: int
    pillar_count: int
    heading_count: int
    bench_count: int
    total_mined_volume_m3: float = Field(alias="totalMinedVolumeM3")
    total_pillar_volume_m3: float = Field(alias="totalPillarVolumeM3")
    panel_volume_m3: float = Field(alias="panelVolumeM3")
    total_mined_tonnes: float
    #: mined / panel geometry fraction — a planning geometry fraction, never a
    #: recovery prediction
    geometric_extraction_fraction: float
    weighted_mean_grade_proxy: float | None


class RoomPillarPayload(ApiModel):
    status: Literal["SUCCESS", "FAILED"]
    failure_reason: str | None
    source_revision: str
    method: Literal["ROOM_AND_PILLAR"]
    rooms: list[RoomCell]
    extraction_units: list[RoomExtractionUnit]
    pillars: list[Pillar]
    metrics: RoomPillarMetrics | None


#: the ACTIVE production payload — exactly one per scenario, discriminated by
#: ``method``. ``StopesPayload`` is the Longhole payload AND the historic typed
#: FAILED boundary of the reserved methods (``method`` = the requested one).
ProductionPayload = StopesPayload | CutFillPayload | RoomPillarPayload

_PRODUCTION_PAYLOAD_CLASSES: dict[MiningMethodType, type[ApiModel]] = {
    MiningMethodType.LONGHOLE_OPEN_STOPING: StopesPayload,
    MiningMethodType.CUT_AND_FILL: CutFillPayload,
    MiningMethodType.ROOM_AND_PILLAR: RoomPillarPayload,
    MiningMethodType.SUBLEVEL_CAVING: StopesPayload,
    MiningMethodType.SHRINKAGE_STOPING: StopesPayload,
}


def production_payload_class(method: MiningMethodType) -> type[ApiModel]:
    """The typed payload class the persisted production artifact of ``method``
    must satisfy (a STRUCTURAL contract of the artifact — the registry, not
    this table, decides whether a method is implemented)."""
    return _PRODUCTION_PAYLOAD_CLASSES[method]


def parse_production_payload(raw: Any) -> ProductionPayload:
    """READ ≠ TRUST structural parse of the active production artifact: the
    document's own ``method`` selects the typed class; a payload whose shape
    does not satisfy that class is a ``ValueError`` (the reader reports
    ARTIFACT_MALFORMED). No method fallback, no cross-method normalization."""
    if not isinstance(raw, dict):
        raise ValueError("production payload is not a JSON object")
    try:
        method = MiningMethodType(str(raw.get("method")))
    except ValueError as err:
        raise ValueError(f"unknown production method {raw.get('method')!r}") from err
    cls = production_payload_class(method)
    payload = cls.model_validate(raw)
    if not isinstance(payload, StopesPayload | CutFillPayload | RoomPillarPayload):
        raise ValueError("production payload class is not a production payload")
    return payload

"""Pydantic domain schemas used at the API boundary.

Conventions
-----------
* Coordinates are ENU Z-up meters (``docs/coordinate-system.md``).
* Wire format is camelCase; Python attribute names are snake_case.
* These are *boundary* models. Bulk numerical data (spatial field arrays,
  cost fields, meshes) live in NumPy arrays and are never expanded into lists
  of these objects (CLAUDE.md rule 6).
"""

from __future__ import annotations

import math
import uuid
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)
from pydantic.alias_generators import to_camel

from minegen.core.enums import (
    FAMILY_ORDER,
    AssetType,
    Capability,
    EdgeType,
    MiningMethodType,
    OrebodyType,
    ScenarioPreset,
    ShaftRole,
)


class ApiModel(BaseModel):
    """Base for every schema crossing the API boundary."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        # Rule 34: API/domain floats are finite. NaN / ±inf are rejected at the
        # boundary; +inf exists only inside numerical cost fields (Phase 03).
        allow_inf_nan=False,
    )


# --------------------------------------------------------------------------- #
# Geometry primitives
# --------------------------------------------------------------------------- #


class Point3D(ApiModel):
    x: float
    y: float
    z: float

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    def distance_to(self, other: Point3D) -> float:
        return math.dist(self.as_tuple(), other.as_tuple())


class Point2D(ApiModel):
    """Plan (horizontal) position; the elevation is derived (e.g. a shaft
    collar sits ON the terrain surface, rule 182)."""

    x: float
    y: float


class Vector3D(Point3D):
    """Same shape as Point3D; semantic marker for directions."""


class BoundingBox(ApiModel):
    min: Point3D
    max: Point3D

    @model_validator(mode="after")
    def _check_order(self) -> BoundingBox:
        if self.min.x > self.max.x or self.min.y > self.max.y or self.min.z > self.max.z:
            raise ValueError("bounding box min must be <= max on every axis")
        return self

    def contains(self, p: Point3D) -> bool:
        return (
            self.min.x <= p.x <= self.max.x
            and self.min.y <= p.y <= self.max.y
            and self.min.z <= p.z <= self.max.z
        )


# --------------------------------------------------------------------------- #
# Scenario configuration
# --------------------------------------------------------------------------- #

PositiveFloat = Annotated[float, Field(gt=0)]
NonNegativeFloat = Annotated[float, Field(ge=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]


class WorldConfig(ApiModel):
    """Extent of the synthetic world.

    * Horizontal origin is at the center: x ∈ [−size_x/2, +size_x/2],
      y ∈ [−size_y/2, +size_y/2].
    * ``depth`` is the **model depth below the terrain reference elevation**
      (``TerrainConfig.base_elevation``), rule 35. With base_elevation = 300
      and depth = 600 the model bottom is at z = −300. Terrain relief may
      push the actual bounding-box top above the reference elevation.
    """

    size_x: PositiveFloat = 1200.0
    size_y: PositiveFloat = 1200.0
    depth: PositiveFloat = 600.0

    def bottom_elevation(self, reference_elevation: float) -> float:
        return reference_elevation - self.depth

    def bounds(self, reference_elevation: float, top_z: float | None = None) -> BoundingBox:
        """Bounding box from the model bottom to ``top_z`` (defaults to the
        reference elevation; pass the actual terrain maximum once known)."""
        top = reference_elevation if top_z is None else top_z
        return BoundingBox(
            min=Point3D(
                x=-self.size_x / 2,
                y=-self.size_y / 2,
                z=self.bottom_elevation(reference_elevation),
            ),
            max=Point3D(x=self.size_x / 2, y=self.size_y / 2, z=top),
        )


class TerrainConfig(ApiModel):
    grid_spacing: PositiveFloat = 10.0
    base_elevation: float = 300.0
    relief: NonNegativeFloat = 100.0
    octaves: Annotated[int, Field(ge=1, le=8)] = 4


#: Phase 19 warped-vein shape-model versions this code can interpret. The
#: mathematical meaning of the resolved coefficients is part of the persisted
#: contract (rule 137): a future basis change gets a NEW version, never a
#: silent reinterpretation of old documents.
SUPPORTED_WARPED_VEIN_SHAPE_MODEL_VERSIONS: tuple[int, ...] = (1,)
#: highest wavenumber a morphology mode may carry (shape model 1): with the
#: body spanning two half-periods of k = 1, k = 3 is a wavelength of 2/3 of
#: the body extent — geological scale, never a 10 m ripple (rule 139)
WARPED_VEIN_MAX_WAVENUMBER = 3


class HarmonicMode(ApiModel):
    """One resolved low-order morphology mode (shape model 1):

        weight · cos(π·ku·s/2 + phaseU) · cos(π·kv·t/2 + phaseV)

    with ``s = u / (length/2)`` and ``t = v / (height/2)`` the normalized
    strike / down-dip coordinates. A field is the weight-normalized sum of
    its modes (see ``world/warped_vein.py``), so it lies in [−1, 1]."""

    ku: Annotated[int, Field(ge=0, le=WARPED_VEIN_MAX_WAVENUMBER)]
    kv: Annotated[int, Field(ge=0, le=WARPED_VEIN_MAX_WAVENUMBER)]
    phase_u: Annotated[float, Field(ge=-2 * math.pi, le=2 * math.pi)] = 0.0
    phase_v: Annotated[float, Field(ge=-2 * math.pi, le=2 * math.pi)] = 0.0
    weight: Annotated[float, Field(ge=-1, le=1)]

    @model_validator(mode="after")
    def _not_constant(self) -> HarmonicMode:
        if self.ku == 0 and self.kv == 0:
            raise ValueError("a morphology mode needs ku > 0 or kv > 0 (constants are not modes)")
        return self


ModeList = Annotated[list[HarmonicMode], Field(min_length=1, max_length=8)]


class WarpedVeinConfig(ApiModel):
    """Fully RESOLVED morphology of a WARPED_VEIN orebody (Phase 19).

    Every stochastic control has been drawn by the scenario realizer
    (rule 136); nothing here is regenerated from the seed. The scalar
    controls are the user-facing knobs, the mode lists are the resolved
    low-order coefficients that fix the actual shape, and
    ``shape_model_version`` pins how they are interpreted (rule 137).

    Physical meaning (nominal length L, down-dip height H, thickness T):

    * ``warp_amplitude`` (m): |mid-surface normal displacement| ≤ this.
    * ``centerline_deviation`` (m): |lateral (strike) shift of the body
      centre as a function of down-dip position| ≤ this.
    * ``outline_irregularity``: relative modulation of the four nominal
      edges (each half-extent varies in
      [(1 − I)·nominal, (1 + I)·nominal]) → asymmetric planform.
    * ``thickness_variability`` V: half-thickness multiplier
      ``1 + V·g`` with g ∈ [−1, 1] → pinch and swell.
    * ``pinch_floor_ratio``: guaranteed lower bound of the interior
      thickness multiplier; ``V ≤ 1 − pinch_floor_ratio`` so the floor
      holds by construction, without clamping.
    * ``edge_taper``: termination shape, exponent ``k = 2 / edge_taper``
      in the taper ``sqrt(1 − P^k)`` (1 = fully lens-like, small = blunt).
    * ``geometry_resolution`` (m): in-plane spacing of the DERIVED geometry
      lattice (clearance / mesh). Never the field-sampling lattice.
    """

    shape_model_version: int = 1
    warp_amplitude: Annotated[float, Field(ge=0, le=200)] = 20.0
    centerline_deviation: Annotated[float, Field(ge=0, le=300)] = 40.0
    outline_irregularity: Annotated[float, Field(ge=0, le=0.6)] = 0.25
    thickness_variability: Annotated[float, Field(ge=0, le=0.9)] = 0.4
    pinch_floor_ratio: Annotated[float, Field(gt=0, le=1)] = 0.5
    edge_taper: Annotated[float, Field(ge=0.1, le=1)] = 0.5
    geometry_resolution: Annotated[float, Field(ge=2.0, le=25.0)] = 5.0
    warp_modes: ModeList
    deviation_modes: ModeList
    outline_modes: ModeList
    thickness_modes: ModeList

    @model_validator(mode="after")
    def _check(self) -> WarpedVeinConfig:
        if self.shape_model_version not in SUPPORTED_WARPED_VEIN_SHAPE_MODEL_VERSIONS:
            raise ValueError(
                f"unsupported warped-vein shapeModelVersion {self.shape_model_version}; "
                f"this build interprets {list(SUPPORTED_WARPED_VEIN_SHAPE_MODEL_VERSIONS)}"
            )
        if self.thickness_variability > 1.0 - self.pinch_floor_ratio + 1e-12:
            raise ValueError(
                "thicknessVariability must be <= 1 - pinchFloorRatio so the interior "
                "thickness floor holds by construction"
            )
        for name in ("warp_modes", "deviation_modes", "outline_modes", "thickness_modes"):
            modes: list[HarmonicMode] = getattr(self, name)
            if sum(abs(m.weight) for m in modes) <= 0.0:
                raise ValueError(f"{name} must carry at least one non-zero weight")
        return self


class OrebodyConfig(ApiModel):
    """Analytic / implicit orebody parameters. ``height`` is the down-dip
    length (CLAUDE.md rule 28), not the vertical extent. For WARPED_VEIN the
    three dimensions are NOMINAL (the resolved morphology in ``warped_vein``
    modulates them); for TABULAR / ELLIPSOID they are exact."""

    orebody_type: OrebodyType = OrebodyType.TABULAR
    center: Point3D
    strike_deg: Annotated[float, Field(ge=0, lt=360)]
    dip_deg: Annotated[float, Field(gt=0, le=90)]
    length: PositiveFloat
    height: PositiveFloat
    thickness: PositiveFloat
    mean_grade: NonNegativeFloat = 4.0
    grade_variability: NonNegativeFloat = 0.3
    # Spatial continuity of grade is a property of the mineralization, not of
    # the host rock mass, so it is parameterized separately from rock quality.
    grade_correlation_length_xy: PositiveFloat = 80.0
    grade_correlation_length_z: PositiveFloat = 40.0
    density: PositiveFloat = 2.8
    #: resolved irregular morphology — present exactly when the type is
    #: WARPED_VEIN (Phase 19). Additive to schema v2: TABULAR / ELLIPSOID
    #: documents are byte-for-byte unchanged.
    warped_vein: WarpedVeinConfig | None = None

    @model_validator(mode="after")
    def _shape_specific(self) -> OrebodyConfig:
        if self.orebody_type is OrebodyType.WARPED_VEIN and self.warped_vein is None:
            raise ValueError(
                "WARPED_VEIN requires a resolved warpedVein morphology; realize it "
                "through the RANDOM_WARPED_VEIN preset (POST /scenarios/realize)"
            )
        if self.orebody_type is not OrebodyType.WARPED_VEIN and self.warped_vein is not None:
            raise ValueError("warpedVein morphology is only valid for orebodyType WARPED_VEIN")
        return self

    @property
    def vertical_extent(self) -> float:
        return self.height * math.sin(math.radians(self.dip_deg))


class FaultConfig(ApiModel):
    """Synthetic planar fault with a core zone and a damage zone
    (CLAUDE.md rule 27).

    Widths are **perpendicular half-widths measured from the fault plane**
    (rule 36). For signed distance ``d`` to the plane::

        |d| <= core_half_width                      → core
        core_half_width < |d| <= influence_half_width → damage zone
        otherwise                                   → undisturbed rock

    The total disturbed thickness is therefore ``2 × influence_half_width``.
    """

    origin: Point3D
    strike_deg: Annotated[float, Field(ge=0, lt=360)]
    dip_deg: Annotated[float, Field(gt=0, le=90)]
    core_half_width: PositiveFloat = 2.5
    influence_half_width: PositiveFloat = 20.0
    core_penalty: NonNegativeFloat = 50.0
    damage_zone_penalty: NonNegativeFloat = 10.0

    @model_validator(mode="after")
    def _check_widths(self) -> FaultConfig:
        if self.influence_half_width < self.core_half_width:
            raise ValueError("influence_half_width must be >= core_half_width")
        return self


class RockQualityConfig(ApiModel):
    """Parameters of the seeded spatially-correlated rock-quality field
    (0–100 scale, RMR/Q-like but dimensionless and synthetic)."""

    mean: Annotated[float, Field(ge=0, le=100)] = 65.0
    std: NonNegativeFloat = 12.0
    correlation_length_xy: PositiveFloat = 80.0
    correlation_length_z: PositiveFloat = 40.0
    minimum: Annotated[float, Field(ge=0, le=100)] = 20.0
    maximum: Annotated[float, Field(ge=0, le=100)] = 90.0

    @model_validator(mode="after")
    def _check_range(self) -> RockQualityConfig:
        if self.maximum <= self.minimum:
            raise ValueError("maximum must be > minimum")
        if not (self.minimum <= self.mean <= self.maximum):
            raise ValueError("mean must lie within [minimum, maximum]")
        return self


class GeologyConfig(ApiModel):
    """Container for every synthetic geological field. Future members:
    water, lithology, alteration, joint sets, in-situ stress."""

    rock_quality: RockQualityConfig = Field(default_factory=RockQualityConfig)
    faults: list[FaultConfig] = Field(default_factory=list)
    #: hardening PR-2 H3 §6.1: OPTIONAL in-situ host-rock density (t/m³) used
    #: ONLY to express excavated development rock as tonnes in the analysis
    #: time series. No default exists: absent → development tonnes are
    #: NOT_CONFIGURED (null), never 2.7 or any other engineering constant.
    host_rock_density: Annotated[float, Field(gt=0.0, le=10.0)] | None = None


class FieldSamplingConfig(ApiModel):
    """NUMERICAL sampling resolution of the synthetic spatial fields
    (Phase 18, rule 127): the lattice spacing on which rock quality, grade
    and fault measurements are generated and interpolated. It is sampling
    support only — never a block size, an SMU, an ore block or any mining
    unit. The 10 m default keeps the Phase-17 numerical behaviour."""

    spacing_x: PositiveFloat = 10.0
    spacing_y: PositiveFloat = 10.0
    spacing_z: PositiveFloat = 10.0

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.spacing_x, self.spacing_y, self.spacing_z)


class RampConstraints(ApiModel):
    """Engineering constraints for the chained Hybrid-A* decline generator.

    ``max_gradient`` is vertical/horizontal (0.12 = 12 %)."""

    max_gradient: Annotated[float, Field(gt=0, le=0.25)] = 0.12
    min_turn_radius: PositiveFloat = 18.0
    tunnel_width: PositiveFloat = 5.0
    tunnel_height: PositiveFloat = 5.0
    #: RESERVED (Phase 20B.1 C-1 stand-off audit): intended as the inside-
    #: profile operating clearance, but NOT consumed by any backend
    #: calculation in v0.1 — the orebody exclusion is
    #: ``DesignConfig.orebody_exclusion_buffer`` and the layout-v2 centerline
    #: requirement derives from it (``layout/search.py::required_clearance``).
    #: Kept for schema stability; wire or remove it deliberately, never
    #: silently repurpose it.
    clearance: NonNegativeFloat = 3.0
    footwall_access_offset: NonNegativeFloat = 20.0  # rule 29
    level_drift_gradient: Annotated[float, Field(ge=0, le=0.05)] = 0.0  # rule 30


class RestrictedZone(ApiModel):
    """Axis-aligned no-go box (v0.1). Points inside are invalid for design."""

    name: str = "restricted"
    min: Point3D
    max: Point3D

    @model_validator(mode="after")
    def _check_order(self) -> RestrictedZone:
        if self.min.x > self.max.x or self.min.y > self.max.y or self.min.z > self.max.z:
            raise ValueError("restricted zone min must be <= max on every axis")
        return self


class DeclineSearchConfig(ApiModel):
    """Chained Hybrid-A* settings (rules 47–55)."""

    xy_resolution: PositiveFloat = 5.0
    z_resolution: PositiveFloat = 1.0
    heading_bins: Annotated[int, Field(ge=8, le=72)] = 16
    # Chain-level bounded backtracking (rule 66 launchability follow-through):
    # when a level has no feasible candidate, the nearest ancestor level with
    # an untried candidate advances to its next deterministic pick and the
    # chain below is re-searched. Each accepted backtrack consumes one unit;
    # exhausting the budget fails the level explicitly.
    max_chain_backtracks: Annotated[int, Field(ge=0, le=200)] = 24
    grade_fractions: list[Annotated[float, Field(ge=0, le=1)]] = Field(
        default_factory=lambda: [0.0, 0.5, 1.0]
    )
    max_sample_spacing: PositiveFloat = 2.0
    goal_shot_radius_primitives: PositiveFloat = 5.0
    goal_shot_max_heading_change_deg: Annotated[float, Field(gt=0, le=90)] = 45.0
    vertical_tolerance: NonNegativeFloat = 0.5
    max_expansions_per_candidate: Annotated[int, Field(ge=100, le=5_000_000)] = 250_000
    max_candidates_per_level: Annotated[int, Field(ge=1, le=25)] = 5
    tie_break_bucket_primitives: NonNegativeFloat = 2.0
    # Added to every turning primitive's cost (in units of one straight
    # primitive at minimum cost). Keeps declines from zig-zagging; h ignores it.
    turn_penalty_factor: NonNegativeFloat = 0.5
    tie_break_mode: Literal["horizontal", "docking", "cone"] = "cone"
    # "cone" mode: while descending, prefer states on a ring of this many
    # minimum radii around the access target (a spiral-decline layout prior)
    standoff_radius_factor: PositiveFloat = 3.0
    # Weighted A*: f = g + ε·h with the admissible h (rule 25). ε = 1 is plain
    # A*; ε > 1 bounds suboptimality by ε and is what makes long descents
    # tractable when real cost/m exceeds the minimum used by h.
    heuristic_weight: Annotated[float, Field(ge=1.0, le=5.0)] = 2.0
    max_search_seconds: PositiveFloat | None = None
    allow_reverse_grade: bool = False  # reserved (rule 49)

    @model_validator(mode="after")
    def _check(self) -> DeclineSearchConfig:
        if not self.grade_fractions:
            raise ValueError("grade_fractions must not be empty")
        if self.allow_reverse_grade:
            raise ValueError("allow_reverse_grade is reserved for a future version")
        return self


class SmoothingConfig(ApiModel):
    """Phase 05 smoothing + revalidation parameters (rules 61–63)."""

    control_spacing: PositiveFloat = 5.0
    output_spacing: PositiveFloat = 2.0
    bending_weight: NonNegativeFloat = 1.0
    fidelity_weight: NonNegativeFloat = 0.1
    step_size: PositiveFloat = 0.03
    max_iterations: Annotated[int, Field(ge=1, le=10_000)] = 200
    max_deviation_from_raw: PositiveFloat = 10.0
    max_repairs: Annotated[int, Field(ge=0, le=10)] = 3
    repair_blend_factor: Annotated[float, Field(gt=0, lt=1)] = 0.5
    radius_numerical_tolerance: NonNegativeFloat = 0.05
    grade_numerical_tolerance: NonNegativeFloat = 1e-5
    max_field_cost_increase_pct: NonNegativeFloat = 5.0


class DesignConfig(ApiModel):
    """Phase 03 parameters: cost weights, exclusions and access-target
    lattice. Cost units are dimensionless 'cost per metre' with base 1.0;
    monetary calibration is out of scope for v0.1."""

    base_cost_per_m: PositiveFloat = 1.0
    rock_penalty_weight: NonNegativeFloat = 2.0
    orebody_exclusion_buffer: NonNegativeFloat = 5.0
    # Soft sterilization penalty decays from the hard buffer over this range.
    # buffer + range = 20 m = the default footwall access offset, so level
    # access targets at the design offset are neutral; closer is discouraged.
    orebody_sterilization_weight: NonNegativeFloat = 5.0
    orebody_sterilization_range: PositiveFloat = 15.0

    minimum_surface_cover: NonNegativeFloat = 0.0
    restricted_zones: list[RestrictedZone] = Field(default_factory=list)

    top_mining_margin: NonNegativeFloat = 10.0
    bottom_mining_margin: NonNegativeFloat = 10.0
    candidate_count: Annotated[int, Field(ge=1, le=25)] = 5
    candidate_along_strike_span: NonNegativeFloat = 100.0
    portal_footwall_distance: PositiveFloat = 350.0
    search: DeclineSearchConfig = Field(default_factory=DeclineSearchConfig)
    smoothing: SmoothingConfig = Field(default_factory=SmoothingConfig)


class TunnelProfile(ApiModel):
    """Horseshoe SHAPE + meshing parameters only (rules 65/67).

    Tunnel width and height come exclusively from ``RampConstraints`` —
    duplicating them here caused two dimension sources; Phase 06 removed the
    old ``width``/``crown_radius`` fields. The circular crown radius is
    DERIVED from (width, height, wall_height):
    ``rise = height − wall_height``, ``R_c = (a² + rise²) / (2·rise)`` with
    ``a = width / 2`` — never an independent input."""

    wall_height: PositiveFloat = 2.5
    arch_segments: Annotated[int, Field(ge=2, le=64)] = 16
    ring_max_spacing: PositiveFloat = 2.0
    ring_max_turn_deg: PositiveFloat = 7.0
    crease_angle_deg: Annotated[float, Field(gt=0, lt=180)] = 40.0

    @model_validator(mode="before")
    @classmethod
    def _drop_deprecated_dimensions(cls, data: Any) -> Any:
        """Deprecated migration: pre-Phase-06 scenarios persisted ``width`` and
        ``crownRadius`` here; both are ignored — dimensions come exclusively
        from ``RampConstraints`` and the crown radius is derived (rule 65/67)."""
        if isinstance(data, dict):
            for legacy in ("width", "crownRadius", "crown_radius"):
                data.pop(legacy, None)
        return data


#: Cut & Fill slice direction INSIDE a stope block (H2-CF). OVERHAND mines
#: lifts bottom → top under the previous lift's fill; UNDERHAND (top → bottom
#: under cemented fill) is a declared axis that production generation refuses
#: with the typed UNSUPPORTED_STOPING_DIRECTION failure — never a fallback.
StopingDirection = Literal["OVERHAND", "UNDERHAND"]
#: the order in which the stope BLOCKS (level interval × strike panel) are
#: started. Never "top-down" / "bottom-up" (those words name the slice
#: direction in the literature and would be confused with UNDERHAND).
BlockOrder = Literal["SHALLOW_TO_DEEP", "DEEP_TO_SHALLOW"]


#: E1 — the Cut & Fill FILL CYCLE: which cuts are prepared, filled and cured as
#: ONE operation. ``PER_CUT_V1`` (rule 196: PREP → STOPING → MUCKING →
#: BACKFILL → CURE for EVERY cut) is the retained default and is expressed by
#: the ABSENCE of ``fillCycle`` — there is exactly one representation of it, so
#: a V1 document, payload and timeline carry no new key. ``PANEL_LIFT_V2``
#: (rule 232) is the explicit research cycle: one panel × one lift is prepared
#: once, its cuts are stoped and mucked in the snake order, filled together
#: and cured once.
FillCycleMode = Literal["PER_CUT_V1", "PANEL_LIFT_V2"]
PER_CUT_V1: FillCycleMode = "PER_CUT_V1"
PANEL_LIFT_V2: FillCycleMode = "PANEL_LIFT_V2"


class CutFillFillCycle(ApiModel):
    """E1 (rule 232) — the explicit ``PANEL_LIFT_V2`` fill cycle of a Cut &
    Fill scenario. Both numbers are REQUIRED, finite and positive: nothing
    is defaulted, clamped or corrected.

    ``preparationDaysPerCycle`` is the ONLY preparation duration a V2 cycle
    uses (``schedule.stopePreparationDays`` is the V1 per-cut value and is
    never added to it): a time proxy for setting up / re-entering the working
    area, not the panel access crosscut (that is a development task) and not
    drilling, blasting, ventilation or ground support (those stay inside the
    effective stoping rate — they are not modelled separately).

    ``maxCycleStrikeM`` is the user-DECLARED upper bound of the strike length
    one cycle may open (checked against the actual ``max(uMax) − min(uMin)``
    of the cycle). A cycle above it FAILS production generation with the
    panel, the lift, the actual and the declared value — it is never split,
    never raised and never a silent return to PER_CUT_V1. It is a scenario
    assumption: NOT an unsupported span, a stability criterion or any other
    geotechnical value."""

    mode: Literal["PANEL_LIFT_V2"]
    preparation_days_per_cycle: PositiveFloat
    max_cycle_strike_m: PositiveFloat

    @model_validator(mode="before")
    @classmethod
    def _one_representation_of_v1(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("mode") == PER_CUT_V1:
            raise ValueError(
                "fillCycle.mode PER_CUT_V1 is the default fill cycle and is selected by "
                "OMITTING fillCycle; the fillCycle object declares PANEL_LIFT_V2 only "
                "(mode, preparationDaysPerCycle, maxCycleStrikeM)"
            )
        return data


class CutFillParameters(ApiModel):
    """Phase 21B CUT_AND_FILL production parameters — SYNTHETIC planning
    assumptions, never fill-strength, binder or geotechnical design values.
    Lifts, cuts and panels are DETERMINISTIC EQUAL PARTITIONS of the
    available span (``n = ceil(span / target)``, ``actual = span / n``), so
    no tiny residual lift / cut / panel is ever produced at an edge.

    H2-CF (hardening PR-2) adds the two sequencing axes and the block /
    panel structure: a level interval × a strike panel is one stope BLOCK;
    ``maxConcurrentPanels`` is an explicit precedence rule (panel k + N starts
    after panel k is cured), never a resource solver; ``ribPillarWidthM > 0``
    leaves RETAINED rib pillars between panels; ``sillMatCureDays`` is the
    cure of a CEMENTED sill-mat fill (the bottom lift of a block mined above
    an unmined block under SHALLOW_TO_DEEP). Every value is a planning
    default exposed by the registry, never engineering truth."""

    kind: Literal["CUT_AND_FILL"] = "CUT_AND_FILL"
    #: target VERTICAL lift height (metres); the local down-dip span uses the dip
    lift_height_m: PositiveFloat = Field(default=4.0, alias="liftHeightM")
    #: target along-strike cut length (metres)
    cut_length_m: PositiveFloat = Field(default=15.0, alias="cutLengthM")
    stoping_direction: StopingDirection = "OVERHAND"
    block_order: BlockOrder = "SHALLOW_TO_DEEP"
    #: target along-strike panel length (metres): the strike extent of every
    #: level interval is partitioned equally into panels; one production
    #: access crosscut is developed per panel
    panel_length_m: PositiveFloat = Field(default=60.0, alias="panelLengthM")
    #: rib pillar left between adjacent panels (metres, 0 = none); retained
    #: material, never scheduled, never planned tonnes
    rib_pillar_width_m: NonNegativeFloat = Field(default=0.0, alias="ribPillarWidthM")
    #: upper bound of panels in production at once — a deterministic
    #: precedence rule (rule 82), not a resource constraint
    max_concurrent_panels: Annotated[int, Field(ge=1)] = 2
    #: cure of a cemented sill-mat fill (days); non-cemented fill cures with
    #: ``schedule.backfillCureDays``
    sill_mat_cure_days: PositiveFloat = Field(default=28.0, alias="sillMatCureDays")
    #: E1 (rule 232): the explicit PANEL_LIFT_V2 fill cycle. ABSENT == the
    #: retained PER_CUT_V1 cycle of rule 196, and OMITTED from serialization
    #: when absent so every pre-E1 Cut & Fill document round-trips unchanged
    fill_cycle: CutFillFillCycle | None = None

    @property
    def fill_cycle_mode(self) -> FillCycleMode:
        """The resolved fill cycle (absence is PER_CUT_V1)."""
        return PER_CUT_V1 if self.fill_cycle is None else PANEL_LIFT_V2

    @model_serializer(mode="wrap")
    def _omit_absent_fill_cycle(self, handler: SerializerFunctionWrapHandler) -> Any:
        out = handler(self)
        if isinstance(out, dict):
            for key in ("fillCycle", "fill_cycle"):
                if key in out and out[key] is None:
                    del out[key]
        return out

    @model_validator(mode="after")
    def _rib_pillar_inside_panel(self) -> CutFillParameters:
        # a rib pillar is carved out of the panel partition: it must leave a
        # positive mined span even before the orebody length is known
        if self.rib_pillar_width_m >= self.panel_length_m:
            raise ValueError(
                f"ribPillarWidthM ({self.rib_pillar_width_m:g} m) must be smaller than "
                f"panelLengthM ({self.panel_length_m:g} m): a rib pillar is carved out of "
                "the panel partition and must leave a mined span"
            )
        return self


class RoomPillarParameters(ApiModel):
    """Phase 21C ROOM_AND_PILLAR production parameters — SYNTHETIC planning
    values. Pillar dimensions are NOT a geotechnical pillar design, a stress
    analysis or a statutory requirement. ``benchCount`` selects HEADING +
    one bench (1) or HEADING + two benches (2); the remaining thickness below
    the heading is partitioned deterministically and equally."""

    kind: Literal["ROOM_AND_PILLAR"] = "ROOM_AND_PILLAR"
    room_width_m: PositiveFloat = Field(default=8.0, alias="roomWidthM")
    pillar_width_m: PositiveFloat = Field(default=6.0, alias="pillarWidthM")
    #: heading (first pass) height measured along the thickness normal
    heading_height_m: PositiveFloat = Field(default=5.0, alias="headingHeightM")
    bench_count: Literal[1, 2] = 1
    #: unmined perimeter shell inside the orebody outline (plan inset)
    boundary_pillar_m: NonNegativeFloat = Field(default=6.0, alias="boundaryPillarM")


MethodParameters = CutFillParameters | RoomPillarParameters

#: which typed parameter block each method takes (``None`` = the method
#: carries no ``methodParameters``; Longhole keeps its historic flat fields)
METHOD_PARAMETER_CLASSES: dict[MiningMethodType, type[ApiModel] | None] = {
    MiningMethodType.LONGHOLE_OPEN_STOPING: None,
    MiningMethodType.CUT_AND_FILL: CutFillParameters,
    MiningMethodType.ROOM_AND_PILLAR: RoomPillarParameters,
    MiningMethodType.SUBLEVEL_CAVING: None,
    MiningMethodType.SHRINKAGE_STOPING: None,
}


class MiningConfig(ApiModel):
    """Mining-method configuration. ``method`` + the three Longhole fields are
    the Phase 09 contract and stay exactly as serialized before Phase 21B/C.

    ``methodParameters`` (Phase 21B/C) is the OPTIONAL method-specific typed
    block: REQUIRED-BY-DEFAULT for CUT_AND_FILL / ROOM_AND_PILLAR (an omitted
    block resolves to that method's canonical defaults, so a client may change
    the method alone and read the normalized document back), FORBIDDEN for
    every other method (422), and mismatching the method (422). It is omitted
    from serialization when ``None`` so every pre-21B/C scenario document
    round-trips byte-for-byte."""

    method: MiningMethodType = MiningMethodType.LONGHOLE_OPEN_STOPING
    sublevel_interval: PositiveFloat = 25.0
    stope_length: PositiveFloat = 30.0
    minimum_pillar: NonNegativeFloat = 5.0
    method_parameters: MethodParameters | None = None

    @model_validator(mode="before")
    @classmethod
    def _resolve_method_parameters(cls, data: Any) -> Any:
        """Parse ``methodParameters`` against the class the METHOD declares —
        never by pydantic's left-to-right union guess (two all-default blocks
        would otherwise be indistinguishable)."""
        if not isinstance(data, dict):
            return data
        raw_method = data.get("method", MiningMethodType.LONGHOLE_OPEN_STOPING)
        try:
            method = MiningMethodType(raw_method)
        except ValueError:
            return data  # the field validator reports the bad enum value
        key = "methodParameters" if "methodParameters" in data else "method_parameters"
        raw = data.get(key)
        expected = METHOD_PARAMETER_CLASSES[method]
        if raw is None:
            if expected is not None:
                data = dict(data)
                data[key] = expected()
            return data
        if expected is None:
            raise ValueError(
                f"methodParameters is not accepted for {method.value}: this method takes no "
                "method-specific parameter block"
            )
        if isinstance(raw, ApiModel):
            parsed: ApiModel = raw
        elif isinstance(raw, dict):
            parsed = expected.model_validate(raw)
        else:
            raise ValueError("methodParameters must be an object")
        if not isinstance(parsed, expected):
            raise ValueError(
                f"methodParameters kind {type(parsed).__name__} does not match method "
                f"{method.value} (expected {expected.__name__})"
            )
        data = dict(data)
        data[key] = parsed
        return data

    @model_serializer(mode="wrap")
    def _omit_absent_parameters(self, handler: SerializerFunctionWrapHandler) -> Any:
        out = handler(self)
        if isinstance(out, dict):
            for key in ("methodParameters", "method_parameters"):
                if key in out and out[key] is None:
                    del out[key]
        return out


# --------------------------------------------------------------------------- #
# Scenario document
# --------------------------------------------------------------------------- #


class CommunicationConfig(ApiModel):
    """Phase 11 communication planning parameters (rules 87–92). All
    defaults are explicitly SYNTHETIC planning/demo assumptions — not
    measured RF parameters, vendor specifications, or regulatory
    thresholds. Coverage/backhaul ranges are NETWORK-GEODESIC tunnel
    distances (rule 88), never Euclidean through-rock distances."""

    asset_type: AssetType = AssetType.MESH_ROUTER
    candidate_spacing_m: PositiveFloat = 40.0
    demand_spacing_m: PositiveFloat = 20.0
    coverage_range_m: PositiveFloat = 100.0
    backhaul_range_m: PositiveFloat = 120.0
    required_coverage_fraction: float = Field(default=1.0, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _candidate_lattice_can_chain(self) -> CommunicationConfig:
        # guarantees the deterministic candidate lattice can, in principle,
        # maintain a backhaul chain along every continuously developed edge
        if self.candidate_spacing_m > self.backhaul_range_m:
            raise ValueError(
                "candidateSpacingM must be <= backhaulRangeM so the candidate "
                "lattice can maintain a backhaul chain along every edge"
            )
        return self


class SensorConfig(ApiModel):
    """Phase 12 sensor placement parameters (rules 93–98). All defaults are
    explicitly SYNTHETIC planning/demo assumptions. ``monitoring_range_m``
    is the maximum allowed MineNetwork PATH distance between a monitoring
    demand and a selected sensor under the layout proxy (rule 95) — it is
    NOT a manufacturer's detection range, gas transport radius or
    probability-of-detection model."""

    asset_type: AssetType = AssetType.GAS_SENSOR
    candidate_spacing_m: PositiveFloat = 40.0
    demand_spacing_m: PositiveFloat = 20.0
    monitoring_range_m: PositiveFloat = 60.0
    required_coverage_fraction: float = Field(default=1.0, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _candidate_lattice_feasible(self) -> SensorConfig:
        # simple feasibility guarantee for the deterministic candidate
        # lattice on continuously represented tunnel edges
        if self.candidate_spacing_m > 2.0 * self.monitoring_range_m:
            raise ValueError(
                "candidateSpacingM must be <= 2 * monitoringRangeM so the "
                "candidate lattice can cover continuously developed edges"
            )
        return self


class InfrastructureConfig(ApiModel):
    """Phase 11+ infrastructure planning configuration."""

    communication: CommunicationConfig = Field(default_factory=CommunicationConfig)
    sensors: SensorConfig = Field(default_factory=SensorConfig)


class ScheduleConfig(ApiModel):
    """Phase 10 temporal planning parameters (rule 82). Transparent
    configurable SYNTHETIC baseline defaults for a research/demo timeline —
    NOT calibrated productivity claims. The timeline is expressed in
    relative continuous days from startDay 0; no calendars/shifts."""

    ramp_advance_m_per_day: PositiveFloat = 4.0
    #: Phase 20B level-access branch drives (same haulage profile as the ramp)
    level_access_advance_m_per_day: PositiveFloat = 4.0
    drift_advance_m_per_day: PositiveFloat = 5.0
    crosscut_advance_m_per_day: PositiveFloat = 4.0
    #: Phase 20C.2B shaft sinking / station-drive rates — SYNTHETIC planning
    #: defaults, never calibrated productivity
    shaft_sink_m_per_day: PositiveFloat = 1.5
    shaft_station_access_advance_m_per_day: PositiveFloat = 4.0
    stope_preparation_days: PositiveFloat = 5.0
    stoping_tonnes_per_day: PositiveFloat = 1000.0
    mucking_tonnes_per_day: PositiveFloat = 1500.0
    backfill_m3_per_day: PositiveFloat = Field(default=500.0, alias="backfillM3PerDay")
    backfill_cure_days: PositiveFloat = 7.0


# --------------------------------------------------------------------------- #
# Phase 20A — layout-v2 (parametric ramp family search) configuration
# --------------------------------------------------------------------------- #

TurnSense = Literal["CW", "CCW"]
StrikeOrientation = Literal["STRIKE_POSITIVE", "STRIKE_NEGATIVE"]
CorridorSide = Literal["FOOTWALL", "HANGING_WALL"]


def _both_turn_senses() -> list[TurnSense]:
    return ["CW", "CCW"]


def _both_strike_orientations() -> list[StrikeOrientation]:
    return ["STRIKE_POSITIVE", "STRIKE_NEGATIVE"]


def _both_corridor_sides() -> list[CorridorSide]:
    return ["FOOTWALL", "HANGING_WALL"]


class SpiralFamilyGrid(ApiModel):
    """Declared finite SPIRAL grid (rule 142). Radius is DERIVED from level
    spacing, target gradient and turns per level — never sampled."""

    turns_per_level: Annotated[list[Annotated[float, Field(gt=0, le=4)]], Field(min_length=1)] = (
        Field(default_factory=lambda: [1.0, 1.5, 2.0])
    )
    turn_senses: Annotated[list[TurnSense], Field(min_length=1)] = Field(
        default_factory=_both_turn_senses
    )
    #: axis placement azimuth offset from the horizontal footwall normal (deg)
    entry_orientations_deg: Annotated[
        list[Annotated[float, Field(ge=-90, le=90)]], Field(min_length=1)
    ] = Field(default_factory=lambda: [-45.0, 0.0, 45.0])


class LongitudinalFamilyGrid(ApiModel):
    """Declared finite LONGITUDINAL grid: one-direction along-strike descent
    whose plan direction is coupled to the footwall drift with depth."""

    orientations: Annotated[list[StrikeOrientation], Field(min_length=1)] = Field(
        default_factory=_both_strike_orientations
    )
    sides: Annotated[list[CorridorSide], Field(min_length=1)] = Field(
        default_factory=_both_corridor_sides
    )


class SwitchbackFamilyGrid(ApiModel):
    """Declared finite SWITCHBACK grid: stacked antiparallel legs joined by
    180° hairpins; leg length is DERIVED from level spacing, gradient and
    the hairpin arc length (rule 143)."""

    legs_per_level: Annotated[list[Annotated[int, Field(ge=1, le=4)]], Field(min_length=1)] = Field(
        default_factory=lambda: [1, 2]
    )
    #: leg azimuth offset from strike (deg)
    principal_orientations_deg: Annotated[
        list[Annotated[float, Field(ge=-60, le=60)]], Field(min_length=1)
    ] = Field(default_factory=lambda: [-20.0, 0.0, 20.0])
    initial_turn_senses: Annotated[list[TurnSense], Field(min_length=1)] = Field(
        default_factory=_both_turn_senses
    )
    #: Phase 20C.1-S hairpin STATION lengths (m): the straight inserted in the
    #: middle of every hairpin (arc–straight–arc) so a level lying on the
    #: hairpin can be served by a turnout on that straight. A declared finite
    #: set competing on score; ``None`` resolves to
    #: ``[0, 2 × access.minimum_turnout_straight_buffer]`` (0 = the plain
    #: arc–arc hairpin, 50 m default = twice the turnout straight buffer, a
    #: planning default, not a statutory value).
    station_lengths_m: Annotated[list[NonNegativeFloat], Field(min_length=1)] | None = None


class LevelAccessConfig(ApiModel):
    """Phase 20B ramp-junction / level-access planning parameters (rules
    153–160). Engineering PLANNING defaults for the synthetic sandbox — never
    statutory or code-compliant values. ``None`` gradient / radius / stand-off
    inherit the scenario ``RampConstraints`` (same haulage geometry)."""

    max_gradient: Annotated[float | None, Field(gt=0.0, le=0.5)] = None
    min_turn_radius: Annotated[float | None, Field(gt=0.0)] = None
    #: chainage step of the ramp-junction candidate lattice (m)
    junction_search_spacing: PositiveFloat = 10.0
    #: two turnouts may not lie closer than this along the ramp (m)
    minimum_ramp_junction_spacing: PositiveFloat = 40.0
    #: junction window relative to the level: the branch may leave the ramp
    #: this far ABOVE (descending branch) or BELOW (climbing branch) the level
    junction_window_above: NonNegativeFloat = 45.0
    junction_window_below: NonNegativeFloat = 10.0
    #: shortest meaningful branch (m, 3-D): below this the "access" would be a
    #: sliver of the ramp itself, not a turnout
    minimum_access_length: PositiveFloat = 15.0
    #: longest accepted access branch (m, 3-D)
    maximum_access_length: PositiveFloat = 300.0
    #: delivered polyline sampling (m)
    access_sampling_spacing: Annotated[float, Field(gt=0.0, le=5.0)] = 2.0
    #: level-entry stand-off from the footwall edge; None → footwall_access_offset
    anchor_standoff: PositiveFloat | None = None
    #: Phase 20B.1 B-1 hard floor on the junction → level-entry PLAN
    #: separation (m); ``None`` → 6 × tunnel_width (30 m for the default
    #: profile). The 3-D chord can exceed it through the vertical drop, but
    #: independent level-access SPACE is a plan-view quantity. Violation is
    #: the typed INSUFFICIENT_RAMP_TO_ENTRY_SEPARATION — never a clamp.
    minimum_ramp_to_entry_plan_separation: PositiveFloat | None = None
    #: Phase 20B.1 B-2 hard floor on the branch-to-ramp excavation
    #: separation (rock pillar between the two envelopes, m); ``None`` →
    #: 2 × tunnel_width (10 m). Keeping 1.5–3 spans of rock between parallel
    #: openings is an engineering PLANNING default, never a statutory value.
    #: Judged on the delivered branch beyond the geometry-derived turnout
    #: taper (``layout/access.py::gate_taper_arc``), terminal always
    #: included; violation is the typed INSUFFICIENT_RAMP_PILLAR.
    minimum_excavation_separation: PositiveFloat | None = None
    #: Phase 20B.1 B-3 chainage half-window (m) around a junction candidate
    #: over which the delivered main ramp's cumulative heading change is
    #: gated (the O-2 diagnostic window)
    minimum_turnout_straight_buffer: PositiveFloat = 25.0
    #: Phase 20B.1 B-3 gate: maximum cumulative |Δheading| (deg) of the
    #: delivered ramp inside that window. The 100° default rejects a turnout
    #: inside a near-minimum-radius turn (mean window radius below
    #: ≈ 1.6 × R_min for the defaults — an R_min hairpin reads ≈ 159°) while
    #: a gently curving helix still passes; a TRUE straight-insert turnout
    #: requirement needs family support for local straight sections
    #: (Phase 20C) and is NOT what this v0.1 gate enforces. Violation is the
    #: typed TURNOUT_NOT_STRAIGHT, family-neutral.
    maximum_turnout_heading_change_deg: PositiveFloat = 100.0
    #: level entry placement on the development backbone
    entry_policy: Literal["NEAREST_TO_RAMP"] = "NEAREST_TO_RAMP"
    #: PREFERRED access length (m, 3-D) — a mine-planning default, never a
    #: statutory value or a mandatory minimum. ``None`` → the engineering
    #: default ``max(minimum_access_length, 6 × tunnel_width)``; an explicit
    #: value must lie inside [minimum_access_length, maximum_access_length]
    #: (validated, never clamped). The planner picks, among the VALID
    #: junction / connector candidates, the one closest to this length
    #: (long branches penalized more) instead of the shortest one.
    preferred_access_length: PositiveFloat | None = None

    @model_validator(mode="after")
    def _access_length_window(self) -> LevelAccessConfig:
        if self.minimum_access_length > self.maximum_access_length:
            raise ValueError(
                "minimumAccessLength must be <= maximumAccessLength "
                f"({self.minimum_access_length:g} > {self.maximum_access_length:g})"
            )
        p = self.preferred_access_length
        if p is not None and not (self.minimum_access_length <= p <= self.maximum_access_length):
            raise ValueError(
                f"preferredAccessLength {p:g} must lie inside "
                f"[minimumAccessLength {self.minimum_access_length:g}, "
                f"maximumAccessLength {self.maximum_access_length:g}]"
            )
        return self


class LayoutScoreWeights(ApiModel):
    """The ONLY user-facing objective controls (rule 148): three
    interpretable groups. Internal coefficients are documented constants in
    ``layout/search.py``."""

    development: NonNegativeFloat = 1.0
    geology: NonNegativeFloat = 1.0
    geometry: NonNegativeFloat = 1.0


class LayoutV2Config(ApiModel):
    """Phase 20A parametric ramp family search (CLAUDE.md rules 141–152).

    Every grid value is declared here; the enumeration order is frozen
    (family order SPIRAL, LONGITUDINAL, SWITCHBACK; then the field order of
    each grid) and candidate IDs encode their parameters. No optimizer, no
    random sampling."""

    #: target descent gradients shared by every family (vertical/horizontal);
    #: a value above ``ramp.max_gradient`` yields an explicit GRADE_LIMIT
    #: infeasible candidate, never a silent clamp
    target_gradients: Annotated[
        list[Annotated[float, Field(gt=0, le=0.25)]], Field(min_length=1)
    ] = Field(default_factory=lambda: [0.12, 0.10])
    #: HEURISTIC access-potential reach (m): the horizontal distance from a
    #: same-RL ramp crossing to the orebody footprint at that level. It feeds
    #: the stage-3 cheap proxy and stays inspectable per level, but it is NOT
    #: the "served" authority and never rejects a candidate (rule 164) — a
    #: level is served only by a validated level access (``plan_level_accesses``)
    access_reach: PositiveFloat = 60.0
    #: perpendicular stand-off of the main-ramp CENTERLINE's ore-facing
    #: nearest approach from the footwall footprint edge (SWITCHBACK: the
    #: ore-facing leg centerline; SPIRAL: the helix rim; LONGITUDINAL: the
    #: corridor centerline — code semantics, Phase 20B.1 C-1 audit).
    #: ``None`` → ``ramp.footwall_access_offset +
    #: RAMP_CORRIDOR_MARGIN_WIDTHS × tunnel_width`` (``layout/families.py``;
    #: 6 widths: half-spans + rock pillar + turnout-taper allowance = 50 m
    #: for the defaults): the PERMANENT main-ramp corridor is deliberately
    #: held clear of the level-development plane (which sits at
    #: ``footwall_access_offset``) by explicit spatial margins — before the
    #: 20B.1 audit both defaulted to the same 20 m, which made the ramp and
    #: every level drift collinear (measured envelope separation −4.9 m)
    footwall_standoff: PositiveFloat | None = None
    #: deterministic discretization / validation spacing of the delivered
    #: centerline (horizontal, m)
    sample_spacing: Annotated[float, Field(ge=0.5, le=5.0)] = 2.0
    #: in-plane spacing of the level-section sampling used by the access
    #: distance (m); the access distance is an upper bound (never optimistic)
    #: whose over-estimate is within ``spacing·√2`` beside a full footprint
    #: cell and wider only across thin slivers (see ``layout/levels.py``)
    section_sampling_spacing: Annotated[float, Field(ge=0.5, le=10.0)] = 2.0
    #: relative tolerance on adjacent level-interval equality for families
    #: that require one constant interval (SPIRAL, SWITCHBACK)
    level_interval_tolerance: Annotated[float, Field(ge=0, le=0.05)] = 1e-6
    #: bounded shortlist that receives detailed engineering validation
    shortlist_size: Annotated[int, Field(ge=1, le=64)] = 12
    #: shortest admissible straight leg / approach piece (m)
    min_straight_length: PositiveFloat = 20.0
    #: SPIRAL approach gradient may be lowered to this fraction of the
    #: target gradient so that level crossings land on the ore-facing side
    approach_min_gradient_fraction: Annotated[float, Field(ge=0.1, le=1.0)] = 0.5
    #: keep every candidate this far inside the world's horizontal edges (m)
    world_margin: NonNegativeFloat = 25.0
    #: how far a LONGITUDINAL corridor may run past the orebody ends (m)
    longitudinal_extension: NonNegativeFloat = 400.0
    #: Phase 20B.1 C-2: stage-4 LOCAL clearance-lattice refinement for
    #: implicit bodies. The shortlisted candidate's ambiguity region (plus
    #: the level-entry corridor) is re-sampled at ``spacing / factor`` and
    #: the SAME 1.5 × ‖spacing‖ conservative bound is recomputed on the
    #: refined window (basis REFINED_CONSERVATIVE); 1 disables refinement.
    #: The bound stays formally conservative — refinement narrows it only by
    #: shrinking the spacing, never by weakening the derivation.
    clearance_refinement_factor: Annotated[int, Field(ge=1, le=4)] = 2
    #: hard cell budget of one refined window; exceeding it skips refinement
    #: for that candidate with an explicit diagnostic (never a failure)
    clearance_refinement_max_cells: Annotated[int, Field(ge=100_000, le=40_000_000)] = 8_000_000
    spiral: SpiralFamilyGrid = Field(default_factory=SpiralFamilyGrid)
    longitudinal: LongitudinalFamilyGrid = Field(default_factory=LongitudinalFamilyGrid)
    switchback: SwitchbackFamilyGrid = Field(default_factory=SwitchbackFamilyGrid)
    #: Phase 20B ramp-junction / level-access planning (rules 153–160)
    access: LevelAccessConfig = Field(default_factory=LevelAccessConfig)
    weights: LayoutScoreWeights = Field(default_factory=LayoutScoreWeights)

    @model_validator(mode="after")
    def _shortlist_holds_every_family(self) -> LayoutV2Config:
        # Phase 20B.1-v2 1.3: the bounded shortlist AND the per-family reserved
        # slot (rule 165) must both hold, so the bound can never be smaller
        # than the number of declared families. Sized from FAMILY_ORDER, never
        # a literal, so a Phase 20C family raises the floor automatically.
        floor = len(FAMILY_ORDER)
        if self.shortlist_size < floor:
            raise ValueError(
                f"shortlist_size ({self.shortlist_size}) must be at least the number of "
                f"declared ramp families ({floor}) so every family keeps its reserved slot"
            )
        return self


# --------------------------------------------------------------------------- #
# Phase 20C.2B — shaft infrastructure + capability graph configuration
# --------------------------------------------------------------------------- #

#: default capability set per declared shaft role (rule 185): a planning
#: convention that seeds ``ShaftSpec.capabilities`` — always persisted
#: resolved, editable per shaft, never inferred from geometry alone
SHAFT_ROLE_DEFAULT_CAPABILITIES: dict[ShaftRole, tuple[Capability, ...]] = {
    ShaftRole.PRODUCTION: (
        Capability.PERSONNEL_ACCESS,
        Capability.MATERIAL_HAULAGE,
        Capability.VENTILATION_PATH,
        Capability.UTILITY_SERVICE,
        Capability.EMERGENCY_EGRESS,
    ),
    ShaftRole.SERVICE: (
        Capability.PERSONNEL_ACCESS,
        Capability.VENTILATION_PATH,
        Capability.UTILITY_SERVICE,
        Capability.EMERGENCY_EGRESS,
    ),
    ShaftRole.VENTILATION: (Capability.VENTILATION_PATH,),
}


class ShaftSpec(ApiModel):
    """One declared vertical shaft (Phase 20C.2B, rules 182–184). A shaft is
    an infrastructure primitive ADDED to the selected layout — never a
    layout-v2 family and never a replacement for the ramp. Its geometry is
    planned deterministically by the backend from these explicit parameters;
    no placement optimization exists."""

    shaft_id: Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9\-]{0,31}$")] = "SHAFT-01"
    role: ShaftRole = ShaftRole.PRODUCTION
    #: explicit collar PLAN position (elevation always from the terrain);
    #: ``None`` → the deterministic default placement (rule 182)
    collar: Point2D | None = None
    #: circular excavation diameter (m)
    diameter: Annotated[float, Field(gt=0.0, le=15.0)] = 6.0
    #: level ids the shaft must serve with a station; empty → every level
    #: with a SUCCESS level development. Every listed level is REQUIRED.
    level_ids: list[str] = Field(default_factory=list)
    #: sump below the lowest station (m) — the shaft bottom
    bottom_sump_depth: PositiveFloat = 10.0
    #: default placement: plan margin (m) beyond the footwall-most extent of
    #: the existing level developments, measured along the away-from-ore
    #: direction through the target-level entry centroid — planning
    #: default, never statutory; unused for an explicit collar
    collar_standoff: PositiveFloat = 40.0
    #: declared capabilities (rule 185); ``None`` → the role default,
    #: resolved at validation so the persisted scenario is explicit
    capabilities: list[Capability] | None = None

    @model_validator(mode="after")
    def _resolve_capabilities(self) -> ShaftSpec:
        if self.capabilities is None:
            self.capabilities = list(SHAFT_ROLE_DEFAULT_CAPABILITIES[self.role])
        elif len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("shaft capabilities must be unique")
        if len(set(self.level_ids)) != len(self.level_ids):
            raise ValueError("shaft levelIds must be unique")
        return self


class ShaftPlanningConfig(ApiModel):
    """Phase 20C.2B shaft planning parameters. ``specs`` empty (the default)
    means no shaft: every no-shaft artifact is unchanged (rule 184)."""

    specs: list[ShaftSpec] = Field(default_factory=list)
    #: hard ceiling on one station drive (m) — SHAFT_STATION_CONNECTION_INFEASIBLE
    maximum_station_access_length: PositiveFloat = 200.0
    #: minimum plan clearance between two shaft envelopes (m); ``None`` →
    #: 2 × tunnel width (the rule 171 rock-pillar default)
    minimum_shaft_separation: PositiveFloat | None = None

    @model_validator(mode="after")
    def _unique_ids(self) -> ShaftPlanningConfig:
        ids = [s.shaft_id for s in self.specs]
        if len(set(ids)) != len(ids):
            raise ValueError("shaft ids must be unique")
        return self


#: default capability set per physical edge type (rule 185): every
#: development drive may carry every capability in v0.1; SHAFT and
#: SHAFT_STATION_ACCESS edges take the owning shaft's DECLARED set instead
EDGE_TYPE_DEFAULT_CAPABILITIES: dict[EdgeType, tuple[Capability, ...]] = {
    EdgeType.RAMP: tuple(Capability),
    EdgeType.LEVEL_ACCESS: tuple(Capability),
    EdgeType.DRIFT: tuple(Capability),
    EdgeType.CROSSCUT: tuple(Capability),
}


class CapabilityConfig(ApiModel):
    """Phase 20C.2B capability-graph configuration (rule 185). Declared
    per-edge-type capability sets; ``None`` keeps the module defaults.
    Capability is a typed tag (may / may not) — never a capacity."""

    edge_type_capabilities: dict[EdgeType, list[Capability]] | None = None

    @model_validator(mode="after")
    def _validate(self) -> CapabilityConfig:
        if self.edge_type_capabilities is not None:
            for etype, caps in self.edge_type_capabilities.items():
                if etype in (EdgeType.SHAFT, EdgeType.SHAFT_STATION_ACCESS):
                    raise ValueError(
                        f"{etype.value} capabilities are declared per shaft "
                        "(ShaftSpec.capabilities), not per edge type"
                    )
                if len(set(caps)) != len(caps):
                    raise ValueError(f"duplicate capability for edge type {etype.value}")
        return self


class ScenarioCreate(ApiModel):
    """Payload for ``POST /scenarios``. Every field has a default so an empty
    body produces a valid baseline scenario."""

    name: str = "Untitled synthetic mine"
    seed: int = 42
    world: WorldConfig = Field(default_factory=WorldConfig)
    terrain: TerrainConfig = Field(default_factory=TerrainConfig)
    orebody: OrebodyConfig = Field(
        default_factory=lambda: OrebodyConfig(
            center=Point3D(x=200.0, y=100.0, z=0.0),
            strike_deg=35.0,
            dip_deg=70.0,
            length=600.0,
            height=350.0,
            thickness=12.0,
            mean_grade=4.2,
        )
    )
    geology: GeologyConfig = Field(default_factory=GeologyConfig)
    field_sampling: FieldSamplingConfig = Field(default_factory=FieldSamplingConfig)
    portal: Point3D | None = Field(
        default=None,
        description="Portal location on the terrain surface. If None, Phase 03 picks one.",
    )
    ramp: RampConstraints = Field(default_factory=RampConstraints)
    design: DesignConfig = Field(default_factory=DesignConfig)
    tunnel_profile: TunnelProfile = Field(default_factory=TunnelProfile)
    mining: MiningConfig = Field(default_factory=MiningConfig)
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    infrastructure: InfrastructureConfig = Field(default_factory=InfrastructureConfig)
    #: Phase 20A layout-v2 search configuration (additive; schema v2 stays)
    layout: LayoutV2Config = Field(default_factory=LayoutV2Config)
    #: Phase 20C.2B shaft infrastructure + capability semantics (additive;
    #: empty specs = no shaft, schema v2 stays)
    shafts: ShaftPlanningConfig = Field(default_factory=ShaftPlanningConfig)
    capability: CapabilityConfig = Field(default_factory=CapabilityConfig)

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_block_model(cls, data: Any) -> Any:
        """Schema v1 → v2 (Phase 18): the persisted ``blockModel {dx, dy, dz}``
        becomes ``fieldSampling {spacingX, spacingY, spacingZ}``. The numbers
        are identical — only the semantics changed from mining-block size to
        numerical field spacing. A document carrying BOTH keys is rejected
        (``extra="forbid"`` sees the leftover legacy key)."""
        if isinstance(data, dict) and "fieldSampling" not in data and "field_sampling" not in data:
            legacy = data.pop("blockModel", None)
            if legacy is None:
                legacy = data.pop("block_model", None)
            if isinstance(legacy, dict):
                data = dict(data)
                data["fieldSampling"] = {
                    "spacingX": legacy.get("dx", 10.0),
                    "spacingY": legacy.get("dy", 10.0),
                    "spacingZ": legacy.get("dz", 10.0),
                }
        return data


class ScenarioRealizeRequest(ApiModel):
    """Body of the NON-persistent ``POST /scenarios/realize`` (Phase 17):
    the response is a fully resolved ScenarioCreate the client may inspect,
    edit and then submit to the existing ``POST /scenarios``."""

    preset: ScenarioPreset = ScenarioPreset.BASELINE
    seed: int = 42
    fault_count: Annotated[int, Field(ge=0, le=6)] | None = None


#: persisted-document schema version. 1 = Phase 02–17 (``blockModel``);
#: 2 = Phase 18 (``fieldSampling``, spatial-field arrays.npz). Phase 19 adds
#: the OPTIONAL ``orebody.warpedVein`` block (with its own
#: ``shapeModelVersion``) without changing any v2 meaning, so v2 stays.
SCENARIO_SCHEMA_VERSION = 2


class Scenario(ScenarioCreate):
    """Persisted scenario document."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    schema_version: int = SCENARIO_SCHEMA_VERSION


class ScenarioSummary(ApiModel):
    id: str
    name: str
    seed: int


class HealthResponse(ApiModel):
    status: str
    app: str
    version: str
    coordinate_system: str


class ErrorDetail(ApiModel):
    code: str
    message: str

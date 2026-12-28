// Wire types mirroring backend/src/minegen/core/models.py (camelCase).
// Coordinates are ENU Z-up meters. Never store Three.js coordinates in these.

import type { AssetType, Capability } from '@/types/enums'
import type { MiningMethodType, OrebodyType } from './enums'

export interface Point3D {
  x: number
  y: number
  z: number
}

export interface WorldConfig {
  sizeX: number
  sizeY: number
  /** model depth below TerrainConfig.baseElevation (rule 35) */
  depth: number
}

export interface TerrainConfig {
  gridSpacing: number
  baseElevation: number
  relief: number
  octaves: number
}

/**
 * One resolved low-order morphology mode of the Phase 19 warped vein
 * (shape model 1). The frontend never generates these — they are drawn by
 * the backend realizer and persisted resolved (rule 136).
 */
export interface HarmonicMode {
  ku: number
  kv: number
  phaseU: number
  phaseV: number
  weight: number
}

/**
 * Fully RESOLVED WARPED_VEIN morphology (Phase 19). `shapeModelVersion`
 * pins how the coefficients are interpreted (rule 137). The scalar
 * controls are user-editable; the mode lists are backend-authored and only
 * ever echoed back.
 */
export interface WarpedVeinConfig {
  shapeModelVersion: number
  /** m — |mid-surface normal displacement| ≤ this */
  warpAmplitude: number
  /** m — |lateral (strike) shift of the centre along dip| ≤ this */
  centerlineDeviation: number
  /** 0–0.6 relative edge modulation → asymmetric outline */
  outlineIrregularity: number
  /** 0–0.9 relative thickness modulation (pinch & swell) */
  thicknessVariability: number
  /** 0–1 guaranteed interior thickness floor (× nominal); needs V ≤ 1 − floor */
  pinchFloorRatio: number
  /** 0.1–1 termination taper (1 = lens-like, small = blunt) */
  edgeTaper: number
  /** m — DERIVED geometry lattice spacing, never the field-sampling lattice */
  geometryResolution: number
  warpModes: HarmonicMode[]
  deviationModes: HarmonicMode[]
  outlineModes: HarmonicMode[]
  thicknessModes: HarmonicMode[]
}

export interface OrebodyConfig {
  orebodyType: OrebodyType
  center: Point3D
  strikeDeg: number
  dipDeg: number
  /** NOMINAL for WARPED_VEIN (the morphology modulates it); exact otherwise */
  length: number
  /** down-dip length, not vertical extent (nominal for WARPED_VEIN) */
  height: number
  /** nominal for WARPED_VEIN — never constant everywhere there */
  thickness: number
  meanGrade: number
  gradeVariability: number
  gradeCorrelationLengthXy: number
  gradeCorrelationLengthZ: number
  density: number
  /** present exactly when orebodyType is WARPED_VEIN */
  warpedVein?: WarpedVeinConfig | null
}

/** Widths are perpendicular half-widths measured from the fault plane (rule 36). */
export interface FaultConfig {
  origin: Point3D
  strikeDeg: number
  dipDeg: number
  coreHalfWidth: number
  influenceHalfWidth: number
  corePenalty: number
  damageZonePenalty: number
}

export interface RockQualityConfig {
  mean: number
  std: number
  correlationLengthXy: number
  correlationLengthZ: number
  minimum: number
  maximum: number
}

export interface GeologyConfig {
  rockQuality: RockQualityConfig
  faults: FaultConfig[]
}

/**
 * NUMERICAL sampling resolution of the synthetic spatial fields (Phase 18,
 * rule 127). Sampling support only — never a block size, SMU or mining unit.
 */
export interface FieldSamplingConfig {
  spacingX: number
  spacingY: number
  spacingZ: number
}

export interface RampConstraints {
  /** vertical / horizontal, 0.12 = 12 % */
  maxGradient: number
  minTurnRadius: number
  tunnelWidth: number
  tunnelHeight: number
  clearance: number
  footwallAccessOffset: number
  levelDriftGradient: number
}

export interface TunnelProfile {
  width: number
  wallHeight: number
  crownRadius: number
}

export interface RestrictedZone {
  name: string
  min: Point3D
  max: Point3D
}

export interface DesignConfig {
  baseCostPerM: number
  rockPenaltyWeight: number
  orebodyExclusionBuffer: number
  orebodySterilizationWeight: number
  orebodySterilizationRange: number
  minimumSurfaceCover: number
  restrictedZones: RestrictedZone[]
  topMiningMargin: number
  bottomMiningMargin: number
  candidateCount: number
  candidateAlongStrikeSpan: number
  portalFootwallDistance: number
}

/** Cut & Fill slice direction inside a stope block. UNDERHAND is a declared
 * axis the backend refuses with a typed UNSUPPORTED_STOPING_DIRECTION
 * failure; the frontend never substitutes OVERHAND. */
export type StopingDirection = 'OVERHAND' | 'UNDERHAND'
/** The order in which stope blocks (level interval × strike panel) are
 * started. Never "top-down" / "bottom-up" (those name a slice direction). */
export type BlockOrder = 'SHALLOW_TO_DEEP' | 'DEEP_TO_SHALLOW'

/** E1 (rule 232) — the Cut & Fill FILL CYCLE: which cuts are prepared,
 * filled and cured as one operation. `PER_CUT_V1` (every cut is its own
 * cycle) is the retained default and is expressed by the ABSENCE of
 * `fillCycle`; `PANEL_LIFT_V2` (one panel × one lift is one cycle) is the
 * explicit research mode. */
export type FillCycleMode = 'PER_CUT_V1' | 'PANEL_LIFT_V2'

/** The explicit PANEL_LIFT_V2 fill cycle. Both numbers are user input,
 * required, finite and positive — the frontend never invents either (rule
 * 124) and the backend never corrects them. `maxCycleStrikeM` is a declared
 * assumption, never an unsupported span or a stability criterion. */
export interface CutFillFillCycle {
  mode: 'PANEL_LIFT_V2'
  preparationDaysPerCycle: number
  maxCycleStrikeM: number
}

/** Phase 21B Cut & Fill production parameters (synthetic planning
 * assumptions; equal partitions of the interval / strike / panel, never
 * fill design). The H2-CF sequencing fields are planning defaults the
 * backend registry exposes — never engineering truth. */
export interface CutFillParameters {
  kind: 'CUT_AND_FILL'
  liftHeightM: number
  cutLengthM: number
  stopingDirection: StopingDirection
  blockOrder: BlockOrder
  panelLengthM: number
  ribPillarWidthM: number
  maxConcurrentPanels: number
  sillMatCureDays: number
  /** E1 (rule 232): present ONLY for PANEL_LIFT_V2; absent == PER_CUT_V1 */
  fillCycle?: CutFillFillCycle
}

/** Phase 21C Room & Pillar production parameters (band-grid planning
 * geometry; never a geotechnical pillar design). */
export interface RoomPillarParameters {
  kind: 'ROOM_AND_PILLAR'
  roomWidthM: number
  pillarWidthM: number
  headingHeightM: number
  benchCount: 1 | 2
  boundaryPillarM: number
}

export type MethodParameters = CutFillParameters | RoomPillarParameters

export interface MiningConfig {
  method: MiningMethodType
  sublevelInterval: number
  stopeLength: number
  minimumPillar: number
  /** Phase 21B/C: the method-specific typed block — present (resolved by the
   * backend) for CUT_AND_FILL / ROOM_AND_PILLAR, absent for every other
   * method. The frontend edits explicit values only; defaults come from the
   * backend registry table (rule 124). */
  methodParameters?: MethodParameters
}

/** Phase 10 temporal planning parameters (rules 81–86): transparent
 * synthetic baseline rates/durations — not calibrated productivity claims. */
export interface ScheduleConfig {
  rampAdvanceMPerDay: number
  driftAdvanceMPerDay: number
  crosscutAdvanceMPerDay: number
  /** Phase 20C.2B synthetic shaft rates (optional on older documents) */
  shaftSinkMPerDay?: number
  shaftStationAccessAdvanceMPerDay?: number
  stopePreparationDays: number
  stopingTonnesPerDay: number
  muckingTonnesPerDay: number
  backfillM3PerDay: number
  backfillCureDays: number
}

/** Phase 11 communication planning parameters (rules 87–92): SYNTHETIC
 * planning/demo assumptions — network-geodesic ranges, not RF parameters. */
export interface CommunicationConfig {
  assetType: AssetType
  candidateSpacingM: number
  demandSpacingM: number
  coverageRangeM: number
  backhaulRangeM: number
  requiredCoverageFraction: number
}

/** Phase 12 sensor placement parameters (rules 93–98): SYNTHETIC planning
 * assumptions — monitoringRangeM is a network-geodesic layout proxy, not a
 * detection range or gas model. */
export interface SensorConfig {
  assetType: AssetType
  candidateSpacingM: number
  demandSpacingM: number
  monitoringRangeM: number
  requiredCoverageFraction: number
}

export interface InfrastructureConfig {
  communication: CommunicationConfig
  sensors: SensorConfig
}

/** Phase 17/19 scenario-realization presets (backend ScenarioPreset). */
export type ScenarioPreset =
  'BASELINE' | 'RANDOM_TABULAR' | 'RANDOM_ELLIPSOID' | 'RANDOM_WARPED_VEIN'
export const SCENARIO_PRESETS: readonly ScenarioPreset[] = [
  'BASELINE',
  'RANDOM_TABULAR',
  'RANDOM_ELLIPSOID',
  'RANDOM_WARPED_VEIN',
]

/** Body of the non-persistent POST /scenarios/realize. */
export interface ScenarioRealizeRequest {
  preset: ScenarioPreset
  seed: number
  faultCount?: number | null
}

export interface ScenarioCreate {
  name: string
  seed: number
  world: WorldConfig
  terrain: TerrainConfig
  orebody: OrebodyConfig
  geology: GeologyConfig
  fieldSampling: FieldSamplingConfig
  portal: Point3D | null
  ramp: RampConstraints
  design: DesignConfig
  tunnelProfile: TunnelProfile
  mining: MiningConfig
  schedule: ScheduleConfig
  infrastructure: InfrastructureConfig
  /** Phase 20A layout-v2 search configuration (declared finite grids and the
   * three user-facing score group weights). Optional on the client so older
   * documents round-trip; the backend fills defaults. */
  layout?: LayoutV2Config
  /** Phase 20C.2B shaft infrastructure (rules 182–184): explicit
   * parameters only; empty specs = no shaft. The backend plans and
   * validates every shaft — the client never derives shaft geometry. */
  shafts?: ShaftPlanningConfig
  /** Phase 20C.2B capability configuration (rule 185): declared
   * per-edge-type capability sets (null = backend defaults). */
  capability?: CapabilityConfig
}

export interface ShaftSpec {
  shaftId: string
  role: 'PRODUCTION' | 'SERVICE' | 'VENTILATION'
  collar: { x: number; y: number } | null
  diameter: number
  levelIds: string[]
  bottomSumpDepth: number
  collarStandoff: number
  capabilities: Capability[] | null
}

export interface ShaftPlanningConfig {
  specs: ShaftSpec[]
  maximumStationAccessLength: number
  minimumShaftSeparation: number | null
}

export interface CapabilityConfig {
  edgeTypeCapabilities: Record<string, Capability[]> | null
}

export interface LayoutScoreWeights {
  development: number
  geology: number
  geometry: number
}

export interface LayoutV2Config {
  targetGradients: number[]
  accessReach: number
  footwallStandoff: number | null
  sampleSpacing: number
  sectionSamplingSpacing: number
  levelIntervalTolerance: number
  shortlistSize: number
  minStraightLength: number
  approachMinGradientFraction: number
  worldMargin: number
  longitudinalExtension: number
  spiral: { turnsPerLevel: number[]; turnSenses: ('CW' | 'CCW')[]; entryOrientationsDeg: number[] }
  longitudinal: {
    orientations: ('STRIKE_POSITIVE' | 'STRIKE_NEGATIVE')[]
    sides: ('FOOTWALL' | 'HANGING_WALL')[]
  }
  switchback: {
    legsPerLevel: number[]
    principalOrientationsDeg: number[]
    initialTurnSenses: ('CW' | 'CCW')[]
    /** Phase 20C.1-S hairpin station lengths (m); null → backend default
     * [0, 2 × minimumTurnoutStraightBuffer] */
    stationLengthsM?: number[] | null
  }
  weights: LayoutScoreWeights
}

export interface Scenario extends ScenarioCreate {
  id: string
  schemaVersion: number
}

export interface ScenarioSummary {
  id: string
  name: string
  seed: number
}

export interface HealthResponse {
  status: string
  app: string
  version: string
  coordinateSystem: string
}

export interface ApiErrorDetail {
  code: string
  message: string
}

// --------------------------------------------------------------------------- //
// Hardening PR-2 H4 — baked demos (GET /demos; read-only in place)
// --------------------------------------------------------------------------- //

/** one baked demo as the backend catalogue reports it (READ ≠ TRUST applied
 * server-side: `available` is false with a reason when the directory and the
 * index disagree) */
export interface DemoCatalogEntry {
  id: string
  title: string
  description: string
  orebodyType: string
  miningMethod: string
  preset: string
  seed: number
  faultCount: number | null
  /** the workflow stages the bake completed, in order */
  stages: string[]
  labels: string[]
  available: boolean
  reason: string | null
}

/** PR #54 review B1: this backend process's automatic bake of the demos the
 * catalogue does not list (`services/demo_materializer.py`) */
export interface DemoMaterialization {
  status: 'DISABLED' | 'IDLE' | 'BAKING' | 'DONE' | 'FAILED'
  recipeId: string | null
  stage: string | null
  pendingRecipes: string[]
  completedRecipes: string[]
  failedRecipes: Record<string, string>
}

export interface DemoCatalog {
  status: 'AVAILABLE' | 'NOT_BAKED'
  reason: string | null
  bakedFromCommit: string | null
  demos: DemoCatalogEntry[]
  notice: string
  /** absent when the catalogue is served without a materializer */
  materialization?: DemoMaterialization | null
}

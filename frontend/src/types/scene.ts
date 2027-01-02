import type { MethodParameters } from '@/types/api'
import type { AssetType, Capability, MiningMethodType } from '@/types/enums'

// Scene / world payloads mirroring backend/src/minegen/export/scene_manifest.py.
// Coordinates ENU Z-up meters. Converted only in scene/ components.

export type SliceAxis = 'x' | 'y' | 'z'
export type SliceField = 'rockQuality' | 'grade' | 'faultInfluence' | 'faultZone'

export interface SliceAxisSpec {
  axis: SliceAxis
  origin: number
  spacing: number
  n: number
}

export interface SlicePayload {
  field: SliceField
  axis: SliceAxis
  index: number
  count: number
  /** coordinate of the slice plane along `axis` */
  coordinate: number
  rows: SliceAxisSpec
  cols: SliceAxisSpec
  /** row-major rows × cols */
  values: number[]
  /** row-major display mask, 1 = shown, 0 = hidden (backend-derived) */
  mask: number[]
  /**
   * How the mask was derived: BELOW_TERRAIN, or for the grade field
   * OREBODY_INTERSECTION_BELOW_TERRAIN — display cells that intersect the
   * analytic orebody solid. An intersection is never a membership claim
   * about the sampled point (rule 129).
   */
  maskSemantics: string
  /** display range over the SHOWN cells */
  min: number
  max: number
}

export interface TerrainPayload {
  x0: number
  y0: number
  spacing: number
  nx: number
  ny: number
  /** row-major (i over x, j over y) */
  z: number[]
  zMin: number
  zMax: number
}

/** Backend-authored morphology readout of a WARPED_VEIN (Phase 19):
 * resolved controls plus 2-D diagnostics of the implicit solid. Display
 * only — the frontend never derives any of it. */
export interface OrebodyMorphologyPayload {
  warpAmplitude: number
  centerlineDeviation: number
  outlineIrregularity: number
  thicknessVariability: number
  pinchFloorRatio: number
  edgeTaper: number
  geometryResolution: number
  planformConnectedComponents: number
  minInteriorThickness: number | null
  maxInteriorThickness: number | null
  [key: string]: number | null
}

export interface OrebodyPayload {
  type: string
  center: [number, number, number]
  u: [number, number, number]
  v: [number, number, number]
  w: [number, number, number]
  /** TABULAR only */
  halfExtents?: [number, number, number]
  /** ELLIPSOID only */
  semiAxes?: [number, number, number]
  /** WARPED_VEIN only: nominal L/2, H/2, T/2 (the morphology modulates them) */
  nominalHalfExtents?: [number, number, number]
  /** geometric solid volume — never a resource or reserve figure */
  volumeM3: number
  /** EXACT_METRIC_SDF (analytic) or DERIVED_APPROXIMATE_CLEARANCE (implicit) */
  distanceContract: string
  shapeModelVersion?: number
  morphology?: OrebodyMorphologyPayload
  bboxMin: [number, number, number]
  bboxMax: [number, number, number]
  /** backend-authored DERIVED render mesh — consumed as-is, never membership */
  meshVertices: number
  meshTriangles: number
  positions: number[]
  indices: number[]
}

export interface FaultPayload {
  id: string
  strikeDeg: number
  dipDeg: number
  coreHalfWidth: number
  influenceHalfWidth: number
  origin: [number, number, number]
  normal: [number, number, number]
  /** flat ordered convex polygon, vertexCount × 3 */
  polygon: number[]
  vertexCount: number
}

/** Numerical field lattice description (Phase 18, rule 127): origin /
 * spacing / shape so slices can be addressed. Cells are sampling support,
 * never blocks. */
export interface FieldGridPayload {
  origin: [number, number, number]
  spacing: [number, number, number]
  shape: [number, number, number]
}

export interface ArrayStat {
  dtype: string
  bytes: number
}

export interface FieldStatistics {
  min: number
  max: number
  mean: number
  std: number
}

/** Neutral field diagnostics (rule 131): no block counts, no ore tonnes. */
export interface FieldSetStats {
  grid: FieldGridPayload
  cellCount: number
  terrainSupportedFraction: number
  rockQuality: FieldStatistics
  rockQualitySemantics: string
  boundaryPolicy: string | null
  arrays: Record<string, ArrayStat>
  totalBytes: number
  totalMB: number
}

export interface WorldStats {
  terrain: { nx: number; ny: number; spacing: number; zMin: number; zMax: number }
  orebody: Omit<OrebodyPayload, 'positions' | 'indices'>
  faults: number
  fields: FieldSetStats
}

export interface AccessCandidatePayload {
  id: string
  levelId: string
  position: [number, number, number]
  uCoord: number
  vCoord: number
  footwallOffset: number
  valid: boolean
  rejectionReasons: string[]
  rockQuality: number | null
  faultPenalty: number | null
  pointCostPerM: number | null
  nextLevelAccessibility: number | null
}

export interface LevelTargetsPayload {
  levelId: string
  index: number
  elevation: number
  nValid: number
  nRejected: number
  candidates: AccessCandidatePayload[]
}

export interface AccessTargetsPayload {
  portal: [number, number, number]
  portalGenerated: boolean
  nLevels: number
  nCandidates: number
  nValid: number
  nRejected: number
  levels: LevelTargetsPayload[]
}

export interface CostEvaluationRow {
  point: [number, number, number]
  valid: boolean
  totalCostPerM: number | null
  baseCost: number | null
  rockPenalty: number | null
  faultPenalty: number | null
  orebodyPenalty: number | null
  rockQuality: number | null
  nearestFaultDistance: number | null
  orebodyDistance: number | null
  rejectionReasons: string[]
}

export interface SearchDiagnostics {
  expandedStates: number
  generatedStates: number
  closedStates: number
  peakOpenSize: number
  prunedOvershoot: number
  rejectedPrimitives: number
  goalShotAttempts: number
  goalShotFailures: Record<string, number>
  elapsedMs: number
  termination: string
  tieBreakBucket: number
  heuristicWeight: number
  admissibleBound: number
  bestApproach: { horizontal: number | null; dz: number | null; depth: number }
}

export interface SegmentPathPayload {
  points: number[]
  pointCount: number
  primitives: {
    steering: string
    grade: number
    curvature: number
    horizontalLength: number
    length3d: number
    endHeadingDeg: number
  }[]
  length: number
  maxGrade: number
  minRadius: number | null
  startHeadingDeg: number
  endHeadingDeg: number
}

export interface CandidateSearchPayload {
  candidateId: string
  initialHeadingDeg: number
  selectionScore: number | null
  selected: boolean
  status: 'SUCCESS' | 'INFEASIBLE' | 'EXPANSION_LIMIT' | 'TIME_LIMIT'
  generalizedCost: number | null
  rawPathLength: number | null
  maxGrade: number | null
  minimumRadius: number | null
  endHeadingDeg: number | null
  diagnostics: SearchDiagnostics
  path: SegmentPathPayload | null
}

export interface LevelDeclinePayload {
  levelId: string
  elevation: number
  status: 'SUCCESS' | 'INFEASIBLE' | 'NO_VALID_CANDIDATES' | 'SKIPPED'
  selectedCandidateId: string | null
  candidateResults: CandidateSearchPayload[]
}

export interface DeclinePayload {
  status: 'SUCCESS' | 'PARTIAL' | 'NO_LEVELS'
  portal: [number, number, number]
  nLevels: number
  completedLevels: number
  elapsedMs: number
  totals: {
    rawLength: number
    generalizedCost: number
    expandedStates: number
    searches: number
    maxGrade: number
    minimumRadius: number | null
  }
  searchConfig: Record<string, unknown>
  levels: LevelDeclinePayload[]
  centerline: { points: number[]; pointCount: number }
}

export interface SmoothedSegmentReport {
  rawLength: number
  smoothedLength: number | null
  fieldCostRaw: number
  fieldCostSmoothed: number | null
  fieldCostDeltaPct: number | null
  maxGradient: number
  minPlanRadius: number | null
  maxDeviationFromRaw: number
  endpointPositionError: number
  startHeadingErrorDeg: number
  endHeadingErrorDeg: number
  invalidSampleCount: number
  rejectionReasonCounts: Record<string, number>
  monotonicityViolations: number
  gradeViolations: number
  radiusViolations: number
  corridorViolations: number
  repairs: number
  valid: boolean
  effectiveSource: EffectiveSource
  fallbackReason: string | null
}

/** Per-segment provenance of an Effective Ramp segment (Phase 20A, rule 149):
 * the two legacy Phase 05 outcomes plus the parametric layout-v2 source. */
export type EffectiveSource = 'SMOOTHED' | 'RAW_FALLBACK' | 'PARAMETRIC_V2'
export type RampSourceKind = 'LEGACY_SMOOTHED' | 'LEGACY_RAW_FALLBACK' | 'PARAMETRIC_V2'
export type RampSource = 'LEGACY' | 'LAYOUT_V2'

/** Phase 20B: turnout on the main ramp where a level access leaves it. */
export interface RampJunction {
  levelId: string
  chainage: number
  position: [number, number, number]
}

/** Phase 20B: the main ramp's RL crossing of a required level — a search /
 * diagnostics reference only, never a level entry (rule 153). */
export interface RampLevelReference {
  levelId: string
  elevation: number
  position: [number, number, number] | null
  chainage: number | null
  footprintDistance: number | null
}

export interface LevelDevelopmentAnchorPayload {
  levelId: string
  elevation: number
  position: [number, number, number]
  headingDeg: number
  backboneDirection: [number, number]
  backboneExtent: [number, number]
  role: string
  orebodySide: string
  miningMethod: string
  standoff: number
  rampLevelReference: [number, number, number] | null
  diagnostics: Record<string, unknown>
}

/** Phase 20B level access (rule 157): RAMP_JUNCTION → LEVEL_ENTRY branch. */
export interface LevelAccessPayload {
  levelId: string
  elevation: number
  status: 'OK' | 'INFEASIBLE'
  anchor: LevelDevelopmentAnchorPayload | null
  rampJunction: [number, number, number] | null
  rampJunctionChainage: number | null
  rampJunctionHeadingDeg: number | null
  rampJunctionEdgeIndex: number | null
  levelEntry: [number, number, number] | null
  terminalHeadingDeg: number | null
  connector: string | null
  pieces: Record<string, unknown>[]
  length3d: number
  horizontalLength: number
  maxGradient: number
  minPlanRadius: number | null
  fieldCost: number | null
  validation: Record<string, number>
  candidatesTried: number
  candidatesValid: number
  rejectionCounts: Record<string, number>
  failureReason: string | null
  failureDetail: string | null
  centerline: { points: number[]; pointCount: number } | null
  /** closeout v3 §2.G: why this branch was selected (backend planning
   * default max(min, 6 × tunnel width) or the explicit scenario value) */
  effectivePreferredAccessLength?: number | null
  lengthDeviationFromPreferred?: number | null
  selectionCost?: number | null
  /** Phase 20B.2-A one-turn CS connector observability (reported, never
   * gated): terminal heading vs the drift AXIS (0–90°), turnout arc and
   * final straight lengths, delivered plan length / junction→entry plan
   * separation */
  terminalHeadingMismatchDeg?: number | null
  turnoutArcLength?: number | null
  straightLength?: number | null
  pathToChordRatio?: number | null
}

export interface LevelAccessSummary {
  feasible: boolean
  levelCount: number
  accessibleLevelCount: number
  totalAccessLength: number
  worstAccessLength: number
  maxAccessGradient: number
  minAccessPlanRadius: number | null
  perLevelLength: Record<string, number | null>
  failures: Record<string, string | null>
  maxGradientLimit: number
  minTurnRadiusLimit: number
  requiredClearance: number
  effectivePreferredAccessLength?: number | null
  preferredAccessSource?: 'DEFAULT_6X_TUNNEL_WIDTH' | 'EXPLICIT' | null
  longAccessCoefficient?: number
  meanAbsDeviationFromPreferred?: number | null
  maxAbsDeviationFromPreferred?: number | null
  /** Phase 20B.2-A one-turn CS observability aggregates */
  maxTerminalHeadingMismatchDeg?: number | null
  maxTurnoutArcLength?: number | null
  maxPathToChordRatio?: number | null
  connectorWords?: Record<string, number>
}

/** derived/shafts.json (Phase 20C.2B, rules 182–184): the ONLY owner of
 * shaft geometry — collar, axis segments, bottom, stations, station drives.
 * Rendered as delivered; nothing is reconstructed on the client. */
export interface ShaftCenterline {
  id: string
  shaftId: string
  kind: 'SHAFT_SEGMENT' | 'STATION_ACCESS'
  levelId: string | null
  centerline: { points: number[] }
  length3d: number
  fieldCost: number
}

export interface ShaftStation {
  stationId: string
  levelId: string
  elevation: number
  point: [number, number, number]
  connectionTarget: {
    nodeKind: 'LEVEL_ENTRY' | 'JUNCTION'
    levelId: string
    stationU: number
    position: [number, number, number]
    planDistanceToAxis: number
  } | null
  accessCenterlineIndex: number | null
  status: 'OK' | 'FAILED'
  failureCode?: string | null
  failureReason?: string | null
}

export interface Shaft {
  shaftId: string
  role: 'PRODUCTION' | 'SERVICE' | 'VENTILATION'
  capabilities: Capability[]
  profile: { shape: 'CIRCULAR'; diameter: number; analyticArea: number }
  collar: [number, number, number]
  collarSource: 'EXPLICIT' | 'DEFAULT_DERIVED'
  bottom: [number, number, number]
  stations: ShaftStation[]
  segmentIndices: number[]
  validation: { valid: boolean; rejectionCounts: Record<string, number> } | null
  metrics: {
    depth: number
    stationCount: number
    totalShaftLength3d: number
    totalStationAccessLength3d: number
    nominalExcavationVolume: number
  } | null
  status: 'OK' | 'FAILED'
  failureCode?: string | null
  failureReason?: string | null
}

export interface ShaftsPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  levelsRevision: string
  shafts: Shaft[]
  centerlines: ShaftCenterline[]
  metrics: {
    shaftCount: number
    stationCount: number
    totalShaftLength3d: number
    totalStationAccessLength3d: number
    planningSeconds: number
  } | null
}

/** derived/capability_graph.json (Phase 20C.2B, rule 185): capability
 * semantics over MineNetwork ids — no geometry, no topology of its own.
 * Capability ≠ capacity. */
export interface CapabilityGraphPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  networkRevision: string
  networkSourceRevision: string
  capabilities: Capability[]
  nodes: {
    nodeId: string
    nodeType: string
    supports: Capability[]
    source: string
    surface: boolean
    levelId: string | null
  }[]
  edges: {
    edgeId: string
    edgeType: string
    capabilities: Capability[]
    restrictions: Capability[]
    source: string
    shaftId: string | null
  }[]
  surfaceNodeIds: string[]
  requiredPaths: {
    id: string
    capability: Capability
    sourceNodeId: string
    targetNodeId: string
    rule: string
    physicalReachable: boolean
    capabilityReachable: boolean
    pathEdgeIds: string[] | null
    satisfied: boolean
  }[]
  egressAdvisory: {
    capability: 'EMERGENCY_EGRESS'
    criterion: string
    requiredRoutes: number
    advisoryOnly: boolean
    surfaceNodeIds: string[]
    perNode: {
      nodeId: string
      levelId: string | null
      independentEgressRoutes: number
      meetsCriterion: boolean
    }[]
  } | null
  validation: {
    referencedNodesExist: boolean
    referencedEdgesExist: boolean
    noDuplicateNodeIds: boolean
    noDuplicateEdgeIds: boolean
    networkRevisionMatches: boolean
    requiredPathsSatisfied: boolean
    valid: boolean
    failureReason: string | null
  } | null
  metrics: {
    nodeCount: number
    edgeCount: number
    surfaceNodeCount: number
    edgesPerCapability: Record<string, number>
    requiredPathCount: number
    requiredPathsSatisfiedCount: number
    buildSeconds: number
  } | null
}

export interface CapabilityPathQuery {
  sourceNodeId: string
  targetNodeId: string
  capability: Capability
  physicalReachable: boolean
  capabilityReachable: boolean
  pathNodeIds: string[]
  pathEdgeIds: string[]
}

/** derived/level_accesses.json (rule 157) */
export interface LevelAccessesPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  layoutRevision?: string
  rampSource: 'LAYOUT_V2'
  rampArtifact: string
  candidateId: string
  family: RampFamily
  miningMethod: string
  /** the basis the selected candidate's accesses were actually validated
   *  under (stage-4 REFINED_CONSERVATIVE when refinement applied), with its
   *  bound / refinement diagnostic (Phase 20B.1-v2 1.1) */
  clearanceBasis: ClearanceBasis
  clearanceErrorBound?: number | null
  clearanceRefinement?: Record<string, unknown> | null
  requiredClearance: number
  anchors: (LevelDevelopmentAnchorPayload | null)[]
  accesses: LevelAccessPayload[]
  summary: LevelAccessSummary
}

export interface SmoothedSegmentPayload {
  /** LEGACY: the level whose entry ends this segment; PARAMETRIC_V2: the level
   * whose RAMP JUNCTION ends it (null for the RAMP_END tail) */
  levelId: string | null
  /** stable segment identity (PARAMETRIC_V2: RAMP_JUNCTION:Lxx | RAMP_END) */
  segmentId?: string
  terminalKind?: 'RAMP_JUNCTION' | 'RAMP_END'
  rampJunction?: RampJunction | null
  candidateId: string
  smoothed: { points: number[]; pointCount: number } | null
  effectiveSource: EffectiveSource
  effectiveCenterline: { points: number[]; pointCount: number }
  boundaryTangents: { start: [number, number, number]; end: [number, number, number] }
  report: SmoothedSegmentReport
}

/** Stable identity of an effective-ramp segment (matches the tunnel mesh
 * segmentId): explicit for PARAMETRIC_V2, the level id for LEGACY. */
export function rampSegmentId(s: Pick<SmoothedSegmentPayload, 'segmentId' | 'levelId'>): string {
  return s.segmentId ?? s.levelId ?? ''
}

/**
 * Effective Ramp contract (Phase 20A, rules 149–150). The Phase 05 shape is
 * the payload body; the provenance fields say which source produced it. The
 * scene's `smoothedDecline` is always the ACTIVE effective ramp.
 */
export interface SmoothedDeclinePayload {
  status: 'SUCCESS' | 'SUCCESS_WITH_FALLBACK' | 'FAILED'
  failureReason: string | null
  sourceKind?: RampSourceKind
  owningArtifact?: string
  sourceRevision?: string | null
  activeSource?: RampSource
  candidateId?: string | null
  family?: RampFamily | null
  rampJunctions?: RampJunction[]
  rampLevelReferences?: RampLevelReference[]
  levelAccessArtifact?: string
  layoutRevision?: string
  clearance?: LayoutClearanceReport | null
  scores?: LayoutScores | null
  access?: LevelAccessSummary | null
  segments: SmoothedSegmentPayload[]
  totals: {
    segments: number
    smoothedSegments: number
    fallbackSegments: number
    rawLength: number
    effectiveLength: number
    fieldCostRaw: number
    fieldCostEffective: number
    fieldCostDeltaPct: number | null
    maxGradient: number
    minimumPlanRadius: number | null
    maxDeviation: number
  }
}

export interface TunnelSegmentSummary {
  segmentId: string
  effectiveSource: EffectiveSource
  ringIntervals: number
}

// --------------------------------------------------------------------------- //
// Phase 20A — layout-v2 catalogue (display-only mirrors of the backend contract)
// --------------------------------------------------------------------------- //

export type RampFamily = 'SPIRAL' | 'LONGITUDINAL' | 'SWITCHBACK'
export type LayoutCandidateStatus = 'FEASIBLE' | 'INFEASIBLE' | 'NOT_VALIDATED'

/** Cheap access-potential screen of one level against the main ramp
 * (Phase 20A semantics kept as a stage-2 screen): NOT "served". */
export interface LayoutLevelServiceRecord {
  levelId: string
  elevation: number
  withinReach: boolean
  referencePosition: [number, number, number] | null
  referenceChainage: number | null
  footprintDistance: number | null
  screenReason: string | null
}

/** Phase 20B.1 C-3: an implicit body's basis is never EXACT — the stage 2–3
 *  lattice is COARSE_CONSERVATIVE and a stage-4 locally refined window is
 *  REFINED_CONSERVATIVE (same 1.5 × ‖spacing‖ bound on a smaller spacing) */
export type ClearanceBasis = 'EXACT' | 'COARSE_CONSERVATIVE' | 'REFINED_CONSERVATIVE'

export interface LayoutClearanceReport {
  clearanceBasis: ClearanceBasis
  requiredClearance: number
  conservativeMinimumClearance: number
  approximateMinimumClearance: number | null
  clearanceErrorBound: number | null
  satisfied: boolean
  refinement?: Record<string, unknown> | null
}

export interface LayoutScores {
  development: number
  geology: number
  geometry: number
  total: number
  components: Record<string, number>
}

export interface LayoutCandidateDiagnostics {
  pointCount: number
  length3d: number
  horizontalLength: number
  verticalDrop: number
  maxAbsGradient: number
  meanAbsGradient: number
  minPlanRadius: number | null
  turningLength: number
  cumulativeHeadingChangeDeg: number
  signedHeadingChangeDeg: number
  headingReversalCount: number
  hairpinRunCount: number
  dominantAzimuthsDeg: number[]
  turnDirectionConsistency: number
  maxLocalTurnDeg: number
  monotonicDescent: boolean
}

export interface LayoutCandidateSummary {
  candidateId: string
  family: RampFamily
  parameters: Record<string, unknown>
  status: LayoutCandidateStatus
  stageReached: string
  failureReasons: string[]
  failureDetail: string | null
  shortlisted: boolean
  rank: number | null
  /** levels passing the cheap access-potential screen */
  screenedLevels: number
  /** levels with a validated level access (null before detailed validation) */
  accessibleLevels: number | null
  requiredLevels: number
  rampLevelReferences: LayoutLevelServiceRecord[]
  access: LevelAccessSummary | null
  /** level accesses (geometry only for shortlisted candidates) */
  levelAccesses: LevelAccessPayload[] | null
  diagnostics: LayoutCandidateDiagnostics | null
  scores: LayoutScores | null
  clearance: LayoutClearanceReport | null
  cheapProxy: number | null
  /** Phase 20C.1-Q geometric access screen (stage-3 ordering prefix, never a
   * rejection): levels no stage-4 junction candidate can serve */
  accessScreen?: {
    blockedLevelIds: string[]
    blockedCount: number
    /** closeout B: what a blocked level PROVES, decided by the clearance
     * policy — a necessary condition of stage 4 only under EXACT */
    authority?: 'NECESSARY_CONDITION' | 'HEURISTIC'
    levels: Record<string, { blocked: boolean; reason: string | null }>
  } | null
  /** shipped only by GET …/design/layout-v2 for shortlisted candidates */
  centerline?: { points: number[]; pointCount: number } | null
}

/**
 * Why a REQUIRED level is not serviceable (rule 141, hardening H0 §3.1):
 * the level plane misses the solid, or — TABULAR — its footwall contact lies
 * beyond the slab's dip extent (ore above the level, none next to it).
 * Backend-decided; the frontend only echoes it.
 */
export type LevelExclusionReason =
  'NO_FOOTWALL_CONTACT_AT_LEVEL' | 'NO_OREBODY_SECTION_AT_LEVEL' | 'NO_LEVEL_ENTRY'

export interface LayoutRequiredLevel {
  levelId: string
  index: number
  elevation: number
  /** the level plane cuts the solid (a level without footwall contact still has ore above it) */
  hasOrebodySection: boolean
}

export interface LayoutV2Catalogue {
  layoutVersion: number
  status: 'SUCCESS' | 'NO_FEASIBLE_CANDIDATE'
  portal: [number, number, number]
  portalGenerated: boolean
  requiredLevels: LayoutRequiredLevel[]
  serviceableLevelCount: number
  candidateCount: number
  feasibleCount: number
  shortlist: string[]
  ranking: string[]
  winnerId: string | null
  clearanceBasis: ClearanceBasis
  clearanceErrorBound: number
  requiredClearance: number
  accessReach: number
  footwallStandoff: number
  performance: Record<string, number>
  searchConfig: Record<string, unknown>
  candidates: LayoutCandidateSummary[]
}

/**
 * Hardening H1 §4.4 — "Reset from here". The workflow stage ids the backend
 * owns (`services/workflow_stages.py`); the frontend sends a stage id and
 * renders the backend's answer. WORLD is a preview-only root (a scenario PUT
 * / world regeneration is its reset).
 */
export type WorkflowStage =
  | 'WORLD'
  | 'TARGETS'
  | 'DECLINE'
  | 'SMOOTH'
  | 'LAYOUT'
  | 'LEVELS'
  | 'EXCAVATION'
  | 'SHAFTS'
  | 'NETWORK'
  | 'CAPABILITY'
  | 'PRODUCTION'
  | 'SCHEDULE'
  | 'COMMUNICATION'
  | 'SENSORS'

/** GET …/design/reset-plan?from=<stage>: what the DELETE would remove now */
export interface ResetPlan {
  from: WorkflowStage
  activeSource: RampSource
  stageArtifacts: string[]
  present: boolean
  /** derived file names, in deletion order — the confirm dialog lists these */
  willDelete: string[]
  closure: string[]
}

/** DELETE …/design/stages/{stage}: the files actually removed */
export interface ResetResult {
  from: WorkflowStage
  activeSource: RampSource
  deleted: string[]
}

/** GET …/design/ramp-source (rule 150): the explicit backend-owned source. */
export interface RampSourceSummary {
  activeSource: RampSource
  owningArtifact: string
  available: boolean
  legacyAvailable: boolean
  layoutV2Available: boolean
  layoutV2Selected: boolean
  sourceKind: RampSourceKind | null
  sourceRevision: string | null
  candidateId: string | null
  family: RampFamily | null
  status: string | null
  segmentCount: number
}

// --------------------------------------------------------------------------- //
// Phase 20D.3 — design assessment read model (rule 189; display-only mirror
// of GET …/design/assessment: nothing here is computed on the client)
// --------------------------------------------------------------------------- //

export type AssessmentStatus = 'SATISFIED' | 'NOT_SATISFIED' | 'NOT_APPLICABLE' | 'NOT_EVALUATED'
export type AssessmentAuthority =
  'HARD_DESIGN_RULE' | 'DERIVED_VALIDATION' | 'ADVISORY' | 'INFORMATIONAL'
export type AssessmentEvidenceValue = number | boolean | string | string[] | null
/** what a check describes: the ACTIVE design, or a dormant layout-v2
 * selection under a LEGACY source (never conflated) */
export type AssessmentScope = 'ACTIVE_DESIGN' | 'INACTIVE_LAYOUT_V2'
export type LayoutScope = 'ACTIVE_DESIGN' | 'INACTIVE_LAYOUT_V2' | 'NONE'

export interface AssessmentCheck {
  id: string
  title: string
  category: 'LAYOUT' | 'ACCESS' | 'CLEARANCE' | 'GEOMETRY' | 'CAPABILITY' | 'EGRESS'
  status: AssessmentStatus
  authority: AssessmentAuthority
  scope: AssessmentScope
  summary: string
  evidence: Record<string, AssessmentEvidenceValue>
  sourceArtifact: string
  sourceField: string
}

export interface ComparisonScores {
  development: number
  geology: number
  geometry: number
  total: number
}

export interface ScoreDeltas {
  totalScoreDeltaFromWinner: number
  developmentScoreDelta: number
  geologyScoreDelta: number
  geometryScoreDelta: number
}

export interface CandidateComparisonRow {
  candidateId: string
  family: RampFamily
  rank: number | null
  selected: boolean
  winner: boolean
  status: LayoutCandidateStatus
  stageReached: string
  scores: ComparisonScores | null
  deltas: ScoreDeltas | null
  accessibleLevels: number | null
  requiredLevels: number
  clearance: {
    clearanceBasis: ClearanceBasis
    requiredClearance: number
    conservativeMinimumClearance: number
    clearanceErrorBound: number | null
    satisfied: boolean
  } | null
  access: {
    levelCount: number
    accessibleLevelCount: number
    totalAccessLength: number
    worstAccessLength: number
    maxAccessGradient: number
    minAccessPlanRadius: number | null
  } | null
  failureReasons: string[]
  failureDetail: string | null
}

export interface RequiredPathProjection {
  id: string
  capability: Capability
  sourceNodeId: string
  targetNodeId: string
  rule: string
  physicalReachable: boolean
  capabilityReachable: boolean
  satisfied: boolean
}

export interface EgressAdvisoryProjection {
  criterion: string
  requiredRoutes: number
  advisoryOnly: boolean
  surfaceNodeIds: string[]
  undergroundNodeCount: number
  meetingNodeCount: number
  failingNodeCount: number
  failingNodeIds: string[]
  minimumIndependentRoutes: number | null
}

export interface DesignAssessmentSources {
  activeSource: RampSource
  layoutV2Revision: string | null
  selectedLayoutRevision: string | null
  levelAccessesRevision: string | null
  networkRevision: string | null
  capabilityGraphRevision: string | null
}

export interface DesignAssessmentPayload {
  /** generation status of the read model, never a design verdict */
  status: 'SUCCESS'
  activeSource: RampSource
  layoutScope: LayoutScope
  /** the layout-v2 candidate that IS the active ramp (LAYOUT_V2 only) */
  activeDesignCandidateId: string | null
  winnerId: string | null
  selectedCandidateId: string | null
  selectedCandidate: CandidateComparisonRow | null
  checks: AssessmentCheck[]
  /** winner + top FEASIBLE alternatives in the authoritative ranking order */
  candidateComparison: CandidateComparisonRow[]
  requiredPaths: RequiredPathProjection[]
  egressAdvisory: EgressAdvisoryProjection | null
  summary: string
  sources: DesignAssessmentSources
}

export interface NetworkNode {
  id: string
  type:
    | 'PORTAL'
    | 'LEVEL_ENTRY'
    | 'JUNCTION'
    | 'STOPE_ACCESS'
    | 'RAMP_JUNCTION'
    | 'RAMP_END'
    | 'SHAFT_COLLAR'
    | 'SHAFT_STATION'
    | 'SHAFT_BOTTOM'
  position: [number, number, number]
  levelId?: string | null
  candidateId?: string | null
  elevation?: number | null
  stationIndex?: number | null
  /** Phase 20B RAMP_JUNCTION: chainage along the main ramp */
  chainage?: number | null
  stationU?: number | null
}

export type CommunicationLocationKind = 'NODE' | 'EDGE'

export interface CandidateSite {
  id: string
  locationKind: CommunicationLocationKind
  nodeId: string | null
  edgeId: string | null
  chainageM: number | null
  position: [number, number, number]
  eligible: boolean
}

export interface DemandPoint {
  id: string
  locationKind: CommunicationLocationKind
  nodeId: string | null
  edgeId: string | null
  chainageM: number | null
  position: [number, number, number]
  weight: number
}

export interface CommunicationAsset {
  id: string
  assetType: AssetType
  candidateId: string
  position: [number, number, number]
  backhaulParentAssetId: string | null
  hopCount: number
}

export interface DemandCoverage {
  demandId: string
  covered: boolean
  servingAssetId: string | null
  networkDistanceM: number | null
}

export interface CommunicationModelSummary {
  assetType: AssetType
  coverageModel: string
  solver: string
  optimalityClaim: boolean
  coverageRangeM: number
  backhaulRangeM: number
  requiredCoverageFraction: number
}

export interface CommunicationMetrics {
  candidateCount: number
  demandCount: number
  selectedAssetCount: number
  coveredDemandCount: number
  uncoveredDemandCount: number
  coverageFraction: number
  meanServingDistanceM: number | null
  maxServingDistanceM: number | null
  backhaulLinkCount: number
  maxBackhaulHopCount: number
  totalNetworkLength3d: number
}

export interface CommunicationPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  model: CommunicationModelSummary | null
  candidates: CandidateSite[]
  demands: DemandPoint[]
  selectedAssets: CommunicationAsset[]
  demandCoverage: DemandCoverage[]
  metrics: CommunicationMetrics | null
}

export interface SensorAsset {
  id: string
  assetType: AssetType
  candidateId: string
  position: [number, number, number]
}

export interface SensorDemandCoverage {
  demandId: string
  covered: boolean
  servingSensorId: string | null
  networkDistanceM: number | null
}

export interface SensorModelSummary {
  assetType: AssetType
  coverageModel: string
  solver: string
  optimalityClaim: boolean
  monitoringRangeM: number
  requiredCoverageFraction: number
}

export interface SensorMetrics {
  candidateCount: number
  demandCount: number
  selectedSensorCount: number
  coveredDemandCount: number
  uncoveredDemandCount: number
  coverageFraction: number
  meanMonitoringDistanceM: number | null
  maxMonitoringDistanceM: number | null
  totalNetworkLength3d: number
}

export interface SensorPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  model: SensorModelSummary | null
  candidates: CandidateSite[]
  demands: DemandPoint[]
  selectedSensors: SensorAsset[]
  demandCoverage: SensorDemandCoverage[]
  metrics: SensorMetrics | null
}

export type TaskTypeId =
  | 'DEVELOP_RAMP'
  | 'DEVELOP_LEVEL'
  | 'DEVELOP_CROSSCUT'
  | 'DEVELOP_RAISE'
  | 'STOPE_PREPARATION'
  | 'STOPING'
  | 'MUCKING'
  | 'BACKFILL'
  | 'CURE_BACKFILL'

export type ObjectStateId =
  'NOT_BUILT' | 'PLANNED' | 'DEVELOPING' | 'ACTIVE' | 'MINED' | 'VOID' | 'BACKFILLED' | 'CLOSED'

export interface StateTransition {
  day: number
  state: ObjectStateId
}

export interface TimelineTask {
  id: string
  taskType: TaskTypeId
  targetKind: 'DEVELOPMENT' | ProductionTargetKind
  targetId: string
  durationDays: number
  startDay: number
  endDay: number
  dependencies: string[]
  basis: { quantity: number; quantityUnit: string; rate: number; rateUnit: string }
}

export interface DevelopmentTimeline {
  edgeId: string
  edgeType: string
  geometryRef: { artifact: string; segmentIndex: number }
  taskId: string
  initialState: ObjectStateId
  transitions: StateTransition[]
  progressStartDay: number
  progressEndDay: number
  pointChainageFractions: number[]
  /** Phase 20C.1-V (rule 174): the network node the excavation starts from
   * and the direction of progress along the point order (+1: fraction 0 is
   * the start, progress p reveals [0, p]; −1: the LAST point is the start,
   * progress reveals [1 − p, 1]). Optional for pre-20C.1 artifacts (+1). */
  excavationStartNode?: string
  progressDirection?: 1 | -1
}

export interface StopeTimeline {
  stopeId: string
  initialState: ObjectStateId
  transitions: StateTransition[]
}

/** Phase 21B/C: the production target kind of the ACTIVE method's units. */
export type ProductionTargetKind = 'STOPE' | 'CUT' | 'ROOM_EXTRACTION'

/** One non-Longhole production unit's temporal state machine (a cut or a
 * room extraction unit); geometry stays in the production artifact. */
export interface ProductionUnitTimeline {
  unitId: string
  initialState: ObjectStateId
  transitions: StateTransition[]
}

/** E1 (rule 232) — the temporal record of ONE Cut & Fill fill cycle
 * (PANEL_LIFT_V2): the cycle owns its preparation and cure tasks (PREP
 * anchored on the first cut, CURE on the last) and is RELEASED when the cure
 * ends. A cut of the cycle may already be BACKFILLED before that day. */
export interface FillCycleTimeline {
  cycleId: string
  blockId: string
  panelId: string
  liftIndexInBlock: number
  cemented: boolean
  cutIds: string[]
  prepTaskId: string
  cureTaskId: string
  releaseDay: number
}

/** Phase 21B/C generic production block — present only for a non-Longhole
 * method; the Longhole payload keeps `stopes` unchanged. */
export interface ProductionTimeline {
  method: string
  targetKind: ProductionTargetKind
  units: ProductionUnitTimeline[]
  /** E1 (rule 232): Cut & Fill PANEL_LIFT_V2 only (absent otherwise) */
  fillCycleMode?: 'PANEL_LIFT_V2'
  fillCycles?: FillCycleTimeline[]
}

export interface TimelineMetrics {
  taskCount: number
  developmentTaskCount: number
  stopeTaskCount: number
  developmentObjectCount: number
  stopeObjectCount: number
  totalDevelopmentLength3d: number
  totalScheduledTonnes: number
  rampCompletionDay: number
  firstStopingDay: number | null
  endDay: number
  /** Phase 21B/C (non-Longhole methods only; absent for Longhole) */
  productionTaskCount?: number
  productionObjectCount?: number
  productionTargetKind?: ProductionTargetKind
  /** E1 (rule 232): Cut & Fill PANEL_LIFT_V2 only (absent otherwise) */
  fillCycleCount?: number
}

export interface TimelinePayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  startDay: number
  endDay: number
  tasks: TimelineTask[]
  developments: DevelopmentTimeline[]
  stopes: StopeTimeline[]
  metrics: TimelineMetrics | null
  /** Phase 21B/C generic production block (absent for Longhole) */
  production?: ProductionTimeline | null
}

export interface StopeReport {
  upperAnchorError: number
  lowerAnchorError: number
  hardInvalidSamples: number
  strikePillarClearance?: number | null
  finite: boolean
  valid: boolean
  failureReason: string | null
}

export interface Stope {
  id: string
  method: 'LONGHOLE_OPEN_STOPING'
  stationIndex: number
  stationU: number
  upperLevelId: string
  lowerLevelId: string
  upperAccessNodeId: string
  lowerAccessNodeId: string
  localBounds: {
    uMin: number
    uMax: number
    vMin: number
    vMax: number
    wMin: number
    wMax: number
  }
  geometry: { vertices: number[]; triangleIndices: number[] }
  strikeLength: number
  downDipSpan: number
  verticalHeight: number
  thickness: number
  geometricVolumeM3: number
  tonnes: number
  meanGradeProxy: number | null
  report: StopeReport
  plannedState: 'PLANNED'
}

export interface StopesPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  /** the Longhole payload; reserved methods persist this shape as their
   * typed FAILED boundary (never a substitute geometry) */
  method: 'LONGHOLE_OPEN_STOPING' | 'SUBLEVEL_CAVING' | 'SHRINKAGE_STOPING'
  stopes: Stope[]
  metrics: {
    stopeCount: number
    levelIntervalCount: number
    stationsPerInterval: number
    totalGeometricVolumeM3: number
    totalTonnes: number
    geometricExtractionFractionOfOrebody: number
    weightedMeanGradeProxy: number | null
  } | null
}

// --------------------------------------------------------------------------- //
// Phase 21B/C — Cut & Fill / Room & Pillar production payloads. ONE active
// production artifact per scenario (`derived/stopes.json`, legacy path),
// typed by `method`. Geometry is backend world-space vertices assembled
// verbatim (rule 80); the frontend performs no production engineering.
// --------------------------------------------------------------------------- //

export interface LocalBounds {
  uMin: number
  uMax: number
  vMin: number
  vMax: number
  wMin: number
  wMax: number
}

export interface SolidGeometry {
  vertices: number[]
  triangleIndices: number[]
}

export interface ProductionReport {
  hardInvalidSamples: number
  meshClosedSolid: boolean
  meshVolumeM3: number
  volumeAgreement: boolean
  finite: boolean
  valid: boolean
  failureReason: string | null
}

export interface CutFillSequencing {
  stopingDirection: 'OVERHAND' | 'UNDERHAND'
  blockOrder: 'SHALLOW_TO_DEEP' | 'DEEP_TO_SHALLOW'
  panelLengthM: number
  ribPillarWidthM: number
  maxConcurrentPanels: number
  sillMatCureDays: number
  blockOrderIds: string[]
  panelStartOrder: string[]
}

export interface CutFillBlock {
  id: string
  lowerLevelId: string
  upperLevelId: string
  startOrder: number
  vMin: number
  vMax: number
  verticalHeight: number
  panelIds: string[]
  liftIndices: number[]
  sillMatRequired: boolean
}

export interface CutFillPanel {
  id: string
  blockId: string
  panelIndex: number
  lowerLevelId: string
  upperLevelId: string
  startOrder: number
  uMin: number
  uMax: number
  strikeLength: number
  accessDevelopmentId: string
  cutIds: string[]
}

export interface CutFillLift {
  liftIndex: number
  blockId: string
  liftIndexInBlock: number
  lowerLevelId: string
  upperLevelId: string
  vMin: number
  vMax: number
  verticalHeight: number
  cutIds: string[]
}

export interface CutFillCut {
  id: string
  method: 'CUT_AND_FILL'
  blockId: string
  panelId: string
  panelIndex: number
  liftIndex: number
  liftIndexInBlock: number
  cutIndex: number
  lowerLevelId: string
  upperLevelId: string
  accessDevelopmentId: string
  localBounds: LocalBounds
  geometry: SolidGeometry
  strikeLength: number
  downDipSpan: number
  verticalHeight: number
  thickness: number
  geometricVolumeM3: number
  tonnes: number
  meanGradeProxy: number | null
  plannedState: 'PLANNED'
  report: ProductionReport
}

export interface CutFillBackfill {
  id: string
  sourceCutId: string
  volumeM3: number
  /** cemented sill-mat fill (the bottom lift of a block mined above an
   * unmined block); cures with sillMatCureDays — a semantic flag only */
  cemented: boolean
}

/** RETAINED rib pillar between two panels — never scheduled, never tonnes. */
export interface CutFillRibPillar {
  id: string
  blockId: string
  leftPanelId: string
  rightPanelId: string
  localBounds: LocalBounds
  geometry: SolidGeometry
  geometricVolumeM3: number
  tonnesEquivalent: number
  meanGradeProxy: number | null
  report: ProductionReport
}

export interface CutFillMetrics {
  cutCount: number
  backfillCount: number
  liftCount: number
  levelIntervalCount: number
  blockCount: number
  panelCount: number
  ribPillarCount: number
  cementedBackfillCount: number
  totalGeometricVolumeM3: number
  totalTonnes: number
  cementedBackfillVolumeM3: number
  totalRibPillarVolumeM3: number
  totalRibPillarTonnesEquivalent: number
  geometricExtractionFractionOfOrebody: number
  weightedMeanGradeProxy: number | null
  actualMeanLiftHeight: number
  actualMeanCutLength: number
  actualMeanPanelLength: number
}

export interface CutFillPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  method: 'CUT_AND_FILL'
  /** PR #54 review B2: the Cut & Fill production MODEL VERSION (backend
   * `CUT_FILL_MODEL_VERSION`); a persisted artifact of another version is a
   * typed LEGACY read the scene migrates — it never reaches the frontend */
  cutFillModelVersion: 2
  sequencing: CutFillSequencing | null
  blocks: CutFillBlock[]
  panels: CutFillPanel[]
  lifts: CutFillLift[]
  cuts: CutFillCut[]
  backfills: CutFillBackfill[]
  ribPillars: CutFillRibPillar[]
  metrics: CutFillMetrics | null
  /** E1 (rule 232): the PANEL_LIFT_V2 fill-cycle plan (absent == PER_CUT_V1) */
  fillCyclePlan?: CutFillCyclePlan
}

/** E1 (rule 232) — one fill cycle of the production artifact: the cuts of
 * one panel × one lift in mining order. Semantic only (no geometry of its
 * own); the bounds are the union of its cuts' local bounds. */
export interface CutFillCycle {
  id: string
  blockId: string
  panelId: string
  panelIndex: number
  liftIndex: number
  liftIndexInBlock: number
  lowerLevelId: string
  upperLevelId: string
  accessDevelopmentId: string
  cemented: boolean
  cutIds: string[]
  backfillIds: string[]
  localBounds: LocalBounds
  strikeLength: number
  downDipSpan: number
  verticalHeight: number
  thickness: number
  geometricVolumeM3: number
  tonnes: number
  prepTaskId: string
  cureTaskId: string
}

/** E1 (rule 232) — the persisted PANEL_LIFT_V2 plan: the declared inputs,
 * the resulting counts / actual extremes and every cycle in start order.
 * `maxCycleStrikeM` is the declared assumption, `maxCycleStrikeLength` the
 * largest actual cycle — neither is a stability value. */
export interface CutFillCyclePlan {
  mode: 'PANEL_LIFT_V2'
  preparationDaysPerCycle: number
  maxCycleStrikeM: number
  cycleCount: number
  cementedCycleCount: number
  maxCutsPerCycle: number
  maxCycleStrikeLength: number
  maxCycleVolumeM3: number
  cycles: CutFillCycle[]
}

export interface RoomCell {
  id: string
  rowIndex: number
  columnIndex: number
  localPlanBounds: { uMin: number; uMax: number; vMin: number; vMax: number }
  accessDevelopmentId: string
  extractionUnitIds: string[]
}

export type ExtractionStage = 'HEADING' | 'BENCH_1' | 'BENCH_2'

export interface RoomExtractionUnit {
  id: string
  roomId: string
  stage: ExtractionStage
  benchIndex: number
  localBounds: LocalBounds
  geometry: SolidGeometry
  geometricVolumeM3: number
  tonnes: number
  meanGradeProxy: number | null
  plannedState: 'PLANNED'
  report: ProductionReport
}

export interface Pillar {
  id: string
  rowIndex: number
  columnIndex: number
  localBounds: LocalBounds
  geometry: SolidGeometry
  geometricVolumeM3: number
  tonnesEquivalent: number
  meanGradeProxy: number | null
  report: ProductionReport
}

export interface RoomPillarMetrics {
  roomCount: number
  extractionUnitCount: number
  pillarCount: number
  headingCount: number
  benchCount: number
  totalMinedVolumeM3: number
  totalPillarVolumeM3: number
  panelVolumeM3: number
  totalMinedTonnes: number
  geometricExtractionFraction: number
  weightedMeanGradeProxy: number | null
}

export interface RoomPillarPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  method: 'ROOM_AND_PILLAR'
  rooms: RoomCell[]
  extractionUnits: RoomExtractionUnit[]
  pillars: Pillar[]
  metrics: RoomPillarMetrics | null
}

/** The ACTIVE production payload, discriminated by `method`. `StopesPayload`
 * is the Longhole payload AND the typed FAILED boundary of reserved methods. */
export type ProductionPayload = StopesPayload | CutFillPayload | RoomPillarPayload

export type ProductionKind = 'STOPES' | 'CUT_FILL' | 'ROOM_PILLAR'

export interface LevelDevelopmentReport {
  startWeldError: number
  envelopeHardViolations: number
  envelopeAboveTerrain: number
  terminalSdf?: number | null
  interiorBreachSamples: number
  fieldCost: number
  valid: boolean
  failureReason: string | null
}

export interface LevelDevelopment {
  id: string
  kind: 'DRIFT' | 'CROSSCUT'
  levelId: string
  stationIndex?: number | null
  stationU?: number | null
  fromU: number
  toU: number
  centerline: { points: number[] }
  length3d: number
  meanGradientSigned: number
  maxAbsGradient: number
  report: LevelDevelopmentReport
}

export interface LevelsPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  /** Phase 20B: where the LEVEL_ENTRY positions came from (rule 157) */
  entrySource?: 'LEGACY_RAMP_SEGMENT' | 'LEVEL_ACCESS'
  /**
   * Phase 20C.2A: which backbone geometry contract developed the levels —
   * the exact TABULAR strike line, or the curved section-trace backbone of
   * an implicit orebody. Absent on pre-20C.2A artifacts.
   */
  developmentGeometry?: 'TABULAR_RULE_43' | 'SECTION_FOOTWALL_OFFSET_TRACE' | null
  /** Phase 20B: method-specific production development status (rule 159) */
  productionDevelopment?: {
    method: string
    status: 'IMPLEMENTED' | 'UNSUPPORTED_METHOD'
    reason: string | null
    /** PR #54 review B2: present only for a method that versions its
     * production development (Cut & Fill) */
    modelVersion?: number | null
  } | null
  developments: LevelDevelopment[]
  levels: {
    levelId: string
    candidateId: string
    entry: [number, number, number]
    entryU: number
    driftPieceCount: number
    crosscutCount: number
    valid: boolean
  }[]
  metrics: {
    levelCount: number
    developmentCount: number
    driftPieceCount: number
    crosscutCount: number
    stationPitch: number
    stationsPerLevel: number
    totalDriftLength3d: number
    totalCrosscutLength3d: number
  } | null
  /**
   * Hardening H0 §3.1: every REQUIRED level without a development, with its
   * typed reason, and the production intervals that go with it (absent on
   * pre-hardening artifacts; empty when every level is developed).
   */
  excludedLevels?: ExcludedLevel[]
  unservedIntervals?: UnservedInterval[]
}

export interface ExcludedLevel {
  levelId: string
  index: number
  elevation: number
  reason: LevelExclusionReason
  overshootM: number | null
  minimumTopMiningMarginM: number | null
}

/** an adjacent required-level pair with no production between them (rules 76 / 195) */
export interface UnservedInterval {
  upperLevelId: string
  lowerLevelId: string
  upperElevation: number
  lowerElevation: number
  reason: LevelExclusionReason
}

/** Typed RESERVED simulation attributes: later phases fill these; until
 * then the only legal value per slot is null. */
export interface SimulationSlots {
  haulage: null
  ventilation: null
  communication: null
  rockRisk: null
}

export interface NetworkEdge {
  id: string
  type: 'RAMP' | 'LEVEL_ACCESS' | 'DRIFT' | 'CROSSCUT' | 'RAISE' | 'SHAFT' | 'SHAFT_STATION_ACCESS'
  fromNode: string
  toNode: string
  length3d: number
  /** null for a VERTICAL (shaft axis) edge — no horizontal length (Phase 20C.2B) */
  meanGradientSigned: number | null
  maxAbsGradient: number | null
  orientation?: 'DEVELOPMENT' | 'VERTICAL'
  verticalDrop?: number | null
  crossSection: {
    width: number
    height: number
    analyticArea: number
    shape?: 'HORSESHOE' | 'CIRCULAR'
  }
  effectiveSource: EffectiveSource | 'ANALYTIC'
  fieldCost: number
  geometryRef: { artifact: string; segmentIndex: number }
  simulation: SimulationSlots
}

export interface NetworkMetrics {
  rampJunctionCount?: number
  levelAccessEdgeCount?: number
  totalLevelAccessLength3d?: number
  /** Phase 20C.2B shaft counters (zero without a shaft) */
  shaftCount?: number
  shaftStationCount?: number
  shaftEdgeCount?: number
  shaftStationAccessEdgeCount?: number
  totalShaftLength3d?: number
  totalShaftStationAccessLength3d?: number
  nodeCount: number
  edgeCount: number
  levelCount: number
  junctionCount: number
  stopeAccessCount: number
  driftEdgeCount: number
  crosscutEdgeCount: number
  totalRampLength3d: number
  totalDriftLength3d: number
  totalCrosscutLength3d: number
  minimumElevation: number
  verticalDropFromPortal: number
}

export interface NetworkValidation {
  maxNodeSyncError: number
  syncTolerance: number
  synchronized: boolean
  connected: boolean
  connectedComponents: number
}

export interface NetworkPayload {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  sourceRevision: string
  nodes: NetworkNode[]
  edges: NetworkEdge[]
  metrics: NetworkMetrics | null
  validation: NetworkValidation | null
  surfacePathAdvisory: {
    criterion: string
    requiredPaths: number
    advisoryOnly: boolean
    perNode: {
      nodeId: string
      levelId: string
      independentSurfacePaths: number
      meetsCriterion: boolean
    }[]
  }[]
}

export interface TunnelJunctionOpening {
  type: 'RAMP_ACCESS' | 'ACCESS_DRIFT' | 'DRIFT_CROSSCUT'
  nodeId: string
  parentId: string
  childId: string
  levelId: string
  point: [number, number, number]
  childEnd: 'start' | 'end'
  removedTriangles: number
  /** PR-4 W1b: chainage span [min, max] along the PARENT centerline of the
   * ring intervals that lost a quad — the doorway's footprint on the parent
   * (absent on pre-PR-4 artifacts, null when nothing was cut) */
  parentCutChainage?: [number, number] | null
  parentExtensionIntervals?: number
}
export interface TunnelJunctionSummary {
  count: number
  byType: Record<string, number>
  openedEndpointCount: number
  removedTriangles: number
  openings?: TunnelJunctionOpening[]
}

export interface TunnelMeshReport {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  length3d?: number
  analyticProfileArea?: number
  meshProfileArea?: number
  tessellationBiasPct?: number
  crownRadius?: number
  profileEnvelopeReach?: number
  nominalExcavationVolume?: number
  meshEnclosedVolume?: number
  volumeDifferencePct?: number | null
  excavationSurfaceArea?: number
  closedMeshSurfaceArea?: number
  ringCount?: number
  logicalVertexCount?: number
  renderVertexCount?: number
  triangleCount?: number
  watertight?: boolean
  manifold?: boolean
  /** closedness of the EMITTED render mesh (false once a typed junction
   * aperture exists — Phase 20D.1) */
  geometricallyClosed?: boolean
  /** weld QA of the sweep before the junction apertures (Phase 20D.1) */
  baseSweepGeometricallyClosed?: boolean
  /** Phase 20D.1 typed junction apertures cut into the ramp tube */
  junctions?: TunnelJunctionSummary
  degenerateTriangles?: number
  outwardOrientation?: boolean
  junctionGapMax?: number
  maxLocalTurnDeg?: number
  envelopeViolations?: number
  envelopeReasonCounts?: Record<string, number>
  burialRing?: number
  selfIntersectionCheck?: string
  segments?: TunnelSegmentSummary[]
  artifactRevision: string | null
  meshUrl: string | null
}

/** derived/development_mesh.json (Phase 20B closeout v3 §4): LEVEL_ACCESS /
 * DRIFT / CROSSCUT excavation meshes swept on their owning centerlines with
 * an explicit CAP / OPEN endpoint policy. Presentation only. */
export interface DevelopmentMeshKindSummary {
  developmentCount: number
  ringCount: number
  triangleCount: number
  length3d: number
  nominalExcavationVolume: number
  surfaceArea: number
  endpointPolicies: string[]
}

export interface DevelopmentMeshReport {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  developmentCount?: number
  ringCount?: number
  triangleCount?: number
  renderVertexCount?: number
  primitiveCount?: number
  length3d?: number
  nominalExcavationVolume?: number
  byKind?: Record<'LEVEL_ACCESS' | 'DRIFT' | 'CROSSCUT', DevelopmentMeshKindSummary>
  profile?: {
    archSegments: number
    mainRampArchSegments: number
    ringMaxSpacing: number
    mainRampRingMaxSpacing: number
    analyticProfileArea: number
  }
  developments?: {
    developmentId: string
    kind: 'LEVEL_ACCESS' | 'DRIFT' | 'CROSSCUT'
    levelId: string
    endpointPolicy: { start: 'CAP' | 'OPEN'; end: 'CAP' | 'OPEN' }
    length3d: number
    triangleCount: number
    topology: { valid: boolean; boundaryEdges: number; expectedBoundaryEdges: number }
  }[]
  booleanUnion?: string
  generationSeconds?: number
  sources?: { levelAccesses: boolean; levels: boolean; rampSource: string }
  glbBytes?: number
  artifactRevision: string | null
  meshUrl: string | null
}

/** derived/shaft_mesh.json (hardening PR-2 H2-SH): the shaft excavation
 * sweep — circular barrel + collar / sump caps + station drives — derived
 * from shafts.json. A leaf artifact: it invalidates nothing and is deleted
 * with the shafts. Rendered through the development-mesh GLB reader (same
 * `ranges` grammar); the frontend performs no shaft engineering. */
export interface ShaftMeshReport {
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  shaftsRevision?: string
  shaftCount?: number
  stationAccessCount?: number
  skippedShafts?: string[]
  ringCount?: number
  renderVertexCount?: number
  primitiveCount?: number
  length3d?: number
  nominalExcavationVolume?: number
  byKind?: Record<
    'SHAFT' | 'SHAFT_STATION_ACCESS',
    { count: number; length3d: number; nominalExcavationVolume: number; endpointPolicies: string[] }
  >
  profile?: { barrelSegments: number; driveArchSegments: number; collarZoneDiameters: number }
  shafts?: {
    shaftId: string
    diameter: number
    barrel: {
      pieceIds: string[]
      ringCount: number
      triangleCount: number
      length3d: number
      nominalExcavationVolume: number
      meshVolume: number
      volumeDifferencePct: number
      topology: {
        manifold: boolean
        watertight: boolean
        outwardOrientation: boolean
        valid: boolean
      }
      envelope: {
        hardViolations: number
        aboveTerrainBelowCollarZone: number
        collarZoneAboveTerrain: number
      }
    } | null
    stationAccesses: {
      pieceId: string
      levelId: string
      length3d: number
      triangleCount: number
      topology: { valid: boolean; boundaryEdges: number; expectedBoundaryEdges: number }
    }[]
  }[]
  booleanUnion?: string
  limitations?: string[]
  generationSeconds?: number
  sources?: { shafts: boolean; rampSource: string }
  glbBytes?: number
  artifactRevision: string | null
  meshUrl: string | null
}

/** `POST …/design/shafts/suggest-collar`: the planner's default collar for
 * one declared spec — a suggestion the user copies into the explicit spec. */
export interface CollarSuggestion {
  shaftId: string
  status: 'OK' | 'FAILED'
  collar: [number, number, number] | null
  collarSource: 'DEFAULT_DERIVED'
  levelIds: string[]
  collarStandoff: number
  failureCode?: string | null
  failureReason?: string | null
}

export type JobStatus = 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED'

export interface JobProgress {
  stage: string
  phase: string
  level: number
  total_levels: number
  candidate: number
  total_candidates: number
  progress: number
  expanded_states: number
  message: string
  level_id: string
  candidate_id: string
  candidate_status: string
  /** acceptance A1 — a phase made of named steps (the excavation meshes):
   * the step, its place among the phase's steps and how many of ITS units
   * are done out of how many (`step_total` 0: a step that cannot be
   * counted). `level_id` names the unit in work; `progress` is the fraction
   * of this step, never of the job. */
  step: string
  step_index: number
  step_count: number
  step_done: number
  step_total: number
}

export interface JobRecord {
  jobId: string
  scenarioId: string
  kind: string
  status: JobStatus
  createdAt: number
  startedAt: number | null
  finishedAt: number | null
  progress: Partial<JobProgress>
  error: { code: string; message: string } | null
  version: number
  /** acceptance A1 — when the WORK last reported (server clock, seconds);
   * null when it never did */
  progressAt?: number | null
  /** the server's clock when this record was read (seconds) */
  serverTime?: number
  result?:
    | DeclinePayload
    | SmoothedDeclinePayload
    | TunnelMeshReport
    | DevelopmentMeshReport
    | LayoutV2Catalogue
    | null
}

export interface JobSubmission {
  jobId: string
  status: JobStatus
  scenarioId: string
  kind: string
}

/**
 * Phase 21A — read-only mining-method presentation. The backend registry is
 * the single authority for `implementationStatus`; the frontend renders it
 * and never maps a method to a status or offers a method selector.
 */
/**
 * Acceptance A3 — whether a mining method generates production geometry for
 * an orebody type: the backend registry's verdict (`mining/methods/support.py`).
 * The frontend reads it and decides nothing of its own.
 */
export interface ProductionSupport {
  supported: boolean
  code: 'SUPPORTED' | 'UNSUPPORTED_METHOD' | 'PRODUCTION_UNSUPPORTED_FOR_OREBODY'
  orebodyType: string
  method: string
  methodName: string
  /** the orebody types this method generates production for */
  supportedOrebodyTypes: string[]
  /** the design stages this combination closes (empty when supported) */
  blockedStages: string[]
  /** the refusal in one English sentence (empty when supported) */
  message: string
}

/** `GET /mining/production-support`: the verdict for every orebody type ×
 * method, and the orebody type each scenario preset realizes */
export interface ProductionSupportTable {
  blockedStages: string[]
  presetOrebodyTypes: Record<string, string>
  rows: ProductionSupport[]
}

export interface MiningMethodSummary {
  method: string
  displayName: string
  implementationStatus: 'IMPLEMENTED' | 'UNSUPPORTED_METHOD'
  /** acceptance A3: the verdict for THIS scenario's orebody type and method */
  productionSupport?: ProductionSupport
  sublevelInterval: number
  stopeLength: number
  minimumPillar: number
  /** Phase 21B/C: the persisted method-specific parameters (null for Longhole
   * and reserved methods) */
  methodParameters: MethodParameters | null
  /** the production semantics kind of the ACTIVE method — null for a method
   * the registry does not implement (no production geometry exists for it) */
  productionKind: ProductionKind | null
  /** the registry's whole method table with canonical default parameters —
   * the ONLY source of selector options, statuses and defaults (rule 124) */
  availableMethods: AvailableMethod[]
}

export interface AvailableMethod {
  method: MiningMethodType
  displayName: string
  implementationStatus: 'IMPLEMENTED' | 'UNSUPPORTED_METHOD'
  /** null for a reserved (not implemented) method */
  productionKind: ProductionKind | null
  defaultParameters: MethodParameters | null
  /** acceptance A3: the verdict for this method on the scenario's orebody */
  productionSupport?: ProductionSupport
}

/**
 * PR #54 review B2 — what ONE scene read migrated: a recognized earlier
 * derived-artifact model (today the PR #53 Cut & Fill artifacts) whose
 * Levels closure the backend discarded under the scenario lock. Empty on
 * every ordinary read; the frontend only shows it and regenerates nothing.
 */
export interface SceneMigration {
  code: 'CUT_FILL_LEGACY_ARTIFACTS_DISCARDED'
  /** the version-carrying artifacts found legacy */
  artifacts: string[]
  /** the well-formed artifacts that were legacy by derivation */
  derivedArtifacts: string[]
  reason: string
  resetFrom: 'LEVELS'
  /** every file the migration deleted, in deletion order */
  deleted: string[]
}

export interface WorldScene {
  scenarioId: string
  coordinateSystem: 'ENU_Z_UP'
  world: {
    sizeX: number
    sizeY: number
    depth: number
    bottomElevation: number
    referenceElevation: number
  }
  terrain: TerrainPayload
  orebody: OrebodyPayload
  faults: FaultPayload[]
  /** Phase 21A read-only method card data (registry authority, rule 192) */
  miningMethod: MiningMethodSummary
  fieldGrid: FieldGridPayload
  rockQuality: { min: number; max: number; defaultSlice: SlicePayload }
  stats: WorldStats
  accessTargets: AccessTargetsPayload | null
  decline: DeclinePayload | null
  /** the ACTIVE Effective Ramp (rules 149–150): the legacy Phase 05 artifact
   * (adapter view) or the selected layout-v2 candidate, never both */
  smoothedDecline: SmoothedDeclinePayload | null
  /** the raw legacy Phase 05 artifact, for the legacy pipeline readout */
  legacySmoothedDecline: SmoothedDeclinePayload | null
  rampSource: RampSourceSummary
  /** layout-v2 catalogue without candidate geometry */
  layoutV2: LayoutV2Catalogue | null
  /** the selected (materialized) layout-v2 effective ramp, active or not */
  layoutV2Selected: SmoothedDeclinePayload | null
  /** Phase 20B: ramp junctions + level accesses of the selection (rule 157) */
  levelAccesses: LevelAccessesPayload | null
  tunnelMesh: TunnelMeshReport | null
  /** closeout v3 §4: level access / drift / crosscut excavation meshes */
  developmentMesh: DevelopmentMeshReport | null
  levels: LevelsPayload | null
  /** Phase 20C.2B optional shaft infrastructure (levels → shafts → network) */
  shafts?: ShaftsPayload | null
  /** hardening PR-2 H2-SH: the shaft excavation mesh (shafts → shaft mesh, a leaf) */
  shaftMesh?: ShaftMeshReport | null
  network: NetworkPayload | null
  /** Phase 20C.2B capability semantics over the network (network → capability) */
  capabilityGraph?: CapabilityGraphPayload | null
  /** the ACTIVE production artifact (`derived/stopes.json`), typed by method */
  stopes: ProductionPayload | null
  timeline: TimelinePayload | null
  communication: CommunicationPayload | null
  sensors: SensorPayload | null
  /** PR #54 review B2: the migrations THIS read performed (absent / empty normally) */
  migrations?: SceneMigration[]
}

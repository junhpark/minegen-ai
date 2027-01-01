/**
 * Phase 22A/B — the mine analysis read model and the planning-economics
 * assumption document, as the backend emits them (`analysis/models.py`,
 * `analysis/economics.py`). Read-only DTOs: the frontend renders these
 * values and computes no engineering or economic quantity itself.
 */
import type { EdgeType, MiningMethodType } from './enums'

export type Availability = 'AVAILABLE' | 'NOT_AVAILABLE' | 'NOT_CONFIGURED'

export interface AnalysisSources {
  scenarioRevision: string
  networkRevision: string | null
  productionRevision: string | null
  timelineRevision: string | null
  economicsRevision: string | null
}

export interface DevelopmentCategory {
  edgeType: EdgeType
  edgeCount: number
  totalLengthM: number
  grossExcavationVolumeM3: number
}

export interface DevelopmentTotals {
  totalDevelopmentLengthM: number
  grossDevelopmentVolumeM3: number
  rampLengthM: number
  levelAccessLengthM: number
  driftLengthM: number
  crosscutLengthM: number
  shaftLengthM: number
  shaftStationAccessLengthM: number
}

export interface DevelopmentSection {
  availability: Availability
  reason: string | null
  categories: DevelopmentCategory[]
  totals: DevelopmentTotals | null
  crossCheck: {
    toleranceM: number
    maxLengthDifferenceM: number
    maxCountDifference: number
  } | null
}

export interface LongholeProductionDetail {
  kind: 'LONGHOLE_OPEN_STOPING'
  stopeCount: number
  levelIntervalCount: number
}

export interface CutFillProductionDetail {
  kind: 'CUT_AND_FILL'
  cutCount: number
  liftCount: number
  backfillCount: number
  totalBackfillVolumeM3: number
  /** E1 (rule 232): present ONLY under the PANEL_LIFT_V2 fill cycle */
  fillCycleMode?: 'PANEL_LIFT_V2'
  fillCycleCount?: number
  cementedFillCycleCount?: number
}

export interface RoomPillarProductionDetail {
  kind: 'ROOM_AND_PILLAR'
  roomCount: number
  extractionUnitCount: number
  pillarCount: number
  headingCount: number
  benchCount: number
  retainedPillarVolumeM3: number
  retainedPillarTonnesEquivalent: number
  geometricExtractionFraction: number
}

export type ProductionDetail =
  LongholeProductionDetail | CutFillProductionDetail | RoomPillarProductionDetail

export interface ProductionSection {
  availability: Availability
  reason: string | null
  method: MiningMethodType | null
  productionObjectCount: number | null
  totalProductionVolumeM3: number | null
  totalPlannedMinedTonnes: number | null
  weightedMeanGradeProxy: number | null
  detail: ProductionDetail | null
}

export interface ScheduleSection {
  availability: Availability
  reason: string | null
  taskCount: number | null
  developmentTaskCount: number | null
  productionTaskCount: number | null
  startDay: number | null
  endDay: number | null
  mineDurationDays: number | null
  rampCompletionDay: number | null
  firstProductionDay: number | null
}

export interface PlanningRatios {
  availability: Availability
  reason: string | null
  developmentMetresPerKt: number | null
  grossDevelopmentM3PerKt: number | null
}

export interface EconomicsSummary {
  developmentCost: number
  productionMiningCost: number
  processingCost: number
  backfillCost: number
  fixedOperatingCost: number
  initialCapitalCost: number
  totalCost: number
  totalRevenue: number
  undiscountedNetCashflow: number
  npv: number
}

export interface CashflowBucket {
  index: number
  startDay: number
  endDay: number
  developmentCost: number
  productionMiningCost: number
  processingCost: number
  backfillCost: number
  fixedOperatingCost: number
  initialCapitalCost: number
  revenue: number
  netCashflow: number
  cumulativeCashflow: number
  discountedNetCashflow: number
}

/** hardening PR-2 H3 §8.2 — Planning IRR under the mid-bucket convention,
 * typed: DEFINED | NOT_DEFINED (NO_SIGN_CHANGE | MULTIPLE_SIGN_CHANGES) |
 * NOT_CONFIGURED; never NaN / Infinity */
export interface PlanningIrr {
  status: 'DEFINED' | 'NOT_DEFINED' | 'NOT_CONFIGURED'
  annualRate: number | null
  reason: 'NO_SIGN_CHANGE' | 'MULTIPLE_SIGN_CHANGES' | null
  convention: 'MID_BUCKET_MIDPOINT'
  bracket: [number, number]
  name: 'Planning IRR'
}

export interface EconomicsSection {
  availability: Availability
  reason: string | null
  economicsRevision: string | null
  currencyCode: string | null
  cashflowBucketDays: number | null
  annualDiscountRate: number | null
  revenueModel: 'GROSS_REVENUE_PER_MINED_TONNE'
  npvConvention: 'MID_BUCKET_MIDPOINT'
  summary: EconomicsSummary | null
  cashflow: CashflowBucket[]
  planningIrr: PlanningIrr
  disclaimer: string
}

export interface MineAnalysisPayload {
  status: 'SUCCESS'
  sources: AnalysisSources
  development: DevelopmentSection
  production: ProductionSection
  schedule: ScheduleSection
  ratios: PlanningRatios
  economics: EconomicsSection
}

// --------------------------------------------------------------------------- //
// economics.json (user-authored, beside scenario.json — never derived)
// --------------------------------------------------------------------------- //

export interface DevelopmentCostRates {
  rampPerM: number
  levelAccessPerM: number
  driftPerM: number
  crosscutPerM: number
  raisePerM: number
  shaftPerM: number
  shaftStationAccessPerM: number
}

export interface ProductionCostRates {
  longholeOpenStopingPerTonne: number
  cutAndFillPerTonne: number
  roomAndPillarPerTonne: number
}

export interface EconomicsConfig {
  version: 1
  currencyCode: string
  developmentCosts: DevelopmentCostRates
  productionCosts: ProductionCostRates
  processingCostPerTonne: number
  backfillCostPerM3: number
  fixedOperatingCostPerDay: number
  grossRevenuePerMinedTonne: number
  initialCapitalCost: number
  annualDiscountRate: number
  cashflowBucketDays: number
}

export interface EconomicsConfigResponse {
  configured: boolean
  revision: string | null
  config: EconomicsConfig | null
}

// --------------------------------------------------------------------------- //
// Phase 22C — Layout Development Economics (rules 204–206): read-only mirror
// of GET …/analysis/layout-comparison. Every length is the persisted
// candidate fact, every cost is backend `length × rate`; the frontend never
// sums a centerline, never re-ranks and never derives a cost.
// --------------------------------------------------------------------------- //

import type { ComparisonScores, LayoutScope, ScoreDeltas } from './scene'

export type LayoutComparisonAvailability = 'AVAILABLE' | 'NOT_AVAILABLE' | 'NOT_CONFIGURED'

export interface LayoutComparisonBasis {
  included: string[]
  excluded: string[]
}

export interface LayoutDevelopmentComparisonRow {
  candidateId: string
  family: string
  /** the persisted layout rank (1 = ranking winner) — the ONLY rank */
  catalogueRank: number | null
  selected: boolean
  winner: boolean
  status: 'FEASIBLE' | 'INFEASIBLE' | 'NOT_VALIDATED'
  mainRampLengthM: number
  levelAccessLengthM: number
  comparableDevelopmentLengthM: number
  rampCost: number | null
  levelAccessCost: number | null
  comparableDevelopmentCost: number | null
  costDeltaFromWinner: number | null
  costDeltaFromSelected: number | null
  scores: ComparisonScores | null
  scoreDeltaFromWinner: ScoreDeltas | null
}

export interface LayoutComparisonPayload {
  status: 'SUCCESS'
  availability: LayoutComparisonAvailability
  reason: string | null
  scope: LayoutScope
  activeSource: string
  winnerId: string | null
  selectedCandidateId: string | null
  currencyCode: string | null
  rampRatePerM: number | null
  levelAccessRatePerM: number | null
  economicsRevision: string | null
  layoutRevision: string | null
  selectionRevision: string | null
  comparisonBasis: LayoutComparisonBasis
  /** persisted ranking order — never sorted by cost */
  rows: LayoutDevelopmentComparisonRow[]
  disclaimer: string
}

// --------------------------------------------------------------------------- //
// Hardening PR-2 H3 §6 — GET …/analysis/timeseries?bucketDays=<n>
// --------------------------------------------------------------------------- //

/** one bucket's quantities, or the running cumulative; `null` money cells
 * mean "not configured", `null` development tonnes mean "no host-rock density
 * declared" — never zero */
export interface TimeseriesQuantities {
  developmentLengthM: number
  developmentExcavationM3: number
  developmentTonnes: number | null
  productionTonnes: number
  backfillM3: number
  cementedBackfillM3: number
  cost: number | null
  revenue: number | null
  netCashflow: number | null
}

export interface TimeseriesBucket {
  index: number
  startDay: number
  endDay: number
  bucket: TimeseriesQuantities
  cumulative: TimeseriesQuantities
  cumulativeCashflow: number | null
}

export interface TimeseriesPayload {
  status: 'SUCCESS'
  sources: AnalysisSources
  availability: Availability
  reason: string | null
  bucketDays: number
  bucketCount: number
  startDay: number | null
  endDay: number | null
  developmentTonnes: {
    status: 'AVAILABLE' | 'NOT_CONFIGURED'
    hostRockDensity: number | null
    reason: string | null
  }
  retained: {
    availability: Availability
    reason: string | null
    pillarCount: number | null
    pillarVolumeM3: number | null
    pillarTonnesEquivalent: number | null
  }
  economics: {
    availability: Availability
    reason: string | null
    currencyCode: string | null
    economicsRevision: string | null
  }
  totals: TimeseriesQuantities | null
  buckets: TimeseriesBucket[]
  developmentRockVocabulary: 'Excavated development rock'
  allocation: 'LINEAR_OVER_TASK_WINDOW'
  disclaimer: string
}

// --------------------------------------------------------------------------- //
// Hardening PR-2 H3 §8.3 — sensitivity / what-if (READ-ONLY, never persisted)
// --------------------------------------------------------------------------- //

export const WHAT_IF_LABEL = 'WHAT-IF OVERRIDE — NOT SCENARIO VALUE'

/** multiplicative overrides, 1.0 = the scenario / economics value */
export interface WhatIfFactors {
  grossRevenuePerMinedTonne?: number
  developmentCost?: number
  miningCost?: number
  processingCost?: number
  backfillCost?: number
  initialCapital?: number
  discountRate?: number
  developmentRate?: number
  miningRate?: number
}

export type SensitivityParameterKey = keyof Required<WhatIfFactors>
export type SensitivityParameterKind = 'ECONOMIC' | 'SCHEDULE'

export interface WhatIfOutcome {
  label: typeof WHAT_IF_LABEL
  status: 'AVAILABLE' | 'NOT_AVAILABLE' | 'FAILED'
  reason: string | null
  factors: Required<WhatIfFactors>
  scheduleRebuilt: boolean
  planningNpv: number | null
  planningIrr: PlanningIrr
  mineDurationDays: number | null
  firstProductionDay: number | null
  endDay: number | null
  undiscountedNetCashflow: number | null
  npvDelta: number | null
  mineDurationDeltaDays: number | null
  firstProductionDeltaDays: number | null
}

export interface SensitivityCase {
  parameter: SensitivityParameterKey
  label: string
  kind: SensitivityParameterKind
  perturbationPct: number
  factor: number
  outcome: WhatIfOutcome
}

export interface SensitivityPayload {
  status: 'SUCCESS'
  label: typeof WHAT_IF_LABEL
  notice: string
  sources: AnalysisSources
  availability: Availability
  reason: string | null
  revenueModel: 'GROSS_REVENUE_PER_MINED_TONNE'
  perturbationsPct: number[]
  parameters: { key: SensitivityParameterKey; label: string; kind: SensitivityParameterKind }[]
  base: WhatIfOutcome
  cases: SensitivityCase[]
  disclaimer: string
}

// --------------------------------------------------------------------------- //
// E2 (rule 234) — the production capacity comparison
// --------------------------------------------------------------------------- //

export const CAPACITY_POLICY = 'FIFO_NONPREEMPTIVE_V1'
export const CAPACITY_LABEL = 'CAPACITY COMPARISON — NOT THE BASELINE SCHEDULE'

/** the four independent resource groups, in report order */
export const CAPACITY_GROUPS = ['preparation', 'stoping', 'mucking', 'backfill'] as const
export type CapacityGroup = (typeof CAPACITY_GROUPS)[number]

/** how many tasks of each operation may run at once (strictly positive integers) */
export type CapacityLimits = Record<CapacityGroup, number>

export interface CapacityRequest {
  policy: typeof CAPACITY_POLICY
  limits: CapacityLimits
}

export interface CapacityRates {
  preparationDays: number
  preparationBasis: 'PER_UNIT' | 'PER_FILL_CYCLE'
  stopingTonnesPerDay: number
  muckingTonnesPerDay: number
  backfillM3PerDay: number
  maxConcurrentPanels: number | null
}

export interface CapacityMilestones {
  firstStopingStart: number | null
  firstMuckingEnd: number | null
  lastMuckingEnd: number | null
  lastBackfillEnd: number | null
  lastCureEnd: number | null
  endDay: number
  daysAfterLastMucking: number | null
}

export interface CapacityBacklog {
  objectCount: number
  maxUnfilledObjects: number
  maxUnfilledObjectsDay: number | null
  maxWaitBeforeFillDays: number
  maxWaitBeforeFillObjectId: string
  maxUnfilledVolumeM3: number
  maxUnfilledVolumeDay: number | null
  totalVolumeM3: number
  residualVolumeM3: number
  maxUnfilledCycles: number | null
  maxUnfilledCyclesDay: number | null
}

export interface CapacitySide {
  milestones: CapacityMilestones
  backlog: CapacityBacklog | null
  muckedTonnesPerYear: number | null
  economics: EconomicsSummary | null
}

/** constrained − baseline, always */
export interface CapacityDelta {
  firstStopingStart: number | null
  firstMuckingEnd: number | null
  lastMuckingEnd: number | null
  lastBackfillEnd: number | null
  lastCureEnd: number | null
  endDay: number
  daysAfterLastMucking: number | null
  maxUnfilledObjects: number | null
  maxUnfilledVolumeM3: number | null
  muckedTonnesPerYear: number | null
  fixedOperatingCost: number | null
  undiscountedNetCashflow: number | null
  npv: number | null
}

export type CapacityRateUnit = 't/day' | 'm3/day'

export interface CapacityGroupUse {
  group: CapacityGroup
  limit: number
  applicable: boolean
  taskCount: number
  unitRate: number | null
  rateUnit: CapacityRateUnit | null
  baselineMaxConcurrent: number
  constrainedMaxConcurrent: number
  constrainedMaxRate: number | null
  busySlotDays: number
  slotsUsed: number
  waitedTaskCount: number
  directWaitDaysTotal: number
  directWaitDaysMax: number
  longestWaitTaskId: string | null
  occupancy: number | null
  occupancyPeriodDays: number | null
}

export interface CapacityBindingPath {
  targetTaskId: string | null
  endDay: number
  taskCount: number
  daysByCategory: Record<string, number>
  unitLinks: Record<string, number>
  reconciles: boolean
}

export interface CapacityYearQuantities {
  stopedTonnes: number
  muckedTonnes: number
  backfilledM3: number
}

export interface CapacityYear {
  year: number
  startDay: number
  baseline: CapacityYearQuantities | null
  baselinePartial: boolean | null
  constrained: CapacityYearQuantities | null
  constrainedPartial: boolean | null
}

export interface CapacityQuantities {
  stopedTonnes: number
  muckedTonnes: number
  backfillM3: number | null
}

export interface CapacityEconomics {
  availability: Availability
  reason: string | null
  currencyCode: string | null
  annualDiscountRate: number | null
  cashflowBucketDays: number | null
  fixedOperatingCostPerDay: number | null
  quantityCostsIdentical: boolean | null
  expectedFixedCostDelta: number | null
}

export interface CapacityVerification {
  holds: boolean
  checks: string[]
  problems: string[]
}

export type CapacityFillCycleMode = 'PER_CUT_V1' | 'PANEL_LIFT_V2'

/** `POST …/analysis/capacity` — a comparison, never a schedule artifact */
export interface CapacityPayload {
  status: 'AVAILABLE' | 'NOT_AVAILABLE'
  reason: string | null
  label: typeof CAPACITY_LABEL
  policy: typeof CAPACITY_POLICY
  limits: CapacityLimits
  sources: AnalysisSources
  method: string | null
  fillCycleMode: CapacityFillCycleMode | null
  unitKind: string | null
  rates: CapacityRates | null
  taskCount: number | null
  productionTaskCount: number | null
  quantities: CapacityQuantities | null
  baseline: CapacitySide | null
  constrained: CapacitySide | null
  delta: CapacityDelta | null
  groups: CapacityGroupUse[]
  bindingPath: CapacityBindingPath | null
  yearly: CapacityYear[]
  economics: CapacityEconomics | null
  verification: CapacityVerification | null
  notApplicable: Record<string, string>
  notModelled: string[]
}

export interface CapacityBaselineGroup {
  group: CapacityGroup
  applicable: boolean
  taskCount: number
  unitRate: number | null
  rateUnit: CapacityRateUnit | null
  baselineMaxConcurrent: number
}

/** `GET …/analysis/capacity` — what a limit would be applied to */
export interface CapacityBaselinePayload {
  status: 'AVAILABLE' | 'NOT_AVAILABLE'
  reason: string | null
  label: string
  policies: string[]
  limitMin: number
  limitMax: number
  sources: AnalysisSources
  method: string | null
  fillCycleMode: CapacityFillCycleMode | null
  unitKind: string | null
  rates: CapacityRates | null
  taskCount: number | null
  productionTaskCount: number | null
  quantities: CapacityQuantities | null
  milestones: CapacityMilestones | null
  backlog: CapacityBacklog | null
  muckedTonnesPerYear: number | null
  groups: CapacityBaselineGroup[]
  notApplicable: Record<string, string>
  notModelled: string[]
}

// --------------------------------------------------------------------------- //
// Acceptance B1 — GET …/analysis/schedule-facts (READ-ONLY)
// --------------------------------------------------------------------------- //

/** a milestone of a task type the schedule does not have is `null` — not
 * applicable, never 0 */
export interface ScheduleMilestones {
  startDay: number
  /** start of the first STOPING task */
  firstProductionDay: number | null
  /** the last end over every DEVELOPMENT-target task (usually AFTER the first
   * production day: development and production overlap) */
  lastDevelopmentDay: number | null
  lastStopingDay: number | null
  lastMuckingDay: number | null
  lastBackfillDay: number | null
  lastCureDay: number | null
  endDay: number
  /** `endDay − startDay` */
  durationDays: number
}

/** the chain of tasks whose durations (and gaps) add up to the end day */
export interface CriticalPath {
  targetTaskId: string | null
  taskCount: number
  /** days on the chain per task type — every task type of the schedule */
  daysByTaskType: Record<string, number>
  taskDays: number
  gapDays: number
  /** above zero: another chain of the same length exists */
  tiedChoices: number
  reconciles: boolean
}

export interface DurationGroup {
  days: number
  count: number
  /** a cemented sill-mat cure; `null` where the distinction does not apply */
  cemented: boolean | null
}

export interface PanelConcurrency {
  declaredLimit: number
  peakOccupiedPanels: number
  peakOccupiedDay: number | null
  peakStopingPanels: number
  peakStopingDay: number | null
  occupiedPanelDays: number
  stopingPanelDays: number
  occupiedCounts: string[]
  stopingCounts: string[]
  intervalRule: 'HALF_OPEN_START_INCLUSIVE'
}

export interface FillCycleFacts {
  mode: CapacityFillCycleMode
  blockCount: number
  panelCount: number
  liftCount: number
  cutCount: number
  fillCycleCount: number
  cementedFillCycleCount: number
  preparation: DurationGroup[]
  cure: DurationGroup[]
  preparationDaysPerCycle: number | null
  maxCycleStrikeM: number | null
  maxCycleStrikeLength: number | null
  concurrency: PanelConcurrency
}

export interface ScheduleFacts {
  taskCounts: Record<string, number>
  milestones: ScheduleMilestones
  criticalPath: CriticalPath
  /** Cut & Fill only */
  fillCycles: FillCycleFacts | null
}

export interface ScheduleFactsPayload {
  status: 'SUCCESS'
  sources: AnalysisSources
  /** ONE value over every source revision (schedule AND economics inputs) */
  identity: string
  availability: Availability
  reason: string | null
  facts: ScheduleFacts | null
  schedule: 'STORED_BASELINE'
}

// --------------------------------------------------------------------------- //
// Acceptance B2 — POST …/analysis/fill-cycle-comparison (READ-ONLY)
// --------------------------------------------------------------------------- //

/** the fill cycle of one side; PANEL_LIFT_V2 carries BOTH numbers, PER_CUT_V1 none */
export interface FillCycleChoice {
  mode: CapacityFillCycleMode
  preparationDaysPerCycle: number | null
  maxCycleStrikeM: number | null
}

export interface FillCycleEconomics {
  availability: Availability
  reason: string | null
  currencyCode: string | null
  planningNpv: number | null
  undiscountedNetCashflow: number | null
  fixedOperatingCost: number | null
  /** the fixed operating cost as the Planning NPV discounts it */
  discountedFixedOperatingCost: number | null
  totalCost: number | null
  totalRevenue: number | null
}

export interface FillCycleSide {
  origin: 'STORED' | 'IN_MEMORY'
  fillCycle: FillCycleChoice
  status: 'SUCCESS' | 'FAILED'
  failureReason: string | null
  facts: ScheduleFacts | null
  productionTonnes: number | null
  backfillM3: number | null
  cementedBackfillM3: number | null
  economics: FillCycleEconomics | null
}

/** every entry is compared item by item, never as a total */
export interface SameMineCheck {
  equivalent: boolean
  cutIds: boolean
  cutGeometry: boolean
  cutTonnes: boolean
  backfillVolumes: boolean
  backfillCemented: boolean
  panelsAndLifts: boolean
  developmentTasks: boolean
  differences: string[]
}

/** alternative minus stored */
export interface FillCycleDifferences {
  endDay: number
  firstProductionDay: number | null
  lastDevelopmentDay: number | null
  fillCycleCount: number
  criticalPathDays: Record<string, number>
  preparationDays: number
  cureDays: number
  planningNpv: number | null
  undiscountedNetCashflow: number | null
  fixedOperatingCost: number | null
  /** the part of the Planning NPV difference that is the fixed operating
   * cost of a shorter or longer schedule … */
  planningNpvFromFixedCost: number | null
  /** … and the rest: WHEN revenue and the other costs fall */
  planningNpvFromTiming: number | null
}

export interface FillCycleComparisonPayload {
  status: 'SUCCESS'
  sources: AnalysisSources
  identity: string
  availability: Availability
  reason: string | null
  baselineReproduced: boolean | null
  baseline: FillCycleSide | null
  alternative: FillCycleSide | null
  sameMine: SameMineCheck | null
  differences: FillCycleDifferences | null
  persisted: false
}

// --------------------------------------------------------------------------- //
// Acceptance C1 — GET …/analysis/playback (READ-ONLY)
// --------------------------------------------------------------------------- //

/**
 * One cumulative quantity as a piecewise-linear function of the day, stored at
 * its change points: `value(t) = cumulative[i] + ratePerDay[i] · (t − days[i])`
 * for the last `i` with `days[i] <= t`. Read with `timeline/playback.ts`.
 */
export interface PlaybackSeries {
  days: number[]
  /** the value AT `days[i]`, the events of that day included */
  cumulative: number[]
  ratePerDay: number[]
}

export interface PlaybackSeriesSet {
  developmentLengthM: PlaybackSeries
  developmentExcavationM3: PlaybackSeries
  developmentTonnes: PlaybackSeries | null
  productionTonnes: PlaybackSeries
  backfillM3: PlaybackSeries
  cementedBackfillM3: PlaybackSeries
  cost: PlaybackSeries | null
  revenue: PlaybackSeries | null
  netCashflow: PlaybackSeries | null
}

export type PlaybackSeriesKey = keyof PlaybackSeriesSet

export interface PlaybackPayload {
  status: 'SUCCESS'
  sources: AnalysisSources
  /** ONE value over every source revision — schedule AND economics inputs */
  identity: string
  availability: Availability
  reason: string | null
  /** `sourceRevision` as the timeline document itself carries it — the value
   * the scene holds for the timeline it draws */
  timelineSourceRevision: string | null
  startDay: number | null
  endDay: number | null
  developmentTonnes: TimeseriesPayload['developmentTonnes']
  economics: TimeseriesPayload['economics']
  series: PlaybackSeriesSet | null
  /** the value of every series at `endDay` (the mine totals) */
  totals: TimeseriesQuantities | null
  semantics: 'CUMULATIVE_AT_DAY_EVENTS_OF_THE_DAY_INCLUDED'
  allocation: 'LINEAR_OVER_TASK_WINDOW'
  schedule: 'STORED_BASELINE'
  disclaimer: string
}

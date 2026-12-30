/**
 * Phase 24 (rules 237 / 238) — experiments, as the backend answers them
 * (`backend/src/minegen/experiments/records.py`, `design.py`). Types only:
 * every number here is a stored backend value; the frontend derives none.
 *
 * Two kinds: a WHAT_IF experiment changes assumptions on fixed geometry (its
 * cases are nine multiplicative factors); a LAYOUT_CANDIDATE experiment
 * designs two candidates of one layout catalogue again from the same
 * geology (its cases are candidates).
 */
import type { SensitivityParameterKey, WhatIfOutcome } from '@/types/analysis'

export type ExperimentKind = 'WHAT_IF' | 'LAYOUT_CANDIDATE'
export type RunStatus = 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'PARTIAL' | 'FAILED' | 'CANCELLED'
export type CaseExecution = 'COMPLETED' | 'ERROR' | 'NOT_RUN' | 'PENDING' | 'DAMAGED'
export type FactorKey = SensitivityParameterKey
export type FactorMap = Record<FactorKey, number>

/** the stages one candidate goes through, in their only order */
export type DesignStage =
  | 'RESTORE'
  | 'ACTIVATE'
  | 'LEVELS'
  | 'NETWORK'
  | 'CAPABILITY'
  | 'PRODUCTION'
  | 'TIMELINE'
  | 'CAPTURE'
  | 'EVALUATE'

// -- requests ---------------------------------------------------------------- //
export interface AxisRequest {
  key: FactorKey
  values: number[]
}
export interface CaseRequest {
  label?: string
  factors: Partial<FactorMap>
}
export interface WhatIfExperimentRequest {
  kind: 'WHAT_IF'
  expectedScenarioRevision: string
  /** the analysis revisions the definition was made looking at: each one
   * given is held against the capture (`null`: "there is none") */
  expectedSources?: {
    networkRevision: string | null
    productionRevision: string | null
    timelineRevision: string | null
    economicsRevision: string | null
  }
  name?: string
  cases?: CaseRequest[]
  axes?: AxisRequest[]
}
export interface DesignExperimentRequest {
  kind: 'LAYOUT_CANDIDATE'
  expectedScenarioRevision: string
  expectedLayoutRevision: string
  name?: string
  candidateIds: string[]
  baselineCandidateId: string
}
export type ExperimentRequest = WhatIfExperimentRequest | DesignExperimentRequest

// -- definitions ------------------------------------------------------------- //
export interface AxisDefinition {
  key: FactorKey
  values: number[]
  unit: 'FACTOR'
}
export interface CaseDefinition {
  caseId: string
  ordinal: number
  label: string | null
  factors: FactorMap
  baseline: boolean
}
export interface WhatIfDefinition {
  definitionVersion: string
  kind: 'WHAT_IF'
  name: string | null
  axes: AxisDefinition[] | null
  cases: CaseDefinition[]
  baselineCaseId: string
}
export interface CatalogueIdentity {
  layoutRevision: string
  sha256: string
  size: number
  candidateCount: number
  feasibleCount: number
  winnerId: string | null
}
export interface CandidateCaseDefinition {
  caseId: string
  ordinal: number
  label: string | null
  candidateId: string
  rank: number | null
  family: string | null
  targetGradient: number | null
  baseline: boolean
}
export interface DesignDefinition {
  definitionVersion: string
  kind: 'LAYOUT_CANDIDATE'
  name: string | null
  procedure: string
  designInputsId: string
  catalogue: CatalogueIdentity
  cases: CandidateCaseDefinition[]
  baselineCaseId: string
}
export type ExperimentDefinition = WhatIfDefinition | DesignDefinition

// -- records shown with an experiment ---------------------------------------- //
export interface RunBudget {
  unit: 'CASHFLOW_BUCKETS'
  perCase: number
  perRun: number
}
export interface Contracts {
  storeFormat: string
  evaluationContract: string
  engineSha: string | null
}
export interface Counts {
  total: number
  available: number
  notAvailable: number
  evaluationFailed: number
  executionErrors: number
  notRun: number
}
export interface RunSummary {
  runId: string
  status: RunStatus
  reasonCode: string | null
  createdAt: string
  startedAt: string | null
  finishedAt: string | null
  parentRunId: string | null
  counts: Counts
}
export interface FileRevision {
  name: string
  present: boolean
  revision: string | null
}
export interface SourceRelation {
  relation: 'SAME' | 'CHANGED' | 'DELETED' | 'UNKNOWN'
  differences: { file: string; recorded: FileRevision; current: FileRevision }[]
  reason: string | null
  observedAt: string
}
export interface InputsState {
  state: 'OK' | 'DAMAGED' | 'UNKNOWN'
  checked: 'PRESENCE_AND_SIZE'
  problems: string[]
}
export interface NewRuns {
  allowed: boolean
  code: string | null
  reasons: string[]
  budget: RunBudget
}
export interface CaptureView {
  /** only a design capture says its kind */
  kind?: 'LAYOUT_CANDIDATE'
  snapshotId: string
  capturedAt: string
  scenarioId: string
  contentId: string
  totalBytes: number
  scenario: {
    name: string | null
    seed: number | null
    schemaVersion: number | null
    miningMethod: string | null
    fillCycleMode: string | null
  }
  currencyCode: string | null
  files: { name: string; kind: string; present: boolean; revision: string | null }[]
  /** a what-if capture: where it came from */
  provenance?: { scenarioRevision: string }
  catalogue?: CatalogueIdentity
}
export interface ExperimentView {
  experimentId: string
  scenarioId: string
  createdAt: string
  definition: ExperimentDefinition
  units: { time: 'd'; currency: string | null; irr: 'FRACTION_PER_YEAR'; factor: 'MULTIPLIER' }
  limits: { maxCases: number; caseCount: number; inputBytes: number; estimatedRunBytes: number }
  contracts: Contracts
  snapshot: CaptureView
  integrity: { state: 'OK' | 'DAMAGED'; problems: string[] }
  source: SourceRelation
  inputs: InputsState
  newRuns: NewRuns
  runs: RunSummary[]
}
export interface ExperimentSummary {
  experimentId: string
  scenarioId: string
  name: string | null
  kind: ExperimentKind
  createdAt: string
  caseCount: number
  snapshotId: string
  contentId: string
  integrity: 'OK' | 'DAMAGED'
  latestRun: RunSummary | null
}
export interface ExperimentPage {
  items: ExperimentSummary[]
  nextCursor: string | null
}

// -- a run -------------------------------------------------------------------- //
export interface BaselineDifference {
  baselineCaseId: string
  basis: 'CASE_MINUS_BASELINE'
  planningNpv: number | null
  undiscountedNetCashflow: number | null
  mineDurationDays: number | null
  firstProductionDay: number | null
  endDay: number | null
  planningIrrAnnualRate: number | null
  reason: string | null
}
export interface CaseError {
  code: string
  stage: string
  needed: number | null
  limit: number | null
  scope: 'CASE' | 'RUN' | null
}
interface CaseViewBase {
  caseId: string
  ordinal: number
  label: string | null
  baseline: boolean
  execution: CaseExecution
  outcome: WhatIfOutcome | null
  error: CaseError | null
  difference: BaselineDifference | null
  workUnits: number | null
  startedAt: string | null
  finishedAt: string | null
  problem: string | null
}
export interface WhatIfCaseView extends CaseViewBase {
  factors: FactorMap
}
export interface StageRecord {
  stage: DesignStage
  status: 'COMPLETED' | 'FAILED'
  seconds: number
}
export interface CandidateProvenance {
  designInputsId: string
  catalogueSha256: string
  procedure: string
  evaluationContentId: string | null
  timelineBuiltInDesign: boolean
  artifacts: { name: string; size: number; sha256: string }[]
  workBytes: number | null
  workRootRemoved: boolean
}
export interface CandidateCaseView extends CaseViewBase {
  candidateId: string
  rank: number | null
  family: string | null
  targetGradient: number | null
  stages: StageRecord[] | null
  provenance: CandidateProvenance | null
}
interface RunViewBase {
  experimentId: string
  runId: string
  scenarioId: string
  snapshotId: string
  contentId: string
  status: RunStatus
  reasonCode: string | null
  reason: string | null
  createdAt: string
  startedAt: string | null
  finishedAt: string | null
  cancelRequested: boolean
  cancelRequestedAt: string | null
  parentRunId: string | null
  counts: Counts
  evaluations: number | null
  budget: RunBudget
  workUnits: number
  baselineCaseId: string
  contracts: Contracts
  warnings: string[]
}
export interface WhatIfRunView extends RunViewBase {
  /** a what-if run says no kind: it answers what it answered before a second kind existed */
  kind?: undefined
  cases: WhatIfCaseView[]
}
export interface DesignRunView extends RunViewBase {
  kind: 'LAYOUT_CANDIDATE'
  cases: CandidateCaseView[]
  current: {
    ordinal: number
    caseId: string
    candidateId: string
    stage: DesignStage | null
  } | null
  design: { designInputsId: string; catalogue: CatalogueIdentity; procedure: string }
}
export type RunView = WhatIfRunView | DesignRunView

// -- what a design experiment could be defined on ----------------------------- //
export interface CandidateOption {
  candidateId: string
  status: string
  rank: number | null
  family: string | null
  targetGradient: number | null
  eligible: boolean
  reasons: string[]
  selectedInSource: boolean
}
export interface DesignCandidatesView {
  scenarioId: string
  scenarioRevision: string
  layoutRevision: string
  supported: boolean
  reasons: string[]
  candidateCount: number
  winnerId: string | null
  selectedCandidateId: string | null
  currencyCode: string | null
  inputBytes: number
  workBytesPerCandidate: number
  budget: RunBudget
  candidates: CandidateOption[]
}

/**
 * Phase 24D — the draft of a NEW experiment: what the person has chosen so
 * far, and the request it would make. Pure. Nothing here decides what an
 * experiment is — the request is sent as written and the server's answer is
 * the definition; the checks say early what the server would say, and what
 * is shown for review is exactly what is sent.
 */
import type { AnalysisSources, Availability } from '@/types/analysis'
import type {
  CaseRequest,
  DesignCandidatesView,
  DesignExperimentRequest,
  ExperimentKind,
  ExperimentRequest,
  FactorKey,
  FactorMap,
  WhatIfExperimentRequest,
} from '@/types/experiments'
import {
  FACTOR_KEYS,
  parseValues,
  previewCases,
  type AxisDraft,
  type DraftCase,
  type Problem,
} from './model'

export type WizardStep = 'MINE' | 'KIND' | 'EDIT' | 'REVIEW'
export const WIZARD_STEPS: readonly WizardStep[] = ['MINE', 'KIND', 'EDIT', 'REVIEW']
export const STEP_LABEL: Record<WizardStep, string> = {
  MINE: 'Check the mine',
  KIND: 'Choose what to compare',
  EDIT: 'Define the cases',
  REVIEW: 'Review and keep the inputs',
}

/** how many axes a what-if may have: one per factor. How many CASES the axes
 * may ask for is the server's limit, and the server says so when it is passed. */
export const MAX_AXES = FACTOR_KEYS.length
/** how many cases an explicit list may hold, the baseline included: the
 * server's default limit of cases (the server's own limit is what decides) */
export const MAX_LISTED = 100

/** a what-if is a grid of axes, or a list of cases written one by one */
export type FactorMode = 'AXES' | 'LIST'

export interface CaseDraft {
  label: string
  factors: { key: FactorKey; text: string }[]
}

export interface Draft {
  step: WizardStep
  kind: ExperimentKind | null
  name: string
  mode: FactorMode
  axes: AxisDraft[]
  /** LIST: the cases beside the baseline — the baseline (every factor 1) is
   * always the first case of a list and is not written here */
  cases: CaseDraft[]
  candidateIds: string[]
  baselineCandidateId: string | null
}

/** the label of the baseline case of an explicit list */
export const BASELINE_LABEL = 'BASE'

const GRID: AxisDraft[] = [
  { key: 'developmentRate', text: '0.8, 1, 1.2' },
  { key: 'miningRate', text: '0.8, 1, 1.2' },
]
const D120: CaseDraft[] = [{ label: 'D120', factors: [{ key: 'developmentRate', text: '1.2' }] }]

export const INITIAL_DRAFT: Draft = {
  step: 'MINE',
  kind: null,
  name: '',
  // the two schedule rates, three values each: a 3 × 3 grid around the baseline
  mode: 'AXES',
  axes: GRID,
  cases: D120,
  candidateIds: [],
  baselineCandidateId: null,
}

/** the three worked examples: each one is a definition a person can change */
export type Preset = 'BASE_D120' | 'GRID_3X3' | 'DEVELOPMENT_COST_120'
export const PRESETS: readonly Preset[] = ['BASE_D120', 'GRID_3X3', 'DEVELOPMENT_COST_120']
export const PRESET_LABEL: Record<Preset, string> = {
  BASE_D120: 'Baseline + development rate ×1.2',
  GRID_3X3: '3 × 3: development rate × mining rate',
  DEVELOPMENT_COST_120: 'Baseline + development cost ×1.2',
}
const PRESET: Record<Preset, Pick<Draft, 'mode' | 'axes' | 'cases'>> = {
  BASE_D120: { mode: 'LIST', axes: GRID, cases: D120 },
  GRID_3X3: { mode: 'AXES', axes: GRID, cases: D120 },
  DEVELOPMENT_COST_120: {
    mode: 'LIST',
    axes: GRID,
    cases: [{ label: 'C120', factors: [{ key: 'developmentCost', text: '1.2' }] }],
  },
}

export type DraftAction =
  | { type: 'STEP'; step: WizardStep }
  | { type: 'KIND'; kind: ExperimentKind }
  | { type: 'NAME'; name: string }
  | { type: 'MODE'; mode: FactorMode }
  | { type: 'PRESET'; preset: Preset }
  | { type: 'AXIS_KEY'; index: number; key: FactorKey }
  | { type: 'AXIS_TEXT'; index: number; text: string }
  | { type: 'AXIS_ADD' }
  | { type: 'AXIS_REMOVE'; index: number }
  | { type: 'CASE_ADD' }
  | { type: 'CASE_REMOVE'; index: number }
  | { type: 'CASE_LABEL'; index: number; label: string }
  | { type: 'CASE_FACTOR_ADD'; index: number }
  | { type: 'CASE_FACTOR_REMOVE'; index: number; factor: number }
  | { type: 'CASE_FACTOR_KEY'; index: number; factor: number; key: FactorKey }
  | { type: 'CASE_FACTOR_TEXT'; index: number; factor: number; text: string }
  | { type: 'CANDIDATE'; candidateId: string; picked: boolean }
  | { type: 'BASELINE'; candidateId: string }
  | { type: 'RESET' }

function withCase(draft: Draft, index: number, change: (c: CaseDraft) => CaseDraft): Draft {
  return { ...draft, cases: draft.cases.map((c, i) => (i === index ? change(c) : c)) }
}

export function draftReducer(draft: Draft, action: DraftAction): Draft {
  switch (action.type) {
    case 'STEP':
      return { ...draft, step: action.step }
    case 'KIND':
      return { ...draft, kind: action.kind }
    case 'NAME':
      return { ...draft, name: action.name }
    case 'MODE':
      return { ...draft, mode: action.mode }
    case 'PRESET':
      return { ...draft, ...PRESET[action.preset] }
    case 'AXIS_KEY':
      return {
        ...draft,
        axes: draft.axes.map((axis, i) =>
          i === action.index ? { ...axis, key: action.key } : axis,
        ),
      }
    case 'AXIS_TEXT':
      return {
        ...draft,
        axes: draft.axes.map((axis, i) =>
          i === action.index ? { ...axis, text: action.text } : axis,
        ),
      }
    case 'AXIS_ADD': {
      if (draft.axes.length >= MAX_AXES) return draft
      const free = FACTOR_KEYS.find((key) => !draft.axes.some((axis) => axis.key === key))
      return free === undefined
        ? draft
        : { ...draft, axes: [...draft.axes, { key: free, text: '0.9, 1, 1.1' }] }
    }
    case 'AXIS_REMOVE':
      return draft.axes.length <= 1
        ? draft
        : { ...draft, axes: draft.axes.filter((_, i) => i !== action.index) }
    case 'CASE_ADD':
      return draft.cases.length + 1 >= MAX_LISTED
        ? draft
        : {
            ...draft,
            cases: [...draft.cases, { label: '', factors: [{ key: 'developmentRate', text: '' }] }],
          }
    case 'CASE_REMOVE':
      return draft.cases.length <= 1
        ? draft
        : { ...draft, cases: draft.cases.filter((_, i) => i !== action.index) }
    case 'CASE_LABEL':
      return withCase(draft, action.index, (c) => ({ ...c, label: action.label }))
    case 'CASE_FACTOR_ADD':
      return withCase(draft, action.index, (c) => {
        const free = FACTOR_KEYS.find((key) => !c.factors.some((f) => f.key === key))
        return free === undefined ? c : { ...c, factors: [...c.factors, { key: free, text: '' }] }
      })
    case 'CASE_FACTOR_REMOVE':
      return withCase(draft, action.index, (c) =>
        c.factors.length <= 1
          ? c
          : { ...c, factors: c.factors.filter((_, i) => i !== action.factor) },
      )
    case 'CASE_FACTOR_KEY':
      return withCase(draft, action.index, (c) => ({
        ...c,
        factors: c.factors.map((f, i) => (i === action.factor ? { ...f, key: action.key } : f)),
      }))
    case 'CASE_FACTOR_TEXT':
      return withCase(draft, action.index, (c) => ({
        ...c,
        factors: c.factors.map((f, i) => (i === action.factor ? { ...f, text: action.text } : f)),
      }))
    case 'CANDIDATE': {
      const without = draft.candidateIds.filter((id) => id !== action.candidateId)
      // exactly two are compared: a third pick replaces the one that is not the baseline
      const kept =
        action.picked && without.length >= 2
          ? without.filter((id) => id === draft.baselineCandidateId).slice(0, 1)
          : without
      const candidateIds = action.picked ? [...kept, action.candidateId] : without
      const baseline =
        draft.baselineCandidateId !== null && candidateIds.includes(draft.baselineCandidateId)
          ? draft.baselineCandidateId
          : (candidateIds[0] ?? null)
      return { ...draft, candidateIds, baselineCandidateId: baseline }
    }
    case 'BASELINE':
      return draft.candidateIds.includes(action.candidateId)
        ? { ...draft, baselineCandidateId: action.candidateId }
        : draft
    case 'RESET':
      return INITIAL_DRAFT
  }
}

export interface Prepared {
  request: ExperimentRequest | null
  problems: Problem[]
  /** a what-if: the cases in the order the server will keep them (review shows these) */
  cases: (DraftCase & { label?: string })[]
}

function nameOf(draft: Draft): { name?: string } {
  const name = draft.name.trim()
  return name === '' ? {} : { name }
}

const NAME_TOO_LONG: Problem = { text: 'The name is longer than 120 characters' }

/** the cases of an explicit list: the baseline first, then each written case */
function listedCases(draft: Draft): { cases: CaseRequest[]; problems: Problem[] } {
  const problems: Problem[] = []
  const cases: CaseRequest[] = [{ label: BASELINE_LABEL, factors: {} }]
  const seen = new Set<string>()
  draft.cases.forEach((written, index) => {
    const where = { n: index + 2 }
    const factors: Partial<FactorMap> = {}
    const keys = written.factors.map((f) => f.key)
    if (new Set(keys).size !== keys.length) {
      problems.push({ text: 'Case {n}: the same factor is given more than once', vars: where })
    }
    let read = true
    for (const factor of written.factors) {
      const parsed = parseValues(factor.text)
      const value = parsed.values[0]
      if (parsed.problems.length > 0 || parsed.values.length !== 1 || value === undefined) {
        read = false
        problems.push({
          text: 'Case {n}: one multiplier is needed, more than 0 and at most 10',
          vars: where,
          factor: factor.key,
        })
      } else if (value !== 1) {
        factors[factor.key] = value
      }
    }
    const label = written.label.trim()
    if (label.length > 120) {
      problems.push({ text: 'Case {n}: the label is longer than 120 characters', vars: where })
    }
    const identity = JSON.stringify(FACTOR_KEYS.map((key) => factors[key] ?? 1))
    // what a case IS can only be judged once every multiplier of it was read
    if (!read) {
      // said above
    } else if (Object.keys(factors).length === 0) {
      problems.push({
        text: 'Case {n} leaves every factor at 1: that is the baseline, which is already case 1',
        vars: where,
      })
    } else if (seen.has(identity)) {
      problems.push({ text: 'Case {n} repeats the factors of an earlier case', vars: where })
    }
    seen.add(identity)
    cases.push(label === '' ? { factors } : { label, factors })
  })
  return { cases, problems }
}

/** the WHAT_IF request of a draft, or what keeps it from being one */
export function whatIfRequest(draft: Draft, sources: AnalysisSources | null): Prepared {
  const problems: Problem[] = []
  let body: Pick<WhatIfExperimentRequest, 'axes'> | Pick<WhatIfExperimentRequest, 'cases'>
  let cases: Prepared['cases']
  if (draft.mode === 'LIST') {
    const listed = listedCases(draft)
    problems.push(...listed.problems)
    body = { cases: listed.cases }
    cases = listed.cases.map((c, index) => ({
      ordinal: index + 1,
      factors: c.factors,
      baseline: index === 0,
      ...(c.label === undefined ? {} : { label: c.label }),
    }))
  } else {
    const axes = draft.axes.map((axis) => {
      const parsed = parseValues(axis.text)
      problems.push(...parsed.problems.map((problem) => ({ ...problem, factor: axis.key })))
      return { key: axis.key, values: parsed.values }
    })
    const preview = previewCases(axes)
    problems.push(...preview.problems)
    body = { axes }
    cases = preview.cases
  }
  if (draft.name.trim().length > 120) problems.push(NAME_TOO_LONG)
  if (sources === null) problems.push({ text: 'The mine is being read.' })
  if (problems.length > 0 || sources === null) return { request: null, problems, cases }
  const request: WhatIfExperimentRequest = {
    kind: 'WHAT_IF',
    expectedScenarioRevision: sources.scenarioRevision,
    // what was looked at is what must be captured: another revision is a refusal
    expectedSources: {
      networkRevision: sources.networkRevision,
      productionRevision: sources.productionRevision,
      timelineRevision: sources.timelineRevision,
      economicsRevision: sources.economicsRevision,
    },
    ...nameOf(draft),
    ...body,
  }
  return { request, problems, cases }
}

/** the LAYOUT_CANDIDATE request of a draft, or what keeps it from being one */
export function designRequest(draft: Draft, view: DesignCandidatesView | null): Prepared {
  const problems: Problem[] = []
  if (view === null) problems.push({ text: 'The layout candidates are being read.' })
  else if (!view.supported) problems.push(...view.reasons.map((text) => ({ text })))
  if (draft.candidateIds.length !== 2) {
    problems.push({ text: 'Pick exactly two candidates to compare.' })
  }
  if (
    draft.baselineCandidateId === null ||
    !draft.candidateIds.includes(draft.baselineCandidateId)
  ) {
    problems.push({ text: 'Choose which of the two candidates is the baseline.' })
  }
  for (const id of draft.candidateIds) {
    const option = view?.candidates.find((c) => c.candidateId === id)
    if (view !== null && (option === undefined || !option.eligible)) {
      problems.push({ text: '{candidate} cannot be compared', vars: { candidate: id } })
    }
  }
  if (draft.name.trim().length > 120) problems.push(NAME_TOO_LONG)
  if (problems.length > 0 || view === null || draft.baselineCandidateId === null) {
    return { request: null, problems, cases: [] }
  }
  const request: DesignExperimentRequest = {
    kind: 'LAYOUT_CANDIDATE',
    expectedScenarioRevision: view.scenarioRevision,
    expectedLayoutRevision: view.layoutRevision,
    ...nameOf(draft),
    candidateIds: [...draft.candidateIds],
    baselineCandidateId: draft.baselineCandidateId,
  }
  return { request, problems, cases: [] }
}

export function prepared(
  draft: Draft,
  sources: AnalysisSources | null,
  view: DesignCandidatesView | null,
): Prepared {
  if (draft.kind === 'WHAT_IF') return whatIfRequest(draft, sources)
  if (draft.kind === 'LAYOUT_CANDIDATE') return designRequest(draft, view)
  return { request: null, problems: [{ text: 'Choose what to compare.' }], cases: [] }
}

/** what is known of the open mine when a definition is started on it */
export interface MineCheck {
  state: 'NONE' | 'DEMO' | 'PENDING' | 'READY' | 'FAILED'
  id: string | null
  name: string | null
  /** the mining method of the open mine (its scenario's), as the backend names it */
  method: string | null
  sources: AnalysisSources | null
  economics: Availability | null
  currency: string | null
  problem: string | null
}

export interface CandidateCheck {
  state: 'IDLE' | 'PENDING' | 'READY' | 'FAILED'
  view: DesignCandidatesView | null
  problem: string | null
}

/** what keeps the flow from moving on from a step (empty: it may) */
export function stepProblems(p: {
  draft: Draft
  mine: MineCheck
  candidates: CandidateCheck
}): Problem[] {
  const { draft, mine, candidates } = p
  if (mine.state === 'NONE') return [{ text: 'Open a mine to define an experiment on it.' }]
  if (mine.state === 'DEMO') {
    return [{ text: 'A demo mine is read-only: no experiment is defined on it.' }]
  }
  if (mine.state === 'PENDING') return [{ text: 'The mine is being read.' }]
  if (mine.state === 'FAILED') return [{ text: mine.problem ?? 'The mine could not be read.' }]
  if (draft.step === 'MINE') return []
  if (draft.kind === null) return [{ text: 'Choose what to compare.' }]
  if (draft.kind === 'LAYOUT_CANDIDATE') {
    if (candidates.state === 'PENDING' || candidates.state === 'IDLE') {
      return [{ text: 'The layout candidates are being read.' }]
    }
    if (candidates.state === 'FAILED' || candidates.view === null) {
      return [{ text: candidates.problem ?? 'The layout candidates could not be read.' }]
    }
    if (!candidates.view.supported) return candidates.view.reasons.map((text) => ({ text }))
  }
  if (draft.step === 'KIND') return []
  return prepared(draft, mine.sources, candidates.view).problems
}

/** One key per request AS WRITTEN: sending the same request again (an answer
 * was lost) uses the same key; a request that differs in anything is a new
 * request with a new key. */
export class RequestKeys {
  private held: { signature: string; key: string } | null = null

  constructor(private readonly make: () => string) {}

  /** the key of this request body: the held one when the body is the same */
  keyFor(body: unknown): string {
    const signature = JSON.stringify(body)
    if (this.held === null || this.held.signature !== signature) {
      this.held = { signature, key: this.make() }
    }
    return this.held.key
  }

  /** the request was answered: the next one is a new request */
  settle(): void {
    this.held = null
  }
}

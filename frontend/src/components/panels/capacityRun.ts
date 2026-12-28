/**
 * E2 (rule 234) — the input draft and the run state of the production
 * capacity comparison. Pure: no request, no store, no engineering.
 *
 * The inputs start EMPTY (nothing is pre-filled and nothing is run); the one
 * way to fill them without typing is the explicit example. A comparison is
 * shown only for the mine, the method and the economics it was computed for
 * and only while the inputs still say what it was computed with.
 */
import {
  CAPACITY_GROUPS,
  type AnalysisSources,
  type CapacityGroup,
  type CapacityLimits,
  type CapacityPayload,
} from '@/types/analysis'

/** what the four inputs hold while they are edited — text, never a number */
export type CapacityDraft = Record<CapacityGroup, string>

export const EMPTY_CAPACITY_DRAFT: CapacityDraft = {
  preparation: '',
  stoping: '',
  mucking: '',
  backfill: '',
}

/** an EXAMPLE the user may load explicitly — never a default of the product */
export const CAPACITY_EXAMPLE: CapacityLimits = {
  preparation: 2,
  stoping: 2,
  mucking: 2,
  backfill: 1,
}

export const draftOf = (limits: CapacityLimits): CapacityDraft => ({
  preparation: String(limits.preparation),
  stoping: String(limits.stoping),
  mucking: String(limits.mucking),
  backfill: String(limits.backfill),
})

export type LimitProblem = 'EMPTY' | 'NOT_A_WHOLE_NUMBER' | 'OUT_OF_RANGE'

/**
 * Why one input is not a limit the server accepts (the server refuses the
 * same things with a 422): a whole number, no sign, no fraction, no exponent,
 * within the range the server declares.
 */
export function limitProblem(text: string, min: number, max: number): LimitProblem | null {
  const trimmed = text.trim()
  if (trimmed === '') return 'EMPTY'
  if (!/^\d+$/.test(trimmed)) return 'NOT_A_WHOLE_NUMBER'
  // a digit string too long to be exact is out of range, never rounded into it
  if (trimmed.replace(/^0+/, '').length > String(max).length) return 'OUT_OF_RANGE'
  const value = Number(trimmed)
  return value < min || value > max ? 'OUT_OF_RANGE' : null
}

export interface ParsedDraft {
  /** `null` while any input is not a limit */
  limits: CapacityLimits | null
  problems: Record<CapacityGroup, LimitProblem | null>
}

export function parseDraft(draft: CapacityDraft, min: number, max: number): ParsedDraft {
  const problems = {} as Record<CapacityGroup, LimitProblem | null>
  const limits = {} as CapacityLimits
  let valid = true
  for (const group of CAPACITY_GROUPS) {
    const problem = limitProblem(draft[group], min, max)
    problems[group] = problem
    if (problem === null) limits[group] = Number(draft[group].trim())
    else valid = false
  }
  return { limits: valid ? limits : null, problems }
}

export const sameLimits = (a: CapacityLimits, b: CapacityLimits): boolean =>
  CAPACITY_GROUPS.every((group) => a[group] === b[group])

export const sameSources = (a: AnalysisSources, b: AnalysisSources): boolean =>
  a.scenarioRevision === b.scenarioRevision &&
  a.networkRevision === b.networkRevision &&
  a.productionRevision === b.productionRevision &&
  a.timelineRevision === b.timelineRevision &&
  a.economicsRevision === b.economicsRevision

// --------------------------------------------------------------------------- //
// the run state
// --------------------------------------------------------------------------- //

/** `mine`: the scenario, its epoch and its scene; `economics`: the revision of
 * the assumptions. Together they name what a comparison was computed for. */
export interface CapacityIdentity {
  mine: string
  economics: string | null
}

export const sameIdentity = (a: CapacityIdentity, b: CapacityIdentity): boolean =>
  a.mine === b.mine && a.economics === b.economics

export interface CapacityRunState {
  identity: CapacityIdentity
  draft: CapacityDraft
  /** the number of the newest request; an answer to an older one is dropped */
  sequence: number
  pending: { sequence: number; limits: CapacityLimits } | null
  result: { limits: CapacityLimits; payload: CapacityPayload } | null
  error: string | null
}

export type CapacityRunEvent =
  | { type: 'IDENTITY'; identity: CapacityIdentity }
  | { type: 'EDIT'; group: CapacityGroup; text: string }
  | { type: 'LOAD_EXAMPLE' }
  | { type: 'START'; limits: CapacityLimits }
  | {
      type: 'RESOLVED'
      sequence: number
      identity: CapacityIdentity
      payload: CapacityPayload
      /** the sources of the baseline on screen when the answer arrived */
      baselineSources: AnalysisSources | null
    }
  | { type: 'REJECTED'; sequence: number; identity: CapacityIdentity; message: string }
  | { type: 'RESET' }

export const SOURCES_MOVED =
  'The mine changed while the comparison ran. The baseline was read again; run the comparison again.'

export function initialCapacityRun(identity: CapacityIdentity): CapacityRunState {
  return {
    identity,
    draft: EMPTY_CAPACITY_DRAFT,
    sequence: 0,
    pending: null,
    result: null,
    error: null,
  }
}

export function capacityRunReducer(
  state: CapacityRunState,
  event: CapacityRunEvent,
): CapacityRunState {
  switch (event.type) {
    case 'IDENTITY': {
      if (sameIdentity(state.identity, event.identity)) return state
      // another mine, method, schedule or set of assumptions: the comparison
      // (and a request still in flight) belongs to what is no longer shown.
      // The inputs are kept only while the MINE is the same.
      return {
        identity: event.identity,
        draft: state.identity.mine === event.identity.mine ? state.draft : EMPTY_CAPACITY_DRAFT,
        sequence: state.sequence + 1,
        pending: null,
        result: null,
        error: null,
      }
    }
    case 'EDIT':
      return { ...state, draft: { ...state.draft, [event.group]: event.text } }
    case 'LOAD_EXAMPLE':
      return { ...state, draft: draftOf(CAPACITY_EXAMPLE) }
    case 'START': {
      if (state.pending !== null) return state // one request at a time
      const sequence = state.sequence + 1
      return { ...state, sequence, pending: { sequence, limits: event.limits }, error: null }
    }
    case 'RESOLVED': {
      if (!answersPending(state, event.sequence, event.identity)) return state
      const limits = state.pending?.limits ?? event.payload.limits
      if (
        event.baselineSources !== null &&
        !sameSources(event.baselineSources, event.payload.sources)
      ) {
        // computed from other files than the baseline on screen describes
        return { ...state, pending: null, result: null, error: SOURCES_MOVED }
      }
      return { ...state, pending: null, result: { limits, payload: event.payload }, error: null }
    }
    case 'REJECTED': {
      if (!answersPending(state, event.sequence, event.identity)) return state
      // a failed run never leaves the previous figures standing as its answer
      return { ...state, pending: null, result: null, error: event.message }
    }
    case 'RESET':
      // the current comparison only: inputs, answer and a request in flight
      return { ...initialCapacityRun(state.identity), sequence: state.sequence + 1 }
  }
}

function answersPending(
  state: CapacityRunState,
  sequence: number,
  identity: CapacityIdentity,
): boolean {
  return (
    state.pending !== null &&
    state.pending.sequence === sequence &&
    sameIdentity(state.identity, identity)
  )
}

/**
 * `CURRENT`: the answer on screen is for the inputs on screen. `STALE`: the
 * inputs were edited since — the answer is shown as what it was computed
 * with, never as the answer to the edited inputs.
 */
export function resultFreshness(
  state: CapacityRunState,
  parsed: ParsedDraft,
): 'NONE' | 'CURRENT' | 'STALE' {
  if (state.result === null) return 'NONE'
  return parsed.limits !== null && sameLimits(parsed.limits, state.result.limits)
    ? 'CURRENT'
    : 'STALE'
}

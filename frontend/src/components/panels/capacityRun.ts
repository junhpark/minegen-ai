/**
 * E2 (rule 234) — the input draft and the run state of the production
 * capacity comparison. Pure: no request, no store, no engineering.
 *
 * The inputs start EMPTY (nothing is pre-filled and nothing is run); the one
 * way to fill them without typing is the explicit example. A comparison is
 * shown only for the mine, the method and the economics it was computed for
 * and only while the inputs still say what it was computed with.
 *
 * PR #67 review B1: a comparison also belongs to the FILES it was computed
 * from. The scenario id, the scene and the economics on screen can stay the
 * same while the server's baseline is regenerated (another window), so the
 * sources of the baseline the panel last read are part of the run state: a
 * request records them when it starts, and an answer or a request in flight
 * that was made from other files is discarded the moment another baseline is
 * on screen — never kept as a stale answer, never adopted late.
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
  /** the sources of the baseline on screen — the panel's last read of what a
   * limit would be applied to; `null` until this identity's baseline is read */
  baseline: AnalysisSources | null
  draft: CapacityDraft
  /** the number of the newest request; an answer to an older one is dropped */
  sequence: number
  /** `sources`: the baseline on screen when the request was started */
  pending: { sequence: number; limits: CapacityLimits; sources: AnalysisSources } | null
  result: { limits: CapacityLimits; payload: CapacityPayload } | null
  error: string | null
}

export type CapacityRunEvent =
  | { type: 'IDENTITY'; identity: CapacityIdentity }
  /** the baseline that is on screen now (every read of it, from any mount) */
  | { type: 'BASELINE'; sources: AnalysisSources }
  | { type: 'EDIT'; group: CapacityGroup; text: string }
  | { type: 'LOAD_EXAMPLE' }
  | { type: 'START'; limits: CapacityLimits }
  | { type: 'RESOLVED'; sequence: number; identity: CapacityIdentity; payload: CapacityPayload }
  | { type: 'REJECTED'; sequence: number; identity: CapacityIdentity; message: string }
  | { type: 'RESET' }

export const SOURCES_MOVED =
  'The mine changed while the comparison ran. The baseline was read again; run the comparison again.'

/** shown once a comparison (or a request in flight) was discarded because the
 * baseline that was read again is made of other files */
export const BASELINE_MOVED =
  'The baseline schedule was read again and is no longer the one the comparison was computed from. The comparison was discarded; compare again for the baseline shown above.'

export function initialCapacityRun(identity: CapacityIdentity): CapacityRunState {
  return {
    identity,
    baseline: null,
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
        baseline: null,
        draft: state.identity.mine === event.identity.mine ? state.draft : EMPTY_CAPACITY_DRAFT,
        sequence: state.sequence + 1,
        pending: null,
        result: null,
        error: null,
      }
    }
    case 'BASELINE': {
      if (state.baseline !== null && sameSources(state.baseline, event.sources)) return state
      // The baseline on screen is made of other files than the one before it
      // (the mine was regenerated or its assumptions were replaced elsewhere,
      // under the SAME identity). An answer computed from the earlier files,
      // and a request that was started under them, are not a comparison with
      // this baseline: they are discarded, and a new comparison is the user's
      // explicit run. The inputs are kept.
      const result =
        state.result !== null && sameSources(state.result.payload.sources, event.sources)
          ? state.result
          : null
      const pending =
        state.pending !== null && sameSources(state.pending.sources, event.sources)
          ? state.pending
          : null
      const discarded = result !== state.result || pending !== state.pending
      return {
        ...state,
        baseline: event.sources,
        // a request that was dropped can never be answered: its number is gone
        sequence: pending === state.pending ? state.sequence : state.sequence + 1,
        pending,
        result,
        error: discarded ? BASELINE_MOVED : state.error,
      }
    }
    case 'EDIT':
      return { ...state, draft: { ...state.draft, [event.group]: event.text } }
    case 'LOAD_EXAMPLE':
      return { ...state, draft: draftOf(CAPACITY_EXAMPLE) }
    case 'START': {
      if (state.pending !== null) return state // one request at a time
      if (state.baseline === null) return state // nothing on screen to compare with
      const sequence = state.sequence + 1
      return {
        ...state,
        sequence,
        pending: { sequence, limits: event.limits, sources: state.baseline },
        error: null,
      }
    }
    case 'RESOLVED': {
      const pending = awaited(state, event.sequence, event.identity)
      if (pending === null) return state
      if (!sameSources(pending.sources, event.payload.sources)) {
        // computed from other files than the baseline the request was started
        // under: the server's files moved between the read and the comparison
        return { ...state, pending: null, result: null, error: SOURCES_MOVED }
      }
      return {
        ...state,
        pending: null,
        result: { limits: pending.limits, payload: event.payload },
        error: null,
      }
    }
    case 'REJECTED': {
      if (awaited(state, event.sequence, event.identity) === null) return state
      // a failed run never leaves the previous figures standing as its answer
      return { ...state, pending: null, result: null, error: event.message }
    }
    case 'RESET':
      // the current comparison only: inputs, answer and a request in flight —
      // the baseline on screen is still the one on screen
      return {
        ...initialCapacityRun(state.identity),
        baseline: state.baseline,
        sequence: state.sequence + 1,
      }
  }
}

/** the request this answer belongs to, if it is still the one waited for */
function awaited(
  state: CapacityRunState,
  sequence: number,
  identity: CapacityIdentity,
): CapacityRunState['pending'] {
  return state.pending !== null &&
    state.pending.sequence === sequence &&
    sameIdentity(state.identity, identity)
    ? state.pending
    : null
}

/**
 * The run state of what is on screen NOW — the identity and, once it is read,
 * the baseline. Applied in the render itself (the store catches up in an
 * effect), so a comparison made from other files is gone in the very render
 * that draws the new baseline: it is never on screen under it, not for one
 * frame.
 */
export function capacityRunOnScreen(
  state: CapacityRunState,
  identity: CapacityIdentity,
  baseline: AnalysisSources | null,
): CapacityRunState {
  const at = capacityRunReducer(state, { type: 'IDENTITY', identity })
  return baseline === null ? at : capacityRunReducer(at, { type: 'BASELINE', sources: baseline })
}

/**
 * The answer that may be drawn under a baseline: one computed from exactly
 * the files that baseline describes. Any other answer is not a stale answer
 * to this baseline — it answers another question and is not drawn at all.
 */
export function resultUnder(
  state: CapacityRunState,
  baseline: AnalysisSources | null,
): CapacityRunState['result'] {
  if (state.result === null || baseline === null) return null
  return sameSources(state.result.payload.sources, baseline) ? state.result : null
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

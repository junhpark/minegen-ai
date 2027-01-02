/**
 * Acceptance B2 — the input draft and the run state of the fill-cycle
 * comparison. Pure: no request, no store, no engineering.
 *
 * The alternative is what the USER states. PANEL_LIFT_V2 has two numbers and
 * neither has a default anywhere (rule 124): both inputs start empty, nothing
 * is pre-filled and nothing is run until the user asks.
 *
 * A comparison belongs to the FILES it was computed from. `baseline` is the
 * identity of the stored schedule on screen (the schedule-facts read: ONE
 * value over the scenario, network, production, timeline and economics
 * revisions). A request records it when it starts; an answer or a request in
 * flight made from other files is discarded the moment another baseline is on
 * screen, an answer that arrives for another request or another mine is
 * dropped, and an alternative can be handed to the method card only while it
 * is the answer to the inputs and the baseline on screen.
 */
import type { CutFillParameters, FillCycleMode } from '@/types/api'
import type { FillCycleChoice, FillCycleComparisonPayload } from '@/types/analysis'

/** what the inputs hold while they are edited — text, never a number */
export interface FillCycleCompareDraft {
  mode: FillCycleMode
  preparationDaysPerCycle: string
  maxCycleStrikeM: string
}

export type NumberProblem = 'EMPTY' | 'NOT_A_NUMBER' | 'NOT_POSITIVE'

export const NUMBER_PROBLEM_TEXT: Record<NumberProblem, string> = {
  EMPTY: 'Enter a value.',
  NOT_A_NUMBER: 'Enter a plain number (digits, one decimal point).',
  NOT_POSITIVE: 'Enter a value greater than 0.',
}

/**
 * Why a text is not a number the server accepts (it refuses the same with a
 * 422): plain decimal digits — no sign, no exponent, no separator — finite
 * and greater than zero.
 */
export function numberProblem(text: string): NumberProblem | null {
  const trimmed = text.trim()
  if (trimmed === '') return 'EMPTY'
  if (!/^(\d+\.?\d*|\.\d+)$/.test(trimmed)) return 'NOT_A_NUMBER'
  const value = Number(trimmed)
  if (!Number.isFinite(value)) return 'NOT_A_NUMBER'
  return value > 0 ? null : 'NOT_POSITIVE'
}

/** the fill cycle a mine is stored with; absence of `fillCycle` IS PER_CUT_V1 */
export function storedChoiceOf(mp: CutFillParameters): FillCycleChoice {
  return mp.fillCycle
    ? {
        mode: 'PANEL_LIFT_V2',
        preparationDaysPerCycle: mp.fillCycle.preparationDaysPerCycle,
        maxCycleStrikeM: mp.fillCycle.maxCycleStrikeM,
      }
    : { mode: 'PER_CUT_V1', preparationDaysPerCycle: null, maxCycleStrikeM: null }
}

export const sameChoice = (a: FillCycleChoice, b: FillCycleChoice): boolean =>
  a.mode === b.mode &&
  a.preparationDaysPerCycle === b.preparationDaysPerCycle &&
  a.maxCycleStrikeM === b.maxCycleStrikeM

/** the draft a mine starts with: the OTHER mode, no number typed */
export function initialDraft(stored: FillCycleChoice | null): FillCycleCompareDraft {
  return {
    mode: stored?.mode === 'PANEL_LIFT_V2' ? 'PER_CUT_V1' : 'PANEL_LIFT_V2',
    preparationDaysPerCycle: '',
    maxCycleStrikeM: '',
  }
}

export interface ParsedCompareDraft {
  /** `null` while an input is not a number, or the draft IS the stored cycle */
  choice: FillCycleChoice | null
  problems: {
    preparationDaysPerCycle: NumberProblem | null
    maxCycleStrikeM: NumberProblem | null
  }
  /** the draft states exactly the fill cycle the mine is stored with */
  sameAsStored: boolean
}

export function parseCompareDraft(
  draft: FillCycleCompareDraft,
  stored: FillCycleChoice | null,
): ParsedCompareDraft {
  if (draft.mode === 'PER_CUT_V1') {
    const choice: FillCycleChoice = {
      mode: 'PER_CUT_V1',
      preparationDaysPerCycle: null,
      maxCycleStrikeM: null,
    }
    const same = stored !== null && sameChoice(choice, stored)
    return {
      choice: same ? null : choice,
      problems: { preparationDaysPerCycle: null, maxCycleStrikeM: null },
      sameAsStored: same,
    }
  }
  const problems = {
    preparationDaysPerCycle: numberProblem(draft.preparationDaysPerCycle),
    maxCycleStrikeM: numberProblem(draft.maxCycleStrikeM),
  }
  if (problems.preparationDaysPerCycle !== null || problems.maxCycleStrikeM !== null) {
    return { choice: null, problems, sameAsStored: false }
  }
  const choice: FillCycleChoice = {
    mode: 'PANEL_LIFT_V2',
    preparationDaysPerCycle: Number(draft.preparationDaysPerCycle.trim()),
    maxCycleStrikeM: Number(draft.maxCycleStrikeM.trim()),
  }
  const same = stored !== null && sameChoice(choice, stored)
  return { choice: same ? null : choice, problems, sameAsStored: same }
}

// --------------------------------------------------------------------------- //
// the run state
// --------------------------------------------------------------------------- //

export interface FillCycleCompareState {
  /** `scenarioId:epoch` — the scenario REVISION the comparison is made on */
  mine: string
  /** the identity of the stored schedule on screen; `null` until it is read */
  baseline: string | null
  draft: FillCycleCompareDraft
  /** the number of the newest request; an answer to an older one is dropped */
  sequence: number
  pending: { sequence: number; choice: FillCycleChoice; baseline: string } | null
  result: { choice: FillCycleChoice; payload: FillCycleComparisonPayload } | null
  error: string | null
}

export type FillCycleCompareEvent =
  | { type: 'MINE'; mine: string; stored: FillCycleChoice | null }
  | { type: 'BASELINE'; identity: string }
  | { type: 'MODE'; mode: FillCycleMode }
  | { type: 'NUMBER'; key: 'preparationDaysPerCycle' | 'maxCycleStrikeM'; text: string }
  | { type: 'START'; choice: FillCycleChoice }
  | { type: 'RESOLVED'; sequence: number; mine: string; payload: FillCycleComparisonPayload }
  | { type: 'REJECTED'; sequence: number; mine: string; message: string }
  /** give up ONE request — the one with this number, made on this mine */
  | { type: 'CANCEL'; sequence: number; mine: string }

export const SOURCES_MOVED =
  'The mine changed while the fill cycles were compared. The stored schedule was read again; compare again.'

export const BASELINE_MOVED =
  'The stored schedule was read again and is no longer the one the comparison was computed from. The comparison was discarded; compare again for the schedule shown above.'

export function initialCompare(
  mine: string,
  stored: FillCycleChoice | null,
): FillCycleCompareState {
  return {
    mine,
    baseline: null,
    draft: initialDraft(stored),
    sequence: 0,
    pending: null,
    result: null,
    error: null,
  }
}

export function fillCycleCompareReducer(
  state: FillCycleCompareState,
  event: FillCycleCompareEvent,
): FillCycleCompareState {
  switch (event.type) {
    case 'MINE': {
      if (state.mine === event.mine) return state
      // another scenario or another revision of this one: nothing of the
      // previous mine is kept — inputs, answer, request in flight
      return { ...initialCompare(event.mine, event.stored), sequence: state.sequence + 1 }
    }
    case 'BASELINE': {
      if (state.baseline === event.identity) return state
      const result =
        state.result !== null && state.result.payload.identity === event.identity
          ? state.result
          : null
      const pending =
        state.pending !== null && state.pending.baseline === event.identity ? state.pending : null
      const discarded = result !== state.result || pending !== state.pending
      return {
        ...state,
        baseline: event.identity,
        // a request that was dropped can never be answered: its number is gone
        sequence: pending === state.pending ? state.sequence : state.sequence + 1,
        pending,
        result,
        error: discarded ? BASELINE_MOVED : state.error,
      }
    }
    case 'MODE':
      return { ...state, draft: { ...state.draft, mode: event.mode } }
    case 'NUMBER':
      return { ...state, draft: { ...state.draft, [event.key]: event.text } }
    case 'START': {
      if (state.pending !== null) return state // one request at a time
      if (state.baseline === null) return state // nothing on screen to compare with
      const sequence = state.sequence + 1
      return {
        ...state,
        sequence,
        pending: { sequence, choice: event.choice, baseline: state.baseline },
        error: null,
      }
    }
    case 'RESOLVED': {
      const pending = awaited(state, event.sequence, event.mine)
      if (pending === null) return state
      if (event.payload.identity !== pending.baseline) {
        // computed from other files than the schedule the request was started under
        return { ...state, pending: null, result: null, error: SOURCES_MOVED }
      }
      return {
        ...state,
        pending: null,
        result: { choice: pending.choice, payload: event.payload },
        error: null,
      }
    }
    case 'REJECTED': {
      if (awaited(state, event.sequence, event.mine) === null) return state
      // a failed run never leaves the previous figures standing as its answer
      return { ...state, pending: null, result: null, error: event.message }
    }
    case 'CANCEL': {
      // PR #73 review R2 — ONE way a request is given up: the Cancel button,
      // leaving the tab or the mine while it is on its way, and the request's
      // own promise noticing it was aborted all send this, with the number of
      // the request they mean. Only THAT request is cleared: a clean-up that
      // arrives after another request was started clears nothing.
      if (awaited(state, event.sequence, event.mine) === null) return state
      // the answer, should it still arrive, belongs to no request any more;
      // the inputs and an earlier answer stay what they were
      return { ...state, pending: null, sequence: state.sequence + 1, error: null }
    }
  }
}

function awaited(
  state: FillCycleCompareState,
  sequence: number,
  mine: string,
): FillCycleCompareState['pending'] {
  return state.pending !== null && state.pending.sequence === sequence && state.mine === mine
    ? state.pending
    : null
}

/**
 * The run state of what is on screen NOW, applied in the render itself (the
 * store catches up in an effect): a comparison made from other files is gone
 * in the very render that draws the new schedule.
 */
export function compareOnScreen(
  state: FillCycleCompareState,
  mine: string,
  stored: FillCycleChoice | null,
  baseline: string | null,
): FillCycleCompareState {
  const at = fillCycleCompareReducer(state, { type: 'MINE', mine, stored })
  return baseline === null
    ? at
    : fillCycleCompareReducer(at, { type: 'BASELINE', identity: baseline })
}

/** the answer that may be drawn under the schedule on screen */
export function resultUnder(
  state: FillCycleCompareState,
  baseline: string | null,
): FillCycleCompareState['result'] {
  if (state.result === null || baseline === null) return null
  return state.result.payload.identity === baseline ? state.result : null
}

/**
 * `CURRENT`: the answer on screen is for the inputs on screen. `STALE`: the
 * inputs were edited since — it is shown as what it was computed with.
 */
export function resultFreshness(
  state: FillCycleCompareState,
  parsed: ParsedCompareDraft,
): 'NONE' | 'CURRENT' | 'STALE' {
  if (state.result === null) return 'NONE'
  return parsed.choice !== null && sameChoice(parsed.choice, state.result.choice)
    ? 'CURRENT'
    : 'STALE'
}

export type HandoffBlock =
  | 'NO_RESULT'
  | 'RUNNING'
  | 'INPUTS_EDITED'
  | 'ALTERNATIVE_FAILED'
  | 'NOT_THE_SAME_MINE'
  | 'NOT_AVAILABLE'
  | 'DEMO'

export const HANDOFF_BLOCK_TEXT: Record<HandoffBlock, string> = {
  NO_RESULT:
    'Compare first: an alternative is handed to the method card only after it was compared.',
  RUNNING: 'A comparison is running.',
  INPUTS_EDITED:
    'The inputs were edited after this comparison: compare again before handing the alternative over.',
  ALTERNATIVE_FAILED: 'The alternative could not be generated, so there is nothing to apply.',
  NOT_THE_SAME_MINE: 'The two sides are not the same mine, so the alternative is not offered.',
  NOT_AVAILABLE: 'The comparison is not available for the stored schedule.',
  DEMO: 'A demo mine is read-only: compare freely, but its fill cycle cannot be changed.',
}

/**
 * Why the compared alternative may NOT be handed to the method card, or
 * `null` when it may: only the answer to the inputs AND the schedule on
 * screen, with an alternative that was generated on the same mine.
 */
export function handoffBlock(
  state: FillCycleCompareState,
  parsed: ParsedCompareDraft,
  baseline: string | null,
  demo: boolean,
): HandoffBlock | null {
  if (state.pending !== null) return 'RUNNING'
  const result = resultUnder(state, baseline)
  if (result === null) return 'NO_RESULT'
  if (resultFreshness(state, parsed) !== 'CURRENT') return 'INPUTS_EDITED'
  const { payload } = result
  if (payload.availability !== 'AVAILABLE' || payload.alternative === null) {
    return payload.sameMine !== null && !payload.sameMine.equivalent
      ? 'NOT_THE_SAME_MINE'
      : 'NOT_AVAILABLE'
  }
  if (payload.alternative.status !== 'SUCCESS') return 'ALTERNATIVE_FAILED'
  if (payload.sameMine === null || !payload.sameMine.equivalent) return 'NOT_THE_SAME_MINE'
  return demo ? 'DEMO' : null
}

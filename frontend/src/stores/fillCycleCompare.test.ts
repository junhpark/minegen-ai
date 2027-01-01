/**
 * Acceptance B2 — the input draft and the run state of the fill-cycle
 * comparison: nothing is assumed for the two PANEL_LIFT_V2 numbers, one
 * request at a time, and an answer is shown and handed on only for the inputs,
 * the mine and the stored schedule it was computed for.
 */
import { describe, expect, it } from 'vitest'
import { CUT_FILL_DEFAULTS } from '@/components/panels/miningMethod.fixture'
import {
  BASELINE_MOVED,
  SOURCES_MOVED,
  compareOnScreen,
  fillCycleCompareReducer as reduce,
  handoffBlock,
  initialCompare,
  initialDraft,
  numberProblem,
  parseCompareDraft,
  resultFreshness,
  resultUnder,
  storedChoiceOf,
  type FillCycleCompareState,
} from './fillCycleCompare'
import { V1_CHOICE, V2_CHOICE, comparison, sideOf } from '@/components/panels/scheduleFacts.fixture'

const MINE = 'mine-a:3'
const IDENTITY = 'identity-1'

/** a state with the schedule read and both numbers typed */
function ready(): FillCycleCompareState {
  let s = initialCompare(MINE, V1_CHOICE)
  s = reduce(s, { type: 'BASELINE', identity: IDENTITY })
  s = reduce(s, { type: 'NUMBER', key: 'preparationDaysPerCycle', text: '5' })
  return reduce(s, { type: 'NUMBER', key: 'maxCycleStrikeM', text: '60' })
}

/** …and a comparison on screen for them */
function compared(): FillCycleCompareState {
  const s = reduce(ready(), { type: 'START', choice: V2_CHOICE })
  return reduce(s, { type: 'RESOLVED', sequence: s.sequence, mine: MINE, payload: comparison() })
}

describe('the inputs', () => {
  it('reads the stored fill cycle from the scenario: no fillCycle IS the per-cut cycle', () => {
    expect(storedChoiceOf(CUT_FILL_DEFAULTS)).toEqual(V1_CHOICE)
    expect(
      storedChoiceOf({
        ...CUT_FILL_DEFAULTS,
        fillCycle: { mode: 'PANEL_LIFT_V2', preparationDaysPerCycle: 5, maxCycleStrikeM: 60 },
      }),
    ).toEqual(V2_CHOICE)
  })

  it('starts at the OTHER mode with nothing typed — no number is assumed', () => {
    expect(initialDraft(V1_CHOICE)).toEqual({
      mode: 'PANEL_LIFT_V2',
      preparationDaysPerCycle: '',
      maxCycleStrikeM: '',
    })
    expect(initialDraft(V2_CHOICE).mode).toBe('PER_CUT_V1')
    const parsed = parseCompareDraft(initialDraft(V1_CHOICE), V1_CHOICE)
    expect(parsed.choice).toBeNull()
    expect(parsed.problems).toEqual({ preparationDaysPerCycle: 'EMPTY', maxCycleStrikeM: 'EMPTY' })
  })

  it('accepts plain positive decimals and nothing else', () => {
    for (const ok of ['5', '5.', '.5', '0.25', ' 60 ', '12.50'])
      expect(numberProblem(ok)).toBeNull()
    expect(numberProblem('')).toBe('EMPTY')
    expect(numberProblem('   ')).toBe('EMPTY')
    for (const bad of ['-5', '+5', '5e2', '1,5', 'five', '5 m', '0x10', 'Infinity', 'NaN', '.']) {
      expect(numberProblem(bad)).toBe('NOT_A_NUMBER')
    }
    for (const zero of ['0', '0.0', '.0']) expect(numberProblem(zero)).toBe('NOT_POSITIVE')
  })

  it('makes a choice only when both numbers are stated', () => {
    const one = parseCompareDraft(
      { mode: 'PANEL_LIFT_V2', preparationDaysPerCycle: '5', maxCycleStrikeM: '' },
      V1_CHOICE,
    )
    expect(one.choice).toBeNull()
    expect(one.problems).toEqual({ preparationDaysPerCycle: null, maxCycleStrikeM: 'EMPTY' })
    const both = parseCompareDraft(
      { mode: 'PANEL_LIFT_V2', preparationDaysPerCycle: ' 5 ', maxCycleStrikeM: '60.0' },
      V1_CHOICE,
    )
    expect(both.choice).toEqual(V2_CHOICE)
    expect(both.sameAsStored).toBe(false)
  })

  it('refuses the fill cycle the mine is stored with, in both modes', () => {
    const sameV2 = parseCompareDraft(
      { mode: 'PANEL_LIFT_V2', preparationDaysPerCycle: '5', maxCycleStrikeM: '60' },
      V2_CHOICE,
    )
    expect(sameV2).toMatchObject({ choice: null, sameAsStored: true })
    const otherNumbers = parseCompareDraft(
      { mode: 'PANEL_LIFT_V2', preparationDaysPerCycle: '2', maxCycleStrikeM: '60' },
      V2_CHOICE,
    )
    expect(otherNumbers.choice).toEqual({ ...V2_CHOICE, preparationDaysPerCycle: 2 })
    const sameV1 = parseCompareDraft(
      { mode: 'PER_CUT_V1', preparationDaysPerCycle: '', maxCycleStrikeM: '' },
      V1_CHOICE,
    )
    expect(sameV1).toMatchObject({ choice: null, sameAsStored: true })
    const back = parseCompareDraft(
      { mode: 'PER_CUT_V1', preparationDaysPerCycle: '9', maxCycleStrikeM: '' },
      V2_CHOICE,
    )
    // the per-cut cycle has no number: what was typed for the other mode is not sent
    expect(back.choice).toEqual(V1_CHOICE)
  })
})

describe('the run', () => {
  it('needs the stored schedule on screen and runs one request at a time', () => {
    const unread = reduce(initialCompare(MINE, V1_CHOICE), { type: 'START', choice: V2_CHOICE })
    expect(unread.pending).toBeNull()
    const first = reduce(ready(), { type: 'START', choice: V2_CHOICE })
    expect(first.pending).toMatchObject({ choice: V2_CHOICE, baseline: IDENTITY })
    const second = reduce(first, { type: 'START', choice: { ...V2_CHOICE, maxCycleStrikeM: 70 } })
    expect(second).toBe(first)
  })

  it('shows an answer for the request it belongs to and drops every other', () => {
    const started = reduce(ready(), { type: 'START', choice: V2_CHOICE })
    const payload = comparison()
    const older = reduce(started, {
      type: 'RESOLVED',
      sequence: started.sequence - 1,
      mine: MINE,
      payload,
    })
    expect(older).toBe(started)
    const elsewhere = reduce(started, {
      type: 'RESOLVED',
      sequence: started.sequence,
      mine: 'mine-b:1',
      payload,
    })
    expect(elsewhere).toBe(started)
    const done = reduce(started, {
      type: 'RESOLVED',
      sequence: started.sequence,
      mine: MINE,
      payload,
    })
    expect(done.pending).toBeNull()
    expect(done.result).toEqual({ choice: V2_CHOICE, payload })
    expect(resultUnder(done, IDENTITY)?.payload).toBe(payload)
  })

  it('discards an answer computed from other files than the schedule it was started under', () => {
    const started = reduce(ready(), { type: 'START', choice: V2_CHOICE })
    const moved = reduce(started, {
      type: 'RESOLVED',
      sequence: started.sequence,
      mine: MINE,
      payload: comparison({ identity: 'identity-2' }),
    })
    expect(moved.result).toBeNull()
    expect(moved.error).toBe(SOURCES_MOVED)
  })

  it('a refusal leaves no earlier figures standing as its answer', () => {
    const again = reduce(compared(), { type: 'START', choice: V2_CHOICE })
    const refused = reduce(again, {
      type: 'REJECTED',
      sequence: again.sequence,
      mine: MINE,
      message: 'FILL_CYCLE_COMPARISON_INVALID: …',
    })
    expect(refused.result).toBeNull()
    expect(refused.pending).toBeNull()
    expect(refused.error).toContain('FILL_CYCLE_COMPARISON_INVALID')
  })

  it('a cancelled request is answered by nothing, and an earlier answer stays what it was', () => {
    const before = compared()
    const started = reduce(before, { type: 'START', choice: V2_CHOICE })
    const cancelled = reduce(started, { type: 'CANCEL', sequence: started.sequence, mine: MINE })
    expect(cancelled.pending).toBeNull()
    expect(cancelled.result).toBe(before.result)
    const late = reduce(cancelled, {
      type: 'RESOLVED',
      sequence: started.sequence,
      mine: MINE,
      payload: comparison({ reason: 'late' }),
    })
    expect(late).toBe(cancelled)
    // and it can be started again
    expect(reduce(cancelled, { type: 'START', choice: V2_CHOICE }).pending).not.toBeNull()
    // nothing on its way: nothing to give up
    expect(reduce(before, { type: 'CANCEL', sequence: before.sequence, mine: MINE })).toBe(before)
  })

  it('PR #73 R2 — a request is given up by its number: the inputs stay, and it can be asked again', () => {
    // typed, asked, and the tab is left: the request is given up
    const typed = reduce(
      reduce(ready(), { type: 'NUMBER', key: 'preparationDaysPerCycle', text: '5' }),
      {
        type: 'NUMBER',
        key: 'maxCycleStrikeM',
        text: '60',
      },
    )
    const started = reduce(typed, { type: 'START', choice: V2_CHOICE })
    expect(started.pending).not.toBeNull()
    const left = reduce(started, { type: 'CANCEL', sequence: started.sequence, mine: MINE })
    expect(left.pending).toBeNull()
    expect(left.error).toBeNull()
    expect(left.draft).toEqual(typed.draft) // this mine's draft is kept
    expect(left.result).toBeNull()
    // back on the tab: asked again at once, under a new number
    const again = reduce(left, { type: 'START', choice: V2_CHOICE })
    expect(again.pending?.sequence).toBeGreaterThan(started.sequence)
    // the clean-up of the FIRST request arrives late (its aborted promise): it
    // clears nothing of the second, and neither does its answer
    expect(reduce(again, { type: 'CANCEL', sequence: started.sequence, mine: MINE })).toBe(again)
    const late = reduce(again, {
      type: 'RESOLVED',
      sequence: started.sequence,
      mine: MINE,
      payload: comparison({ reason: 'the answer of the request that was given up' }),
    })
    expect(late).toBe(again)
    // the second is answered as itself
    const answered = reduce(again, {
      type: 'RESOLVED',
      sequence: again.sequence,
      mine: MINE,
      payload: comparison(),
    })
    expect(answered.pending).toBeNull()
    expect(answered.result?.choice).toEqual(V2_CHOICE)
  })

  it('PR #73 R2 — a clean-up of another mine, or given twice, changes nothing', () => {
    const started = reduce(ready(), { type: 'START', choice: V2_CHOICE })
    const other = { type: 'CANCEL', sequence: started.sequence, mine: 'mine-b:1' } as const
    expect(reduce(started, other)).toBe(started)
    const once = reduce(started, { type: 'CANCEL', sequence: started.sequence, mine: MINE })
    expect(reduce(once, { type: 'CANCEL', sequence: started.sequence, mine: MINE })).toBe(once)
    // the answer of a request that was given up is not an answer, so nothing
    // of it can be handed to the method card
    const late = reduce(once, {
      type: 'RESOLVED',
      sequence: started.sequence,
      mine: MINE,
      payload: comparison(),
    })
    expect(late.result).toBeNull()
    expect(
      handoffBlock(late, parseCompareDraft(late.draft, V1_CHOICE), IDENTITY, false),
    ).not.toBeNull()
  })

  it('another schedule on screen discards the answer and the request made for the earlier one', () => {
    const shown = compared()
    const regenerated = reduce(shown, { type: 'BASELINE', identity: 'identity-2' })
    expect(regenerated.result).toBeNull()
    expect(regenerated.error).toBe(BASELINE_MOVED)
    expect(regenerated.draft).toEqual(shown.draft) // the inputs are kept
    const started = reduce(ready(), { type: 'START', choice: V2_CHOICE })
    const moved = reduce(started, { type: 'BASELINE', identity: 'identity-2' })
    expect(moved.pending).toBeNull()
    const late = reduce(moved, {
      type: 'RESOLVED',
      sequence: started.sequence,
      mine: MINE,
      payload: comparison(),
    })
    expect(late).toBe(moved)
    // the same schedule read again changes nothing
    expect(reduce(shown, { type: 'BASELINE', identity: IDENTITY })).toBe(shown)
  })

  it('another scenario revision keeps nothing: inputs, answer, request', () => {
    const next = reduce(compared(), { type: 'MINE', mine: 'mine-a:4', stored: V2_CHOICE })
    expect(next.result).toBeNull()
    expect(next.baseline).toBeNull()
    expect(next.draft).toEqual(initialDraft(V2_CHOICE))
    expect(reduce(next, { type: 'MINE', mine: 'mine-a:4', stored: V2_CHOICE })).toBe(next)
  })

  it('is applied in the render itself: an answer of other files is never drawn under this schedule', () => {
    const shown = compared()
    expect(resultUnder(compareOnScreen(shown, MINE, V1_CHOICE, IDENTITY), IDENTITY)).not.toBeNull()
    expect(
      resultUnder(compareOnScreen(shown, MINE, V1_CHOICE, 'identity-2'), 'identity-2'),
    ).toBeNull()
    expect(compareOnScreen(shown, 'mine-b:1', V1_CHOICE, IDENTITY).result).toBeNull()
    expect(resultUnder(shown, null)).toBeNull()
  })

  it('says when the inputs were edited after the comparison', () => {
    const shown = compared()
    const parsed = (s: FillCycleCompareState) => parseCompareDraft(s.draft, V1_CHOICE)
    expect(resultFreshness(shown, parsed(shown))).toBe('CURRENT')
    const edited = reduce(shown, { type: 'NUMBER', key: 'maxCycleStrikeM', text: '70' })
    expect(resultFreshness(edited, parsed(edited))).toBe('STALE')
    const emptied = reduce(shown, { type: 'NUMBER', key: 'maxCycleStrikeM', text: '' })
    expect(resultFreshness(emptied, parsed(emptied))).toBe('STALE')
    expect(resultFreshness(ready(), parsed(ready()))).toBe('NONE')
  })
})

describe('handing the alternative to the method card', () => {
  const parsed = (s: FillCycleCompareState) => parseCompareDraft(s.draft, V1_CHOICE)
  const block = (s: FillCycleCompareState, identity: string | null = IDENTITY, demo = false) =>
    handoffBlock(s, parsed(s), identity, demo)

  it('is offered for the answer to the inputs and the schedule on screen, and only then', () => {
    expect(block(compared())).toBeNull()
    expect(block(ready())).toBe('NO_RESULT')
    expect(block(reduce(ready(), { type: 'START', choice: V2_CHOICE }))).toBe('RUNNING')
    const edited = reduce(compared(), { type: 'NUMBER', key: 'maxCycleStrikeM', text: '70' })
    expect(block(edited)).toBe('INPUTS_EDITED')
    // the schedule was read again and is another one: no answer is under it
    expect(block(compared(), 'identity-2')).toBe('NO_RESULT')
    expect(block(compared(), null)).toBe('NO_RESULT')
  })

  it('is not offered for a side that failed, is another mine, or is not available', () => {
    const shown = (payload: ReturnType<typeof comparison>) => {
      const s = reduce(ready(), { type: 'START', choice: V2_CHOICE })
      return reduce(s, { type: 'RESOLVED', sequence: s.sequence, mine: MINE, payload })
    }
    const failed = comparison({
      alternative: { ...sideOf('IN_MEMORY', V2_CHOICE, null), status: 'FAILED', facts: null },
      sameMine: null,
      differences: null,
    })
    expect(block(shown(failed))).toBe('ALTERNATIVE_FAILED')
    const other = comparison({
      alternative: null,
      differences: null,
      sameMine: { ...comparison().sameMine!, equivalent: false, cutTonnes: false },
    })
    expect(block(shown(other))).toBe('NOT_THE_SAME_MINE')
    const unavailable = comparison({
      availability: 'NOT_AVAILABLE',
      reason: 'SOURCE_NOT_AVAILABLE: requires schedule',
      baseline: null,
      alternative: null,
      sameMine: null,
      differences: null,
    })
    expect(block(shown(unavailable))).toBe('NOT_AVAILABLE')
  })

  it('is never offered on a demo: it may be compared, not changed', () => {
    expect(block(compared(), IDENTITY, true)).toBe('DEMO')
  })
})

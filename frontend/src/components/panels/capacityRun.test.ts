/**
 * E2 (rule 234) — the input draft and the run state of the production
 * capacity comparison: what counts as a limit, and which answer may be shown
 * for which mine and which inputs.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import type { AnalysisSources, CapacityPayload } from '@/types/analysis'
import {
  BASELINE_MOVED,
  CAPACITY_EXAMPLE,
  capacityRunOnScreen,
  capacityRunReducer,
  draftOf,
  EMPTY_CAPACITY_DRAFT,
  initialCapacityRun,
  limitProblem,
  parseDraft,
  resultFreshness,
  resultUnder,
  sameLimits,
  SOURCES_MOVED,
  type CapacityIdentity,
  type CapacityRunEvent,
  type CapacityRunState,
} from './capacityRun'

const fixture = JSON.parse(
  readFileSync(join(__dirname, 'capacity.fixture.json'), 'utf8'),
) as Record<string, CapacityPayload>
const ANSWER = fixture.binding as CapacityPayload
const SOURCES: AnalysisSources = ANSWER.sources

const A: CapacityIdentity = { mine: 'mine-a', economics: 'eco-1' }
const A2: CapacityIdentity = { mine: 'mine-a', economics: 'eco-2' }
const B: CapacityIdentity = { mine: 'mine-b', economics: 'eco-1' }
const ONE = { preparation: 1, stoping: 1, mucking: 1, backfill: 1 }

const play = (state: CapacityRunState, ...events: CapacityRunEvent[]): CapacityRunState =>
  events.reduce(capacityRunReducer, state)

/** the panel has read the baseline of this identity: SOURCES are on screen */
const read = (identity: CapacityIdentity, sources: AnalysisSources = SOURCES): CapacityRunState =>
  play(initialCapacityRun(identity), { type: 'BASELINE', sources })

const REVISIONS = [
  'scenarioRevision',
  'networkRevision',
  'productionRevision',
  'timelineRevision',
  'economicsRevision',
] as const
/** the same mine regenerated elsewhere: one of its files is another one */
const regenerated = (key: (typeof REVISIONS)[number]): AnalysisSources => ({
  ...SOURCES,
  [key]: 'regenerated',
})

const typed = (state: CapacityRunState, text: string): CapacityRunState =>
  play(
    state,
    { type: 'EDIT', group: 'preparation', text },
    { type: 'EDIT', group: 'stoping', text },
    { type: 'EDIT', group: 'mucking', text },
    { type: 'EDIT', group: 'backfill', text },
  )

describe('a capacity limit is a whole number in the declared range', () => {
  it('accepts 1 … max and nothing else', () => {
    expect(limitProblem('1', 1, 1_000_000)).toBeNull()
    expect(limitProblem(' 2 ', 1, 1_000_000)).toBeNull()
    expect(limitProblem('1000000', 1, 1_000_000)).toBeNull()
    expect(limitProblem('', 1, 1_000_000)).toBe('EMPTY')
    expect(limitProblem('   ', 1, 1_000_000)).toBe('EMPTY')
    expect(limitProblem('0', 1, 1_000_000)).toBe('OUT_OF_RANGE')
    expect(limitProblem('1000001', 1, 1_000_000)).toBe('OUT_OF_RANGE')
    // too long to be exact: out of range, never rounded into it
    expect(limitProblem('99999999999999999999999', 1, 1_000_000)).toBe('OUT_OF_RANGE')
    for (const bad of [
      '-1',
      '+2',
      '1.0',
      '1.5',
      '2e3',
      '1,000',
      'two',
      '٣',
      'true',
      '0x10',
      'Infinity',
    ])
      expect(limitProblem(bad, 1, 1_000_000), bad).toBe('NOT_A_WHOLE_NUMBER')
  })

  it('parses a draft only when all four inputs are limits', () => {
    const empty = parseDraft(EMPTY_CAPACITY_DRAFT, 1, 1_000_000)
    expect(empty.limits).toBeNull()
    expect(Object.values(empty.problems)).toEqual(['EMPTY', 'EMPTY', 'EMPTY', 'EMPTY'])
    const example = parseDraft(draftOf(CAPACITY_EXAMPLE), 1, 1_000_000)
    expect(example.limits).toEqual({ preparation: 2, stoping: 2, mucking: 2, backfill: 1 })
    const one = parseDraft({ ...draftOf(CAPACITY_EXAMPLE), mucking: '2.5' }, 1, 1_000_000)
    expect(one.limits).toBeNull()
    expect(one.problems).toEqual({
      preparation: null,
      stoping: null,
      mucking: 'NOT_A_WHOLE_NUMBER',
      backfill: null,
    })
    expect(sameLimits(CAPACITY_EXAMPLE, { ...CAPACITY_EXAMPLE })).toBe(true)
    expect(sameLimits(CAPACITY_EXAMPLE, { ...CAPACITY_EXAMPLE, backfill: 2 })).toBe(false)
  })
})

describe('the run state', () => {
  it('starts with empty inputs, nothing pending and no answer', () => {
    const state = initialCapacityRun(A)
    expect(state.draft).toEqual({ preparation: '', stoping: '', mucking: '', backfill: '' })
    expect(state.pending).toBeNull()
    expect(state.result).toBeNull()
    expect(state.error).toBeNull()
    expect(resultFreshness(state, parseDraft(state.draft, 1, 10))).toBe('NONE')
  })

  it('the example is loaded only on request and is never the initial state', () => {
    const loaded = play(initialCapacityRun(A), { type: 'LOAD_EXAMPLE' })
    expect(loaded.draft).toEqual({ preparation: '2', stoping: '2', mucking: '2', backfill: '1' })
    expect(loaded.result).toBeNull()
    expect(loaded.pending).toBeNull()
  })

  it('runs one request at a time and adopts its answer', () => {
    const started = play(typed(read(A), '1'), { type: 'START', limits: ONE })
    expect(started.pending).toEqual({ sequence: 1, limits: ONE, sources: SOURCES })
    // a second start while one is pending changes nothing
    expect(play(started, { type: 'START', limits: CAPACITY_EXAMPLE })).toBe(started)
    const done = play(started, { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER })
    expect(done.pending).toBeNull()
    expect(done.result).toEqual({ limits: ONE, payload: ANSWER })
    expect(resultFreshness(done, parseDraft(done.draft, 1, 10))).toBe('CURRENT')
  })

  it('an answer for another mine, method or set of assumptions is dropped', () => {
    for (const next of [B, A2]) {
      const started = play(typed(read(A), '1'), { type: 'START', limits: ONE })
      const moved = play(started, { type: 'IDENTITY', identity: next })
      expect(moved.pending).toBeNull()
      // the late answer of the old identity arrives: nothing is shown
      const late = play(moved, { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER })
      expect(late).toBe(moved)
      expect(late.result).toBeNull()
      // … and a late failure of the old identity is not shown either
      expect(play(moved, { type: 'REJECTED', sequence: 1, identity: A, message: 'x' })).toBe(moved)
    }
  })

  it('a change of identity discards the answer on screen; the inputs survive only on the same mine', () => {
    const done = play(
      typed(read(A), '1'),
      { type: 'START', limits: ONE },
      { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER },
    )
    const economics = play(done, { type: 'IDENTITY', identity: A2 })
    expect(economics.result).toBeNull()
    expect(economics.draft).toEqual(done.draft)
    const mine = play(done, { type: 'IDENTITY', identity: B })
    expect(mine.result).toBeNull()
    expect(mine.draft).toEqual(EMPTY_CAPACITY_DRAFT)
    // the same identity again is not a change
    expect(play(done, { type: 'IDENTITY', identity: { ...A } })).toBe(done)
  })

  it('an answer that arrives after Clear is dropped, and Clear empties the inputs', () => {
    const started = play(typed(read(A), '1'), { type: 'START', limits: ONE })
    const cleared = play(started, { type: 'RESET' })
    expect(cleared.draft).toEqual(EMPTY_CAPACITY_DRAFT)
    expect(cleared.pending).toBeNull()
    const late = play(cleared, { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER })
    expect(late).toBe(cleared)
    // a new run after Clear gets a new number: the old answer can never match it
    const again = play(typed(cleared, '1'), { type: 'START', limits: ONE })
    expect(again.pending?.sequence).toBeGreaterThan(1)
  })

  it('edited inputs make the answer on screen STALE, never the answer to the new inputs', () => {
    const done = play(
      typed(read(A), '1'),
      { type: 'START', limits: ONE },
      { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER },
    )
    const edited = play(done, { type: 'EDIT', group: 'backfill', text: '2' })
    expect(edited.result).toEqual(done.result)
    expect(resultFreshness(edited, parseDraft(edited.draft, 1, 10))).toBe('STALE')
    // an input that is not a limit is stale too
    const broken = play(done, { type: 'EDIT', group: 'backfill', text: '' })
    expect(resultFreshness(broken, parseDraft(broken.draft, 1, 10))).toBe('STALE')
    // typing the old value back makes it current again
    const back = play(edited, { type: 'EDIT', group: 'backfill', text: '1' })
    expect(resultFreshness(back, parseDraft(back.draft, 1, 10))).toBe('CURRENT')
  })

  it('a failed run leaves no earlier figures standing as its answer', () => {
    const done = play(
      typed(read(A), '1'),
      { type: 'START', limits: ONE },
      { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER },
    )
    const failed = play(
      done,
      { type: 'EDIT', group: 'backfill', text: '2' },
      { type: 'START', limits: { ...ONE, backfill: 2 } },
      { type: 'REJECTED', sequence: 2, identity: A, message: 'READ_SNAPSHOT_CHANGED: moved' },
    )
    expect(failed.result).toBeNull()
    expect(failed.error).toBe('READ_SNAPSHOT_CHANGED: moved')
    expect(failed.pending).toBeNull()
    // the next start clears the message
    expect(play(failed, { type: 'START', limits: ONE }).error).toBeNull()
  })

  it('an answer computed from other files than the baseline on screen is refused', () => {
    for (const key of REVISIONS) {
      // the request starts under the baseline on screen; the server answers
      // from files that moved in between
      const started = play(typed(read(A, regenerated(key)), '1'), { type: 'START', limits: ONE })
      expect(started.pending?.sources, key).toEqual(regenerated(key))
      const moved = play(started, {
        type: 'RESOLVED',
        sequence: 1,
        identity: A,
        payload: ANSWER,
      })
      expect(moved.pending, key).toBeNull()
      expect(moved.result, key).toBeNull()
      expect(moved.error, key).toBe(SOURCES_MOVED)
    }
  })

  it('no request starts before a baseline is on screen', () => {
    const blind = typed(initialCapacityRun(A), '1')
    expect(blind.baseline).toBeNull()
    expect(play(blind, { type: 'START', limits: ONE })).toBe(blind)
  })
})

/**
 * PR #67 review B1 — the mine keeps its id, its scene and its economics on
 * this page (the IDENTITY does not move) while the server's baseline is
 * regenerated elsewhere. The sources of the baseline that is read again are
 * what tells the two apart.
 */
describe('the baseline a comparison was computed from', () => {
  const done = play(
    typed(read(A), '1'),
    { type: 'START', limits: ONE },
    { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER },
  )
  const current = (state: CapacityRunState) =>
    resultFreshness(state, parseDraft(state.draft, 1, 10))

  it('reading the SAME baseline again changes nothing: the answer stays the current one', () => {
    expect(done.result).not.toBeNull()
    const again = play(done, { type: 'BASELINE', sources: { ...SOURCES } })
    expect(again).toBe(done)
    expect(capacityRunOnScreen(done, { ...A }, { ...SOURCES })).toBe(done)
    expect(resultUnder(done, { ...SOURCES })).toBe(done.result)
    expect(current(again)).toBe('CURRENT')
    // … and editing a limit is still STALE, not a discarded answer
    const edited = play(again, { type: 'EDIT', group: 'backfill', text: '2' })
    expect(edited.result).toBe(done.result)
    expect(current(edited)).toBe('STALE')
  })

  it('a completed answer is discarded as soon as the baseline on screen is made of other files', () => {
    for (const key of REVISIONS) {
      const moved = play(done, { type: 'BASELINE', sources: regenerated(key) })
      expect(moved.result, key).toBeNull()
      expect(current(moved), key).toBe('NONE') // not STALE: there is no answer to this baseline
      expect(moved.baseline, key).toEqual(regenerated(key))
      expect(moved.draft, key).toEqual(done.draft) // the inputs wait for an explicit run
      expect(moved.pending, key).toBeNull() // nothing is run for the user
      expect(moved.error, key).toBe(BASELINE_MOVED)
      // going back to the old files later does not bring the answer back
      const back = play(moved, { type: 'BASELINE', sources: SOURCES })
      expect(back.result, key).toBeNull()
    }
  })

  it('the render never draws an answer under another baseline, whatever the store still holds', () => {
    for (const key of REVISIONS) {
      // the store has not caught up yet (the effect runs after the render)
      expect(done.result, key).not.toBeNull()
      expect(resultUnder(done, regenerated(key)), key).toBeNull()
      const rendered = capacityRunOnScreen(done, A, regenerated(key))
      expect(rendered.result, key).toBeNull()
      expect(resultUnder(rendered, regenerated(key)), key).toBeNull()
    }
    // no baseline on screen (it is being read, or the read failed): no answer
    expect(resultUnder(done, null)).toBeNull()
    // the reducer is pure: the stored state was not touched by the render
    expect(done.result).not.toBeNull()
  })

  it('a request in flight is dropped when the baseline moves, and its late answer is never adopted', () => {
    for (const key of REVISIONS) {
      const asked = play(typed(read(A), '1'), { type: 'START', limits: ONE })
      expect(asked.pending?.sources).toEqual(SOURCES)
      // the panel is mounted again and draws the regenerated baseline first
      const moved = play(asked, { type: 'BASELINE', sources: regenerated(key) })
      expect(moved.pending, key).toBeNull()
      expect(moved.result, key).toBeNull()
      expect(moved.error, key).toBe(BASELINE_MOVED)
      // … then the answer computed from the OLD files arrives
      const late = play(moved, { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER })
      expect(late, key).toBe(moved)
      expect(play(moved, { type: 'REJECTED', sequence: 1, identity: A, message: 'x' })).toBe(moved)
      // an explicit new run is answered from the baseline on screen, and only that
      const again = play(moved, { type: 'START', limits: ONE })
      expect(again.pending?.sequence, key).toBeGreaterThan(1)
      expect(again.pending?.sources, key).toEqual(regenerated(key))
      expect(again.error, key).toBeNull()
      const fresh: CapacityPayload = { ...ANSWER, sources: regenerated(key) }
      const stale = play(again, { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER })
      expect(stale, key).toBe(again) // the first request's number is gone for good
      const answered = play(again, {
        type: 'RESOLVED',
        sequence: again.pending?.sequence ?? -1,
        identity: A,
        payload: fresh,
      })
      expect(answered.result, key).toEqual({ limits: ONE, payload: fresh })
      expect(resultUnder(answered, regenerated(key)), key).toBe(answered.result)
    }
  })

  it('an answer adopted while the panel was away is discarded when another baseline is read', () => {
    // asked under SOURCES, answered while no panel is mounted: adopted — it IS
    // the answer to the baseline the store knows
    expect(done.result?.payload.sources).toEqual(SOURCES)
    // the panel comes back and its read returns the regenerated mine
    const back = capacityRunOnScreen(done, A, regenerated('timelineRevision'))
    expect(back.result).toBeNull()
    expect(back.error).toBe(BASELINE_MOVED)
  })

  it('Clear keeps the baseline on screen; another identity forgets it', () => {
    const cleared = play(done, { type: 'RESET' })
    expect(cleared.baseline).toEqual(SOURCES)
    expect(cleared.result).toBeNull()
    expect(play(typed(cleared, '1'), { type: 'START', limits: ONE }).pending?.sources).toEqual(
      SOURCES,
    )
    const other = play(done, { type: 'IDENTITY', identity: B })
    expect(other.baseline).toBeNull()
    expect(other.result).toBeNull()
    // the first baseline of an identity discards nothing and says nothing
    const first = play(other, { type: 'BASELINE', sources: regenerated('scenarioRevision') })
    expect(first.error).toBeNull()
    expect(first.baseline).toEqual(regenerated('scenarioRevision'))
  })

  it('a message about moved files survives the baseline that is read because of it', () => {
    // the server answered from other files → SOURCES_MOVED → the baseline is
    // read again and is those other files: the reason stays on screen
    const started = play(typed(read(A), '1'), { type: 'START', limits: ONE })
    const other: CapacityPayload = { ...ANSWER, sources: regenerated('timelineRevision') }
    const refused = play(started, { type: 'RESOLVED', sequence: 1, identity: A, payload: other })
    expect(refused.error).toBe(SOURCES_MOVED)
    const reread = play(refused, { type: 'BASELINE', sources: other.sources })
    expect(reread.error).toBe(SOURCES_MOVED)
    expect(reread.baseline).toEqual(other.sources)
  })
})

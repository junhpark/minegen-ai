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
  CAPACITY_EXAMPLE,
  capacityRunReducer,
  draftOf,
  EMPTY_CAPACITY_DRAFT,
  initialCapacityRun,
  limitProblem,
  parseDraft,
  resultFreshness,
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
    const started = play(typed(initialCapacityRun(A), '1'), { type: 'START', limits: ONE })
    expect(started.pending).toEqual({ sequence: 1, limits: ONE })
    // a second start while one is pending changes nothing
    expect(play(started, { type: 'START', limits: CAPACITY_EXAMPLE })).toBe(started)
    const done = play(started, {
      type: 'RESOLVED',
      sequence: 1,
      identity: A,
      payload: ANSWER,
      baselineSources: SOURCES,
    })
    expect(done.pending).toBeNull()
    expect(done.result).toEqual({ limits: ONE, payload: ANSWER })
    expect(resultFreshness(done, parseDraft(done.draft, 1, 10))).toBe('CURRENT')
  })

  it('an answer for another mine, method or set of assumptions is dropped', () => {
    for (const next of [B, A2]) {
      const started = play(typed(initialCapacityRun(A), '1'), { type: 'START', limits: ONE })
      const moved = play(started, { type: 'IDENTITY', identity: next })
      expect(moved.pending).toBeNull()
      // the late answer of the old identity arrives: nothing is shown
      const late = play(moved, {
        type: 'RESOLVED',
        sequence: 1,
        identity: A,
        payload: ANSWER,
        baselineSources: SOURCES,
      })
      expect(late).toBe(moved)
      expect(late.result).toBeNull()
      // … and a late failure of the old identity is not shown either
      expect(play(moved, { type: 'REJECTED', sequence: 1, identity: A, message: 'x' })).toBe(moved)
    }
  })

  it('a change of identity discards the answer on screen; the inputs survive only on the same mine', () => {
    const done = play(
      typed(initialCapacityRun(A), '1'),
      { type: 'START', limits: ONE },
      { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER, baselineSources: SOURCES },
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
    const started = play(typed(initialCapacityRun(A), '1'), { type: 'START', limits: ONE })
    const cleared = play(started, { type: 'RESET' })
    expect(cleared.draft).toEqual(EMPTY_CAPACITY_DRAFT)
    expect(cleared.pending).toBeNull()
    const late = play(cleared, {
      type: 'RESOLVED',
      sequence: 1,
      identity: A,
      payload: ANSWER,
      baselineSources: SOURCES,
    })
    expect(late).toBe(cleared)
    // a new run after Clear gets a new number: the old answer can never match it
    const again = play(typed(cleared, '1'), { type: 'START', limits: ONE })
    expect(again.pending?.sequence).toBeGreaterThan(1)
  })

  it('edited inputs make the answer on screen STALE, never the answer to the new inputs', () => {
    const done = play(
      typed(initialCapacityRun(A), '1'),
      { type: 'START', limits: ONE },
      { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER, baselineSources: SOURCES },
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
      typed(initialCapacityRun(A), '1'),
      { type: 'START', limits: ONE },
      { type: 'RESOLVED', sequence: 1, identity: A, payload: ANSWER, baselineSources: SOURCES },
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
    const started = play(typed(initialCapacityRun(A), '1'), { type: 'START', limits: ONE })
    for (const key of [
      'scenarioRevision',
      'networkRevision',
      'productionRevision',
      'timelineRevision',
      'economicsRevision',
    ] as const) {
      const moved = play(started, {
        type: 'RESOLVED',
        sequence: 1,
        identity: A,
        payload: ANSWER,
        baselineSources: { ...SOURCES, [key]: 'another-revision' },
      })
      expect(moved.result, key).toBeNull()
      expect(moved.error, key).toBe(SOURCES_MOVED)
    }
  })
})

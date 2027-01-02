/**
 * Acceptance A2 — the state of ONE Walk entry: preparing (which stage),
 * ready, or failed (at which stage, why). Decided by what was reported, in
 * order, for the entry it was reported for.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { isWalkReady, useWalkReadiness, WALK_FAILURE_TEXT, WALK_STAGE_TEXT } from './walkReadiness'

const walk = () => useWalkReadiness.getState()

beforeEach(() => walk().reset())

describe('one Walk entry, from entering to ready', () => {
  it('passes its stages in order and is ready only when the first frame is reported', () => {
    walk().begin(1, 'STATIC_FINAL', 1000)
    expect(walk().state).toEqual({
      phase: 'PREPARING',
      entry: 1,
      context: 'STATIC_FINAL',
      stage: 'LOADING',
      sinceMs: 1000,
    })
    expect(isWalkReady(walk().state, 1)).toBe(false)
    walk().reach(1, 'STATIC_FINAL', 'PHYSICS', 1400)
    expect(walk().state).toMatchObject({ phase: 'PREPARING', stage: 'PHYSICS', sinceMs: 1000 })
    walk().reach(1, 'STATIC_FINAL', 'SPAWN', 1500)
    expect(walk().state).toMatchObject({ phase: 'PREPARING', stage: 'SPAWN' })
    expect(isWalkReady(walk().state, 1)).toBe(false)
    walk().ready(1, 'STATIC_FINAL', 2250)
    expect(walk().state).toEqual({
      phase: 'READY',
      entry: 1,
      context: 'STATIC_FINAL',
      seconds: 1.25,
    })
    expect(isWalkReady(walk().state, 1)).toBe(true)
    // ready for THIS entry only
    expect(isWalkReady(walk().state, 2)).toBe(false)
  })

  it('never goes back a stage, and a ready entry does not prepare again', () => {
    walk().begin(1, 'STATIC_FINAL', 0)
    walk().reach(1, 'STATIC_FINAL', 'SPAWN', 10)
    walk().reach(1, 'STATIC_FINAL', 'PHYSICS', 20)
    expect(walk().state).toMatchObject({ stage: 'SPAWN' })
    walk().ready(1, 'STATIC_FINAL', 30)
    // a body placed again (another navigation mode) reports its spawn again
    walk().reach(1, 'STATIC_FINAL', 'SPAWN', 40)
    walk().ready(1, 'STATIC_FINAL', 50)
    expect(walk().state).toEqual({
      phase: 'READY',
      entry: 1,
      context: 'STATIC_FINAL',
      seconds: 0.03,
    })
  })

  it('a report that arrives before the entry was announced starts it', () => {
    walk().reach(3, 'TIMELINE_SNAPSHOT', 'PHYSICS', 500)
    expect(walk().state).toEqual({
      phase: 'PREPARING',
      entry: 3,
      context: 'TIMELINE_SNAPSHOT',
      stage: 'PHYSICS',
      sinceMs: 500,
    })
    // and the announcement that follows changes nothing
    walk().begin(3, 'TIMELINE_SNAPSHOT', 900)
    expect(walk().state).toMatchObject({ stage: 'PHYSICS', sinceMs: 500 })
  })

  it('has a sentence for every stage and every failure', () => {
    for (const text of [...Object.values(WALK_STAGE_TEXT), ...Object.values(WALK_FAILURE_TEXT)]) {
      expect(text.length).toBeGreaterThan(10)
    }
  })
})

describe('a failed entry', () => {
  it('records the stage it was in and why, and Walk is no longer preparing', () => {
    walk().begin(1, 'TIMELINE_SNAPSHOT', 0)
    walk().reach(1, 'TIMELINE_SNAPSHOT', 'PHYSICS', 5)
    walk().fail(1, 'SNAPSHOT_INVALID', 'RAMP development count mismatch')
    expect(walk().state).toEqual({ phase: 'IDLE' })
    expect(walk().failure).toEqual({
      entry: 1,
      context: 'TIMELINE_SNAPSHOT',
      stage: 'PHYSICS',
      reason: 'SNAPSHOT_INVALID',
      detail: 'RAMP development count mismatch',
    })
  })

  it('a ready entry that loses what it was entered on fails with no stage', () => {
    walk().begin(1, 'STATIC_FINAL', 0)
    walk().ready(1, 'STATIC_FINAL', 10)
    walk().fail(1, 'PREREQUISITE_LOST', 'TUNNEL_NOT_GENERATED')
    expect(walk().failure).toMatchObject({ stage: null, reason: 'PREREQUISITE_LOST' })
  })

  it('a step that threw fails the entry at the stage it was in, once', () => {
    // PR #73 follow-up (A2)
    walk().begin(1, 'STATIC_FINAL', 0)
    walk().reach(1, 'STATIC_FINAL', 'PHYSICS', 1)
    walk().reach(1, 'STATIC_FINAL', 'SPAWN', 2)
    walk().fail(1, 'PHYSICS_FAILED', 'physics step: no controller')
    expect(walk().state).toEqual({ phase: 'IDLE' })
    expect(walk().failure).toEqual({
      entry: 1,
      context: 'STATIC_FINAL',
      stage: 'SPAWN',
      reason: 'PHYSICS_FAILED',
      detail: 'physics step: no controller',
    })
    // a later report of the entry that failed — a frame already on its way —
    // changes nothing: it is neither ready nor failed again
    walk().ready(1, 'STATIC_FINAL', 50)
    walk().fail(1, 'PHYSICS_FAILED', 'frame: something else')
    expect(walk().state).toEqual({ phase: 'IDLE' })
    expect(walk().failure?.detail).toBe('physics step: no controller')
    // the next entry starts clean
    walk().begin(2, 'STATIC_FINAL', 60)
    expect(walk().failure).toBeNull()
  })

  it('stays after Walk was left, until it is dismissed or the next entry starts', () => {
    walk().begin(1, 'STATIC_FINAL', 0)
    walk().fail(1, 'RAMP_MESH_INVALID')
    walk().end(1)
    expect(walk().failure).toMatchObject({ entry: 1, reason: 'RAMP_MESH_INVALID', detail: null })
    walk().dismissFailure()
    expect(walk().failure).toBeNull()

    walk().begin(2, 'STATIC_FINAL', 0)
    walk().fail(2, 'MESH_NOT_LOADED', '404')
    expect(walk().failure).toMatchObject({ entry: 2 })
    walk().begin(3, 'STATIC_FINAL', 0)
    expect(walk().failure).toBeNull()
  })
})

describe('late reports of an earlier entry', () => {
  it('a failed entry cannot become ready, reach a stage or fail again', () => {
    walk().begin(1, 'STATIC_FINAL', 0)
    walk().fail(1, 'MESH_NOT_LOADED', 'first')
    // its callbacks arrive late
    walk().reach(1, 'STATIC_FINAL', 'SPAWN', 10)
    walk().ready(1, 'STATIC_FINAL', 20)
    walk().fail(1, 'RAMP_MESH_INVALID', 'second')
    walk().begin(1, 'STATIC_FINAL', 30)
    expect(walk().state).toEqual({ phase: 'IDLE' })
    expect(walk().failure).toMatchObject({ reason: 'MESH_NOT_LOADED', detail: 'first' })
  })

  it('an entry that was left cannot become ready', () => {
    walk().begin(1, 'STATIC_FINAL', 0)
    walk().end(1)
    walk().ready(1, 'STATIC_FINAL', 10)
    expect(walk().state).toEqual({ phase: 'IDLE' })
  })

  it('does not touch the entry that followed it', () => {
    walk().begin(1, 'STATIC_FINAL', 0)
    walk().end(1)
    walk().begin(2, 'TIMELINE_SNAPSHOT', 100)
    walk().reach(1, 'STATIC_FINAL', 'SPAWN', 110)
    walk().ready(1, 'STATIC_FINAL', 120)
    walk().fail(1, 'SPAWN_UNAVAILABLE')
    walk().setHeldKeys(1, true)
    walk().end(1)
    expect(walk().state).toEqual({
      phase: 'PREPARING',
      entry: 2,
      context: 'TIMELINE_SNAPSHOT',
      stage: 'LOADING',
      sinceMs: 100,
    })
    expect(walk().failure).toBeNull()
    expect(walk().heldKeys).toBe(false)
  })

  it('three entries in a row each start from nothing', () => {
    for (const entry of [1, 2, 3]) {
      walk().begin(entry, 'STATIC_FINAL', entry * 1000)
      expect(walk().state).toMatchObject({ phase: 'PREPARING', entry, stage: 'LOADING' })
      walk().setHeldKeys(entry, true)
      walk().reach(entry, 'STATIC_FINAL', 'PHYSICS', entry * 1000 + 1)
      walk().reach(entry, 'STATIC_FINAL', 'SPAWN', entry * 1000 + 2)
      walk().ready(entry, 'STATIC_FINAL', entry * 1000 + 500)
      expect(walk().state).toEqual({ phase: 'READY', entry, context: 'STATIC_FINAL', seconds: 0.5 })
      walk().end(entry)
      expect(walk().state).toEqual({ phase: 'IDLE' })
      expect(walk().heldKeys).toBe(false)
    }
  })
})

describe('a key held from before the entry was ready', () => {
  it('is known for the current entry only and forgotten when the entry ends', () => {
    walk().begin(1, 'STATIC_FINAL', 0)
    walk().setHeldKeys(1, true)
    expect(walk().heldKeys).toBe(true)
    walk().setHeldKeys(2, false)
    expect(walk().heldKeys).toBe(true)
    walk().end(1)
    expect(walk().heldKeys).toBe(false)
    walk().setHeldKeys(1, true)
    expect(walk().heldKeys).toBe(false)
  })
})

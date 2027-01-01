import { describe, expect, it } from 'vitest'
import type { JobRecord } from '@/types/scene'
import { formatSeconds, jobFollowState, jobProgressView } from './jobProgressView'

function job(over: Partial<JobRecord>, progress: JobRecord['progress'] = {}): JobRecord {
  return {
    jobId: 'j1',
    scenarioId: 's1',
    kind: 'DEVELOPMENT_MESH',
    status: 'RUNNING',
    createdAt: 1000,
    startedAt: 1001,
    finishedAt: null,
    progress,
    error: null,
    version: 3,
    progressAt: 1040,
    serverTime: 1042,
    ...over,
  }
}

const step = (name: string, index: number, done: number, total: number, id = '') => ({
  phase: 'DEVELOPMENT_MESH',
  step: name,
  step_index: index,
  step_count: 5,
  step_done: done,
  step_total: total,
  level_id: id,
  progress: total > 0 ? done / total : 0,
})

describe('jobProgressView (acceptance A1)', () => {
  it('names the job by its kind — a mesh sweep is never "generating decline"', () => {
    const titles = (['DECLINE', 'SMOOTH', 'MESH', 'DEVELOPMENT_MESH', 'LAYOUT_V2'] as const).map(
      (kind) => jobProgressView(job({ kind }), 0, 0).title,
    )
    expect(titles).toEqual([
      'Searching the decline',
      'Smoothing the decline',
      'Sweeping the ramp mesh',
      'Sweeping the level development mesh',
      'Searching layouts',
    ])
    expect(new Set(titles).size).toBe(5)
    expect(jobProgressView(job({ kind: 'SOMETHING_NEW' }), 0, 0).title).toBe('Running the job')
  })

  it('shows the step in work with ITS OWN count, and the unit in work', () => {
    const view = jobProgressView(job({}, step('JUNCTIONS', 2, 120, 247, 'JUNCTION:L05:S+03')), 0, 0)
    expect(view.step).toEqual({
      label: 'Opening and cutting junctions',
      index: 2,
      count: 5,
      done: 120,
      total: 247,
      unit: 'junctions',
      current: 'JUNCTION:L05:S+03',
    })
    expect(view.percent).toBe(48) // 120 / 247 = 48.58 %: floored
  })

  it('never reads 100 % while the job is running — the last unit in work is not done', () => {
    // 246 of 247 done, the last one in work: 99.6 % — rounding would say 100
    const last = jobProgressView(job({}, step('SWEEP', 1, 246, 247, 'CROSSCUT:L13:S+08')), 0, 0)
    expect(last.percent).toBe(99)
    // every unit of a step done, the job still running (the next step's first
    // report has not arrived): still below 100
    const full = jobProgressView(job({}, step('JUNCTIONS', 2, 247, 247)), 0, 0)
    expect(full.percent).toBe(99)
    // the legacy fraction of a job without steps is floored and capped the same way
    const legacy = jobProgressView(job({ kind: 'DECLINE' }, { progress: 0.999 }), 0, 0)
    expect(legacy.percent).toBe(99)
    // only an ended job reads 100
    const done = jobProgressView(
      job({ status: 'SUCCEEDED', finishedAt: 1050 }, step('PUBLISH', 5, 0, 0)),
      0,
      0,
    )
    expect(done.state).toBe('SUCCEEDED')
    const doneCounted = jobProgressView(
      job({ status: 'SUCCEEDED', finishedAt: 1050 }, step('JUNCTIONS', 2, 247, 247)),
      0,
      0,
    )
    expect(doneCounted.percent).toBe(100)
  })

  it('a step that cannot be counted has no fraction at all', () => {
    for (const name of ['GLB', 'PUBLISH']) {
      const view = jobProgressView(job({}, step(name, 4, 0, 0)), 0, 0)
      expect(view.percent).toBeNull()
      expect(view.step?.done).toBeNull()
      expect(view.step?.total).toBeNull()
      expect(view.step?.unit).toBeNull()
    }
  })

  it('a queued job is waiting: no fraction, no step, no elapsed time', () => {
    const view = jobProgressView(job({ status: 'QUEUED', startedAt: null, progressAt: null }), 0, 0)
    expect(view.state).toBe('WAITING')
    expect(view.percent).toBeNull()
    expect(view.step).toBeNull()
    expect(view.elapsedSeconds).toBeNull()
    expect(view.sinceProgressSeconds).toBeNull()
  })

  it("times are the SERVER's ages plus the time the record was held — never two clocks subtracted", () => {
    // the reader's clock is an hour off the server's: it must not matter
    const received = 5_000_000
    const record = job({ startedAt: 1001, progressAt: 1040, serverTime: 1042 })
    const fresh = jobProgressView(record, received, received)
    expect(fresh.elapsedSeconds).toBe(41)
    expect(fresh.sinceProgressSeconds).toBe(2)
    // three seconds later, no new record: both ages grew by the three seconds
    const held = jobProgressView(record, received, received + 3000)
    expect(held.elapsedSeconds).toBe(44)
    expect(held.sinceProgressSeconds).toBe(5)
    // work that never reported has no "since progress"
    expect(jobProgressView(job({ progressAt: null }), 0, 0).sinceProgressSeconds).toBeNull()
    // an ended job: its own duration, and no "since progress" any more
    const ended = jobProgressView(job({ status: 'FAILED', finishedAt: 1061 }), received, received)
    expect(ended.elapsedSeconds).toBe(60)
    expect(ended.sinceProgressSeconds).toBeNull()
    // a record of an older server (no clock): no invented ages
    const old = job({})
    delete old.serverTime
    expect(jobProgressView(old, 0, 9000).elapsedSeconds).toBeNull()
  })

  it('formats seconds as the panel writes them', () => {
    expect(formatSeconds(0.4)).toBe('0 s')
    expect(formatSeconds(59.9)).toBe('59 s')
    expect(formatSeconds(65)).toBe('1 min 05 s')
    expect(formatSeconds(503.65)).toBe('8 min 23 s')
  })
})

describe('jobFollowState (acceptance A1 / I02) — when a job is being followed', () => {
  const none = { submitting: false, jobId: null, job: null, forgotten: false }

  it('a submitted job whose status was never read is followed and busy', () => {
    // the first status check is on its way — or is not answering at all
    expect(jobFollowState({ ...none, jobId: 'j1' })).toEqual({
      running: false,
      awaiting: true,
      busy: true,
    })
  })

  it('is busy while the submission is on its way and while the job waits or runs', () => {
    expect(jobFollowState({ ...none, submitting: true }).busy).toBe(true)
    for (const status of ['QUEUED', 'RUNNING'] as const) {
      expect(jobFollowState({ ...none, jobId: 'j1', job: job({ status }) })).toEqual({
        running: true,
        awaiting: false,
        busy: true,
      })
    }
  })

  it('an ended job, a forgotten job and no job at all leave the button free', () => {
    for (const status of ['SUCCEEDED', 'FAILED'] as const) {
      expect(jobFollowState({ ...none, jobId: 'j1', job: job({ status }) }).busy).toBe(false)
    }
    // the server answered that it does not know the job: nothing is followed
    expect(jobFollowState({ ...none, jobId: 'j1', forgotten: true })).toEqual({
      running: false,
      awaiting: false,
      busy: false,
    })
    expect(jobFollowState(none).busy).toBe(false)
  })
})

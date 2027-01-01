import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { useLocaleStore } from '@/i18n/locale'
import type { JobRecord } from '@/types/scene'
import { JobProgress } from './JobProgress'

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

const junctions = {
  phase: 'DEVELOPMENT_MESH',
  step: 'JUNCTIONS',
  step_index: 2,
  step_count: 5,
  step_done: 246,
  step_total: 247,
  level_id: 'JUNCTION:L13:S+08',
  progress: 246 / 247,
}

afterEach(() => useLocaleStore.getState().setLocale('en'))

describe('JobProgress (acceptance A1)', () => {
  it('a level development mesh job says what it is, its step, that step’s count and the unit in work', () => {
    useLocaleStore.getState().setLocale('en')
    const html = renderToStaticMarkup(<JobProgress job={job({}, junctions)} receivedAtMs={0} />)
    expect(html).toContain('Sweeping the level development mesh')
    expect(html).not.toContain('Generating decline')
    expect(html).toContain('Step 2 of 5')
    expect(html).toContain('Opening and cutting junctions')
    expect(html).toContain('246 of 247 junctions done')
    expect(html).toContain('working on JUNCTION:L13:S+08')
    expect(html).toContain('data-job-step="JUNCTIONS"')
    // 246 / 247 is 99.6 %: shown as 99, never as 100
    expect(html).toContain('>99 %<')
    expect(html).not.toContain('100 %')
    // the rows of the decline search are not shown for a stepped job
    expect(html).not.toContain('Candidate')
  })

  it('a step without a count shows no percentage and says so', () => {
    useLocaleStore.getState().setLocale('en')
    const html = renderToStaticMarkup(
      <JobProgress
        job={job(
          {},
          {
            ...junctions,
            step: 'PUBLISH',
            step_index: 5,
            step_done: 0,
            step_total: 0,
            level_id: '',
          },
        )}
        receivedAtMs={0}
      />,
    )
    expect(html).toContain('Checking the inputs again and publishing the files')
    expect(html).toContain('This step has no count; the time is shown.')
    expect(html).toMatch(/data-testid="job-progress-percent">\s*</)
    expect(html).not.toContain(' %<')
  })

  it('keeps the work and the status check apart', () => {
    useLocaleStore.getState().setLocale('en')
    const quiet = renderToStaticMarkup(<JobProgress job={job({}, junctions)} receivedAtMs={0} />)
    expect(quiet).not.toContain('job-progress-poll-failing')
    const failing = renderToStaticMarkup(
      <JobProgress job={job({}, junctions)} receivedAtMs={0} pollFailing />,
    )
    expect(failing).toContain('job-progress-poll-failing')
    expect(failing).toContain('it may still be running')
    // the job is still shown as running, with its step
    expect(failing).toContain('data-job-state="RUNNING"')
    expect(failing).toContain('246 of 247 junctions done')
  })

  it('a failed job shows its code and message; a job without steps keeps the search rows', () => {
    useLocaleStore.getState().setLocale('en')
    const failed = renderToStaticMarkup(
      <JobProgress
        job={job(
          {
            status: 'FAILED',
            finishedAt: 1050,
            error: { code: 'JOB_INPUTS_CHANGED', message: 'the inputs changed while the job ran' },
          },
          junctions,
        )}
      />,
    )
    expect(failed).toContain('The job failed')
    expect(failed).toContain('JOB_INPUTS_CHANGED: the inputs changed while the job ran')
    const decline = renderToStaticMarkup(
      <JobProgress
        job={job(
          { kind: 'DECLINE' },
          { level: 2, total_levels: 13, candidate: 1, total_candidates: 3, progress: 0.2 },
        )}
      />,
    )
    expect(decline).toContain('Searching the decline')
    expect(decline).toContain('Candidate')
    expect(decline).toContain('>20 %<')
  })

  it('is written in Korean under the Korean locale', () => {
    useLocaleStore.getState().setLocale('ko')
    const html = renderToStaticMarkup(<JobProgress job={job({}, junctions)} receivedAtMs={0} />)
    expect(html).toContain('레벨 갱도 메시 스윕 중')
    expect(html).toContain('5단계 중 2단계')
    expect(html).toContain('분기부 247개 중 246개 완료')
    expect(html).toContain('처리 중: JUNCTION:L13:S+08')
    expect(html).not.toMatch(/Generating|Sweeping|Step \d/)
  })
})

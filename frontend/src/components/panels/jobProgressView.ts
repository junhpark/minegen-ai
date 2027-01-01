/**
 * Acceptance A1 — what a job record SAYS, as the panel shows it (pure: no
 * React, no clock of its own; the caller passes the time).
 *
 * Four things a reader must be able to tell apart, and never could from one
 * "99 %":
 *  - WHICH job this is (a ramp mesh is not "generating decline");
 *  - WHICH step it is in and how many of that step's own units are done — a
 *    fraction is the step's, never the job's: nothing predicts how long the
 *    later steps take, so no whole-job percentage is invented;
 *  - that a running job is NOT finished: a fraction is floored and a step in
 *    work never reads 100 %;
 *  - whether the WORK is advancing (the server's last progress report) as
 *    opposed to the status check merely answering.
 */
import type { JobRecord } from '@/types/scene'

/** job kinds the backend submits (`api/design.py`) */
export type KnownJobKind = 'DECLINE' | 'SMOOTH' | 'MESH' | 'DEVELOPMENT_MESH' | 'LAYOUT_V2'

/** English source strings (i18n keys) — what the job is doing, by kind */
const RUNNING_TITLE: Record<KnownJobKind, string> = {
  DECLINE: 'Searching the decline',
  SMOOTH: 'Smoothing the decline',
  MESH: 'Sweeping the ramp mesh',
  DEVELOPMENT_MESH: 'Sweeping the level development mesh',
  LAYOUT_V2: 'Searching layouts',
}

/** the steps of the excavation mesh jobs (`tunnel_mesh.py::MESH_STEPS`) */
const STEP_LABEL: Record<string, string> = {
  SWEEP: 'Sweeping the excavations',
  JUNCTIONS: 'Opening and cutting junctions',
  RENDER: 'Rebuilding the cut surfaces',
  GLB: 'Writing the mesh file',
  PUBLISH: 'Checking the inputs again and publishing the files',
}

/** what the units of a countable step are called */
const STEP_UNIT: Record<string, string> = {
  SWEEP: 'excavations',
  JUNCTIONS: 'junctions',
  RENDER: 'cut excavations',
}

export interface JobProgressView {
  /** i18n key */
  title: string
  state: 'WAITING' | 'RUNNING' | 'SUCCEEDED' | 'FAILED'
  /** the step in work, or null for a job that reports no steps */
  step: {
    /** i18n key */
    label: string
    index: number
    count: number
    /** units of THIS step done / in the step; null when it cannot be counted */
    done: number | null
    total: number | null
    /** i18n key of the unit noun, or null */
    unit: string | null
    /** the unit in work */
    current: string | null
  } | null
  /** whole percent of the step in work — floored, below 100 while the job
   * runs; null when there is nothing to count (the bar is then indeterminate) */
  percent: number | null
  /** seconds since the job started, by the server's clock; null when not started */
  elapsedSeconds: number | null
  /** seconds since the work last reported; null when it never did or is over */
  sinceProgressSeconds: number | null
}

function isKnownKind(kind: string): kind is KnownJobKind {
  return kind in RUNNING_TITLE
}

/**
 * `receivedAtMs` is when THIS record arrived and `nowMs` the present, both on
 * the reader's clock: ages are the server's own (`serverTime − …`) plus the
 * time the record has been held — never a difference of two clocks.
 */
export function jobProgressView(
  job: JobRecord,
  receivedAtMs: number,
  nowMs: number,
): JobProgressView {
  const running = job.status === 'QUEUED' || job.status === 'RUNNING'
  const p = job.progress
  const held = Math.max(0, (nowMs - receivedAtMs) / 1000)
  const server = typeof job.serverTime === 'number' ? job.serverTime : null
  const age = (at: number | null | undefined): number | null =>
    server !== null && typeof at === 'number' ? Math.max(0, server - at) + held : null
  const state: JobProgressView['state'] =
    job.status === 'QUEUED'
      ? 'WAITING'
      : job.status === 'RUNNING'
        ? 'RUNNING'
        : job.status === 'SUCCEEDED'
          ? 'SUCCEEDED'
          : 'FAILED'
  const title = isKnownKind(job.kind) ? RUNNING_TITLE[job.kind] : 'Running the job'
  let step: JobProgressView['step'] = null
  let percent: number | null = null
  if (typeof p.step === 'string' && p.step !== '') {
    const counted = typeof p.step_total === 'number' && p.step_total > 0
    const done = counted ? Math.min(p.step_done ?? 0, p.step_total as number) : null
    step = {
      label: STEP_LABEL[p.step] ?? p.step,
      index: p.step_index ?? 0,
      count: p.step_count ?? 0,
      done,
      total: counted ? (p.step_total as number) : null,
      unit: STEP_UNIT[p.step] ?? null,
      current: p.level_id ? p.level_id : null,
    }
    if (counted && done !== null) {
      const floored = Math.floor((done / (p.step_total as number)) * 100)
      // a job that is still running has not finished anything it is working on
      percent = running ? Math.min(floored, 99) : floored
    }
  } else if (typeof p.progress === 'number') {
    const floored = Math.floor(p.progress * 100)
    percent = running ? Math.min(floored, 99) : floored
  }
  if (state === 'WAITING') percent = null
  return {
    title,
    state,
    step,
    percent,
    elapsedSeconds:
      job.finishedAt !== null && job.startedAt !== null
        ? Math.max(0, job.finishedAt - job.startedAt)
        : age(job.startedAt),
    sinceProgressSeconds: running ? age(job.progressAt) : null,
  }
}

/**
 * Whether a job is being FOLLOWED, from what the panel holds of it (pure).
 *
 * A job that was submitted (or adopted) and whose status has not been read
 * once is `awaiting`: it is followed, and it is busy — until the first answer
 * the panel knows nothing that would allow another submission, also when
 * that answer does not come (the status check then says so). A job the
 * server forgot is not followed at all.
 */
export function jobFollowState(input: {
  /** the submission itself is on its way */
  submitting: boolean
  jobId: string | null
  job: JobRecord | null
  /** the status check answered that the server does not know the job */
  forgotten: boolean
}): { running: boolean; awaiting: boolean; busy: boolean } {
  const running = input.job?.status === 'QUEUED' || input.job?.status === 'RUNNING'
  const awaiting = input.jobId !== null && input.job === null && !input.forgotten
  return { running, awaiting, busy: input.submitting || running || awaiting }
}

/** seconds as the panel writes them: "8 s", "1 min 05 s" */
export function formatSeconds(seconds: number): string {
  const whole = Math.floor(seconds)
  if (whole < 60) return `${String(whole)} s`
  const s = whole % 60
  return `${String(Math.floor(whole / 60))} min ${s < 10 ? '0' : ''}${String(s)} s`
}

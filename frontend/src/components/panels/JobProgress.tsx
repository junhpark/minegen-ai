import { useEffect, useState } from 'react'
import type { JobRecord } from '@/types/scene'
import { formatSeconds, jobProgressView } from '@/components/panels/jobProgressView'
import { tr } from '@/i18n/t'

/** the present, re-read once a second while `active` (for the elapsed time) */
function useNowMs(active: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [active])
  return now
}

/**
 * Progress readout of one asynchronous job (acceptance A1). Display only —
 * what it says is decided in `jobProgressView`:
 *  - the job is named by its KIND (a mesh sweep is never "generating decline");
 *  - a stepped job shows the step it is in, that step's own count and the
 *    unit in work; a step that cannot be counted shows no fraction and an
 *    indeterminate bar;
 *  - a running job never reads 100 %;
 *  - the elapsed time and the time since the WORK last reported are the
 *    server's; `pollFailing` — the status check itself not answering — is a
 *    separate line and says nothing about the work.
 */
export function JobProgress({
  job,
  receivedAtMs,
  pollFailing = false,
}: {
  job: JobRecord
  /** when this record arrived (`useQuery().dataUpdatedAt`); absent: now */
  receivedAtMs?: number
  /** the status check is failing and being retried */
  pollFailing?: boolean
}) {
  const running = job.status === 'QUEUED' || job.status === 'RUNNING'
  const now = useNowMs(running)
  const view = jobProgressView(job, receivedAtMs ?? now, now)
  const p = job.progress
  const color =
    view.state === 'FAILED' ? 'bg-danger' : view.state === 'SUCCEEDED' ? 'bg-ore' : 'bg-lamp'
  const heading =
    view.state === 'WAITING'
      ? `${tr('Waiting to start')} · ${tr(view.title)}`
      : view.state === 'RUNNING'
        ? tr(view.title)
        : view.state === 'SUCCEEDED'
          ? tr('The server finished the job')
          : tr('The job failed')
  const indeterminate = running && view.percent === null
  return (
    <div
      className="readout mt-2 text-[11px]"
      data-testid="job-progress"
      data-job-state={view.state}
      data-job-kind={job.kind}
      data-job-step={view.step ? (p.step ?? '') : ''}
    >
      <div aria-live="polite">
        <div className="flex justify-between text-chalk-dim">
          <span className="plate">{heading}</span>
          <span data-testid="job-progress-percent">
            {view.percent !== null ? `${String(view.percent)} %` : ''}
          </span>
        </div>
        <div
          className="mt-1 h-2 w-full overflow-hidden rounded-sm bg-rock-700"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={view.percent ?? undefined}
        >
          <div
            className={`h-full ${color} ${
              indeterminate ? 'w-full animate-pulse opacity-40' : 'transition-[width] duration-300'
            }`}
            style={indeterminate ? undefined : { width: `${String(view.percent ?? 0)}%` }}
          />
        </div>
        {view.step ? (
          <div className="mt-1 text-chalk-dim" data-testid="job-progress-step">
            <div>
              {tr('Step {index} of {count}', {
                index: view.step.index,
                count: view.step.count,
              })}
              {' · '}
              {tr(view.step.label)}
            </div>
            {view.step.total !== null && view.step.done !== null ? (
              <div>
                {tr('{done} of {total} {unit} done', {
                  done: view.step.done,
                  total: view.step.total,
                  unit: tr(view.step.unit ?? 'units'),
                })}
                {running && view.step.current ? (
                  <span className="text-mute">
                    {' · '}
                    {tr('working on {id}', { id: view.step.current })}
                  </span>
                ) : null}
              </div>
            ) : running ? (
              <div className="text-mute">{tr('This step has no count; the time is shown.')}</div>
            ) : null}
          </div>
        ) : (
          <div className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-chalk-dim">
            <span className="text-mute">{tr('Level')}</span>
            <span>
              {p.level ?? '–'} / {p.total_levels ?? '–'} {p.level_id ? `(${p.level_id})` : ''}
            </span>
            <span className="text-mute">{tr('Candidate')}</span>
            <span>
              {p.candidate ?? '–'} / {p.total_candidates ?? '–'}{' '}
              {p.candidate_status ? <span className="text-mute">{p.candidate_status}</span> : null}
            </span>
            <span className="text-mute">{tr('Expanded')}</span>
            <span>{(p.expanded_states ?? 0).toLocaleString()} states</span>
          </div>
        )}
        {pollFailing ? (
          <div className="mt-1 text-warn" role="status" data-testid="job-progress-poll-failing">
            {tr(
              'The status check is not answering and is being retried. This says nothing about the job: it may still be running.',
            )}
          </div>
        ) : null}
        {job.error ? (
          <div className="mt-1 text-danger" role="alert">
            {job.error.code ? `${job.error.code}: ` : ''}
            {job.error.message}
          </div>
        ) : null}
      </div>
      {view.elapsedSeconds !== null ? (
        <div className="mt-1 text-mute" data-testid="job-progress-time">
          {tr('Elapsed {time}', { time: formatSeconds(view.elapsedSeconds) })}
          {view.sinceProgressSeconds !== null
            ? ` · ${tr('last progress from the server {time} ago', {
                time: formatSeconds(view.sinceProgressSeconds),
              })}`
            : ''}
        </div>
      ) : null}
    </div>
  )
}

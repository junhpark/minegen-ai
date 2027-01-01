import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, ApiError } from '@/api/client'
import { jobFollowState } from '@/components/panels/jobProgressView'
import { useJobPoll } from '@/components/panels/useJobPoll'
import { useScenarioStore, type DesignJobKind } from '@/stores/scenarioStore'
import type { JobRecord, JobSubmission } from '@/types/scene'

/**
 * Acceptance A1 — one asynchronous excavation-mesh job of the open mine:
 * submit, follow, and the three ways a job can be NOT followed that used to
 * look like a frozen bar or a second submission:
 *
 *  - ALREADY RUNNING. The server runs one job per mine. A submission refused
 *    for that reason adopts the running job when it is this kind of job —
 *    the panel follows it instead of reporting an error — and says which job
 *    is in the way when it is another kind.
 *  - THE ID WAS LOST (the page was reloaded while the job ran): with no id in
 *    the store, the jobs of the mine are asked for once and a running job of
 *    this kind is adopted.
 *  - THE SERVER FORGOT THE JOB (it was restarted; the registry is in memory):
 *    the status check answers 404. Following stops, `lost` is set, and the
 *    panel offers to read the server's current artifact — which is a
 *    different action from generating again.
 *
 * `pollFailing` is the status check not answering for any other reason; the
 * check keeps being retried and the job is not declared anything.
 *
 * `awaiting` is a job that was submitted (or adopted) whose status has not
 * been read once. It IS being followed: until the first answer the panel
 * knows nothing that would allow another submission, so it counts as busy —
 * also when that first answer does not come.
 */
export function useMeshJob(
  kind: Extract<DesignJobKind, 'tunnel' | 'developmentMesh'>,
  backendKind: 'MESH' | 'DEVELOPMENT_MESH',
  submit: (scenarioId: string) => Promise<JobSubmission>,
) {
  const scenarioId = useScenarioStore((s) => s.scene?.scenarioId ?? null)
  const epoch = useScenarioStore((s) => s.epoch)
  const jobId = useScenarioStore((s) => s.jobs[kind])
  const setJob = useScenarioStore((s) => s.setJob)
  // `lost` belongs to the mine it happened in (the epoch), never to the next
  const [lostAt, setLostAt] = useState<number | null>(null)
  const lost = lostAt === epoch

  const start = useMutation({
    mutationFn: async () => {
      if (scenarioId === null) throw new Error('open a mine first')
      const started = epoch
      try {
        const job = await submit(scenarioId)
        setJob(kind, job.jobId, started)
      } catch (error) {
        const running =
          error instanceof ApiError && error.code === 'JOB_ALREADY_RUNNING'
            ? error.detail?.jobId
            : null
        if (typeof running !== 'string') throw error
        const record = await api.getJob(running)
        if (record.kind !== backendKind) {
          throw new Error(
            `JOB_ALREADY_RUNNING: another job of this mine is still running (${record.kind}); this one starts when it has ended`,
            { cause: error },
          )
        }
        // the same kind of job is already running for this mine: follow it
        setJob(kind, running, started)
      }
      setLostAt(null)
    },
  })

  // no id in the store: is a job of this kind running for the mine anyway?
  const known = useQuery({
    queryKey: ['jobs-of-mine', kind, epoch, scenarioId],
    queryFn: () => api.listJobs(scenarioId ?? ''),
    enabled: scenarioId !== null && jobId === null && !lost,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: false,
  })
  useEffect(() => {
    if (jobId !== null || !known.data) return
    const running = known.data.find(
      (j) => j.kind === backendKind && (j.status === 'QUEUED' || j.status === 'RUNNING'),
    )
    if (running) setJob(kind, running.jobId, epoch)
  }, [known.data, jobId, backendKind, kind, epoch, setJob])

  const poll = useJobPoll(kind, jobId, epoch, 400)
  const forgotten = poll.error instanceof ApiError && poll.error.code === 'JOB_NOT_FOUND'
  useEffect(() => {
    if (!forgotten) return
    setJob(kind, null, epoch)
    setLostAt(epoch)
  }, [forgotten, kind, epoch, setJob])

  const job: JobRecord | null = poll.data ?? null
  const { running, awaiting, busy } = jobFollowState({
    submitting: start.isPending,
    jobId,
    job,
    forgotten,
  })
  return {
    job,
    running,
    busy,
    /** submitted, and no status of it has been read yet */
    awaiting,
    start: () => start.mutate(),
    startPending: start.isPending,
    error: start.error,
    lost,
    dismissLost: () => setLostAt(null),
    /** the status check is failing (and being retried) while the job is followed */
    pollFailing: jobId !== null && !forgotten && (poll.isError || poll.failureCount > 0),
    receivedAtMs: poll.dataUpdatedAt > 0 ? poll.dataUpdatedAt : undefined,
  }
}

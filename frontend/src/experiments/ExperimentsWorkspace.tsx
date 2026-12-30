/**
 * Phase 24D (rule 238) — the Experiments workspace: the kept experiments
 * (of the open mine, or of every mine when none is open), defining a new
 * one, running it, and comparing the cases of a run.
 *
 * This is the ONE container of `experiments/`: every request of the
 * workspace is made here, under query keys that begin with `experiments`
 * and that no other view reads. The workspace reads the open mine's
 * identity and nothing else of the application's state — it never replaces
 * the scenario, never moves the baseline 4D, never writes a cache another
 * view reads, and persists nothing in the browser (FE-02). What it shows is
 * what the backend stored: an experiment stays readable after its mine has
 * changed or is gone.
 *
 * Requests that MAKE something (keep the inputs, register a run) carry an
 * `Idempotency-Key`: sending the same request again after a lost answer
 * uses the same key, so nothing is made twice; a different request is a new
 * key. An answer for something the person has since left is never shown in
 * its place — results are read under the key of what they belong to.
 */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { api, ApiError } from '@/api/client'
import { tr } from '@/i18n/t'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useViewerStore } from '@/stores/viewerStore'
import type { ExperimentRequest } from '@/types/experiments'
import { saveFile } from '@/utils/download'
import { INITIAL_COMPARE, type CompareState } from './compareState'
import {
  draftReducer,
  INITIAL_DRAFT,
  prepared,
  RequestKeys,
  type CandidateCheck,
  type MineCheck,
} from './draft'
import { ExperimentDetailBody, type ActionProblem } from './ExperimentDetail'
import { HistoryBody } from './History'
import {
  defaultSelection,
  isTerminal,
  layoutOf,
  mayResend,
  newRequestKey,
  pollDelayMs,
  rowsOf,
  type Layout,
} from './model'
import { NewExperimentBody } from './NewExperiment'
import { useExperimentSession } from './session'
import { Button, Notice } from './parts'

const PAGE = 25

function problemOf(error: unknown, action: ActionProblem['action']): ActionProblem {
  if (error instanceof ApiError) return { code: error.code, message: error.message, action }
  return {
    code: 'NO_ANSWER',
    message: error instanceof Error ? error.message : String(error),
    action,
  }
}

/** a request that was answered is over; one that was not may be sent again as it was */
function settleUnlessResendable(keys: RequestKeys, error: unknown): void {
  if (!mayResend(error instanceof ApiError ? error.status : null)) keys.settle()
}

/** the width of the workspace's own box */
function useBoxWidth(): [(element: HTMLElement | null) => void, number | null] {
  const [width, setWidth] = useState<number | null>(null)
  const observer = useRef<ResizeObserver | null>(null)
  const attach = useCallback((element: HTMLElement | null) => {
    observer.current?.disconnect()
    observer.current = null
    if (element === null || typeof ResizeObserver === 'undefined') return
    observer.current = new ResizeObserver((entries) => {
      const box = entries[0]?.contentRect.width
      if (box !== undefined) setWidth(Math.round(box))
    })
    observer.current.observe(element)
    setWidth(Math.round(element.getBoundingClientRect().width))
  }, [])
  return [attach, width]
}

function pageVisible(): boolean {
  return typeof document === 'undefined' || document.visibilityState === 'visible'
}

export function ExperimentsWorkspace() {
  const active = useViewerStore((s) => s.mode === 'ANALYSIS' && s.analysisTab === 'EXPERIMENTS')
  const mineId = useScenarioStore((s) => s.scenario?.id ?? null)
  const mineName = useScenarioStore((s) => s.scenario?.name ?? null)
  const demo = useScenarioStore((s) => s.demo !== null)
  const mineMethod = useScenarioStore((s) => s.scenario?.mining.method ?? null)
  const qc = useQueryClient()
  const [attach, width] = useBoxWidth()
  const layout: Layout = layoutOf(width ?? 1180)

  // which experiment and run are open outlives this component (it is unmounted
  // when the Analysis step is left): identifiers only, in memory only
  const scope = useExperimentSession((x) => x.scope)
  const setScope = useExperimentSession((x) => x.setScope)
  const openId = useExperimentSession((x) => x.openId)
  const chosenRunId = useExperimentSession((x) => x.runId)
  const openExperiment = useExperimentSession((x) => x.open)
  const setChosenRunId = useExperimentSession((x) => x.chooseRun)
  /** the run this page registered last, until the experiment lists it */
  const [registered, setRegistered] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [historySearch, setHistorySearch] = useState('')
  const [compare, setCompare] = useState<CompareState>(INITIAL_COMPARE)
  const [problem, setProblem] = useState<ActionProblem | null>(null)
  const [wizardProblem, setWizardProblem] = useState<ActionProblem | null>(null)
  const [draft, dispatch] = useReducer(draftReducer, INITIAL_DRAFT)
  const [createKeys] = useState(() => new RequestKeys(newRequestKey))
  const [runKeys] = useState(() => new RequestKeys(newRequestKey))

  // what the person is looking at NOW — an answer for anything else is not shown in its place
  const openRef = useRef<string | null>(openId)
  openRef.current = openId
  const mineRef = useRef<string | null>(mineId)
  mineRef.current = mineId

  // -- the kept experiments ------------------------------------------------- //
  const listed = mineId !== null && scope === 'MINE' ? mineId : null
  const history = useInfiniteQuery({
    queryKey: ['experiments', 'list', listed ?? '*'],
    queryFn: ({ pageParam }) =>
      api.listExperiments({
        limit: PAGE,
        ...(listed === null ? {} : { scenarioId: listed }),
        ...(pageParam === null ? {} : { cursor: pageParam }),
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor,
    enabled: active,
    retry: false,
  })
  const items = history.data?.pages.flatMap((page) => page.items) ?? []

  // -- the open experiment and its run --------------------------------------- //
  const experiment = useQuery({
    queryKey: ['experiments', 'one', openId],
    queryFn: () => api.getExperiment(openId ?? ''),
    enabled: active && openId !== null,
    retry: false,
  })
  const runs = experiment.data?.runs ?? []
  // the runs are listed oldest first: without a choice the newest is open
  const runId =
    chosenRunId !== null && runs.some((r) => r.runId === chosenRunId)
      ? chosenRunId
      : (runs[runs.length - 1]?.runId ?? null)
  const run = useQuery({
    queryKey: ['experiments', 'run', openId, runId],
    queryFn: () => api.getExperimentRun(openId ?? '', runId ?? ''),
    enabled: active && openId !== null && runId !== null,
    retry: false,
    // a run that has not ended is asked for again: quick at first, slower as
    // it goes on, much slower while the tab is hidden, never once it has ended
    refetchInterval: (query) =>
      pollDelayMs(
        query.state.data?.status,
        query.state.dataUpdateCount + query.state.errorUpdateCount,
        pageVisible(),
      ),
    refetchIntervalInBackground: true,
  })
  const runData = run.data !== undefined && run.data.runId === runId ? run.data : null
  const runStatus = runData?.status ?? null
  const runEnded = runStatus !== null && isTerminal(runStatus)

  // a run that has ENDED changed what the experiment and the list say about it
  const endedRef = useRef<string | null>(null)
  useEffect(() => {
    if (!runEnded || runId === null || endedRef.current === runId) return
    endedRef.current = runId
    void qc.invalidateQueries({ queryKey: ['experiments', 'one', openId] })
    void qc.invalidateQueries({ queryKey: ['experiments', 'list'] })
  }, [runEnded, runId, openId, qc])

  // A comparison opens on a row; another run is another comparison. Until the
  // person chooses a row, the open row follows the run (while it runs, the row
  // the baseline is compared with has no number yet); a row the person chose
  // is never taken from them.
  const firstCase = runData === null ? null : defaultSelection(rowsOf(runData))
  const comparedRef = useRef<string | null>(null)
  const choseRef = useRef(false)
  useEffect(() => {
    if (runData === null) return
    if (runId !== comparedRef.current) {
      comparedRef.current = runId
      choseRef.current = false
      setCompare((state) => ({
        ...INITIAL_COMPARE,
        detail: state.detail,
        selectedCaseId: firstCase,
      }))
    } else if (!choseRef.current && compare.selectedCaseId !== firstCase) {
      setCompare((state) => ({ ...state, selectedCaseId: firstCase }))
    }
  }, [runId, runData, firstCase, compare.selectedCaseId])

  // -- a new experiment ------------------------------------------------------ //
  const wizard = active && creating && mineId !== null && !demo
  const analysis = useQuery({
    queryKey: ['experiments', 'mine', mineId],
    queryFn: () => api.getAnalysis(mineId ?? ''),
    enabled: wizard,
    retry: false,
    staleTime: 0,
    gcTime: 0,
  })
  const candidates = useQuery({
    queryKey: ['experiments', 'candidates', mineId],
    queryFn: () => api.getDesignCandidates(mineId ?? ''),
    enabled: wizard,
    retry: false,
    staleTime: 0,
    gcTime: 0,
  })
  // another mine is another draft
  useEffect(() => {
    dispatch({ type: 'RESET' })
    setWizardProblem(null)
  }, [mineId])

  const unread = { method: mineMethod, sources: null, economics: null, currency: null }
  const mine: MineCheck =
    mineId === null
      ? { ...unread, state: 'NONE', id: null, name: null, method: null, problem: null }
      : demo
        ? { ...unread, state: 'DEMO', id: mineId, name: mineName, problem: null }
        : analysis.data !== undefined
          ? {
              state: 'READY',
              id: mineId,
              name: mineName,
              method: mineMethod,
              sources: analysis.data.sources,
              economics: analysis.data.economics.availability,
              currency: analysis.data.economics.currencyCode,
              problem: null,
            }
          : {
              ...unread,
              state: analysis.isError ? 'FAILED' : 'PENDING',
              id: mineId,
              name: mineName,
              problem: analysis.isError ? problemText(analysis.error) : null,
            }
  const candidateCheck: CandidateCheck = {
    state:
      candidates.data !== undefined
        ? 'READY'
        : candidates.isError
          ? 'FAILED'
          : wizard
            ? 'PENDING'
            : 'IDLE',
    view: candidates.data ?? null,
    problem: candidates.isError ? problemText(candidates.error) : null,
  }

  const create = useMutation({
    mutationFn: (v: { scenarioId: string; request: ExperimentRequest }) =>
      api.postExperiment(v.scenarioId, v.request, createKeys.keyFor(v)),
    onSuccess: ({ payload }, v) => {
      createKeys.settle()
      void qc.invalidateQueries({ queryKey: ['experiments', 'list'] })
      // the answer of a request made on a mine the person has since left opens nothing
      if (mineRef.current !== v.scenarioId) return
      setWizardProblem(null)
      setCreating(false)
      dispatch({ type: 'RESET' })
      setProblem(null)
      openExperiment(payload.experimentId)
    },
    onError: (error) => {
      settleUnlessResendable(createKeys, error)
      setWizardProblem(problemOf(error, 'RUN'))
      // the mine is not what was read here: it is read again, and what is
      // kept next is another request (another body, another key)
      if (error instanceof ApiError && error.code === 'READ_SNAPSHOT_CHANGED') {
        void qc.invalidateQueries({ queryKey: ['experiments', 'mine'] })
        void qc.invalidateQueries({ queryKey: ['experiments', 'candidates'] })
      }
    },
  })
  const freeze = () => {
    const made = prepared(draft, mine.sources, candidateCheck.view)
    if (made.request === null || mineId === null) return
    setWizardProblem(null)
    create.mutate({ scenarioId: mineId, request: made.request })
  }

  // -- running ---------------------------------------------------------------- //
  const startRun = useMutation({
    mutationFn: (v: { experimentId: string; body: { retryOf?: string } }) =>
      api.postExperimentRun(v.experimentId, v.body, runKeys.keyFor(v)),
    onSuccess: ({ payload }, v) => {
      runKeys.settle()
      void qc.invalidateQueries({ queryKey: ['experiments', 'one', v.experimentId] })
      void qc.invalidateQueries({ queryKey: ['experiments', 'list'] })
      if (openRef.current !== v.experimentId) return
      setProblem(null)
      // no second run is offered until the experiment itself lists this one
      setRegistered(payload.runId)
      setChosenRunId(payload.runId)
    },
    onError: (error, v) => {
      settleUnlessResendable(runKeys, error)
      if (openRef.current === v.experimentId) setProblem(problemOf(error, 'RUN'))
    },
  })
  const cancelRun = useMutation({
    mutationFn: (v: { experimentId: string; runId: string }) =>
      api.postExperimentRunCancel(v.experimentId, v.runId),
    onSuccess: (_payload, v) => {
      if (openRef.current === v.experimentId) setProblem(null)
    },
    onError: (error, v) => {
      if (openRef.current === v.experimentId) setProblem(problemOf(error, 'CANCEL'))
    },
    // what the run IS is read from the run, under the run's own key
    onSettled: (_payload, _error, v) =>
      qc.invalidateQueries({ queryKey: ['experiments', 'run', v.experimentId, v.runId] }),
  })
  const exportRun = useMutation({
    mutationFn: (v: { experimentId: string; runId: string; format: 'csv' | 'json' }) =>
      api.getExperimentRunExport(v.experimentId, v.runId, v.format),
    onSuccess: (file, v) => {
      saveFile(file.blob, file.filename)
      if (openRef.current === v.experimentId) setProblem(null)
    },
    onError: (error, v) => {
      if (openRef.current === v.experimentId) setProblem(problemOf(error, 'EXPORT'))
    },
  })

  const open = (experimentId: string) => {
    setCreating(false)
    setHistoryOpen(false)
    setProblem(null)
    openExperiment(experimentId)
  }
  const newBlocked =
    mineId === null
      ? 'Open a mine to define an experiment on it.'
      : demo
        ? 'A demo mine is read-only: no experiment is defined on it.'
        : null

  const historyPane = (
    <HistoryBody
      items={items}
      mine={mineId === null ? null : { id: mineId, name: mineName ?? mineId }}
      scope={scope}
      onScope={setScope}
      selectedId={creating ? null : openId}
      onOpen={open}
      onNew={() => {
        setHistoryOpen(false)
        setWizardProblem(null)
        setCreating(true)
      }}
      newBlocked={newBlocked}
      hasMore={history.hasNextPage}
      onMore={() => void history.fetchNextPage()}
      pending={history.isPending && active}
      loadingMore={history.isFetchingNextPage}
      problem={history.isError ? problemText(history.error) : null}
      emphasiseNew={!creating && openId === null}
      search={historySearch}
      onSearch={setHistorySearch}
    />
  )

  const main = creating ? (
    <NewExperimentBody
      draft={draft}
      dispatch={dispatch}
      mine={mine}
      candidates={candidateCheck}
      onFreeze={freeze}
      freezing={create.isPending}
      problem={wizardProblem}
      onClose={() => setCreating(false)}
    />
  ) : openId === null ? (
    <p
      className="px-1 py-6 text-[12px] leading-relaxed text-chalk-dim"
      data-testid="experiments-nothing-open"
    >
      {tr(
        'An experiment evaluates several cases on ONE kept copy of a mine and keeps the results. Open a kept experiment from the list, or define a new one.',
      )}
    </p>
  ) : experiment.data !== undefined && experiment.data.experimentId === openId ? (
    <ExperimentDetailBody
      experiment={experiment.data}
      run={runData}
      runId={runId}
      runPending={run.isPending}
      onSelectRun={(id) => {
        setProblem(null)
        setChosenRunId(id)
      }}
      onStartRun={() => {
        const retry =
          runData !== null && isTerminal(runData.status) && runData.status !== 'SUCCEEDED'
        startRun.mutate({
          experimentId: openId,
          body: retry && runData !== null ? { retryOf: runData.runId } : {},
        })
      }}
      onCancelRun={() => {
        if (runId !== null) cancelRun.mutate({ experimentId: openId, runId })
      }}
      onExport={(format) => {
        if (runId !== null) exportRun.mutate({ experimentId: openId, runId, format })
      }}
      starting={
        startRun.isPending || (registered !== null && !runs.some((r) => r.runId === registered))
      }
      cancelling={cancelRun.isPending}
      exporting={exportRun.isPending}
      problem={problem ?? (run.isError ? problemOf(run.error, 'LOAD') : null)}
      compare={compare}
      onCompare={(patch) => {
        if (patch.selectedCaseId !== undefined) choseRef.current = true
        setCompare((state) => ({ ...state, ...patch }))
      }}
      layout={layout}
    />
  ) : experiment.isError ? (
    <Notice tone="danger" testId="experiment-load-problem">
      {problemText(experiment.error)}
    </Notice>
  ) : (
    <p className="px-1 py-3 text-[11.5px] text-mute">{tr('Loading…')}</p>
  )

  return (
    <section
      ref={attach}
      hidden={!active}
      className="relative px-4 py-3"
      data-testid="experiments-workspace"
      data-layout={layout}
      data-active={active}
      aria-label={tr('Experiments')}
    >
      {layout === 'WIDE' ? (
        <div className="grid grid-cols-[210px_minmax(0,1fr)] items-start gap-4">
          {historyPane}
          <div className="min-w-0">{main}</div>
        </div>
      ) : (
        <div className="flex min-w-0 flex-col gap-3">
          <div>
            <Button onClick={() => setHistoryOpen(true)} testId="experiments-history-open">
              {tr('Experiment history')}
            </Button>
          </div>
          <div className="min-w-0">{main}</div>
          {historyOpen ? (
            <div
              role="dialog"
              aria-label={tr('Experiment history')}
              className="fixed inset-y-0 left-0 z-30 w-[min(300px,92vw)] overflow-y-auto border-r border-rock-600 bg-rock-800 p-3 shadow-2xl"
              data-testid="experiments-history-drawer"
              onKeyDown={(event) => {
                if (event.key === 'Escape') setHistoryOpen(false)
              }}
            >
              <div className="mb-2 flex justify-end">
                <Button onClick={() => setHistoryOpen(false)} testId="experiments-history-close">
                  {tr('Close')}
                </Button>
              </div>
              {historyPane}
            </div>
          ) : null}
        </div>
      )}
      <StatusLine
        checkedAt={Math.max(history.dataUpdatedAt, experiment.dataUpdatedAt, run.dataUpdatedAt)}
        unanswered={[history, experiment, run].some(
          (query) => query.isError && !(query.error instanceof ApiError),
        )}
        refreshing={history.isFetching || experiment.isFetching || run.isFetching}
        onRefresh={() => void qc.invalidateQueries({ queryKey: ['experiments'] })}
      />
    </section>
  )
}

/** when the server was last heard from, whether it answered, and asking again
 * by hand. The rows shown of the rows in all are said by the table itself. */
function StatusLine(p: {
  checkedAt: number
  unanswered: boolean
  refreshing: boolean
  onRefresh: () => void
}) {
  const offline = typeof navigator !== 'undefined' && !navigator.onLine
  return (
    <footer
      className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-rock-700 pt-2"
      data-testid="experiments-status"
      data-unanswered={p.unanswered || offline}
    >
      <p className="text-[10.5px] text-mute" role="status">
        {p.checkedAt > 0
          ? tr('Last answer from the server: {time}', {
              time: new Date(p.checkedAt).toLocaleTimeString(),
            })
          : tr('The server has not answered yet.')}
        {p.unanswered || offline
          ? ` · ${tr(
              offline
                ? 'This browser is offline; what is shown is the last answer.'
                : 'The last request was not answered; what is shown is the last answer.',
            )}`
          : ''}
      </p>
      <Button onClick={p.onRefresh} disabled={p.refreshing} testId="experiments-refresh">
        {tr(p.refreshing ? 'Asking…' : 'Ask the server again')}
      </Button>
    </footer>
  )
}

function problemText(error: unknown): string {
  if (error instanceof ApiError) return `${error.code}: ${error.message}`
  return error instanceof Error ? error.message : String(error)
}

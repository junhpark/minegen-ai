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
  awaitsListing,
  defaultSelection,
  isTerminal,
  layoutOf,
  mayResend,
  newRequestKey,
  pollDelayMs,
  rowsOf,
  type Layout,
  type RegisteredRun,
} from './model'
import { NewExperimentBody } from './NewExperiment'
import {
  answersQuestion,
  INITIAL_OBJECTIVES,
  objectivesFilename,
  objectivesKey,
  objectivesWhileRun,
  questionOf,
  type ObjectivesState,
} from './objectives'
import type { ObjectivesProblem, ObjectivesProps } from './ObjectivesView'
import { useExperimentSession } from './session'
import { Button, Drawer, Notice } from './parts'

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

/** the server ANSWERED, and the answer is a refusal (not: it did not answer) */
function refusedBy(error: unknown): boolean {
  return error instanceof ApiError && !mayResend(error.status)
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
  /** the run this page registered last — in WHICH experiment — until that experiment lists it */
  const [registered, setRegistered] = useState<RegisteredRun | null>(null)
  const [creating, setCreating] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [historySearch, setHistorySearch] = useState('')
  const [compare, setCompare] = useState<CompareState>(INITIAL_COMPARE)
  const [objectives, setObjectives] = useState<ObjectivesState>(INITIAL_OBJECTIVES)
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
  /** the run that is open: it is asked for under its own key */
  const shownRunRef = useRef<string | null>(null)
  const experiment = useQuery({
    queryKey: ['experiments', 'one', openId],
    queryFn: () => api.getExperiment(openId ?? ''),
    enabled: active && openId !== null,
    retry: false,
    // A run that is going and is NOT the open one is followed by nothing else
    // (an earlier run is being looked at while a new one runs): the experiment
    // is asked again until it says that run has ended. The open run needs no
    // such asking — its own end re-reads the experiment (below).
    refetchInterval: (query) =>
      (query.state.data?.runs ?? []).some(
        (r) => !isTerminal(r.status) && r.runId !== shownRunRef.current,
      )
        ? pollDelayMs(
            undefined,
            query.state.dataUpdateCount + query.state.errorUpdateCount,
            pageVisible(),
            refusedBy(query.state.error),
          )
        : false,
    refetchIntervalInBackground: true,
  })
  const runs = experiment.data?.runs ?? []
  // the runs are listed oldest first: without a choice the newest is open
  const runId =
    chosenRunId !== null && runs.some((r) => r.runId === chosenRunId)
      ? chosenRunId
      : (runs[runs.length - 1]?.runId ?? null)
  shownRunRef.current = runId
  const run = useQuery({
    queryKey: ['experiments', 'run', openId, runId],
    queryFn: () => api.getExperimentRun(openId ?? '', runId ?? ''),
    enabled: active && openId !== null && runId !== null,
    retry: false,
    // a run that has not ended is asked for again: quick at first, slower as
    // it goes on, much slower while the tab is hidden, never once it has ended
    // — and not again and again once the server has refused to give it
    refetchInterval: (query) =>
      pollDelayMs(
        query.state.data?.status,
        query.state.dataUpdateCount + query.state.errorUpdateCount,
        pageVisible(),
        refusedBy(query.state.error),
      ),
    refetchIntervalInBackground: true,
  })
  const runData = run.data !== undefined && run.data.runId === runId ? run.data : null
  const runStatus = runData?.status ?? null
  const runEnded = runStatus !== null && isTerminal(runStatus)

  // -- two objectives over the open run (Phase 24E) ---------------------------- //
  // Asked for only while the person has that view open, and only of a run that
  // has ended. The key is the whole question — the experiment, the run, the
  // axes in their order, each condition and its value — so an answer is read
  // under what it answers and under nothing else: another run, another axis or
  // another bound is another key, and its answer (however late it arrives) is
  // never shown here. Nothing is kept once the question is left (`gcTime: 0`),
  // and an ended run is not asked about again and again.
  const question = objectives.applied
  const objectivesAsked = active && objectives.open && openId !== null && runId !== null && runEnded
  const objectivesQuery = useQuery({
    queryKey: objectivesKey(openId, runId, question),
    queryFn: () => api.getExperimentRunObjectives(openId ?? '', runId ?? '', question),
    enabled: objectivesAsked,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    refetchInterval: false,
  })
  // What is shown as the answer: the last answer to THIS question — and only
  // while the last asking did not fail (an earlier answer is not the current
  // one once the server has refused or not answered), and only when the
  // answer itself says it is of this run and this question.
  const objectivesAnswer =
    objectivesAsked &&
    objectivesQuery.data !== undefined &&
    !objectivesQuery.isError &&
    answersQuestion(objectivesQuery.data.view, openId, runId, question)
      ? objectivesQuery.data
      : null
  const objectivesProblem: ObjectivesProblem | null =
    !objectivesAsked || !objectivesQuery.isError || objectivesQuery.isFetching
      ? null
      : objectivesQuery.error instanceof ApiError
        ? {
            code: objectivesQuery.error.code,
            message: objectivesQuery.error.message,
            reasonCode:
              typeof objectivesQuery.error.detail?.reasonCode === 'string'
                ? objectivesQuery.error.detail.reasonCode
                : null,
          }
        : {
            code: 'NO_ANSWER',
            message:
              objectivesQuery.error instanceof Error
                ? objectivesQuery.error.message
                : String(objectivesQuery.error),
            reasonCode: null,
          }

  // The comparison of objectives is open because someone opened it, on a run
  // that has ended. A run that is still going closes it — so that when that
  // run ends nothing opens, and nothing is asked, by itself.
  useEffect(() => {
    setObjectives((state) => objectivesWhileRun(state, runData === null ? null : runEnded))
  }, [runData, runEnded, objectives.open])

  // a run that has ENDED changed what the experiment and the list say about it
  const endedRef = useRef<string | null>(null)
  useEffect(() => {
    if (!runEnded || runId === null || endedRef.current === runId) return
    endedRef.current = runId
    void qc.invalidateQueries({ queryKey: ['experiments', 'one', openId] })
    void qc.invalidateQueries({ queryKey: ['experiments', 'list'] })
  }, [runEnded, runId, openId, qc])

  // what the experiment says of its runs changed while it was open (a run that
  // is not the open one has ended): the history says the same
  const runsSignature = runs.map((r) => `${r.runId}:${r.status}`).join('|')
  const runsSeenRef = useRef<{ experimentId: string; signature: string } | null>(null)
  const experimentShown = experiment.data?.experimentId ?? null
  useEffect(() => {
    if (experimentShown === null || experimentShown !== openId) return
    const seen = runsSeenRef.current
    runsSeenRef.current = { experimentId: experimentShown, signature: runsSignature }
    if (
      seen !== null &&
      seen.experimentId === experimentShown &&
      seen.signature !== runsSignature
    ) {
      void qc.invalidateQueries({ queryKey: ['experiments', 'list'] })
    }
  }, [experimentShown, openId, runsSignature, qc])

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
      // another run is another comparison of objectives too: the question
      // stays, what was selected and listed in the other run does not
      setObjectives((state) => ({
        ...state,
        selectedCaseId: null,
        pairCaseId: null,
        filter: 'ALL',
        sort: 'ORDER',
        search: '',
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
      // another experiment: nothing of the comparison of objectives that was
      // open — its view, its axes, its conditions — is carried into this one
      setObjectives(INITIAL_OBJECTIVES)
      openExperiment(payload.experimentId)
    },
    onError: (error, v) => {
      settleUnlessResendable(createKeys, error)
      // the refusal of a request made on a mine the person has since left is
      // not shown in the wizard of another mine
      if (mineRef.current !== v.scenarioId) return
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
    // `after` is the newest run the page knew when the run was asked for. It is
    // not sent: it makes "the next run after R" another request than "the next
    // run after nothing", so a key whose answer was lost is never used for a
    // run the person asks for once they have seen the run that key made.
    mutationFn: (v: { experimentId: string; body: { retryOf?: string }; after: string | null }) =>
      api.postExperimentRun(v.experimentId, v.body, runKeys.keyFor(v)),
    onSuccess: ({ payload }, v) => {
      runKeys.settle()
      void qc.invalidateQueries({ queryKey: ['experiments', 'one', v.experimentId] })
      void qc.invalidateQueries({ queryKey: ['experiments', 'list'] })
      if (openRef.current !== v.experimentId) return
      setProblem(null)
      // a run that was just registered has no comparison of objectives: the
      // view that was open on another run is closed NOW — a run that is over
      // before it is first read must not find it open either
      setObjectives((state) => objectivesWhileRun(state, false))
      // no second run is offered until the experiment itself lists this one
      setRegistered({ experimentId: v.experimentId, runId: payload.runId })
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

  /** close the history drawer (the drawer itself gives the keyboard back to its opener) */
  const closeHistory = () => setHistoryOpen(false)
  const open = (experimentId: string) => {
    setCreating(false)
    setHistoryOpen(false)
    setProblem(null)
    if (experimentId !== openId) setObjectives(INITIAL_OBJECTIVES)
    openExperiment(experimentId)
  }
  const objectivesProps: ObjectivesProps | null =
    !objectives.open || openId === null || runId === null
      ? null
      : {
          experimentId: openId,
          runId,
          mineName: experiment.data?.snapshot.scenario.name ?? null,
          currency: experiment.data?.units.currency ?? null,
          answer: objectivesAnswer?.view ?? null,
          pending: objectivesAsked && objectivesQuery.isFetching && objectivesAnswer === null,
          refreshing: objectivesQuery.isFetching && objectivesAnswer !== null,
          problem: objectivesProblem,
          state: objectives,
          onChange: (patch) => setObjectives((state) => ({ ...state, ...patch })),
          // the form becomes the question that is asked — when it is one
          onApply: () =>
            setObjectives((state) => {
              const made = questionOf(state.form).question
              return made === null ? state : { ...state, applied: made, pairCaseId: null }
            }),
          // the two conditions are released; the axes stay as they are
          onResetConditions: () =>
            setObjectives((state) => ({
              ...state,
              form: { ...state.form, minNpvText: '', maxDayText: '' },
              applied: { ...state.applied, minPlanningNpv: null, maxFirstProductionDay: null },
              pairCaseId: null,
            })),
          // the file is the server's own answer to the applied question, byte for byte
          onSave: () => {
            if (objectivesAnswer === null) return
            saveFile(
              new Blob([objectivesAnswer.text], { type: 'application/json' }),
              objectivesFilename(openId, runId, question),
            )
          },
          onAsk: () => void objectivesQuery.refetch(),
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
      rereadProblem={refusedBy(experiment.error) ? problemText(experiment.error) : null}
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
          after: runs[runs.length - 1]?.runId ?? null,
        })
      }}
      onCancelRun={() => {
        if (runId !== null) cancelRun.mutate({ experimentId: openId, runId })
      }}
      onExport={(format) => {
        if (runId !== null) exportRun.mutate({ experimentId: openId, runId, format })
      }}
      starting={startRun.isPending || awaitsListing(registered, openId, runs)}
      cancelling={cancelRun.isPending}
      exporting={exportRun.isPending}
      problem={problem ?? (run.isError ? problemOf(run.error, 'LOAD') : null)}
      compare={compare}
      onCompare={(patch) => {
        if (patch.selectedCaseId !== undefined) choseRef.current = true
        setCompare((state) => ({ ...state, ...patch }))
      }}
      objectives={objectivesProps}
      onObjectivesOpen={(shown) => setObjectives((state) => ({ ...state, open: shown }))}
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
            <Drawer
              label={tr('Experiment history')}
              side="left"
              onClose={closeHistory}
              testId="experiments-history-drawer"
            >
              <div className="mb-2 flex justify-end">
                <Button onClick={closeHistory} testId="experiments-history-close">
                  {tr('Close')}
                </Button>
              </div>
              {historyPane}
            </Drawer>
          ) : null}
        </div>
      )}
      <StatusLine
        checkedAt={Math.max(
          history.dataUpdatedAt,
          experiment.dataUpdatedAt,
          run.dataUpdatedAt,
          objectivesAsked ? objectivesQuery.dataUpdatedAt : 0,
        )}
        unanswered={[history, experiment, run, ...(objectivesAsked ? [objectivesQuery] : [])].some(
          (query) => query.isError && !(query.error instanceof ApiError),
        )}
        refreshing={
          history.isFetching ||
          experiment.isFetching ||
          run.isFetching ||
          (objectivesAsked && objectivesQuery.isFetching)
        }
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

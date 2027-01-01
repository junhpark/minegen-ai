import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { api, ApiError } from '@/api/client'
import { useFillCycleCompareStore } from '@/stores/fillCycleCompareStore'
import { useFillCycleOfferStore } from '@/stores/fillCycleOfferStore'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useViewerStore } from '@/stores/viewerStore'
import type { FillCycleChoice } from '@/types/analysis'
import { assessmentKey } from './assessmentKey'
import { FillCycleComparisonBody } from './FillCycleComparisonBody'
import {
  compareOnScreen,
  handoffBlock,
  initialCompare,
  parseCompareDraft,
  resultFreshness,
  resultUnder,
  storedChoiceOf,
} from '@/stores/fillCycleCompare'
import { ScheduleFactsView, ScheduleMilestonesView } from './ScheduleFactsView'

const errorText = (err: unknown): string =>
  err instanceof ApiError
    ? `${err.code}: ${err.message}`
    : err instanceof Error
      ? err.message
      : String(err)

/**
 * Acceptance B1 — ONE read of the schedule facts for the mine on screen, keyed
 * like every analysis query (scenario epoch, scene identity, timeline and
 * economics revision), so the Overview and the Schedule tab read one cache
 * entry and a response of another scenario or revision never fills this one.
 */
function useScheduleFacts(enabled: boolean) {
  const scene = useScenarioStore((s) => s.scene)
  const scenarioDoc = useScenarioStore((s) => s.scenario)
  const epoch = useScenarioStore((s) => s.epoch)
  const scenarioId = scenarioDoc?.id ?? null
  // the SAME cache entry the Analysis container reads (one economics read)
  const config = useQuery({
    queryKey: ['economics-config', epoch, scenarioId],
    queryFn: () => api.getEconomicsConfig(scenarioId ?? ''),
    enabled: scenarioId !== null,
    retry: false,
  })
  const revision = config.data?.revision ?? null
  const timelineRevision = scene?.timeline?.sourceRevision ?? null
  const facts = useQuery({
    queryKey: [
      'schedule-facts',
      epoch,
      scenarioId,
      ...assessmentKey(scene),
      timelineRevision,
      revision,
    ],
    queryFn: () => api.getScheduleFacts(scenarioId ?? ''),
    enabled: scenarioId !== null && enabled,
    retry: false,
  })
  return { facts, scenarioDoc, scenarioId, epoch }
}

/** Analysis → Overview: the milestones of the stored schedule */
export function ScheduleMilestonesSection({ enabled }: { enabled: boolean }) {
  const { facts, scenarioId } = useScheduleFacts(enabled)
  if (scenarioId === null || !enabled) return null
  return (
    <ScheduleMilestonesView
      payload={facts.data ?? null}
      error={facts.error ? errorText(facts.error) : null}
      loading={facts.isPending}
    />
  )
}

/**
 * Acceptance B1 + B2 — Analysis → Schedule: the facts of the stored schedule
 * and, for a Cut & Fill mine, the fill-cycle comparison.
 *
 * The comparison is ONE explicit POST. Its answer lives in
 * `fillCycleCompareStore` only (memory, never persisted, never a cache entry
 * another view reads): the baseline schedule, the 4D view, the capacity
 * comparison, experiments and exports never see it. It is discarded as soon
 * as the scenario revision or the files of the stored schedule are no longer
 * the ones on screen, an answer that arrives after that is dropped, and a
 * cancelled request is both aborted and ignored.
 *
 * Applying is not done here. "Take the alternative to the method card" hands
 * the fill cycle over as an unapplied DRAFT of that card and opens it; the
 * card's own Apply (reset plan, confirmation, scenario PUT, regeneration) is
 * the one way a fill cycle changes. A demo is compared freely and never
 * handed over.
 */
export function ScheduleFactsSection({ enabled }: { enabled: boolean }) {
  const { facts, scenarioDoc, scenarioId, epoch } = useScheduleFacts(enabled)
  const demo = useScenarioStore((s) => s.demo) !== null
  const qc = useQueryClient()
  const storedRun = useFillCycleCompareStore((s) => s.run)
  const send = useFillCycleCompareStore((s) => s.dispatch)
  const offerToMethodCard = useFillCycleOfferStore((s) => s.offerToMethodCard)
  const inFlight = useRef<AbortController | null>(null)

  const stored: FillCycleChoice | null = useMemo(() => {
    const parameters = scenarioDoc?.mining.methodParameters
    return scenarioDoc?.mining.method === 'CUT_AND_FILL' && parameters?.kind === 'CUT_AND_FILL'
      ? storedChoiceOf(parameters)
      : null
  }, [scenarioDoc])
  // the method card's own identity: a hand-over is for ONE scenario revision
  const mine = `${scenarioId ?? ''}:${epoch}`
  const baseline = facts.data?.availability === 'AVAILABLE' ? facts.data.identity : null
  // what is rendered is ALWAYS the state of the mine AND of the schedule on
  // screen: a change of either discards the comparison in this very render
  const state = compareOnScreen(storedRun ?? initialCompare(mine, stored), mine, stored, baseline)
  const sync = useCallback(() => {
    send({ type: 'MINE', mine, stored }, mine, stored)
    if (baseline !== null) send({ type: 'BASELINE', identity: baseline }, mine, stored)
  }, [mine, stored, baseline, send])
  useEffect(sync, [sync])
  // leaving the tab or the mine: a request still in flight is of no use
  useEffect(() => () => inFlight.current?.abort(), [mine])

  if (scenarioId === null || !enabled) return null
  const view = (
    <ScheduleFactsView
      payload={facts.data ?? null}
      error={facts.error ? errorText(facts.error) : null}
      loading={facts.isPending}
    />
  )
  if (stored === null) return view

  const parsed = parseCompareDraft(state.draft, stored)
  const run = () => {
    const choice = parsed.choice
    if (choice === null || baseline === null) return
    sync()
    // the STORE decides whether a request is in flight: a second click that
    // arrives before this component re-rendered must not send another
    if (useFillCycleCompareStore.getState().run?.pending) return
    send({ type: 'START', choice }, mine, stored)
    const started = useFillCycleCompareStore.getState().run?.pending
    if (!started) return
    const { sequence, baseline: asked } = started
    const controller = new AbortController()
    inFlight.current = controller
    api.postFillCycleComparison(scenarioId, choice, controller.signal).then(
      (payload) => {
        send({ type: 'RESOLVED', sequence, mine, payload }, mine, stored)
        if (payload.identity !== asked) {
          // the files moved between the read and the comparison: read again
          void qc.invalidateQueries({ queryKey: ['schedule-facts'] })
        }
      },
      (err: unknown) => {
        if (controller.signal.aborted) return // cancelled: already dropped
        send({ type: 'REJECTED', sequence, mine, message: errorText(err) }, mine, stored)
      },
    )
  }
  const cancel = () => {
    inFlight.current?.abort()
    inFlight.current = null
    sync()
    send({ type: 'CANCEL' }, mine, stored)
  }
  const shown = resultUnder(state, baseline)
  const block = handoffBlock(state, parsed, baseline, demo)
  const handoff = () => {
    // decided again at the click, on the store's own state: only the answer
    // to the inputs and the schedule on screen is handed over
    const now = useFillCycleCompareStore.getState().run
    if (now === null) return
    const at = compareOnScreen(now, mine, stored, baseline)
    if (handoffBlock(at, parseCompareDraft(at.draft, stored), baseline, demo) !== null) return
    const choice = resultUnder(at, baseline)?.choice
    if (!choice) return
    offerToMethodCard(mine, choice)
    useViewerStore.getState().setStage('METHOD')
  }
  return (
    <>
      {view}
      <FillCycleComparisonBody
        stored={stored}
        draft={state.draft}
        parsed={parsed}
        pending={state.pending !== null}
        result={shown?.payload ?? null}
        resultChoice={shown?.choice ?? null}
        freshness={shown === null ? 'NONE' : resultFreshness(state, parsed)}
        error={state.error}
        handoffBlock={block}
        ready={baseline !== null}
        onMode={(mode) => {
          sync()
          send({ type: 'MODE', mode }, mine, stored)
        }}
        onNumber={(key, text) => {
          sync()
          send({ type: 'NUMBER', key, text }, mine, stored)
        }}
        onRun={run}
        onCancel={cancel}
        onHandoff={handoff}
      />
    </>
  )
}

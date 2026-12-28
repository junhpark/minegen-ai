import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo } from 'react'
import { api, ApiError } from '@/api/client'
import { ActionButton } from '@/components/ui/ActionButton'
import { Metrics } from '@/components/ui/MetricRow'
import { tr } from '@/i18n/t'
import { useCapacityStore } from '@/stores/capacityStore'
import { useScenarioStore } from '@/stores/scenarioStore'
import {
  CAPACITY_GROUPS,
  CAPACITY_POLICY,
  type AnalysisSources,
  type CapacityBaselinePayload,
  type CapacityGroup,
  type CapacityLimits,
  type CapacityPayload,
  type CapacityRateUnit,
} from '@/types/analysis'
import {
  AVAILABILITY_LABEL,
  cubic,
  days,
  fmt0,
  fmt1,
  fmt2,
  METHOD_LABEL,
  money,
  signedMoney,
  tonnes,
} from './analysisFormat'
import { assessmentKey } from './assessmentKey'
import {
  CAPACITY_EXAMPLE,
  capacityRunOnScreen,
  initialCapacityRun,
  parseDraft,
  resultFreshness,
  resultUnder,
  sameSources,
  type CapacityDraft,
  type CapacityIdentity,
  type LimitProblem,
  type ParsedDraft,
} from './capacityRun'
import { FILL_CYCLE_LABEL } from './miningDraft'

const FIELD =
  'w-20 rounded-sm border border-rock-700 bg-rock-900 px-1.5 py-0.5 text-right text-[11px] text-chalk focus:border-lamp focus:outline-none disabled:opacity-50'

const errorText = (err: unknown): string =>
  err instanceof ApiError
    ? `${err.code}: ${err.message}`
    : err instanceof Error
      ? err.message
      : String(err)

/**
 * E2 (rule 234) — the container of Analysis → Schedule → Production capacity.
 *
 * ONE read (what a limit would be applied to — keyed like every analysis
 * query on the scenario epoch, the scene identity, the timeline and the
 * economics revision) and ONE explicit POST per comparison. The answer lives
 * in `capacityStore` only (memory, never persisted): nothing is cached under
 * a key another view reads, and the baseline schedule, the 4D view and the
 * exports never see it. A comparison is discarded as soon as the mine, the
 * method, the schedule or the economics it was computed for is no longer the
 * one on screen, and an answer that arrives after that is dropped.
 *
 * PR #67 review B1: "the one on screen" includes the FILES the baseline was
 * read from. The mine can be regenerated elsewhere under the same id while
 * this page keeps its scene, so the key above does not move — but the next
 * read of the baseline (every mount reads it again) carries other sources.
 * Those sources are part of the run state in the store, not a ref of one
 * mounted component: the request records them when it starts, and a
 * comparison or a request made from other files is discarded in the render
 * that draws the new baseline. A new comparison is the user's explicit run.
 */
export function CapacitySection({ enabled }: { enabled: boolean }) {
  const scene = useScenarioStore((s) => s.scene)
  const scenarioDoc = useScenarioStore((s) => s.scenario)
  const epoch = useScenarioStore((s) => s.epoch)
  const qc = useQueryClient()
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
  const baseline = useQuery({
    queryKey: [
      'analysis-capacity',
      epoch,
      scenarioId,
      ...assessmentKey(scene),
      timelineRevision,
      revision,
    ],
    queryFn: () => api.getCapacityBaseline(scenarioId ?? ''),
    enabled: scenarioId !== null && enabled,
    retry: false,
  })
  const mine = JSON.stringify([epoch, scenarioId, ...assessmentKey(scene), timelineRevision])
  const identity: CapacityIdentity = useMemo(
    () => ({ mine, economics: revision }),
    [mine, revision],
  )
  const storedRun = useCapacityStore((st) => st.run)
  const send = useCapacityStore((st) => st.dispatch)
  const baselineSources: AnalysisSources | null = baseline.data?.sources ?? null
  // what is rendered is ALWAYS the state of the identity AND of the baseline
  // on screen: a change of either discards the comparison in this very
  // render, and the store catches up in the effect below
  const state = capacityRunOnScreen(
    storedRun ?? initialCapacityRun(identity),
    identity,
    baselineSources,
  )
  /** bring the store to what is on screen (before every event, and on change) */
  const sync = useCallback(() => {
    send({ type: 'IDENTITY', identity }, identity)
    if (baselineSources !== null) send({ type: 'BASELINE', sources: baselineSources }, identity)
  }, [identity, baselineSources, send])
  useEffect(sync, [sync])

  const limitMin = baseline.data?.limitMin ?? 1
  const limitMax = baseline.data?.limitMax ?? 1
  const parsed = parseDraft(state.draft, limitMin, limitMax)
  const available = baseline.data?.status === 'AVAILABLE'

  const run = () => {
    const limits = parsed.limits
    if (scenarioId === null || !available || limits === null || state.pending !== null) return
    const at = identity
    sync()
    // the STORE decides whether a request is in flight — a second click that
    // arrives before this component has re-rendered must not send another
    if (useCapacityStore.getState().run?.pending) return
    send({ type: 'START', limits }, identity)
    // the number the store gave THIS request and the baseline it was started
    // under: an answer is adopted only while it is still the request the
    // store is waiting for — whichever mount of this panel is on screen then
    const started = useCapacityStore.getState().run?.pending
    if (!started) return
    const { sequence, sources: asked } = started
    api.postCapacity(scenarioId, { policy: CAPACITY_POLICY, limits }).then(
      (payload) => {
        send({ type: 'RESOLVED', sequence, identity: at, payload }, at)
        if (!sameSources(asked, payload.sources)) {
          // the files moved between the read and the comparison: read again
          void qc.invalidateQueries({ queryKey: ['analysis-capacity'] })
        }
      },
      (err: unknown) => {
        send({ type: 'REJECTED', sequence, identity: at, message: errorText(err) }, at)
      },
    )
  }

  if (scenarioId === null || !enabled) return null
  // drawn only under the baseline it was computed from — never as a stale
  // answer to another one
  const shown = resultUnder(state, baselineSources)
  return (
    <CapacityBody
      baseline={baseline.data ?? null}
      baselineError={baseline.error ? errorText(baseline.error) : null}
      baselineLoading={baseline.isPending}
      draft={state.draft}
      parsed={parsed}
      pending={state.pending !== null}
      result={shown?.payload ?? null}
      resultLimits={shown?.limits ?? null}
      freshness={shown === null ? 'NONE' : resultFreshness(state, parsed)}
      error={state.error}
      onEdit={(group, text) => {
        sync()
        send({ type: 'EDIT', group, text }, identity)
      }}
      onLoadExample={() => {
        sync()
        send({ type: 'LOAD_EXAMPLE' }, identity)
      }}
      onRun={run}
      onReset={() => {
        sync()
        send({ type: 'RESET' }, identity)
      }}
    />
  )
}

// --------------------------------------------------------------------------- //
// presentation — every number is a backend value
// --------------------------------------------------------------------------- //

export interface CapacityBodyProps {
  baseline: CapacityBaselinePayload | null
  baselineError: string | null
  baselineLoading: boolean
  draft: CapacityDraft
  parsed: ParsedDraft
  pending: boolean
  result: CapacityPayload | null
  /** the limits the answer on screen was computed with */
  resultLimits: CapacityLimits | null
  freshness: 'NONE' | 'CURRENT' | 'STALE'
  error: string | null
  onEdit: (group: CapacityGroup, text: string) => void
  onLoadExample: () => void
  onRun: () => void
  onReset: () => void
}

const GROUP_LABEL: Record<CapacityGroup, string> = {
  preparation: 'Preparation',
  stoping: 'Stoping',
  mucking: 'Mucking',
  backfill: 'Backfill',
}

/** the noun of a production object, by the backend's unit kind */
const UNIT_NOUN: Record<string, string> = {
  STOPE: 'stopes',
  CUT: 'cuts',
  ROOM_EXTRACTION: 'extraction units',
}

const PROBLEM_TEXT: Record<LimitProblem, string> = {
  EMPTY: 'Enter a whole number.',
  NOT_A_WHOLE_NUMBER: 'Whole numbers only — no sign, fraction or exponent.',
  OUT_OF_RANGE: 'Must be from {min} to {max}.',
}

const limitsText = (limits: CapacityLimits): string =>
  CAPACITY_GROUPS.map((g) => `${tr(GROUP_LABEL[g])} ${fmt0(limits[g])}`).join(' · ')

const rateText = (rate: number | null, unit: CapacityRateUnit | null): string =>
  rate === null || unit === null ? '—' : `${fmt0(rate)} ${unit === 't/day' ? 't/d' : 'm³/d'}`

const signed = (v: number | null | undefined, format: (x: number) => string): string =>
  v === null || v === undefined ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${format(Math.abs(v))}`

const signedDays = (v: number | null | undefined): string => signed(v, (x) => `${fmt1(x)} d`)

export function CapacityBody(p: CapacityBodyProps) {
  const b = p.baseline
  return (
    <section className="border-b border-rock-700 px-4 py-3" data-testid="capacity">
      <h3 className="plate mb-1.5 text-[12px] text-chalk">{tr('Production capacity')}</h3>
      <p className="mb-2 text-[11px] leading-relaxed text-chalk-dim" data-testid="capacity-notice">
        {tr(
          'Compare the baseline schedule with the same schedule when only a limited number of preparation, stoping, mucking and backfill tasks may run at once. A comparison only: the baseline schedule, the 4D view and the exports are not changed and nothing is saved.',
        )}
      </p>
      {p.baselineError ? (
        <p
          role="alert"
          className="break-words text-[11px] text-danger"
          data-testid="capacity-error"
        >
          {p.baselineError}
        </p>
      ) : !b ? (
        <p className="text-[11px] text-mute">
          {p.baselineLoading ? tr('Reading the baseline schedule…') : ''}
        </p>
      ) : b.status !== 'AVAILABLE' ? (
        <p className="text-[11px] text-mute" data-testid="capacity-unavailable">
          {b.reason}
        </p>
      ) : (
        <>
          <BaselineFacts baseline={b} />
          <LimitInputs {...p} baseline={b} />
          {p.error ? (
            <p
              role="alert"
              className="mt-2 break-words text-[11px] text-danger"
              data-testid="capacity-run-error"
            >
              {tr(p.error)}
            </p>
          ) : null}
          {p.result && p.resultLimits && sameSources(p.result.sources, b.sources) ? (
            <CapacityResult
              payload={p.result}
              limits={p.resultLimits}
              stale={p.freshness === 'STALE'}
              unitKind={b.unitKind}
            />
          ) : (
            <p className="mt-2 text-[11px] text-mute" data-testid="capacity-not-run">
              {p.pending
                ? tr('Computing the comparison…')
                : tr('No comparison has been run. Enter the four limits and compare.')}
            </p>
          )}
        </>
      )}
    </section>
  )
}

function BaselineFacts({ baseline: b }: { baseline: CapacityBaselinePayload }) {
  const rates = b.rates
  return (
    <div data-testid="capacity-baseline">
      <Metrics
        rows={[
          {
            label: 'Method',
            value: b.method ? (METHOD_LABEL[b.method] ?? b.method) : '—',
          },
          b.fillCycleMode
            ? { label: 'Fill cycle', value: FILL_CYCLE_LABEL[b.fillCycleMode] }
            : null,
          { label: 'Production tasks', value: fmt0(b.productionTaskCount) },
          rates
            ? {
                label:
                  rates.preparationBasis === 'PER_FILL_CYCLE'
                    ? 'Preparation per cycle'
                    : 'Preparation per production object',
                value: days(rates.preparationDays),
              }
            : null,
          rates && rates.maxConcurrentPanels !== null
            ? {
                label: 'Panels open at once (method rule, kept)',
                value: fmt0(rates.maxConcurrentPanels),
              }
            : null,
          { label: 'Baseline: last mucking ends', value: days(b.milestones?.lastMuckingEnd) },
          { label: 'Baseline: schedule ends', value: days(b.milestones?.endDay) },
        ]}
      />
    </div>
  )
}

function LimitInputs(p: CapacityBodyProps & { baseline: CapacityBaselinePayload }) {
  const b = p.baseline
  const range = { min: fmt0(b.limitMin), max: fmt0(b.limitMax) }
  const anyText = CAPACITY_GROUPS.some((g) => p.draft[g].trim() !== '')
  return (
    <div className="mt-2" data-testid="capacity-inputs">
      <table className="w-full border-collapse text-[11px]">
        <thead>
          <tr className="text-mute">
            <th className="text-left font-normal">{tr('Operation')}</th>
            <th className="text-right font-normal">{tr('One unit performs')}</th>
            <th className="text-right font-normal">{tr('Baseline runs at once')}</th>
            <th className="text-right font-normal">{tr('Limit (units at once)')}</th>
          </tr>
        </thead>
        <tbody>
          {b.groups.map((r) => {
            const problem = p.parsed.problems[r.group]
            // an untouched empty input is not an error yet; an edited one is
            const shown = problem !== null && (problem !== 'EMPTY' || anyText)
            return (
              <tr key={r.group} className="border-t border-rock-800 text-chalk-dim">
                <td className="py-1">
                  <label htmlFor={`capacity-limit-${r.group}`}>{tr(GROUP_LABEL[r.group])}</label>
                </td>
                <td className="text-right">
                  {r.group === 'preparation'
                    ? tr('one preparation at a time')
                    : rateText(r.unitRate, r.rateUnit)}
                </td>
                <td className="text-right" data-baseline-concurrent={r.group}>
                  {r.applicable ? fmt0(r.baselineMaxConcurrent) : tr('no such task')}
                </td>
                <td className="text-right">
                  <input
                    id={`capacity-limit-${r.group}`}
                    type="text"
                    inputMode="numeric"
                    autoComplete="off"
                    className={FIELD}
                    value={p.draft[r.group]}
                    disabled={p.pending}
                    aria-invalid={shown}
                    aria-describedby={shown ? `capacity-limit-${r.group}-problem` : undefined}
                    onChange={(e) => p.onEdit(r.group, e.target.value)}
                  />
                  {shown ? (
                    <div
                      id={`capacity-limit-${r.group}-problem`}
                      className="text-[10px] text-danger"
                      data-limit-problem={r.group}
                    >
                      {tr(PROBLEM_TEXT[problem], range)}
                    </div>
                  ) : !r.applicable ? (
                    <div className="text-[10px] text-mute" data-limit-note={r.group}>
                      {tr('required, applies to nothing here')}
                    </div>
                  ) : null}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="mt-1 text-[10px] text-mute">
        {tr(
          'Each limit is a whole number from {min} to {max}. One unit is an independent crew or equipment set that performs one task at the rate shown — not a machine count; two units assume twice the supply. There is no "unlimited" value: the baseline column is the schedule without a limit.',
          range,
        )}
      </p>
      <div className="mt-2 grid grid-cols-3 gap-2">
        <ActionButton
          variant="primary"
          disabled={p.pending || p.parsed.limits === null}
          onClick={p.onRun}
        >
          {p.pending ? tr('Comparing…') : tr('Compare (not saved)')}
        </ActionButton>
        <ActionButton variant="secondary" disabled={p.pending} onClick={p.onLoadExample}>
          {tr('Load example ({limits})', {
            limits: CAPACITY_GROUPS.map((g) => String(CAPACITY_EXAMPLE[g])).join(' / '),
          })}
        </ActionButton>
        <ActionButton
          variant="secondary"
          disabled={!anyText && p.result === null && p.error === null && !p.pending}
          onClick={p.onReset}
        >
          {tr('Clear comparison')}
        </ActionButton>
      </div>
    </div>
  )
}

function CapacityResult({
  payload,
  limits,
  stale,
  unitKind,
}: {
  payload: CapacityPayload
  limits: CapacityLimits
  stale: boolean
  unitKind: string | null
}) {
  const base = payload.baseline
  const moved = payload.constrained
  const delta = payload.delta
  const code = payload.economics?.currencyCode ?? null
  const noun = tr(UNIT_NOUN[payload.unitKind ?? unitKind ?? ''] ?? 'production objects')
  return (
    <div
      className={`mt-3 rounded-sm border border-rock-600 bg-rock-900/60 px-2 py-2 ${stale ? 'opacity-60' : ''}`}
      data-testid="capacity-result"
      data-freshness={stale ? 'STALE' : 'CURRENT'}
    >
      <div className="plate text-[10px] text-lamp" data-testid="capacity-label">
        {payload.label}
      </div>
      <div className="text-[11px] text-chalk-dim" data-testid="capacity-result-limits">
        {tr('Computed with: {limits}', { limits: limitsText(limits) })}
      </div>
      {stale ? (
        <p role="status" className="mt-1 text-[11px] text-lamp" data-testid="capacity-stale">
          {tr(
            'The inputs were changed after this comparison. The figures below are for the limits shown above — compare again for the new inputs.',
          )}
        </p>
      ) : null}
      {payload.status !== 'AVAILABLE' || !base || !moved || !delta ? (
        <p className="mt-1 break-words text-[11px] text-danger" data-testid="capacity-refused">
          {payload.reason}
        </p>
      ) : (
        <>
          <table
            className="mt-2 w-full border-collapse text-[11px]"
            data-testid="capacity-comparison"
          >
            <thead>
              <tr className="text-mute">
                <th className="text-left font-normal" />
                <th className="text-right font-normal">{tr('Baseline')}</th>
                <th className="text-right font-normal">{tr('With limits')}</th>
                <th className="text-right font-normal">{tr('Difference')}</th>
              </tr>
            </thead>
            <tbody>
              <CompareRow
                id="lastMuckingEnd"
                label={tr('Last mucking ends')}
                a={days(base.milestones.lastMuckingEnd)}
                b={days(moved.milestones.lastMuckingEnd)}
                d={signedDays(delta.lastMuckingEnd)}
              />
              <CompareRow
                id="lastBackfillEnd"
                label={tr('Last backfill ends')}
                a={days(base.milestones.lastBackfillEnd)}
                b={days(moved.milestones.lastBackfillEnd)}
                d={signedDays(delta.lastBackfillEnd)}
              />
              <CompareRow
                id="endDay"
                label={tr('Schedule ends')}
                a={days(base.milestones.endDay)}
                b={days(moved.milestones.endDay)}
                d={signedDays(delta.endDay)}
              />
              <CompareRow
                id="daysAfterLastMucking"
                label={tr('From the last mucking to the end')}
                a={days(base.milestones.daysAfterLastMucking)}
                b={days(moved.milestones.daysAfterLastMucking)}
                d={signedDays(delta.daysAfterLastMucking)}
              />
              {base.backlog && moved.backlog ? (
                <>
                  <CompareRow
                    id="maxUnfilledVolumeM3"
                    label={tr('Most unfilled volume at once')}
                    a={cubic(base.backlog.maxUnfilledVolumeM3)}
                    b={cubic(moved.backlog.maxUnfilledVolumeM3)}
                    d={signed(delta.maxUnfilledVolumeM3, (x) => cubic(x))}
                  />
                  <CompareRow
                    id="maxUnfilledObjects"
                    label={tr('Most unfilled {noun} at once', { noun })}
                    a={fmt0(base.backlog.maxUnfilledObjects)}
                    b={fmt0(moved.backlog.maxUnfilledObjects)}
                    d={signed(delta.maxUnfilledObjects, fmt0)}
                  />
                  {base.backlog.maxUnfilledCycles !== null &&
                  moved.backlog.maxUnfilledCycles !== null ? (
                    <CompareRow
                      id="maxUnfilledCycles"
                      label={tr('Most unfinished fill cycles at once')}
                      a={fmt0(base.backlog.maxUnfilledCycles)}
                      b={fmt0(moved.backlog.maxUnfilledCycles)}
                      d="—"
                    />
                  ) : null}
                  <CompareRow
                    id="maxWaitBeforeFillDays"
                    label={tr('Longest wait before a fill starts')}
                    a={days(base.backlog.maxWaitBeforeFillDays)}
                    b={days(moved.backlog.maxWaitBeforeFillDays)}
                    d="—"
                  />
                </>
              ) : (
                <tr className="border-t border-rock-800 text-mute" data-compare="backlog">
                  <td className="py-0.5">{tr('Unfilled backlog')}</td>
                  <td className="text-right" colSpan={3}>
                    {tr('This method schedules no backfill: no fill quantity is defined.')}
                  </td>
                </tr>
              )}
              <CompareRow
                id="muckedTonnesPerYear"
                label={tr('Mucked per year over the whole schedule')}
                a={tonnes(base.muckedTonnesPerYear)}
                b={tonnes(moved.muckedTonnesPerYear)}
                d={signed(delta.muckedTonnesPerYear, (x) => tonnes(x))}
              />
              {base.economics && moved.economics ? (
                <>
                  <CompareRow
                    id="npv"
                    label={tr('Planning NPV')}
                    a={money(base.economics.npv, code)}
                    b={money(moved.economics.npv, code)}
                    d={signedMoney(delta.npv, code)}
                  />
                  <CompareRow
                    id="fixedOperatingCost"
                    label={tr('Fixed operating cost')}
                    a={money(base.economics.fixedOperatingCost, code)}
                    b={money(moved.economics.fixedOperatingCost, code)}
                    d={signedMoney(delta.fixedOperatingCost, code)}
                  />
                </>
              ) : (
                <tr className="border-t border-rock-800 text-mute" data-compare="npv">
                  <td className="py-0.5">{tr('Planning NPV')}</td>
                  <td className="text-right" colSpan={3}>
                    {tr(AVAILABILITY_LABEL[payload.economics?.availability ?? 'NOT_AVAILABLE'])}
                    {payload.economics?.availability === 'NOT_AVAILABLE' && payload.economics.reason
                      ? ` — ${payload.economics.reason}`
                      : ''}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <p className="mt-1 text-[10px] text-mute">
            {tr(
              'Difference = with limits − baseline. Planned tonnes and volumes are the same on both sides ({stoped} stoped, {mucked} mucked{fill}); only the days move. The NPV difference is the effect of the changed days alone — the cost of added crews or equipment is not included, and it is not an investment recommendation.',
              {
                stoped: tonnes(payload.quantities?.stopedTonnes),
                mucked: tonnes(payload.quantities?.muckedTonnes),
                fill:
                  payload.quantities && payload.quantities.backfillM3 !== null
                    ? `, ${cubic(payload.quantities.backfillM3)} ${tr('filled')}`
                    : '',
              },
            )}
          </p>
          <GroupTable payload={payload} />
          <BindingPath payload={payload} />
          <YearTable payload={payload} />
          <details className="mt-2 text-[10px] text-mute" data-testid="capacity-not-modelled">
            <summary className="cursor-pointer text-chalk-dim">{tr('Not modelled here')}</summary>
            <ul className="mt-1 list-disc pl-4">
              {payload.notModelled.map((line) => (
                <li key={line}>{tr(line)}</li>
              ))}
            </ul>
          </details>
          {payload.verification ? (
            <p className="mt-1 text-[10px] text-mute" data-testid="capacity-verification">
              {payload.verification.holds
                ? tr('Independent re-check of the result: {n} checks hold.', {
                    n: fmt0(payload.verification.checks.length),
                  })
                : payload.verification.problems.join(' · ')}
            </p>
          ) : null}
        </>
      )}
    </div>
  )
}

function CompareRow({
  id,
  label,
  a,
  b,
  d,
}: {
  id: string
  label: string
  a: string
  b: string
  d: string
}) {
  return (
    <tr className="border-t border-rock-800 text-chalk-dim" data-compare={id}>
      <td className="py-0.5">{label}</td>
      <td className="readout text-right">{a}</td>
      <td className="readout text-right text-chalk">{b}</td>
      <td className="readout text-right">{d}</td>
    </tr>
  )
}

/** Nine columns in a panel that can be 800 px wide: every cell keeps a gap to
 * its neighbour (a right-aligned figure must never touch the left-aligned
 * text beside it), a wrapped header sits on the line of its column and the
 * operation's name stays on one line. */
const GROUP_FIRST = 'whitespace-nowrap pr-1.5 text-left'
const GROUP_NUM = 'px-1.5 text-right'
const GROUP_LAST = 'pl-1.5 text-left'
/** `break-keep`: a Korean header wraps between words, never inside one. */
const GROUP_HEAD = 'break-keep pb-0.5 align-bottom font-normal'

function GroupTable({ payload }: { payload: CapacityPayload }) {
  return (
    <div className="mt-3" data-testid="capacity-groups">
      <h4 className="plate mb-1 text-[11px] text-chalk">{tr('Use of each limit')}</h4>
      <div className="overflow-x-auto">
        <table className="readout w-full border-collapse text-[10px]">
          <thead>
            <tr className="text-mute">
              <th className={`${GROUP_FIRST} ${GROUP_HEAD}`}>{tr('Operation')}</th>
              <th className={`${GROUP_NUM} ${GROUP_HEAD}`}>{tr('Limit')}</th>
              <th className={`${GROUP_NUM} ${GROUP_HEAD}`}>
                {tr('At once: baseline → with limits')}
              </th>
              <th className={`${GROUP_NUM} ${GROUP_HEAD}`}>{tr('Highest rate at once')}</th>
              <th className={`${GROUP_NUM} ${GROUP_HEAD}`}>{tr('Busy unit-days')}</th>
              <th className={`${GROUP_NUM} ${GROUP_HEAD}`}>{tr('Occupancy of the limit')}</th>
              <th className={`${GROUP_NUM} ${GROUP_HEAD}`}>{tr('Tasks that waited')}</th>
              <th className={`${GROUP_NUM} ${GROUP_HEAD}`}>{tr('Waiting days: sum / longest')}</th>
              <th className={`${GROUP_LAST} ${GROUP_HEAD}`}>{tr('Longest-waiting task')}</th>
            </tr>
          </thead>
          <tbody>
            {payload.groups.map((r) => (
              <tr
                key={r.group}
                className="border-t border-rock-800 text-chalk-dim"
                data-group={r.group}
              >
                <td className={`${GROUP_FIRST} py-0.5`}>{tr(GROUP_LABEL[r.group])}</td>
                <td className={GROUP_NUM}>{fmt0(r.limit)}</td>
                {r.applicable ? (
                  <>
                    <td className={`${GROUP_NUM} whitespace-nowrap`}>
                      {fmt0(r.baselineMaxConcurrent)} → {fmt0(r.constrainedMaxConcurrent)}
                    </td>
                    <td className={`${GROUP_NUM} whitespace-nowrap`}>
                      {rateText(r.constrainedMaxRate, r.rateUnit)}
                    </td>
                    <td className={GROUP_NUM}>{fmt1(r.busySlotDays)}</td>
                    <td className={`${GROUP_NUM} whitespace-nowrap`}>
                      {r.occupancy === null ? '—' : `${fmt2(r.occupancy * 100)} %`}
                    </td>
                    <td className={`${GROUP_NUM} whitespace-nowrap`}>
                      {fmt0(r.waitedTaskCount)} / {fmt0(r.taskCount)}
                    </td>
                    <td className={`${GROUP_NUM} whitespace-nowrap`}>
                      {fmt1(r.directWaitDaysTotal)} / {fmt1(r.directWaitDaysMax)}
                    </td>
                    <td className={`${GROUP_LAST} break-all`}>{r.longestWaitTaskId ?? '—'}</td>
                  </>
                ) : (
                  <td className="pl-1.5 text-right text-mute" colSpan={7}>
                    {tr('This method schedules no such task: the limit applies to nothing.')}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-[10px] text-mute">
        {tr(
          'Occupancy = busy unit-days ÷ (limit × {period} days from the first production preparation to the end of the schedule with limits). It is the share of the declared limit that is in use, never a machine utilization. Waiting days are summed over tasks that wait in parallel, so their sum is not the delay of the schedule.',
          { period: fmt1(payload.groups.find((r) => r.applicable)?.occupancyPeriodDays) },
        )}
      </p>
    </div>
  )
}

const PATH_LABEL: Record<string, string> = {
  development: 'Development',
  preparation: 'Preparation',
  stoping: 'Stoping',
  mucking: 'Mucking',
  backfill: 'Backfill',
  cure: 'Cure',
}

function BindingPath({ payload }: { payload: CapacityPayload }) {
  const path = payload.bindingPath
  if (!path) return null
  const links = CAPACITY_GROUPS.filter((g) => (path.unitLinks[g] ?? 0) > 0)
  return (
    <div className="mt-3 text-[11px] text-chalk-dim" data-testid="capacity-path">
      <h4 className="plate mb-1 text-[11px] text-chalk">
        {tr('What ends the schedule with limits')}
      </h4>
      <p>
        {tr('The chain of {n} tasks that ends on day {day} with {task}:', {
          n: fmt0(path.taskCount),
          day: fmt1(path.endDay),
          task: path.targetTaskId ?? '—',
        })}{' '}
        {Object.entries(path.daysByCategory)
          .filter(([, value]) => value > 0)
          .map(([key, value]) => `${tr(PATH_LABEL[key] ?? key)} ${fmt1(value)} d`)
          .join(' + ')}
      </p>
      <p className="text-[10px] text-mute" data-testid="capacity-path-links">
        {links.length === 0
          ? tr('No step of this chain waited for a unit: it is the original chain of dependencies.')
          : tr('Steps that followed the task holding their unit: {links}.', {
              links: links
                .map((g) => `${tr(GROUP_LABEL[g])} × ${fmt0(path.unitLinks[g])}`)
                .join(', '),
            })}
      </p>
    </div>
  )
}

function YearTable({ payload }: { payload: CapacityPayload }) {
  if (payload.yearly.length === 0) return null
  const cell = (
    value: number | undefined,
    partial: boolean | null,
    format: (x: number) => string,
  ) => (value === undefined ? '—' : `${format(value)}${partial ? '*' : ''}`)
  return (
    <details className="mt-3" data-testid="capacity-years">
      <summary className="cursor-pointer text-[11px] text-chalk-dim">
        {tr('Quantities per 365-day year ({n} years)', { n: fmt0(payload.yearly.length) })}
      </summary>
      <div className="readout mt-1 max-h-64 overflow-y-auto text-[10px]">
        <table className="w-full border-collapse">
          <thead>
            <tr className="text-mute">
              <th className="text-left font-normal">{tr('Year')}</th>
              <th className="text-right font-normal">{tr('Mucked t: baseline')}</th>
              <th className="text-right font-normal">{tr('Mucked t: with limits')}</th>
              <th className="text-right font-normal">{tr('Filled m³: baseline')}</th>
              <th className="text-right font-normal">{tr('Filled m³: with limits')}</th>
            </tr>
          </thead>
          <tbody>
            {payload.yearly.map((y) => (
              <tr key={y.year} className="border-t border-rock-800 text-chalk-dim">
                <td className="py-0.5">{fmt0(y.year)}</td>
                <td className="text-right">
                  {cell(y.baseline?.muckedTonnes, y.baselinePartial, fmt0)}
                </td>
                <td className="text-right">
                  {cell(y.constrained?.muckedTonnes, y.constrainedPartial, fmt0)}
                </td>
                <td className="text-right">
                  {cell(y.baseline?.backfilledM3, y.baselinePartial, fmt0)}
                </td>
                <td className="text-right">
                  {cell(y.constrained?.backfilledM3, y.constrainedPartial, fmt0)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-[10px] text-mute">
        {tr(
          '* the last, partial year. A reporting year is 365 days from day 0; the Planning NPV keeps its own 365.25-day discounting year.',
        )}
      </p>
    </details>
  )
}

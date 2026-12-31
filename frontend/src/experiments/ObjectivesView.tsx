/**
 * Phase 24E (rule 239) — two objectives over ONE ended run: the question, the
 * counts, the plot, the selected case beside a case that dominates it, and
 * the table.
 *
 * Pure presentation of the backend's answer. Which cases are compared, which
 * are outside a condition and which are dominated is what the server said —
 * nothing here orders two cases by an objective. Sorting, searching, hiding
 * rows and selecting change what is LISTED, never the answer or its counts.
 * A case without a number says why; a condition that left a case out is told
 * apart from a case without data; with fewer than two comparable cases
 * nothing is judged. A non-dominated case is never called the best one.
 *
 * What is shown is the answer to the question that was APPLIED. While the
 * form says something else that is said, and the analysis file — the
 * server's own bytes — cannot be saved until the form is applied.
 */
import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { tr } from '@/i18n/t'
import type {
  CaseExecution,
  ObjectiveAxis,
  ObjectiveMetricKey,
  ObjectiveReason,
  ObjectiveRow,
  ObjectivesView,
} from '@/types/experiments'
import { EXECUTION_LABEL, FACTOR_KEYS, FACTOR_LABEL, KIND_LABEL, RUN_STATUS_LABEL } from './model'
import {
  DIRECTION_LABEL,
  dominatorsOf,
  isDirty,
  NO_ECONOMICS_NOTE,
  listedObjectiveRows,
  MARK_LABEL,
  markOf,
  OBJECTIVE_KEYS,
  OBJECTIVE_LABEL,
  objectiveScatter,
  objectivesRefusalText,
  pairOf,
  questionOf,
  rowTitle,
  UNSUPPORTED_LABEL,
  withAxis,
  type ObjectiveFilter,
  type ObjectiveMark,
  type ObjectivesState,
  type ObjectiveSort,
} from './objectives'
import { MarkBadge, ObjectivesPlot, PlotLegend } from './objectivesPlot'
import { Button, Field, Identifier, Notice, Tag } from './parts'
import { axisTitle, daysText, factorCell, fmt0, fmt2, gradientText, npvText } from './readouts'

export interface ObjectivesProblem {
  code: string
  message: string
  /** why the comparison is refused (`EXPERIMENT_OBJECTIVES_UNAVAILABLE`) */
  reasonCode: string | null
}

export interface ObjectivesProps {
  experimentId: string
  runId: string
  /** the mine of the kept inputs, as the experiment names it */
  mineName: string | null
  /** the experiment's currency: the unit beside a bound before an answer is there */
  currency: string | null
  /** the answer to the APPLIED question (null: on its way, or refused) */
  answer: ObjectivesView | null
  pending: boolean
  /** the same question is being asked again */
  refreshing: boolean
  problem: ObjectivesProblem | null
  state: ObjectivesState
  onChange: (patch: Partial<ObjectivesState>) => void
  onApply: () => void
  onResetConditions: () => void
  onSave: () => void
  onAsk: () => void
}

const INPUT =
  'rounded border border-rock-600 bg-rock-900 px-1.5 py-1 text-[11.5px] text-chalk focus:border-lamp focus:outline-none'
const TH =
  'plate whitespace-nowrap bg-rock-800 px-2 py-1.5 text-left text-[10px] font-normal text-mute'
const TD = 'readout whitespace-nowrap px-2 py-1.5 text-[11.5px] text-chalk'
const TABLE_ID = 'objectives-table'

const isAmount = (key: ObjectiveMetricKey): boolean =>
  key === 'planningNpv' || key === 'undiscountedNetCashflow'

/** a stored value of an objective, rounded for the eye with its unit */
function valueText(key: ObjectiveMetricKey, value: number | null, currency: string | null): string {
  if (value === null) return '—'
  if (isAmount(key)) return npvText(value, currency)
  return key === 'planningIrr' ? `${fmt2(value * 100)} %` : daysText(value)
}

/** the unit a stored value of an objective is in, as it is stored */
function storedUnit(key: ObjectiveMetricKey, currency: string | null): string {
  if (isAmount(key)) return currency ?? ''
  return key === 'planningIrr' ? tr('per year, as a fraction') : 'd'
}

/** an objective and — once the server's dictionary is there — which way it
 * is better (a select option). The direction is the server's: before an
 * answer has come, none is written here in its place. */
function objectiveOption(key: ObjectiveMetricKey, view: ObjectivesView | null): string {
  const spec = view?.metrics.find((metric) => metric.key === key)
  const label = tr(OBJECTIVE_LABEL[key])
  return spec === undefined || spec.direction === null
    ? label
    : `${label} · ${tr(DIRECTION_LABEL[spec.direction])}`
}

/** two numbers as text a reader can tell apart: rounded to `digits` decimals,
 * or — when that makes two different numbers the same — as they are stored */
function apart(a: number, b: number, digits: 0 | 2): [string, string] {
  const scale = 10 ** digits
  const round = digits === 0 ? fmt0 : fmt2
  return a !== b && Math.round(a * scale) === Math.round(b * scale)
    ? [String(a), String(b)]
    : [round(a), round(b)]
}

function reasonText(reason: ObjectiveReason, currency: string | null): string {
  const stored = [reason.stage, reason.reason].filter((part) => part !== null).join(': ')
  const withStored = (state: string): string => (stored === '' ? state : `${state} · ${stored}`)
  switch (reason.code) {
    case 'EXECUTION_NOT_COMPLETED':
      return withStored(
        tr(EXECUTION_LABEL[(reason.status ?? '') as CaseExecution] ?? reason.status ?? ''),
      )
    case 'OUTCOME_NOT_AVAILABLE':
      return withStored(tr(reason.status === 'FAILED' ? 'Evaluation failed' : 'Not available'))
    case 'METRIC_UNAVAILABLE': {
      const metric = reason.metric === null ? '' : tr(OBJECTIVE_LABEL[reason.metric])
      const state =
        reason.status === 'NOT_CONFIGURED'
          ? tr('Not configured')
          : reason.status === 'NOT_DEFINED'
            ? `${tr('Not defined')}${reason.reason === null ? '' : ` · ${reason.reason}`}`
            : `${tr('No value')}${
                reason.reason === null || reason.reason === 'NO_VALUE' ? '' : ` · ${reason.reason}`
              }`
      return `${metric}: ${state}`
    }
    case 'BELOW_MIN_PLANNING_NPV': {
      const [actual, limit] = apart(reason.actual ?? 0, reason.limit ?? 0, 0)
      return tr('Planning NPV {actual} {unit} is below the minimum {limit} {unit}', {
        actual,
        limit,
        unit: currency ?? '',
      })
    }
    case 'ABOVE_MAX_FIRST_PRODUCTION_DAY': {
      const [actual, limit] = apart(reason.actual ?? 0, reason.limit ?? 0, 2)
      return tr('First production on day {actual} is after day {limit}', { actual, limit })
    }
  }
}

function CountCard(p: { id: string; label: string; value: string; note?: string }) {
  return (
    <div
      className="min-w-0 rounded-md border border-rock-700 bg-rock-900/60 px-3 py-2"
      data-testid="objectives-count"
      data-count={p.id}
    >
      <p className="plate text-[10px] text-mute">{tr(p.label)}</p>
      <p className="readout mt-1 text-[18px] text-chalk">{p.value}</p>
      {p.note !== undefined ? (
        <p className="mt-0.5 text-[10.5px] text-chalk-dim">{p.note}</p>
      ) : null}
    </div>
  )
}

function QuestionForm(p: ObjectivesProps & { dirty: boolean }) {
  const { form, applied } = p.state
  const made = questionOf(form)
  const conditionsSet =
    applied.minPlanningNpv !== null ||
    applied.maxFirstProductionDay !== null ||
    form.minNpvText.trim() !== '' ||
    form.maxDayText.trim() !== ''
  const set = (patch: Partial<typeof form>) => p.onChange({ form: { ...form, ...patch } })
  const axisSelect = (axis: 'x' | 'y') => (
    <label className="flex min-w-0 flex-col gap-1 text-[11px] text-chalk-dim">
      {tr(axis === 'x' ? 'Objective on the X axis' : 'Objective on the Y axis')}
      <select
        className={INPUT}
        value={form[axis]}
        onChange={(e) =>
          p.onChange({ form: withAxis(form, axis, e.target.value as ObjectiveMetricKey) })
        }
        data-testid={`objectives-${axis}`}
      >
        {OBJECTIVE_KEYS.map((key) => (
          <option key={key} value={key}>
            {objectiveOption(key, p.answer)}
          </option>
        ))}
      </select>
    </label>
  )
  const bound = (
    key: 'minPlanningNpv' | 'maxFirstProductionDay',
    label: string,
    unit: string,
    text: string,
    patch: (value: string) => Partial<typeof form>,
  ) => {
    const problem = made.problems[key]
    return (
      <label className="flex min-w-0 flex-col gap-1 text-[11px] text-chalk-dim">
        <span>
          {tr(label)} <span className="text-mute">({unit})</span>
        </span>
        <input
          type="text"
          inputMode="decimal"
          autoComplete="off"
          className={`${INPUT} w-[150px]`}
          value={text}
          placeholder={tr('no condition')}
          onChange={(e) => set(patch(e.target.value))}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && p.dirty && made.question !== null) p.onApply()
          }}
          aria-invalid={problem !== null}
          data-testid={`objectives-${key}`}
        />
        {problem !== null ? (
          <span role="alert" className="text-danger" data-testid="objectives-bound-problem">
            {tr(problem.text, problem.vars)}
          </span>
        ) : null}
      </label>
    )
  }
  return (
    <form
      className="flex flex-col gap-2 rounded-md border border-rock-700 bg-rock-900/40 p-3"
      onSubmit={(e) => {
        e.preventDefault()
        if (p.dirty && made.question !== null) p.onApply()
      }}
      data-testid="objectives-form"
    >
      <div className="flex flex-wrap items-end gap-3">
        {axisSelect('x')}
        {axisSelect('y')}
        {bound(
          'minPlanningNpv',
          'Planning NPV at least',
          p.answer?.source.currencyCode ?? p.currency ?? tr('currency of the kept inputs'),
          form.minNpvText,
          (value) => ({ minNpvText: value }),
        )}
        {bound(
          'maxFirstProductionDay',
          'First production by day',
          tr('days'),
          form.maxDayText,
          (value) => ({ maxDayText: value }),
        )}
        <div className="flex flex-wrap items-center gap-2">
          <Button
            kind={p.dirty && made.question !== null ? 'emphasis' : 'plain'}
            onClick={p.onApply}
            disabled={!p.dirty || made.question === null}
            testId="objectives-apply"
          >
            {tr('Apply')}
          </Button>
          <Button
            onClick={p.onResetConditions}
            disabled={!conditionsSet}
            testId="objectives-reset-conditions"
          >
            {tr('Clear the conditions')}
          </Button>
        </div>
      </div>
      <p className="text-[10.5px] text-mute">
        {tr(
          'A bound is included. An empty bound is no condition; 0 is a condition. Both conditions apply whichever objectives are chosen.',
        )}
      </p>
    </form>
  )
}

function questionLine(view: ObjectivesView): string {
  const currency = view.source.currencyCode
  const conditions: string[] = []
  const npv = view.constraints.minPlanningNpv
  const day = view.constraints.maxFirstProductionDay
  if (npv !== null) {
    conditions.push(`${tr('Planning NPV')} ≥ ${String(npv.value)} ${currency ?? ''}`.trim())
  }
  if (day !== null) conditions.push(`${tr('First production')} ≤ ${String(day.value)} d`)
  return `X: ${axisTitle(view.x)} · Y: ${axisTitle(view.y)} · ${
    conditions.length === 0
      ? tr('No condition is set')
      : `${tr('Conditions')}: ${conditions.join(` ${tr('and')} `)}`
  }`
}

function AnswerNotices({ view }: { view: ObjectivesView }) {
  const { coverage, planningNpv, source } = view
  const baseline = view.rows.find((row) => row.caseId === source.baselineCaseId) ?? null
  const constant = [view.x, view.y].filter((axis) => axis.constant === true)
  const lifeChosen = view.x.key === 'mineDurationDays' || view.y.key === 'mineDurationDays'
  return (
    <div className="flex flex-col gap-1.5" data-testid="objectives-notices">
      {coverage.partialRun ? (
        <Notice tone="warn" testId="objectives-partial">
          {tr(
            'Partial results: this run did not end with every case evaluated ({status}). {eligible} of its {total} cases are compared.',
            {
              status: tr(RUN_STATUS_LABEL[source.runStatus]),
              eligible: coverage.eligible,
              total: coverage.total,
            },
          )}{' '}
          {[source.runReasonCode, source.runReason]
            .filter((text) => text !== null && text !== '')
            .join(' — ')}
        </Notice>
      ) : null}
      {source.currencyCode === null ? (
        <Notice tone="info" testId="objectives-no-economics">
          {tr(NO_ECONOMICS_NOTE)}
        </Notice>
      ) : null}
      {view.state === 'INSUFFICIENT' ? (
        <Notice tone="info" testId="objectives-insufficient">
          {tr(
            'Fewer than two cases can be compared, so nothing is judged: no case is called non-dominated or dominated.',
          )}
        </Notice>
      ) : null}
      {planningNpv.allNegative ? (
        <Notice tone="warn" testId="objectives-negative-npv">
          {tr('The planning NPV of every compared case is negative.')}
        </Notice>
      ) : planningNpv.negative > 0 ? (
        <Notice tone="warn" testId="objectives-negative-npv">
          {tr('The planning NPV is negative in {m} of the {n} compared cases where it is known.', {
            m: planningNpv.negative,
            n: planningNpv.known,
          })}
        </Notice>
      ) : null}
      {constant.map((axis) => (
        <Notice key={axis.key} tone="info" testId="objectives-constant">
          {tr('Every compared case has the same {metric}: it tells no two of them apart.', {
            metric: tr(OBJECTIVE_LABEL[axis.key]),
          })}
        </Notice>
      ))}
      {lifeChosen ? (
        <Notice tone="info" testId="objectives-life-note">
          {tr(
            'A shorter mine life counts as better here only because it was chosen as an objective. Two cases with different mine lives are not guaranteed to mine or recover the same.',
          )}
        </Notice>
      ) : null}
      {view.varyingFactors !== null ? (
        <Notice tone="info" testId="objectives-assumptions">
          {tr(
            'These are results of changed assumptions. Whether a design can be achieved on site needs a separate review.',
          )}{' '}
          {view.varyingFactors.length === 0
            ? tr('No input varies over the cases of this run.')
            : `${tr('Inputs that vary')}: ${view.varyingFactors
                .map(
                  (factor) =>
                    `${tr(FACTOR_LABEL[factor.key])} × ${String(factor.minimum)} – ${String(
                      factor.maximum,
                    )} (${factor.values.map((value) => String(value)).join(', ')})`,
                )
                .join(' · ')}`}
        </Notice>
      ) : null}
      {view.warnings.map((warning) => (
        <Notice key={warning} tone="warn" testId="objectives-warning">
          {warning}
        </Notice>
      ))}
      <p className="text-[10.5px] leading-relaxed text-mute" data-testid="objectives-help">
        {tr(
          'Non-dominated: no other compared case is better in one of the two chosen objectives and at least as good in the other.',
        )}{' '}
        {tr(
          'It holds within this run, these two objectives and these conditions only, and says nothing about which case to choose.',
        )}{' '}
        {baseline !== null
          ? tr(
              'The baseline of this run is #{n} {title}: it is the run’s own and is not chosen again here.',
              { n: baseline.ordinal, title: rowTitle(baseline) },
            )
          : ''}
      </p>
    </div>
  )
}

function StoredValues({ row, view }: { row: ObjectiveRow; view: ObjectivesView }) {
  const currency = view.source.currencyCode
  return (
    <table className="w-full border-collapse" data-testid="objectives-selected-values">
      <thead>
        <tr>
          <th scope="col" className={TH}>
            {tr('Objective')}
          </th>
          <th scope="col" className={TH}>
            {tr('Value')}
          </th>
          <th scope="col" className={TH}>
            {tr('As stored')}
          </th>
        </tr>
      </thead>
      <tbody>
        {OBJECTIVE_KEYS.map((key) => (
          <tr key={key} className="border-t border-rock-700/60" data-metric={key}>
            <th scope="row" className="px-2 py-1 text-left text-[11px] font-normal text-chalk-dim">
              {tr(OBJECTIVE_LABEL[key])}
              {key === view.x.key ? ' · X' : key === view.y.key ? ' · Y' : ''}
            </th>
            <td className={TD}>{valueText(key, row.values[key], currency)}</td>
            <td className="readout break-all px-2 py-1 text-[11px] text-mute">
              {row.values[key] === null
                ? '—'
                : `${String(row.values[key])} ${storedUnit(key, currency)}`.trim()}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Pair(p: {
  view: ObjectivesView
  row: ObjectiveRow
  pairCaseId: string | null
  boxRef: React.RefObject<HTMLDivElement | null>
  onClose: () => void
}) {
  const pair = pairOf(p.view, p.row, p.pairCaseId)
  if (pair === null) return null
  const currency = p.view.source.currencyCode
  const cell = (axis: ObjectiveAxis, value: number | null): ReactNode => (
    <>
      <span className="block">{valueText(axis.key, value, currency)}</span>
      <span className="block break-all text-[10.5px] text-mute">
        {value === null ? '—' : `${String(value)} ${storedUnit(axis.key, currency)}`.trim()}
      </span>
    </>
  )
  return (
    <div
      ref={p.boxRef}
      tabIndex={-1}
      className="rounded-md border border-ore/60 bg-rock-900/60 p-2 focus:outline-none focus-visible:border-lamp"
      role="group"
      aria-label={tr('The selected case beside a case that dominates it')}
      data-testid="objectives-pair"
      data-case={p.row.caseId}
      data-other={pair.other.caseId}
    >
      <header className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[11.5px] text-chalk">
          {tr('#{a} {titleA} beside #{b} {titleB}, which dominates it', {
            a: p.row.ordinal,
            titleA: rowTitle(p.row),
            b: pair.other.ordinal,
            titleB: rowTitle(pair.other),
          })}
        </p>
        <Button onClick={p.onClose} testId="objectives-pair-close">
          {tr('Close')}
        </Button>
      </header>
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th scope="col" className={TH}>
              {tr('Objective')}
            </th>
            <th scope="col" className={TH}>
              #{String(p.row.ordinal)} · {tr('selected')}
            </th>
            <th scope="col" className={TH}>
              #{String(pair.other.ordinal)}
            </th>
            <th scope="col" className={TH}>
              {tr('Which is better')}
            </th>
          </tr>
        </thead>
        <tbody>
          {pair.lines.map((line) => (
            <tr
              key={line.axis.key}
              className="border-t border-rock-700/60 align-top"
              data-testid="objectives-pair-line"
              data-metric={line.axis.key}
              data-same={line.same}
            >
              <th
                scope="row"
                className="px-2 py-1 text-left text-[11px] font-normal text-chalk-dim"
              >
                {tr(OBJECTIVE_LABEL[line.axis.key])}
                <span className="block text-[10px] text-mute">
                  {tr(DIRECTION_LABEL[line.axis.direction])}
                </span>
              </th>
              <td className={TD}>{cell(line.axis, line.mine)}</td>
              <td className={TD}>{cell(line.axis, line.theirs)}</td>
              <td className="px-2 py-1 text-[11px] text-chalk">
                {line.same === null
                  ? '—'
                  : line.same
                    ? tr('The same value')
                    : tr('#{n} is better', { n: pair.other.ordinal })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1.5 text-[10.5px] text-mute">
        {tr(
          'The numbers under each value are as they are stored: two values that read the same when rounded can still differ.',
        )}
      </p>
    </div>
  )
}

function SelectedCase(p: {
  view: ObjectivesView
  row: ObjectiveRow | null
  pairCaseId: string | null
  boxRef: React.RefObject<HTMLDivElement | null>
  onPair: (caseId: string, from: HTMLElement) => void
  onClosePair: () => void
}) {
  const { view, row } = p
  if (row === null) {
    return (
      <p className="text-[11.5px] text-chalk-dim" data-testid="objectives-selected">
        {tr('Select a case in the plot or the table.')}
      </p>
    )
  }
  const mark = markOf(view, row)
  const currency = view.source.currencyCode
  const dominators = dominatorsOf(view, row)
  return (
    <div className="flex flex-col gap-2.5" data-testid="objectives-selected" data-case={row.caseId}>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="readout text-[11.5px] text-mute">#{String(row.ordinal)}</span>
        <span className="break-all text-[12.5px] text-chalk">{rowTitle(row)}</span>
        {row.baseline ? <Tag tone="lamp">{tr('Baseline')}</Tag> : null}
        <span className="text-[11px] text-chalk" data-testid="objectives-selected-mark">
          <MarkBadge mark={mark} />
        </span>
      </div>
      {row.reasons.length > 0 ? (
        <ul className="flex flex-col gap-0.5" data-testid="objectives-selected-reasons">
          {row.reasons.map((reason) => (
            <li
              key={`${reason.code}-${reason.metric ?? ''}`}
              className="break-words text-[11px] text-warn"
            >
              {reasonText(reason, currency)}
            </li>
          ))}
        </ul>
      ) : null}
      {mark === 'NON_DOMINATED' && row.negativePlanningNpv === true ? (
        <p className="text-[11px] text-warn" data-testid="objectives-selected-negative">
          {tr('The planning NPV is negative.')}
        </p>
      ) : null}
      <StoredValues row={row} view={view} />
      {row.candidate !== null ? (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2 sm:grid-cols-3">
          <Field label="Rank">
            {row.candidate.rank === null ? '—' : `#${String(row.candidate.rank)}`}
          </Field>
          <Field label="Ramp gradient">{gradientText(row.candidate.targetGradient)}</Field>
          <Field label="Family">{row.candidate.family ?? '—'}</Field>
        </dl>
      ) : null}
      {row.factors !== null ? (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2 sm:grid-cols-3">
          {FACTOR_KEYS.filter((key) => row.factors !== null && row.factors[key] !== 1).map(
            (key) => (
              <Field key={key} label={FACTOR_LABEL[key]}>
                {factorCell(row.factors?.[key])}
              </Field>
            ),
          )}
        </dl>
      ) : null}
      {mark === 'DOMINATED' ? (
        <div data-testid="objectives-selected-dominators">
          <p className="plate mb-1 text-[10px] text-mute">
            {tr('Dominated by {n} case(s) — every one of them, whatever the table lists', {
              n: dominators.length,
            })}
          </p>
          <ul className="flex max-h-[132px] flex-wrap gap-1 overflow-auto">
            {dominators.map((other) => (
              <li key={other.caseId}>
                <button
                  type="button"
                  className={`rounded border px-1.5 py-0.5 text-[11px] hover:border-lamp hover:text-lamp focus-visible:outline focus-visible:outline-2 focus-visible:outline-lamp ${
                    other.caseId === p.pairCaseId
                      ? 'border-lamp text-lamp'
                      : 'border-rock-600 text-chalk'
                  }`}
                  aria-pressed={other.caseId === p.pairCaseId}
                  onClick={(event) => p.onPair(other.caseId, event.currentTarget)}
                  data-testid="objectives-dominator"
                  data-case={other.caseId}
                >
                  #{String(other.ordinal)} <span className="break-all">{rowTitle(other)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <Pair
        view={view}
        row={row}
        pairCaseId={p.pairCaseId}
        boxRef={p.boxRef}
        onClose={p.onClosePair}
      />
      <dl className="grid grid-cols-1 gap-y-2">
        {row.candidate !== null ? (
          <Field label="Candidate ID">
            <Identifier value={row.candidate.candidateId} label="Candidate ID" />
          </Field>
        ) : null}
        <Field label="Case ID">
          <Identifier value={row.caseId} label="Case ID" />
        </Field>
      </dl>
    </div>
  )
}

const FILTERS: readonly ObjectiveFilter[] = [
  'ALL',
  'NON_DOMINATED',
  'DOMINATED',
  'UNJUDGED',
  'OUTSIDE',
  'UNAVAILABLE',
]

function ResultTable(p: {
  view: ObjectivesView
  state: ObjectivesState
  onChange: (patch: Partial<ObjectivesState>) => void
  onPair: (rowCaseId: string, otherCaseId: string, from: HTMLElement) => void
}) {
  const { view, state } = p
  const currency = view.source.currencyCode
  const listed = listedObjectiveRows(view, state)
  const changed = state.filter !== 'ALL' || state.sort !== 'ORDER' || state.search !== ''
  const byId = new Map(view.rows.map((row) => [row.caseId, row]))
  // the quantity of a condition that is set and is on neither axis gets a column
  const extra: ObjectiveMetricKey[] = []
  const onAxis = (key: ObjectiveMetricKey): boolean => key === view.x.key || key === view.y.key
  if (view.constraints.minPlanningNpv !== null && !onAxis('planningNpv')) extra.push('planningNpv')
  if (view.constraints.maxFirstProductionDay !== null && !onAxis('firstProductionDay')) {
    extra.push('firstProductionDay')
  }
  const selectedHidden =
    state.selectedCaseId !== null &&
    byId.has(state.selectedCaseId) &&
    !listed.some((row) => row.caseId === state.selectedCaseId)
  return (
    <section
      className="rounded-md border border-rock-700 bg-rock-900/40"
      data-testid="objectives-results"
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-rock-700 px-3 py-2">
        <h4 className="plate text-[11.5px] text-chalk">
          {tr('Cases')}{' '}
          <span className="text-mute" data-testid="objectives-listed-count">
            {tr('{shown} of {all} listed', { shown: listed.length, all: view.rows.length })}
          </span>
        </h4>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="search"
            value={state.search}
            onChange={(e) => p.onChange({ search: e.target.value })}
            placeholder={tr('Find a case')}
            aria-label={tr('Find a case')}
            className={`${INPUT} w-[130px]`}
            data-testid="objectives-search"
          />
          <label className="flex items-center gap-1 text-[11px] text-chalk-dim">
            {tr('Show')}
            <select
              className={INPUT}
              value={state.filter}
              onChange={(e) => p.onChange({ filter: e.target.value as ObjectiveFilter })}
              data-testid="objectives-filter"
            >
              {FILTERS.map((filter) => (
                <option key={filter} value={filter}>
                  {tr(filter === 'ALL' ? 'All cases' : MARK_LABEL[filter])}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1 text-[11px] text-chalk-dim">
            {tr('Order')}
            <select
              className={INPUT}
              value={state.sort}
              onChange={(e) => p.onChange({ sort: e.target.value as ObjectiveSort })}
              data-testid="objectives-sort"
            >
              <option value="ORDER">{tr('Experiment order')}</option>
              <option value="X">
                {tr('{metric}, lowest first', { metric: tr(OBJECTIVE_LABEL[view.x.key]) })}
              </option>
              <option value="Y">
                {tr('{metric}, lowest first', { metric: tr(OBJECTIVE_LABEL[view.y.key]) })}
              </option>
            </select>
          </label>
          <Button
            onClick={() => p.onChange({ filter: 'ALL', sort: 'ORDER', search: '' })}
            disabled={!changed}
            testId="objectives-reset-view"
          >
            {tr('Experiment order, all cases')}
          </Button>
        </div>
      </header>
      {selectedHidden ? (
        <p
          className="flex flex-wrap items-center gap-2 border-b border-rock-700 px-3 py-2 text-[11px] text-chalk-dim"
          role="note"
          data-testid="objectives-selected-hidden"
        >
          {tr(
            'The selected case is not in the list as it is filtered. It is still selected, and still part of the comparison.',
          )}
          <Button
            onClick={() => p.onChange({ filter: 'ALL', search: '' })}
            testId="objectives-show-selected"
          >
            {tr('Show all cases')}
          </Button>
        </p>
      ) : null}
      <div className="@container max-h-[520px] overflow-auto">
        <table className="w-full border-collapse" id={TABLE_ID} data-testid="objectives-table">
          <caption className="sr-only">
            {tr('Every case of the run with its state in this comparison — the plot in words')}
          </caption>
          <thead className="sticky top-0 z-[2]">
            <tr className="border-b border-rock-700">
              <th scope="col" className={`${TH} sticky left-0 z-[3]`}>
                {tr('Case')}
              </th>
              <th scope="col" className={TH}>
                {tr('In this comparison')}
              </th>
              <th scope="col" className={TH}>
                X · {tr(OBJECTIVE_LABEL[view.x.key])}
              </th>
              <th scope="col" className={TH}>
                Y · {tr(OBJECTIVE_LABEL[view.y.key])}
              </th>
              {extra.map((key) => (
                <th scope="col" key={key} className={TH}>
                  {tr(OBJECTIVE_LABEL[key])}
                </th>
              ))}
              <th scope="col" className={TH}>
                {tr('Dominated by')}
              </th>
              <th scope="col" className={TH}>
                {tr('Reason')}
              </th>
            </tr>
          </thead>
          <tbody>
            {listed.map((row) => {
              const selected = row.caseId === state.selectedCaseId
              const mark = markOf(view, row)
              const shownDominators = row.dominatedByCaseIds.slice(0, 3)
              const notes = row.reasons.map((reason) => reasonText(reason, currency))
              if (mark === 'NON_DOMINATED' && row.negativePlanningNpv === true) {
                notes.push(tr('The planning NPV is negative.'))
              }
              return (
                <tr
                  key={row.caseId}
                  data-testid="objectives-row"
                  data-case={row.caseId}
                  data-ordinal={row.ordinal}
                  data-selected={selected}
                  data-baseline={row.baseline}
                  data-mark={mark}
                  data-eligibility={row.eligibility}
                  className={`border-b border-rock-700/60 ${
                    selected ? 'bg-rock-700/50 shadow-[inset_3px_0_0_0_var(--color-lamp)]' : ''
                  }`}
                >
                  <th
                    scope="row"
                    className={`sticky left-0 z-[1] px-2 py-1 text-left font-normal ${
                      selected ? 'bg-rock-700' : 'bg-rock-800'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => p.onChange({ selectedCaseId: row.caseId, pairCaseId: null })}
                      aria-pressed={selected}
                      className="flex w-[min(190px,45cqw)] flex-wrap items-center gap-1.5 rounded px-1 py-0.5 text-left text-[11.5px] text-chalk hover:text-lamp focus-visible:outline focus-visible:outline-2 focus-visible:outline-lamp"
                      data-testid="objectives-row-select"
                    >
                      <span className="readout text-mute">#{String(row.ordinal)}</span>
                      <span className="break-all">{rowTitle(row)}</span>
                      {row.baseline ? <Tag tone="lamp">{tr('Baseline')}</Tag> : null}
                    </button>
                  </th>
                  <td className="px-2 py-1.5 text-[11px] text-chalk">
                    <span data-testid="objectives-row-mark">
                      <MarkBadge mark={mark} />
                    </span>
                  </td>
                  <td className={TD}>{valueText(view.x.key, row.values[view.x.key], currency)}</td>
                  <td className={TD}>{valueText(view.y.key, row.values[view.y.key], currency)}</td>
                  {extra.map((key) => (
                    <td key={key} className={TD}>
                      {valueText(key, row.values[key], currency)}
                    </td>
                  ))}
                  <td className="px-2 py-1 text-[11px] text-chalk-dim">
                    <span className="flex flex-wrap items-center gap-1">
                      {shownDominators.map((caseId) => {
                        const other = byId.get(caseId)
                        return other === undefined ? null : (
                          <button
                            key={caseId}
                            type="button"
                            className="readout rounded border border-rock-600 px-1 text-[11px] text-chalk hover:border-lamp hover:text-lamp focus-visible:outline focus-visible:outline-2 focus-visible:outline-lamp"
                            aria-label={tr('Show #{a} beside #{b}, which dominates it', {
                              a: row.ordinal,
                              b: other.ordinal,
                            })}
                            onClick={(event) => p.onPair(row.caseId, caseId, event.currentTarget)}
                            data-testid="objectives-row-dominator"
                            data-case={caseId}
                          >
                            #{String(other.ordinal)}
                          </button>
                        )
                      })}
                      {row.dominatedByCaseIds.length > shownDominators.length ? (
                        <span data-testid="objectives-row-more">
                          {tr('and {n} more', {
                            n: row.dominatedByCaseIds.length - shownDominators.length,
                          })}
                        </span>
                      ) : null}
                    </span>
                  </td>
                  <td className="px-2 py-1.5 text-[11px] text-mute">
                    <span className="break-words" data-testid="objectives-row-why">
                      {notes.join(' · ')}
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {listed.length === 0 ? (
        <p className="px-3 py-4 text-[11.5px] text-chalk-dim" data-testid="objectives-table-empty">
          {tr('No case matches what is shown. The run still has {all} case(s).', {
            all: view.rows.length,
          })}
        </p>
      ) : null}
    </section>
  )
}

function Answer(p: ObjectivesProps & { view: ObjectivesView }) {
  const { view, state } = p
  const scatter = objectiveScatter(view)
  const selected = view.rows.find((row) => row.caseId === state.selectedCaseId) ?? null
  const pairShown = selected !== null && pairOf(view, selected, state.pairCaseId) !== null
  const marks = (
    [
      'NON_DOMINATED',
      'DOMINATED',
      'UNJUDGED',
      'OUTSIDE',
    ] as const satisfies readonly ObjectiveMark[]
  ).filter((mark) => scatter.points.some((point) => point.mark === mark))
  // A pair is opened from a case that dominates: the keyboard goes INTO the
  // comparison with it, and back to what opened it when the person closes it
  // — with the change of the page, never by a timer.
  const box = useRef<HTMLDivElement | null>(null)
  const opener = useRef<HTMLElement | null>(null)
  const closedByPerson = useRef(false)
  const pairKey = pairShown ? `${state.selectedCaseId ?? ''}/${state.pairCaseId ?? ''}` : null
  // the pair this answer was FIRST drawn with: coming back to a view that had
  // one open (another tab and back, the results and back, an answer asked
  // for again) is not an opening — the keyboard stays where the person is
  const drawnPair = useRef(pairKey)
  useLayoutEffect(() => {
    if (pairKey === drawnPair.current) return
    drawnPair.current = pairKey
    if (pairKey !== null) {
      box.current?.focus()
      return
    }
    if (!closedByPerson.current) return
    closedByPerson.current = false
    // back to what opened it — or, when that is no longer on the page (its
    // row was filtered away meanwhile), to the nearest thing that still is
    const still = (selector: string) => document.querySelector<HTMLElement>(selector)
    const back =
      opener.current !== null && opener.current.isConnected
        ? opener.current
        : (still(
            '[data-testid="objectives-row"][data-selected="true"] [data-testid="objectives-row-select"]',
          ) ??
          still('[data-testid="objectives-selected-dominators"] button') ??
          still('[data-testid="objectives-show-selected"]') ??
          still('[data-testid="objectives-detail"]'))
    back?.focus()
  }, [pairKey])
  const openPair = (rowCaseId: string, otherCaseId: string, from: HTMLElement) => {
    opener.current = from
    p.onChange({ selectedCaseId: rowCaseId, pairCaseId: otherCaseId })
  }
  const { coverage } = view
  return (
    <>
      <div
        className="grid grid-cols-2 gap-2 sm:grid-cols-5"
        data-testid="objectives-counts"
        data-state={view.state}
      >
        <CountCard id="total" label="Cases of the run" value={String(coverage.total)} />
        <CountCard
          id="unavailable"
          label="No data"
          value={String(coverage.unavailable)}
          note={tr('no number this question needs')}
        />
        <CountCard
          id="outside"
          label="Outside the conditions"
          value={String(coverage.outside)}
          note={tr('left out by a condition set here')}
        />
        <CountCard id="eligible" label="Eligible" value={String(coverage.eligible)} />
        <CountCard
          id="nonDominated"
          label="Non-dominated"
          value={coverage.nonDominated === null ? tr('Not judged') : String(coverage.nonDominated)}
          {...(coverage.nonDominated === null
            ? { note: tr('fewer than two cases to compare') }
            : {})}
        />
      </div>
      <p className="break-words text-[11px] text-chalk-dim" data-testid="objectives-question">
        {questionLine(view)}
      </p>
      <AnswerNotices view={view} />
      <section
        className="rounded-md border border-rock-700 bg-rock-900/40 p-3"
        data-testid="objectives-plot-card"
      >
        {scatter.points.length === 0 ? (
          <p
            className="py-6 text-center text-[11.5px] text-chalk-dim"
            data-testid="objectives-plot-empty"
          >
            {tr(
              'No case of this run has every number this question needs, so there is nothing to plot.',
            )}
          </p>
        ) : (
          <>
            <ObjectivesPlot
              scatter={scatter}
              x={view.x}
              y={view.y}
              selectedCaseId={state.selectedCaseId}
              onSelect={(caseId) => p.onChange({ selectedCaseId: caseId, pairCaseId: null })}
              describedBy={TABLE_ID}
            />
            <PlotLegend marks={marks} baseline={scatter.points.some((pt) => pt.row.baseline)} />
          </>
        )}
        <p className="mt-2 text-[10.5px] text-mute" data-testid="objectives-plot-note">
          {tr(
            'Every mark is one row of the table below. No line joins two cases: nothing between them was evaluated.',
          )}{' '}
          {scatter.undrawn.length > 0
            ? tr(
                '{n} case(s) lack a number this question needs and are not drawn; the table lists them with the reason.',
                { n: scatter.undrawn.length },
              )
            : ''}
        </p>
      </section>
      <section
        className="rounded-md border border-rock-700 bg-rock-900/60 p-3 focus:outline-none"
        aria-label={tr('Selected case')}
        // (takes the keyboard only when nothing nearer is left to give it back to)
        tabIndex={-1}
        data-testid="objectives-detail"
      >
        <h4 className="plate mb-2 text-[11.5px] text-chalk">{tr('Selected case')}</h4>
        <SelectedCase
          view={view}
          row={selected}
          pairCaseId={state.pairCaseId}
          boxRef={box}
          onPair={(otherCaseId, from) => {
            if (selected !== null) openPair(selected.caseId, otherCaseId, from)
          }}
          onClosePair={() => {
            closedByPerson.current = true
            p.onChange({ pairCaseId: null })
          }}
        />
      </section>
      <ResultTable view={view} state={state} onChange={p.onChange} onPair={openPair} />
      <details
        className="rounded-md border border-rock-700 bg-rock-900/40 px-3 py-2"
        data-testid="objectives-unsupported"
      >
        <summary className="plate cursor-pointer text-[11px] text-chalk-dim">
          {tr('What a run does not answer')}
        </summary>
        <p className="mt-2 text-[11px] text-chalk-dim">
          {tr(
            'A run stores no comparable result of the following, and none is estimated from another number:',
          )}{' '}
          {view.metrics
            .filter((metric) => !metric.supported)
            .map((metric) => tr(UNSUPPORTED_LABEL[metric.key] ?? metric.key))
            .join(' · ')}
        </p>
      </details>
    </>
  )
}

/** two objectives over one ended run */
export function ObjectivesBody(p: ObjectivesProps) {
  const dirty = isDirty(p.state.form, p.state.applied)
  const view = p.answer
  const canSave = view !== null && !dirty && !p.refreshing
  const blocked =
    view === null
      ? 'There is no answer to save.'
      : dirty
        ? 'Apply the question first: the file is the answer to the question that was applied.'
        : p.refreshing
          ? 'The question is being asked again.'
          : null
  return (
    <section
      className="flex min-w-0 flex-col gap-3"
      data-testid="objectives"
      data-run={p.runId}
      data-state={view !== null ? view.state : p.problem !== null ? 'REFUSED' : 'PENDING'}
      data-dirty={dirty}
      aria-label={tr('Objective comparison')}
    >
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-[13.5px] text-chalk">{tr('Objective comparison')}</h4>
            {view !== null ? <Tag>{tr(KIND_LABEL[view.source.kind])}</Tag> : null}
          </div>
          <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 sm:grid-cols-3">
            <Field label="Run ID">
              <Identifier value={p.runId} label="Run ID" />
            </Field>
            <Field label="Mine">
              {p.mineName ?? '—'}{' '}
              <span className="readout text-mute">{view?.source.scenarioId ?? ''}</span>
            </Field>
            <Field label="Currency">
              <span data-testid="objectives-currency">
                {view !== null ? (view.source.currencyCode ?? '—') : (p.currency ?? '—')}
              </span>
            </Field>
          </dl>
        </div>
        <Button
          onClick={p.onSave}
          disabled={!canSave}
          title={blocked === null ? undefined : tr(blocked)}
          testId="objectives-save"
        >
          {tr('Save the analysis as JSON')}
        </Button>
      </header>
      <QuestionForm {...p} dirty={dirty} />
      {dirty ? (
        <Notice tone="info" testId="objectives-dirty">
          {tr(
            view === null
              ? 'The question was changed and is not applied yet.'
              : 'The question was changed and is not applied yet. What is shown below is the answer to the question applied before; it cannot be saved until this one is applied.',
          )}
        </Notice>
      ) : null}
      {p.problem !== null ? (
        <Notice
          tone={p.problem.reasonCode === 'ECONOMICS_NOT_CONFIGURED' ? 'warn' : 'danger'}
          testId="objectives-problem"
        >
          {tr(objectivesRefusalText(p.problem.code, p.problem.reasonCode))}{' '}
          <span className="readout break-words">
            {[p.problem.code, p.problem.reasonCode].filter((text) => text !== null).join(' / ')}:{' '}
            {p.problem.message}
          </span>{' '}
          <Button onClick={p.onAsk} testId="objectives-ask-again">
            {tr('Ask the server again')}
          </Button>
        </Notice>
      ) : view === null ? (
        <p className="px-1 py-3 text-[11.5px] text-mute" data-testid="objectives-pending">
          {tr(p.pending ? 'Loading…' : 'The server has not answered yet.')}
        </p>
      ) : (
        <Answer {...p} view={view} />
      )}
    </section>
  )
}

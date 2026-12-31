/**
 * Phase 24E (rule 239) — what the objectives view SHOWS, as pure functions of
 * what the backend answered.
 *
 * The backend decides which cases of a run are compared, which are outside a
 * condition and which are dominated (`experiments/objectives.py`). Nothing of
 * that is decided again here: this module never orders two cases by an
 * objective to say which is better. What it decides is presentation only —
 * what the text of the form is as a request, whether an answer is the answer
 * to the question that is open, where a stored number sits on an axis, which
 * rows a filter hides, what a state is called.
 */
import type { Vars } from '@/i18n/t'
import type {
  ObjectiveAxis,
  ObjectiveConstraintKey,
  ObjectiveMetricKey,
  ObjectiveRow,
  ObjectivesQuestion,
  ObjectivesView,
  ObjectiveUnitKind,
} from '@/types/experiments'
import { factorText, niceTicks } from './model'

/** the objectives a run answers, in the backend's declared order */
export const OBJECTIVE_KEYS: readonly ObjectiveMetricKey[] = [
  'firstProductionDay',
  'planningNpv',
  'undiscountedNetCashflow',
  'planningIrr',
  'mineDurationDays',
]

/** what an objective is called (an i18n key: the English text) */
export const OBJECTIVE_LABEL: Record<ObjectiveMetricKey, string> = {
  firstProductionDay: 'First production',
  planningNpv: 'Planning NPV',
  undiscountedNetCashflow: 'Undiscounted net cashflow',
  planningIrr: 'Planning IRR',
  mineDurationDays: 'Mine duration',
}

/** which way an objective is better — the backend's `direction`, in words */
export const DIRECTION_LABEL = { MIN: 'lower is better', MAX: 'higher is better' } as const

/** what a run does not answer, as the reader would look for it */
export const UNSUPPORTED_LABEL: Record<string, string> = {
  minedTonnes: 'Mined tonnes',
  grade: 'Grade',
  recovery: 'Recovery',
  dilution: 'Dilution',
  unitProductionCost: 'Unit production cost',
  ventilation: 'Ventilation',
  energy: 'Energy',
  carbon: 'Carbon',
  safety: 'Safety',
  groundStability: 'Ground stability',
  equipmentUtilisation: 'Equipment utilisation',
}

// --------------------------------------------------------------------------- //
// the question: what is typed, and what is asked
// --------------------------------------------------------------------------- //
/** the form as it is being edited: the bounds are the text that was typed */
export interface ObjectivesForm {
  x: ObjectiveMetricKey
  y: ObjectiveMetricKey
  minNpvText: string
  maxDayText: string
}

export type ObjectiveMark = 'NON_DOMINATED' | 'DOMINATED' | 'UNJUDGED' | 'OUTSIDE' | 'UNAVAILABLE'
export type ObjectiveFilter = 'ALL' | ObjectiveMark
export type ObjectiveSort = 'ORDER' | 'X' | 'Y'

export interface ObjectivesState {
  /** the view is open for the run that is open (it is opened by the person) */
  open: boolean
  /** the question that IS asked: the answer shown is the answer to this */
  applied: ObjectivesQuestion
  form: ObjectivesForm
  selectedCaseId: string | null
  /** a case that dominates the selected one, shown beside it (null: none) */
  pairCaseId: string | null
  filter: ObjectiveFilter
  sort: ObjectiveSort
  search: string
}

/** the question a view opens on: the axes are always sent, never left to the server */
export const DEFAULT_QUESTION: ObjectivesQuestion = {
  x: 'firstProductionDay',
  y: 'planningNpv',
  minPlanningNpv: null,
  maxFirstProductionDay: null,
}

export function formOf(question: ObjectivesQuestion): ObjectivesForm {
  return {
    x: question.x,
    y: question.y,
    minNpvText: question.minPlanningNpv ?? '',
    maxDayText: question.maxFirstProductionDay ?? '',
  }
}

export const INITIAL_OBJECTIVES: ObjectivesState = {
  open: false,
  applied: DEFAULT_QUESTION,
  form: formOf(DEFAULT_QUESTION),
  selectedCaseId: null,
  pairCaseId: null,
  filter: 'ALL',
  sort: 'ORDER',
  search: '',
}

export interface BoundProblem {
  text: string
  vars?: Vars
}

/** a bound as the server takes one: a JSON number, nothing else */
const JSON_NUMBER = /^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$/

/** a digit that is not 0 before the exponent: the number is not 0 as it is
 * WRITTEN, whatever a double makes of it (`-0.0e-400` is 0; `1e-400` is not) */
function writtenAsNotZero(typed: string): boolean {
  return /[1-9]/.test(typed.split(/[eE]/)[0] ?? '')
}

/** The text of a bound → what is sent. Blank is NO condition (never 0); `0`
 * is a condition. A text that is not one finite number is a problem said
 * here — the server would refuse it too — and nothing is sent in its place.
 *
 * The text is judged AS IT IS TYPED, before it is given one spelling: a
 * number written as not 0 that a double holds as 0 (`1e-400`, `-2e-324`) is
 * a problem, never the condition `0` — the server refuses that text too
 * (422), and the one spelling of it would be another question. */
export function parseBound(
  text: string,
  kind: 'AMOUNT' | 'DAYS',
): { value: string | null; problem: BoundProblem | null } {
  const typed = text.trim()
  if (typed === '') return { value: null, problem: null }
  const value = Number(typed)
  if (!JSON_NUMBER.test(typed) || !Number.isFinite(value)) {
    return {
      value: null,
      problem: {
        text: '"{value}" is not a number. Write digits only, with a point for decimals.',
        vars: { value: typed },
      },
    }
  }
  if (value === 0 && writtenAsNotZero(typed)) {
    return {
      value: null,
      problem: {
        text: '"{value}" is written as a number that is not 0, and is too small to be told from 0 here. Write 0, or a number that is not this small.',
        vars: { value: typed },
      },
    }
  }
  if (kind === 'DAYS' && value < 0) {
    return { value: null, problem: { text: 'A number of days cannot be negative.' } }
  }
  // one spelling per number: `400.0`, `4e2` and `400` are one question (`-0` is 0)
  return { value: String(value === 0 ? 0 : value), problem: null }
}

/** the request the form is — or what keeps it from being one */
export function questionOf(form: ObjectivesForm): {
  question: ObjectivesQuestion | null
  problems: Record<ObjectiveConstraintKey, BoundProblem | null>
} {
  const amount = parseBound(form.minNpvText, 'AMOUNT')
  const days = parseBound(form.maxDayText, 'DAYS')
  const problems = { minPlanningNpv: amount.problem, maxFirstProductionDay: days.problem }
  if (amount.problem !== null || days.problem !== null || form.x === form.y) {
    return { question: null, problems }
  }
  return {
    question: {
      x: form.x,
      y: form.y,
      minPlanningNpv: amount.value,
      maxFirstProductionDay: days.value,
    },
    problems,
  }
}

export function sameQuestion(a: ObjectivesQuestion, b: ObjectivesQuestion): boolean {
  return (
    a.x === b.x &&
    a.y === b.y &&
    a.minPlanningNpv === b.minPlanningNpv &&
    a.maxFirstProductionDay === b.maxFirstProductionDay
  )
}

/** `true` while the form is not the question that was asked: what is shown is
 * then the answer to the EARLIER question, and it is said — and not saved */
export function isDirty(form: ObjectivesForm, applied: ObjectivesQuestion): boolean {
  const made = questionOf(form).question
  return made === null || !sameQuestion(made, applied)
}

/** choose an objective for one axis; choosing the other axis's objective
 * exchanges the two — two different objectives at all times */
export function withAxis(
  form: ObjectivesForm,
  axis: 'x' | 'y',
  key: ObjectiveMetricKey,
): ObjectivesForm {
  const other = axis === 'x' ? 'y' : 'x'
  return form[other] === key
    ? { ...form, [axis]: key, [other]: form[axis] }
    : { ...form, [axis]: key }
}

/** The key an answer is kept under: everything the question is — the
 * experiment, the run, the axes IN THEIR ORDER, and each condition with its
 * value (null: not set). An answer is never read under another key. */
export function objectivesKey(
  experimentId: string | null,
  runId: string | null,
  question: ObjectivesQuestion,
): readonly unknown[] {
  return [
    'experiments',
    'objectives',
    experimentId,
    runId,
    question.x,
    question.y,
    question.minPlanningNpv,
    question.maxFirstProductionDay,
  ]
}

function boundAnswers(sent: string | null, applied: { value: number } | null): boolean {
  if (sent === null || applied === null) return sent === null && applied === null
  return Number(sent) === applied.value
}

/** `true` when the answer says it is the answer to THIS question of THIS
 * run — its own source, axes and conditions, not the key it arrived under */
export function answersQuestion(
  view: ObjectivesView,
  experimentId: string | null,
  runId: string | null,
  question: ObjectivesQuestion,
): boolean {
  return (
    view.source.experimentId === experimentId &&
    view.source.runId === runId &&
    view.x.key === question.x &&
    view.y.key === question.y &&
    boundAnswers(question.minPlanningNpv, view.constraints.minPlanningNpv) &&
    boundAnswers(question.maxFirstProductionDay, view.constraints.maxFirstProductionDay)
  )
}

/** the name of a saved analysis: the run, and the question it answers */
export function objectivesFilename(
  experimentId: string,
  runId: string,
  question: ObjectivesQuestion,
): string {
  const safe = (text: string): string => text.replace(/[^0-9A-Za-z.-]/g, '_')
  const parts = [`experiment-${experimentId}-run-${runId}-objectives`, question.x, question.y]
  if (question.minPlanningNpv !== null) parts.push(`npv-min-${safe(question.minPlanningNpv)}`)
  if (question.maxFirstProductionDay !== null) {
    parts.push(`day-max-${safe(question.maxFirstProductionDay)}`)
  }
  return `${parts.join('-')}.json`
}

// --------------------------------------------------------------------------- //
// the rows
// --------------------------------------------------------------------------- //
export function rowTitle(row: ObjectiveRow): string {
  return row.label ?? row.candidate?.candidateId ?? `#${String(row.ordinal)}`
}

/** what a row IS in this answer — the backend's eligibility and dominance,
 * as one state to draw and to name */
export function markOf(view: ObjectivesView, row: ObjectiveRow): ObjectiveMark {
  if (row.eligibility === 'UNAVAILABLE') return 'UNAVAILABLE'
  if (row.eligibility === 'OUTSIDE') return 'OUTSIDE'
  if (view.state !== 'READY' || row.dominance === null) return 'UNJUDGED'
  return row.dominance
}

/** what a state is called on screen (an i18n key) */
export const MARK_LABEL: Record<ObjectiveMark, string> = {
  NON_DOMINATED: 'Non-dominated',
  DOMINATED: 'Dominated',
  UNJUDGED: 'Not judged',
  OUTSIDE: 'Outside the conditions',
  UNAVAILABLE: 'No data',
}

/** an axis shows a stored number in a unit a person reads: days as they are,
 * an amount in millions, a rate in percent */
export function axisScale(kind: ObjectiveUnitKind): number {
  return kind === 'CURRENCY' ? 1e6 : kind === 'FRACTION_PER_YEAR' ? 0.01 : 1
}

function searchText(row: ObjectiveRow): string {
  return [
    rowTitle(row),
    `#${String(row.ordinal)}`,
    row.candidate?.candidateId ?? '',
    row.factors === null ? '' : factorText(row.factors),
    ...row.reasons.map((r) => [r.status, r.stage, r.reason].filter((p) => p !== null).join(' ')),
  ]
    .join(' ')
    .toLowerCase()
}

/** The rows as they are LISTED. A filter hides rows and a sort moves them —
 * the answer, its counts and who dominates whom are what the server said,
 * whatever is listed. A sort by an objective lists its stored values in
 * increasing order; a row without one comes after every row that has one. */
export function listedObjectiveRows(
  view: ObjectivesView,
  state: { filter: ObjectiveFilter; sort: ObjectiveSort; search: string },
): ObjectiveRow[] {
  const needle = state.search.trim().toLowerCase()
  const kept = view.rows.filter(
    (row) =>
      (state.filter === 'ALL' || markOf(view, row) === state.filter) &&
      (needle === '' || searchText(row).includes(needle)),
  )
  if (state.sort === 'ORDER') return kept
  const key = state.sort === 'X' ? view.x.key : view.y.key
  const valueOf = (row: ObjectiveRow): number => row.values[key] ?? Number.POSITIVE_INFINITY
  return kept
    .map((row, index) => ({ row, index }))
    .sort((a, b) => valueOf(a.row) - valueOf(b.row) || a.index - b.index)
    .map((entry) => entry.row)
}

/** the cases that dominate a row, as rows — every one the server named, in
 * the order of the run, whatever a filter lists */
export function dominatorsOf(view: ObjectivesView, row: ObjectiveRow): ObjectiveRow[] {
  const byId = new Map(view.rows.map((r) => [r.caseId, r]))
  return row.dominatedByCaseIds
    .map((caseId) => byId.get(caseId))
    .filter((r): r is ObjectiveRow => r !== undefined)
}

export interface PairLine {
  axis: ObjectiveAxis
  mine: number | null
  theirs: number | null
  /** the two stored numbers are the same number (null: one is not there) */
  same: boolean | null
}

/** A row beside ONE of the cases the server says dominate it: the two stored
 * numbers of each objective, and whether they are the same number. Which of
 * two different numbers is the better one is not worked out here — the
 * server said that the other case is at least as good in both, so where the
 * numbers differ it is the other case's that is better. `null` for a pair
 * the server did not name. */
export function pairOf(
  view: ObjectivesView,
  row: ObjectiveRow,
  otherCaseId: string | null,
): { other: ObjectiveRow; lines: [PairLine, PairLine] } | null {
  if (otherCaseId === null || !row.dominatedByCaseIds.includes(otherCaseId)) return null
  const other = view.rows.find((r) => r.caseId === otherCaseId)
  if (other === undefined) return null
  const line = (axis: ObjectiveAxis): PairLine => {
    const mine = row.values[axis.key]
    const theirs = other.values[axis.key]
    return { axis, mine, theirs, same: mine === null || theirs === null ? null : mine === theirs }
  }
  return { other, lines: [line(view.x), line(view.y)] }
}

// --------------------------------------------------------------------------- //
// the plot
// --------------------------------------------------------------------------- //
export interface ObjectivePoint {
  row: ObjectiveRow
  mark: ObjectiveMark
  x: number
  y: number
  /** the rows drawn at exactly this place, this one included, in run order */
  stack: string[]
}
export interface ObjectiveAxisScale {
  low: number
  high: number
  ticks: number[]
  /** the axis runs through zero: a line is drawn there */
  zero: boolean
}
export interface ObjectiveScatter {
  points: ObjectivePoint[]
  /** the rows that are no point: a number this question needs is not there
   * (an objective, or the quantity of a condition that is set) */
  undrawn: ObjectiveRow[]
  x: ObjectiveAxisScale
  y: ObjectiveAxisScale
}

function scaleOf(values: readonly number[]): ObjectiveAxisScale {
  const ticks = values.length === 0 ? [0, 1] : niceTicks(Math.min(...values), Math.max(...values))
  const low = ticks[0] as number
  const high = ticks[ticks.length - 1] as number
  return { low, high, ticks, zero: low < 0 && high > 0 }
}

/** A point per row that is compared or is outside a condition — the rows
 * that have both numbers and a state to show. Both axes run the way the
 * numbers do (left to right, bottom to top): which way is BETTER is said in
 * the axis title, never by turning an axis round. Rows at exactly the same
 * place are each a point of their own and know of one another. */
export function objectiveScatter(view: ObjectivesView): ObjectiveScatter {
  const drawn: { row: ObjectiveRow; x: number; y: number }[] = []
  const undrawn: ObjectiveRow[] = []
  for (const row of view.rows) {
    const x = row.values[view.x.key]
    const y = row.values[view.y.key]
    if (row.eligibility !== 'UNAVAILABLE' && x !== null && y !== null) drawn.push({ row, x, y })
    else undrawn.push(row)
  }
  const stacks = new Map<string, string[]>()
  for (const point of drawn) {
    const place = `${String(point.x)}|${String(point.y)}`
    stacks.set(place, [...(stacks.get(place) ?? []), point.row.caseId])
  }
  return {
    points: drawn.map((point) => ({
      ...point,
      mark: markOf(view, point.row),
      stack: stacks.get(`${String(point.x)}|${String(point.y)}`) ?? [point.row.caseId],
    })),
    undrawn,
    x: scaleOf(drawn.map((point) => point.x)),
    y: scaleOf(drawn.map((point) => point.y)),
  }
}

/** the case a click on a place selects: the next of the cases drawn there
 * after the selected one — every case at one place can be reached */
export function nextInStack(stack: readonly string[], selectedCaseId: string | null): string {
  const at = selectedCaseId === null ? -1 : stack.indexOf(selectedCaseId)
  return stack[(at + 1) % stack.length] as string
}

/** The view is open because someone opened it, on a run that has ended
 * (rule 239 (h)). A run that is still going has no such view — and when it
 * ends, nothing opens by itself: `ended` false closes it, `null` (the run is
 * not known yet) and `true` leave it as it is. */
export function objectivesWhileRun(state: ObjectivesState, ended: boolean | null): ObjectivesState {
  return ended === false && state.open ? { ...state, open: false, pairCaseId: null } : state
}

/** The server refused THIS question because it names an amount and the run
 * was kept on inputs without economic assumptions (`ECONOMICS_NOT_CONFIGURED`):
 * the cause, and what the person can ask instead — the same run answers a
 * question that names no amount. */
export const NO_ECONOMICS_REFUSAL =
  'The kept inputs of this run hold no planning economics assumptions, so the run stores no amount and has no currency: planning NPV and undiscounted net cashflow cannot be compared, and no planning-NPV bound can be set. Choose first production and mine duration as the objectives, leave the planning-NPV bound empty and apply. The run can still be read and exported.'

/** Said with an ANSWER whose source names no currency (the server: no
 * assumptions were captured) — why the amounts are not offered here. */
export const NO_ECONOMICS_NOTE =
  'The kept inputs of this run hold no planning economics assumptions: no amount is stored and there is no currency. Planning NPV, undiscounted net cashflow and a planning-NPV bound are not compared for this run, and its planning IRR is not configured.'

/** What it means that THIS question got no answer (the server's code and
 * reason decide; the text explains and guesses nothing). `NO_ANSWER` is the
 * one case in which the server said nothing at all; every other code is
 * something it answered. */
export function objectivesRefusalText(code: string, reasonCode: string | null): string {
  if (code === 'EXPERIMENT_OBJECTIVES_UNAVAILABLE') {
    return reasonCode === 'CONTRACT_UNSUPPORTED'
      ? 'This run was recorded under a contract this version does not read, so its objectives are not compared here. The run can still be read and exported.'
      : reasonCode === 'CURRENCY_NOT_ESTABLISHED'
        ? 'The record of the kept inputs this run names cannot be read, so the currency of its amounts is not known and its objectives are not compared here. The run can still be read and exported.'
        : reasonCode === 'ECONOMICS_NOT_CONFIGURED'
          ? NO_ECONOMICS_REFUSAL
          : 'The objectives of this run are not compared here. The run can still be read and exported.'
  }
  if (code === 'EXPERIMENT_RUN_NOT_FINISHED') {
    return 'The run has not ended. Its objectives are compared once it has.'
  }
  if (code === 'EXPERIMENT_RECORD_DAMAGED') {
    return 'A stored record of this run is damaged. No number of it is compared and no analysis file is made.'
  }
  if (code === 'VALIDATION_ERROR') return 'The server refused this question.'
  if (code === 'NO_ANSWER') {
    return 'The server did not answer this question. Nothing is shown in its place.'
  }
  return 'The server answered with a problem instead of a comparison. Nothing is shown in its place.'
}

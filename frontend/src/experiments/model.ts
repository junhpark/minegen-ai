/**
 * Phase 24D (rule 238) — what the experiment workspace SHOWS, as pure
 * functions of what the backend answered. Nothing here is an engineering
 * calculation: every number is a stored backend value (a difference is the
 * backend's `difference`, never a subtraction made here), and what this
 * module decides is presentation only — the order of rows on screen, which
 * rows a filter hides, where a value sits in a grid or on an axis, how long
 * to wait before asking again.
 */
import type { Vars } from '@/i18n/t'
import type { WhatIfOutcome } from '@/types/analysis'
import type {
  BaselineDifference,
  CandidateCaseView,
  CaseExecution,
  ExperimentDefinition,
  ExperimentKind,
  FactorKey,
  FactorMap,
  RunStatus,
  RunView,
  WhatIfCaseView,
} from '@/types/experiments'

/** the nine factors of a what-if, in the backend's declared order */
export const FACTOR_KEYS: readonly FactorKey[] = [
  'grossRevenuePerMinedTonne',
  'developmentCost',
  'miningCost',
  'processingCost',
  'backfillCost',
  'initialCapital',
  'discountRate',
  'developmentRate',
  'miningRate',
]

/** the label of a factor (an i18n key: the English text) */
export const FACTOR_LABEL: Record<FactorKey, string> = {
  grossRevenuePerMinedTonne: 'Revenue per mined tonne',
  developmentCost: 'Development cost',
  miningCost: 'Mining cost',
  processingCost: 'Processing cost',
  backfillCost: 'Backfill cost',
  initialCapital: 'Initial capital',
  discountRate: 'Discount rate',
  developmentRate: 'Development rate',
  miningRate: 'Mining rate',
}

/** a factor multiplies the scenario's value: any number in (0, FACTOR_MAX] */
export const FACTOR_MAX = 10
export const TERMINAL: readonly RunStatus[] = ['SUCCEEDED', 'PARTIAL', 'FAILED', 'CANCELLED']

export function isTerminal(status: RunStatus): boolean {
  return TERMINAL.includes(status)
}

// --------------------------------------------------------------------------- //
// a what-if draft: values as the user typed them
// --------------------------------------------------------------------------- //
export interface AxisDraft {
  key: FactorKey
  text: string
}

/** something that keeps a draft from being a request: an i18n key, what goes
 * into it, and the factor it is about (when it is about one) */
export interface Problem {
  text: string
  vars?: Vars
  factor?: FactorKey
}

/** `"0.8, 1.0, 1.2"` → the numbers, and what is wrong with the text. The
 * server decides what an experiment is; this says early what it will say. */
export function parseValues(text: string): { values: number[]; problems: Problem[] } {
  const parts = text
    .split(/[\s,;]+/)
    .map((part) => part.trim())
    .filter((part) => part !== '')
  const values: number[] = []
  const problems: Problem[] = []
  for (const part of parts) {
    const value = Number(part)
    if (!/^[0-9]*\.?[0-9]+$/.test(part) || !Number.isFinite(value)) {
      problems.push({ text: '"{value}" is not a number', vars: { value: part } })
    } else if (!(value > 0 && value <= FACTOR_MAX)) {
      problems.push({
        text: '{value} is outside the range: more than 0, at most {max}',
        vars: { value: part, max: FACTOR_MAX },
      })
    } else if (values.includes(value)) {
      problems.push({ text: '{value} is given more than once', vars: { value: part } })
    } else {
      values.push(value)
    }
  }
  if (parts.length === 0) problems.push({ text: 'No multiplier is given' })
  return { values, problems }
}

export interface DraftCase {
  ordinal: number
  factors: Partial<FactorMap>
  baseline: boolean
}

/** The cases the axes make, in the order the backend makes them: the
 * RIGHT-most axis changes fastest. Shown before a request is sent, so that
 * what is submitted is what was seen; the backend's list is the definition. */
export function previewCases(axes: readonly { key: FactorKey; values: readonly number[] }[]): {
  cases: DraftCase[]
  problems: Problem[]
} {
  const problems: Problem[] = []
  const keys = axes.map((axis) => axis.key)
  if (axes.length === 0) problems.push({ text: 'There is no axis' })
  if (new Set(keys).size !== keys.length) {
    problems.push({ text: 'The same factor is used for more than one axis' })
  }
  let combos: number[][] = [[]]
  for (const axis of axes) {
    combos = combos.flatMap((combo) => axis.values.map((value) => [...combo, value]))
  }
  const cases = (axes.length === 0 ? [] : combos).map((combo, index) => {
    const factors: Partial<FactorMap> = {}
    combo.forEach((value, position) => {
      const key = keys[position]
      if (key !== undefined) factors[key] = value
    })
    return { ordinal: index + 1, factors, baseline: combo.every((value) => value === 1) }
  })
  const baselines = cases.filter((c) => c.baseline).length
  if (cases.length > 0 && baselines !== 1) {
    problems.push({
      text: 'Exactly one case must leave every factor at 1 — the baseline. Give 1 once on every axis.',
    })
  }
  return { cases, problems }
}

/** A new request key. One key is ONE request: a retry after a lost answer
 * sends the same key again; only a new intent makes a new one. */
export function newRequestKey(): string {
  return crypto.randomUUID()
}

// --------------------------------------------------------------------------- //
// the rows of a run
// --------------------------------------------------------------------------- //
export interface Row {
  caseId: string
  ordinal: number
  baseline: boolean
  /** what the row is called on screen */
  title: string
  /** a what-if row: its nine factors; a candidate row: null */
  factors: FactorMap | null
  /** a candidate row: its candidate; a what-if row: null */
  candidate: {
    candidateId: string
    rank: number | null
    family: string | null
    targetGradient: number | null
  } | null
  execution: CaseExecution
  outcome: WhatIfOutcome | null
  difference: BaselineDifference | null
  /** why the row shows no number, in the backend's words (null: it shows them) */
  reason: string | null
  source: WhatIfCaseView | CandidateCaseView
}

function isCandidateCase(c: WhatIfCaseView | CandidateCaseView): c is CandidateCaseView {
  return 'candidateId' in c
}

/** the factors of a what-if row that are not 1, as `key × value` text */
export function factorText(factors: FactorMap): string {
  const changed = FACTOR_KEYS.filter((key) => factors[key] !== 1)
  return changed.length === 0
    ? ''
    : changed.map((key) => `${key} ×${String(factors[key])}`).join(', ')
}

function reasonOf(c: WhatIfCaseView | CandidateCaseView): string | null {
  if (c.execution === 'DAMAGED') return c.problem ?? 'DAMAGED'
  if (c.execution === 'NOT_RUN') return 'NOT_RUN'
  if (c.execution === 'PENDING') return 'PENDING'
  if (c.error !== null) return `${c.error.stage}: ${c.error.code}`
  if (c.outcome !== null && c.outcome.status !== 'AVAILABLE') {
    return c.outcome.reason ?? c.outcome.status
  }
  return null
}

/** One row per case, in the order of the definition the run was registered
 * with — the order of the backend's list, kept. */
export function rowsOf(run: RunView): Row[] {
  return run.cases.map((c): Row => {
    const candidate = isCandidateCase(c)
      ? {
          candidateId: c.candidateId,
          rank: c.rank,
          family: c.family,
          targetGradient: c.targetGradient,
        }
      : null
    return {
      caseId: c.caseId,
      ordinal: c.ordinal,
      baseline: c.baseline,
      title: c.label ?? (candidate !== null ? candidate.candidateId : `#${String(c.ordinal)}`),
      factors: isCandidateCase(c) ? null : c.factors,
      candidate,
      execution: c.execution,
      outcome: c.outcome,
      difference: c.difference,
      reason: reasonOf(c),
      source: c,
    }
  })
}

export type SortKey = 'ORDER' | 'NPV_DESC' | 'DURATION_ASC'
export type StatusFilter = 'ALL' | 'WITH_NUMBERS' | 'WITHOUT_NUMBERS'

function numberOr(value: number | null | undefined, fallback: number): number {
  return value === null || value === undefined ? fallback : value
}

/** The rows as they are LISTED: a filter hides rows, a sort moves them. The
 * run, its baseline and the differences are untouched — a row without a
 * number sorts after every row that has one. */
export function listedRows(
  rows: readonly Row[],
  view: { sort: SortKey; status: StatusFilter; search: string },
): Row[] {
  const needle = view.search.trim().toLowerCase()
  const kept = rows.filter((row) => {
    const numbered = row.outcome !== null && row.outcome.status === 'AVAILABLE'
    if (view.status === 'WITH_NUMBERS' && !numbered) return false
    if (view.status === 'WITHOUT_NUMBERS' && numbered) return false
    if (needle === '') return true
    const text = [
      row.title,
      row.candidate?.candidateId ?? '',
      row.factors === null ? '' : factorText(row.factors),
      row.reason ?? '',
    ]
      .join(' ')
      .toLowerCase()
    return text.includes(needle)
  })
  if (view.sort === 'ORDER') return kept
  const key = (row: Row): number =>
    view.sort === 'NPV_DESC'
      ? -numberOr(row.outcome?.planningNpv, Number.NEGATIVE_INFINITY)
      : numberOr(row.outcome?.mineDurationDays, Number.POSITIVE_INFINITY)
  return kept
    .map((row, index) => ({ row, index }))
    .sort((a, b) => key(a.row) - key(b.row) || a.index - b.index)
    .map((entry) => entry.row)
}

// --------------------------------------------------------------------------- //
// the two plots
// --------------------------------------------------------------------------- //
export type Metric = 'planningNpv' | 'mineDurationDays'

export interface HeatCell {
  row: Row
  value: number | null
  /** where the value sits between the lowest and the highest shown: 0 … 1 */
  level: number | null
}
export interface Heatmap {
  rowKey: FactorKey
  columnKey: FactorKey
  rowValues: number[]
  columnValues: number[]
  /** `cells[i][j]`: row value i, column value j */
  cells: HeatCell[][]
  low: number | null
  high: number | null
  /** the axes beyond the first two, each held at ONE of its values: the grid
   * is the slice of the experiment at these values (empty for two axes) */
  fixed: { key: FactorKey; values: number[]; index: number }[]
}

/** where an axis is held when nothing was chosen: at 1 — the baseline's value */
function restingIndex(values: readonly number[]): number {
  const at = values.indexOf(1)
  return at < 0 ? 0 : at
}

/** A what-if of two or more axes as a grid: the FIRST axis is the rows, the
 * second the columns (the backend's product order, the right-most axis
 * fastest); every further axis is held at one value — `fixed[k]` is the index
 * chosen for the k-th of them — so the grid is a slice, and says which. Null
 * for anything else: one axis and an explicit list are a table, and a grid is
 * never made up for them. */
export function heatmapOf(
  definition: ExperimentDefinition,
  rows: readonly Row[],
  metric: Metric,
  fixed: readonly number[] = [],
): Heatmap | null {
  if (definition.kind !== 'WHAT_IF' || definition.axes === null) return null
  const [first, second, ...rest] = definition.axes
  if (first === undefined || second === undefined) return null
  const expected = definition.axes.reduce((n, axis) => n * axis.values.length, 1)
  if (rows.length !== expected) return null
  const held = rest.map((axis, k) => {
    const chosen = fixed[k]
    const index =
      chosen !== undefined && chosen >= 0 && chosen < axis.values.length
        ? chosen
        : restingIndex(axis.values)
    return { key: axis.key, values: [...axis.values], index }
  })
  const rowAt = (i: number, j: number): Row => {
    let index = i * second.values.length + j
    for (const axis of held) index = index * axis.values.length + axis.index
    return rows[index] as Row
  }
  const grid = first.values.map((_, i) => second.values.map((__, j) => rowAt(i, j)))
  // A cell is headed by two multipliers and held at the others: the row in it
  // must have been evaluated with exactly those. A definition that is not the
  // one the rows were made from gives no grid — never a number under a
  // multiplier it was not computed with.
  const sits = (row: Row | undefined, i: number, j: number): boolean =>
    row !== undefined &&
    row.factors !== null &&
    row.factors[first.key] === first.values[i] &&
    row.factors[second.key] === second.values[j] &&
    held.every((axis) => row.factors?.[axis.key] === axis.values[axis.index])
  if (!grid.every((line, i) => line.every((row, j) => sits(row, i, j)))) return null
  const valueOf = (row: Row): number | null =>
    row.outcome !== null && row.outcome.status === 'AVAILABLE' ? row.outcome[metric] : null
  const shown = grid
    .flat()
    .map(valueOf)
    .filter((v): v is number => v !== null)
  const low = shown.length === 0 ? null : Math.min(...shown)
  const high = shown.length === 0 ? null : Math.max(...shown)
  const cells = grid.map((line) =>
    line.map((row): HeatCell => {
      const value = valueOf(row)
      const level =
        value === null || low === null || high === null
          ? null
          : high === low
            ? 0.5
            : (value - low) / (high - low)
      return { row, value, level }
    }),
  )
  return {
    rowKey: first.key,
    columnKey: second.key,
    rowValues: [...first.values],
    columnValues: [...second.values],
    cells,
    low,
    high,
    fixed: held,
  }
}

export interface ScatterPoint {
  row: Row
  x: number
  y: number
}
export interface Scatter {
  points: ScatterPoint[]
  /** the rows that are no point: no number on an axis, and why */
  excluded: { row: Row; reason: string }[]
  x: { low: number; high: number; ticks: number[] }
  y: { low: number; high: number; ticks: number[] }
}

/** tick values that read well, covering `low … high` */
export function niceTicks(low: number, high: number, count = 5): number[] {
  // Values that differ by less than the numbers can tell apart on an axis
  // (a few units in the last place) are ONE value: the axis is padded around
  // it. A step below that would never move a tick — the loop would not end.
  const scale = Math.max(Math.abs(low), Math.abs(high))
  if (!(high - low > scale * 1e-9)) {
    const middle = high > low ? (low + high) / 2 : low
    const pad = Math.abs(middle) > 0 ? Math.abs(middle) * 0.05 : 1
    return niceTicks(middle - pad, middle + pad, count)
  }
  const raw = (high - low) / count
  const magnitude = 10 ** Math.floor(Math.log10(raw))
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * magnitude >= raw) ?? 10) * magnitude
  const start = Math.floor(low / step) * step
  const ticks: number[] = []
  // by index, never by adding up: a bounded number of ticks whatever the values
  for (let i = 0; i <= 4 * count + 4; i += 1) {
    const tick = start + i * step
    if (tick > high + step * 1e-9) break
    ticks.push(Number(tick.toPrecision(12)))
  }
  if ((ticks[ticks.length - 1] ?? high) < high)
    ticks.push(Number((start + ticks.length * step).toPrecision(12)))
  return ticks
}

/** Mine duration (x, days) against Planning NPV (y): a point per row that has
 * both numbers; every other row is listed with its reason, never dropped. */
export function scatterOf(rows: readonly Row[]): Scatter {
  const points: ScatterPoint[] = []
  const excluded: { row: Row; reason: string }[] = []
  for (const row of rows) {
    const x = row.outcome?.mineDurationDays ?? null
    const y = row.outcome?.planningNpv ?? null
    if (row.outcome !== null && row.outcome.status === 'AVAILABLE' && x !== null && y !== null) {
      points.push({ row, x, y })
    } else {
      excluded.push({ row, reason: row.reason ?? 'NO_NUMBER' })
    }
  }
  const xs = points.map((p) => p.x)
  const ys = points.map((p) => p.y)
  const xTicks = points.length === 0 ? [0, 1] : niceTicks(Math.min(...xs), Math.max(...xs))
  const yTicks = points.length === 0 ? [0, 1] : niceTicks(Math.min(...ys), Math.max(...ys))
  return {
    points,
    excluded,
    x: { low: xTicks[0] as number, high: xTicks[xTicks.length - 1] as number, ticks: xTicks },
    y: { low: yTicks[0] as number, high: yTicks[yTicks.length - 1] as number, ticks: yTicks },
  }
}

// --------------------------------------------------------------------------- //
// asking again
// --------------------------------------------------------------------------- //
/** How long to wait before a run that has not ended is asked for again:
 * quick at first, slower as it goes on, much slower while the tab is hidden —
 * and never again once it has ended. */
export function pollDelayMs(
  status: RunStatus | undefined,
  asked: number,
  visible: boolean,
  refused = false,
): number | false {
  if (status !== undefined && isTerminal(status)) return false
  // the server ANSWERED that it will not give this run (4xx): asking again
  // and again changes nothing; it is asked again by hand
  if (refused) return false
  const base = Math.min(1000 * 1.5 ** Math.min(asked, 6), 8000)
  return Math.round(visible ? base : Math.max(base * 4, 15000))
}

/** what a run status is called on screen (an i18n key) */
export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  QUEUED: 'Waiting',
  RUNNING: 'In progress',
  SUCCEEDED: 'Succeeded',
  PARTIAL: 'Partly succeeded',
  FAILED: 'Failed',
  CANCELLED: 'Cancelled',
}

export const EXECUTION_LABEL: Record<CaseExecution, string> = {
  COMPLETED: 'Evaluated',
  ERROR: 'Execution error',
  NOT_RUN: 'Not run',
  PENDING: 'Waiting',
  DAMAGED: 'Stored result damaged',
}

/** what a row's state is called: the evaluation's own status when there is one */
export function rowStateLabel(row: Row): string {
  if (row.execution !== 'COMPLETED' || row.outcome === null) return EXECUTION_LABEL[row.execution]
  if (row.outcome.status === 'AVAILABLE') return 'Available'
  return row.outcome.status === 'NOT_AVAILABLE' ? 'Not available' : 'Evaluation failed'
}

/** how many cases a run has DONE (waiting ones are not done) */
export function doneCount(run: RunView): number {
  return run.cases.filter((c) => c.execution !== 'PENDING' && c.execution !== 'NOT_RUN').length
}

// --------------------------------------------------------------------------- //
// the screen: how wide it is, what is selected first, what a refusal means
// --------------------------------------------------------------------------- //
export type Layout = 'WIDE' | 'MEDIUM' | 'NARROW'

/** The arrangement for the width of the workspace's OWN box (the Analysis
 * centre may be split beside the 3D scene, so the window says nothing):
 * history · results · detail side by side from 1120 px; history as a drawer
 * from 800 px; one column with both as drawers below. */
export function layoutOf(width: number): Layout {
  if (width >= 1120) return 'WIDE'
  return width >= 800 ? 'MEDIUM' : 'NARROW'
}

/** the factors a what-if's table shows a column for: those a case changes */
export function variedFactors(rows: readonly Row[]): FactorKey[] {
  return FACTOR_KEYS.filter((key) =>
    rows.some((row) => row.factors !== null && row.factors[key] !== 1),
  )
}

/** The row a comparison opens on: the first that is NOT the baseline and has
 * numbers (it is what the baseline is compared with), else the baseline. */
export function defaultSelection(rows: readonly Row[]): string | null {
  const numbered = rows.find(
    (row) => !row.baseline && row.outcome !== null && row.outcome.status === 'AVAILABLE',
  )
  return (numbered ?? rows.find((row) => row.baseline) ?? rows[0])?.caseId ?? null
}

/** What a refused request means for the person looking at it — the backend's
 * code decides; the text explains and never guesses a cause. */
export const REFUSAL_TEXT: Record<string, string> = {
  EXPERIMENT_CONTRACT_UNSUPPORTED:
    'This record was made under an evaluation contract this version does not run. It can be read and exported; a new run of it is refused.',
  EXPERIMENT_DESIGN_UNSUPPORTED:
    'A design experiment cannot be defined on this mine as it is. The reasons are listed by the server.',
  EXPERIMENT_DEFINITION_INVALID: 'The server refused this definition. Nothing was captured.',
  EXPERIMENT_LIMIT_EXCEEDED:
    'The definition is over a limit of the experiment store. Nothing was captured.',
  EXPERIMENT_REQUEST_KEY_CONFLICT:
    'The same request key was already used for a different request. Nothing new was made — send the request again as a new one.',
  EXPERIMENT_INPUTS_DAMAGED:
    'The kept inputs of this experiment are damaged. Its results stay readable; it cannot be run again.',
  EXPERIMENT_RECORD_DAMAGED:
    'A stored record of this experiment is damaged and is not shown as a result.',
  EXPERIMENT_RUN_NOT_FINISHED:
    'The run has not ended. A file is made only from a run that has ended.',
  EXPERIMENT_QUEUE_FULL:
    'Too many runs are waiting. Nothing was registered — try again when one has ended.',
  EXPERIMENT_STORAGE_INSUFFICIENT:
    'The server does not have the disk space this needs. Nothing was written.',
  EXPERIMENT_STORE_UNAVAILABLE:
    'The experiment store is not available in this server process. Nothing was written.',
  SCENARIO_UPGRADE_REQUIRED:
    'This mine was saved by an earlier version and has to be upgraded before it can be captured.',
  DEMO_READ_ONLY: 'A demo mine is read-only: no experiment is defined on it.',
  READ_SNAPSHOT_CHANGED:
    'The mine changed after it was read here, so nothing was kept. It has been read again: check the definition and keep the inputs as a new request.',
  EXPERIMENT_DESIGN_DISABLED:
    'Design experiments are switched off in this server. What is kept can be read and exported; no candidate is designed again.',
}

/** the explanation of a refusal code, or null when the server's own words are all there is */
export function refusalText(code: string): string | null {
  return REFUSAL_TEXT[code] ?? null
}

/** `true` while a request that was not ANSWERED may be sent again with the
 * same key: no response at all, or the server could not take it (5xx). A
 * refusal that is an answer (4xx) ends the request. */
export function mayResend(status: number | null): boolean {
  return status === null || status >= 500
}

/** A run this page registered, and the experiment it was registered in. */
export interface RegisteredRun {
  experimentId: string
  runId: string
}

/** `true` while the OPEN experiment does not list the run this page registered
 * in it: no second run is offered until it does. A run registered in another
 * experiment says nothing about this one — it locks nothing here. */
export function awaitsListing(
  registered: RegisteredRun | null,
  openId: string | null,
  runs: readonly { runId: string }[],
): boolean {
  return (
    registered !== null &&
    registered.experimentId === openId &&
    !runs.some((r) => r.runId === registered.runId)
  )
}

/** what a kind of experiment is called on screen (an i18n key) */
export const KIND_LABEL: Record<ExperimentKind, string> = {
  WHAT_IF: 'Factor experiment',
  LAYOUT_CANDIDATE: 'Design candidate comparison',
}

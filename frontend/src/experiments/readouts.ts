/**
 * Phase 24D — how a backend number is READ on the experiment screens:
 * rounding for the eye and a unit, never a computation. A value that is not
 * there is a dash; a Planning IRR that is not defined says so, with its
 * reason — it is never shown as 0 %.
 */
import { tr } from '@/i18n/t'
import type { PlanningIrr } from '@/types/analysis'
import type { ObjectiveAxis } from '@/types/experiments'
import type { Metric } from './model'
import { DIRECTION_LABEL, OBJECTIVE_LABEL } from './objectives'

const MISSING = '—'

// The same rounding as the Analysis read-outs (`components/panels/analysisFormat.ts`),
// written here so that this workspace's chunk shares no module with the
// charting chunk — opening Experiments must not download the charts. The two
// are held equal by `readouts.test.ts`.
const F0 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })
const F1 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 })
const F2 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 })

export function fmt0(value: number | null | undefined): string {
  return value === null || value === undefined ? MISSING : F0.format(value)
}
export function fmt1(value: number | null | undefined): string {
  return value === null || value === undefined ? MISSING : F1.format(value)
}
export function fmt2(value: number | null | undefined): string {
  return value === null || value === undefined ? MISSING : F2.format(value)
}
function money(value: number | null | undefined, code: string | null): string {
  if (value === null || value === undefined) return MISSING
  return `${code ?? ''} ${F0.format(value)}`.trim()
}
function signedMoney(value: number | null | undefined, code: string | null): string {
  if (value === null || value === undefined) return MISSING
  const sign = value > 0 ? '+' : value < 0 ? '−' : '±'
  return `${sign}${money(Math.abs(value), code)}`
}
function days(value: number | null | undefined): string {
  return value === null || value === undefined ? MISSING : `${F1.format(value)} d`
}

export function npvText(value: number | null | undefined, currency: string | null): string {
  return money(value, currency)
}
export function npvDeltaText(value: number | null | undefined, currency: string | null): string {
  return signedMoney(value, currency)
}
export function daysText(value: number | null | undefined): string {
  return days(value)
}
export function signedDaysText(value: number | null | undefined): string {
  if (value === null || value === undefined) return MISSING
  const text = fmt2(Math.abs(value))
  return `${value < 0 ? '−' : '+'}${text} d`
}
/** a Planning IRR as a percentage — or that it is NOT DEFINED, and why. A
 * missing rate is never shown as 0 %. */
export function irrCell(irr: PlanningIrr | null | undefined): string {
  if (irr === null || irr === undefined) return MISSING
  if (irr.status === 'DEFINED' && irr.annualRate !== null) {
    return `${fmt2(irr.annualRate * 100)} %`
  }
  if (irr.status === 'NOT_CONFIGURED') return tr('Not configured')
  return `${tr('Not defined')}${irr.reason === null ? '' : ` · ${irr.reason}`}`
}
/** a difference of two annual rates, in percentage POINTS */
export function irrPointsText(value: number | null | undefined): string {
  if (value === null || value === undefined) return MISSING
  return `${value < 0 ? '−' : '+'}${fmt2(Math.abs(value) * 100)} %p`
}
export function gradientText(value: number | null | undefined): string {
  return value === null || value === undefined ? MISSING : `${fmt2(value * 100)} %`
}
export function factorCell(value: number | undefined): string {
  return value === undefined ? MISSING : `${String(value)}×`
}
export function timeText(iso: string | null | undefined): string {
  if (iso === null || iso === undefined) return MISSING
  return iso.replace('T', ' ').replace(/\.\d+Z$/, 'Z')
}
export function bytesText(value: number | null | undefined): string {
  if (value === null || value === undefined) return MISSING
  return value >= 1024 * 1024 ? `${fmt2(value / (1024 * 1024))} MB` : `${fmt2(value / 1024)} kB`
}

/** How many decimals a tick step is WRITTEN with (never more than six): 2.5
 * needs one and 0.25 two, whatever the size of the step. */
function stepDecimals(step: number): number {
  if (!(step > 0)) return 0
  for (let decimals = 0; decimals < 6; decimals += 1) {
    const scaled = step * 10 ** decimals
    const whole = Math.round(scaled)
    if (whole !== 0 && Math.abs(scaled - whole) <= 1e-9 * whole) return decimals
  }
  return 6
}

/** An axis tick, with the decimals its step is written with: the label IS
 * the value the tick stands at. (Counted from the size of the step alone, a
 * step of 2.5 got no decimal — evenly spaced lines at 157.5 | 160 | 162.5
 * were labelled 158 | 160 | 163.) */
export function tickText(value: number, step: number): string {
  const decimals = stepDecimals(step)
  return new Intl.NumberFormat('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value)
}

/** the unit a plot or a card shows a metric in */
export function metricUnit(metric: Metric, currency: string | null): string {
  return metric === 'planningNpv' ? `${tr('million')} ${currency ?? ''}`.trim() : tr('days')
}

/** the unit an objective's axis is drawn in: days as they are, an amount in
 * millions of the capture's currency, a rate in percent */
export function axisUnit(axis: ObjectiveAxis): string {
  if (axis.unitKind === 'DAYS') return tr('days')
  if (axis.unitKind === 'FRACTION_PER_YEAR') return '%'
  return `${tr('million')} ${axis.unit ?? ''}`.trim()
}

/** an axis title: the objective, its unit and which way is better */
export function axisTitle(axis: ObjectiveAxis): string {
  return `${tr(OBJECTIVE_LABEL[axis.key])} (${axisUnit(axis)}) · ${tr(DIRECTION_LABEL[axis.direction])}`
}

/**
 * Acceptance B1/B2 — a fill cycle in words, the same sentence wherever one is
 * named: the method card (stored and draft) and the fill-cycle comparison.
 */
import { tr } from '@/i18n/t'
import { FILL_CYCLE_LABEL, type FillCycleStatement } from './miningDraft'

/** a fill cycle in words: its mode and, for the per-panel-and-lift cycle, the
 * two declared numbers; a number still being typed is said to be missing */
export function fillCycleSentence(cycle: FillCycleStatement): string {
  if (cycle.mode === 'PER_CUT_V1') return tr(FILL_CYCLE_LABEL.PER_CUT_V1)
  const number = (value: number | null) =>
    value !== null && Number.isFinite(value) ? String(value) : tr('not entered')
  return tr('{mode} — preparation {days} d per cycle, cycle strike limit {strike} m (declared)', {
    mode: tr(FILL_CYCLE_LABEL.PANEL_LIFT_V2),
    days: number(cycle.preparationDaysPerCycle),
    strike: number(cycle.maxCycleStrikeM),
  })
}

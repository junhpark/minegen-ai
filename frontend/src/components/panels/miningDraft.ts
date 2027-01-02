/**
 * Phase 21B/C — the mining-method card's draft helpers (pure, no React).
 * Defaults always come from the backend registry table carried by the scene
 * (`availableMethods[].defaultParameters`); nothing here invents a value.
 */
import type { CutFillParameters, FillCycleMode, MiningConfig } from '@/types/api'
import type { MiningMethodType } from '@/types/enums'
import type { MiningMethodSummary } from '@/types/scene'

/**
 * The persisted mining configuration as the card's editable draft. Defaults
 * for a method the scenario does not currently use come from the backend
 * registry table (`availableMethods[].defaultParameters`) — the frontend
 * never invents a parameter value (rule 124).
 */
export function miningDraftFor(
  summary: MiningMethodSummary,
  method: MiningMethodType,
  current?: MiningConfig,
): MiningConfig {
  const base: MiningConfig = {
    method,
    sublevelInterval: current?.sublevelInterval ?? summary.sublevelInterval,
    stopeLength: current?.stopeLength ?? summary.stopeLength,
    minimumPillar: current?.minimumPillar ?? summary.minimumPillar,
  }
  if (method === summary.method && summary.methodParameters) {
    return { ...base, methodParameters: summary.methodParameters }
  }
  const row = summary.availableMethods.find((m) => m.method === method)
  return row?.defaultParameters ? { ...base, methodParameters: row.defaultParameters } : base
}

/** The persisted configuration the card starts from. */
export function persistedMining(summary: MiningMethodSummary): MiningConfig {
  return miningDraftFor(summary, summary.method as MiningMethodType)
}

export function miningDraftIsDirty(draft: MiningConfig, persisted: MiningConfig): boolean {
  return JSON.stringify(draft) !== JSON.stringify(persisted)
}

export const IMPLEMENTATION_LABEL = {
  IMPLEMENTED: 'Implemented',
  UNSUPPORTED_METHOD: 'Not implemented',
} as const

/**
 * The card's draft is scoped to ONE scenario revision (Phase 21B/C review
 * blocker 3). `identity` is `scenarioId:epoch`; when it changes — another
 * scenario was loaded, or the document was replaced by a PUT — the pending
 * edits of the previous identity are discarded and the draft restarts at the
 * new persisted configuration. Same identity → the edits are kept.
 */
export interface MiningDraftState {
  identity: string
  draft: MiningConfig
}

export function reconcileMiningDraft(
  state: MiningDraftState,
  identity: string,
  persisted: MiningConfig,
): MiningDraftState {
  return state.identity === identity ? state : { identity, draft: persisted }
}

/* ------------------------------------------------------------------ */
/* E1 (rule 232) — the Cut & Fill fill cycle of the draft              */
/* ------------------------------------------------------------------ */

/** The UI labels of the two fill cycles (English source keys of `tr`). */
export const FILL_CYCLE_LABEL: Record<FillCycleMode, string> = {
  PER_CUT_V1: 'Fill per cut (existing)',
  PANEL_LIFT_V2: 'Fill per panel and lift (research)',
}

/** Absence of `fillCycle` IS the retained per-cut cycle. */
export function fillCycleModeOf(mp: CutFillParameters): FillCycleMode {
  return mp.fillCycle ? 'PANEL_LIFT_V2' : 'PER_CUT_V1'
}

/**
 * Switch the draft's fill cycle. PER_CUT_V1 REMOVES the key (there is one
 * representation of it: no `fillCycle`). PANEL_LIFT_V2 keeps values already
 * in the draft; a first selection starts with BOTH numbers unset (NaN) — the
 * registry carries no default for them and the frontend never invents one
 * (rule 124), so the user must type both before the draft can be applied.
 * `fillCycle` stays the LAST key, as the backend serializes it, so an
 * unchanged draft compares equal to the persisted document.
 */
export function withFillCycleMode(mp: CutFillParameters, mode: FillCycleMode): CutFillParameters {
  const { fillCycle, ...rest } = mp
  if (mode === 'PER_CUT_V1') return rest
  return {
    ...rest,
    fillCycle: fillCycle ?? {
      mode: 'PANEL_LIFT_V2',
      preparationDaysPerCycle: Number.NaN,
      maxCycleStrikeM: Number.NaN,
    },
  }
}

export function withFillCycleValue(
  mp: CutFillParameters,
  key: 'preparationDaysPerCycle' | 'maxCycleStrikeM',
  value: number,
): CutFillParameters {
  if (!mp.fillCycle) return mp
  const { fillCycle, ...rest } = mp
  return { ...rest, fillCycle: { ...fillCycle, [key]: value } }
}

/**
 * Why a draft cannot be applied yet (an English `tr` key), or null. Both
 * PANEL_LIFT_V2 numbers are required, finite and positive; nothing is
 * defaulted, clamped or corrected here or in the backend.
 */
export function fillCycleDraftProblem(draft: MiningConfig): string | null {
  const mp = draft.methodParameters
  if (mp?.kind !== 'CUT_AND_FILL' || !mp.fillCycle) return null
  const ok = (v: number) => Number.isFinite(v) && v > 0
  if (!ok(mp.fillCycle.preparationDaysPerCycle)) {
    return 'Enter the preparation time per cycle (days, greater than 0).'
  }
  if (!ok(mp.fillCycle.maxCycleStrikeM)) {
    return 'Enter the strike length limit of a cycle (m, greater than 0).'
  }
  return null
}

/* ------------------------------------------------------------------ */
/* Acceptance B1/B2 — the stored fill cycle beside the draft            */
/* ------------------------------------------------------------------ */

/** a fill cycle as the two things it is made of: its mode and, for
 * PANEL_LIFT_V2, its two declared numbers */
export interface FillCycleStatement {
  mode: FillCycleMode
  preparationDaysPerCycle: number | null
  maxCycleStrikeM: number | null
}

export function fillCycleStatementOf(mp: CutFillParameters): FillCycleStatement {
  return mp.fillCycle
    ? {
        mode: 'PANEL_LIFT_V2',
        preparationDaysPerCycle: mp.fillCycle.preparationDaysPerCycle,
        maxCycleStrikeM: mp.fillCycle.maxCycleStrikeM,
      }
    : { mode: 'PER_CUT_V1', preparationDaysPerCycle: null, maxCycleStrikeM: null }
}

/** the draft's fill cycle is not the stored one (a number still being typed counts) */
export function fillCycleIsDraft(draft: MiningConfig, persisted: MiningConfig): boolean {
  const a = draft.methodParameters
  const b = persisted.methodParameters
  if (a?.kind !== 'CUT_AND_FILL' || b?.kind !== 'CUT_AND_FILL') return false
  return JSON.stringify(a.fillCycle ?? null) !== JSON.stringify(b.fillCycle ?? null)
}

/**
 * The draft with the fill cycle of a comparison's alternative — the draft of
 * a Cut & Fill mine only (any other draft is returned as it is). `fillCycle`
 * stays the LAST key and PER_CUT_V1 removes it, exactly as the card's own
 * controls do, so taking the stored fill cycle back leaves the draft clean.
 */
export function withOfferedFillCycle(
  draft: MiningConfig,
  offered: FillCycleStatement,
): MiningConfig {
  const mp = draft.methodParameters
  if (mp?.kind !== 'CUT_AND_FILL') return draft
  if (
    offered.mode === 'PER_CUT_V1' ||
    offered.preparationDaysPerCycle === null ||
    offered.maxCycleStrikeM === null
  ) {
    return { ...draft, methodParameters: withFillCycleMode(mp, 'PER_CUT_V1') }
  }
  const started = withFillCycleMode(mp, 'PANEL_LIFT_V2')
  const prepared = withFillCycleValue(
    started,
    'preparationDaysPerCycle',
    offered.preparationDaysPerCycle,
  )
  return {
    ...draft,
    methodParameters: withFillCycleValue(prepared, 'maxCycleStrikeM', offered.maxCycleStrikeM),
  }
}

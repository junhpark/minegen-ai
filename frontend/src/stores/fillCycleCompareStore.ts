import { create } from 'zustand'
import type { FillCycleChoice } from '@/types/analysis'
import {
  fillCycleCompareReducer,
  initialCompare,
  type FillCycleCompareEvent,
  type FillCycleCompareState,
} from './fillCycleCompare'

/**
 * Acceptance B2 — the ONE place a fill-cycle comparison lives: the inputs
 * being edited, the request in flight and the last answer, for the scenario
 * revision they belong to (`fillCycleCompare.ts`, beside this file, is the
 * state machine). In memory only — never persisted, never a react-query cache
 * entry, never read by the scene, the 4D view, an experiment or an export.
 */
interface FillCycleCompareStore {
  run: FillCycleCompareState | null
  /** apply one event; `mine` and `stored` seed the state the first time */
  dispatch: (event: FillCycleCompareEvent, mine: string, stored: FillCycleChoice | null) => void
}

export const useFillCycleCompareStore = create<FillCycleCompareStore>()((set) => ({
  run: null,
  dispatch: (event, mine, stored) =>
    set((s) => ({ run: fillCycleCompareReducer(s.run ?? initialCompare(mine, stored), event) })),
}))

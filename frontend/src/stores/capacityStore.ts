import { create } from 'zustand'
import {
  capacityRunReducer,
  initialCapacityRun,
  type CapacityIdentity,
  type CapacityRunEvent,
  type CapacityRunState,
} from '@/components/panels/capacityRun'

/**
 * E2 (rule 234) — the ONE place a production capacity comparison lives: the
 * inputs being edited, the request in flight and the last answer, for the
 * mine and the economics they belong to (`capacityRun.ts` is the state
 * machine). In memory only — never persisted, never a react-query cache
 * entry, never read by the scene, the 4D view or an export — so leaving the
 * Schedule tab keeps the comparison on screen and reloading the page or
 * changing the mine forgets it.
 */
interface CapacityStore {
  run: CapacityRunState | null
  /** apply one event; `identity` seeds the state the first time */
  dispatch: (event: CapacityRunEvent, identity: CapacityIdentity) => void
}

export const useCapacityStore = create<CapacityStore>()((set) => ({
  run: null,
  dispatch: (event, identity) =>
    set((s) => ({ run: capacityRunReducer(s.run ?? initialCapacityRun(identity), event) })),
}))

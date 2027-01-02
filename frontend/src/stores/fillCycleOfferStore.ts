import { create } from 'zustand'
import type { FillCycleChoice } from '@/types/analysis'

/**
 * Acceptance B2 — the hand-over from the fill-cycle comparison to the method
 * card: the fill cycle the user chose to take there, for ONE scenario
 * revision. It is not a comparison and holds none of its figures: it is an
 * unapplied DRAFT of the method card. Taking it changes no file; the card's
 * own "Apply method" (reset plan, confirmation, scenario PUT, regeneration)
 * is the only way a fill cycle becomes the mine's. In memory only.
 */
export interface FillCycleOffer {
  /** `scenarioId:epoch` — the method card's own identity */
  identity: string
  choice: FillCycleChoice
  /** a new number per hand-over, so the card takes each one exactly once */
  serial: number
}

interface FillCycleOfferStore {
  offer: FillCycleOffer | null
  offerToMethodCard: (identity: string, choice: FillCycleChoice) => void
  /** the card took the hand-over with this number into its draft */
  clearOffer: (serial: number) => void
}

let nextSerial = 1

export const useFillCycleOfferStore = create<FillCycleOfferStore>()((set) => ({
  offer: null,
  offerToMethodCard: (identity, choice) =>
    set({ offer: { identity, choice, serial: nextSerial++ } }),
  clearOffer: (serial) => set((s) => (s.offer?.serial === serial ? { offer: null } : {})),
}))

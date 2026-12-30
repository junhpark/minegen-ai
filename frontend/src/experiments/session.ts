/**
 * Phase 24D — what the experiment workspace remembers while the application
 * is open: which experiment and run are open, and which experiments are
 * listed. The workspace is unmounted when the person leaves the Analysis
 * step (to look at the 4D view, say) — coming back must not be a new start,
 * and a run that was being followed is found again.
 *
 * It is the workspace's OWN state: in memory only (never persisted — FE-02),
 * read by nothing outside `experiments/`, and it holds identifiers, never a
 * result. A result is always what the server answers for the identifier.
 */
import { create } from 'zustand'

export type Scope = 'MINE' | 'ALL'

interface ExperimentSession {
  scope: Scope
  /** the experiment that is open (null: none) */
  openId: string | null
  /** the run chosen in it (null: the newest) */
  runId: string | null
  setScope: (scope: Scope) => void
  /** open an experiment — its newest run unless one is named */
  open: (experimentId: string | null, runId?: string | null) => void
  chooseRun: (runId: string | null) => void
}

export const useExperimentSession = create<ExperimentSession>()((set) => ({
  scope: 'MINE',
  openId: null,
  runId: null,
  setScope: (scope) => set({ scope }),
  open: (openId, runId = null) => set({ openId, runId }),
  chooseRun: (runId) => set({ runId }),
}))

import { useEffect } from 'react'
import { AnalysisPanel } from '@/components/panels/AnalysisPanel'
import { ExperimentsMount } from '@/components/panels/ExperimentsMount'
import { SimulationResultsPanel } from '@/components/panels/SimulationResultsPanel'
import { ANALYSIS_PANEL_ID, ANALYSIS_TABS } from '@/components/panels/workflowTabs'
import { PanelTabs } from '@/components/ui/PanelTabs'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useViewerStore } from '@/stores/viewerStore'
import { tr } from '@/i18n/t'

/**
 * Phase 22A/B — the Analysis workspace as secondary tabs: Overview
 * (development / production / schedule / ratio quantities) and Economics
 * (planning assumptions, cost / revenue summary, Planning Cashflow, Baseline
 * Planning NPV). The panel stays MOUNTED for its tabs so its read-only
 * queries keep their lifetime; switching a tab performs no request and no
 * mutation (Phase 20E §19). Phase 23C adds the Simulation Results tab as a
 * SEPARATE container (its own import / list / frame queries) — no new mode.
 * Phase 24D adds the Experiments tab the same way, behind its own dynamic
 * import (`ExperimentsMount`): it is the one tab that works with no mine open.
 *
 * Rule 191 / R0 review B1 — THIS component being committed is what completes
 * the Analysis stage: it is the workspace the user sees (it renders its
 * header and tabs whatever the mine has to show — a mine without economics
 * still opens it). It is loaded through a dynamic import (PR-10), so the
 * completion cannot live in the frame around it: a frame is mounted while
 * the chunk is still on its way, and stays mounted when the chunk fails. The
 * effect below runs only after React has committed this workspace's own
 * content; it records the completion for the scene revision on screen, in
 * the Analysis mode, over a scene. An import that resolves after the user
 * left never mounts this component, so a late response completes nothing; a
 * scene that changes while the workspace stays open completes again for the
 * new revision (the user is looking at the new mine's analysis). The store
 * keeps the record idempotent and bound to one revision (round 3 B2).
 */
export function AnalysisWorkspace() {
  const tab = useViewerStore((s) => s.analysisTab)
  const setTab = useViewerStore((s) => s.setAnalysisTab)
  const show3d = useViewerStore((s) => s.analysisShow3d)
  const setShow3d = useViewerStore((s) => s.setAnalysisShow3d)
  // Phase 24D: the kept experiments are not THIS mine's analysis — opening only
  // them completes nothing (the stage is completed by an analysis tab being shown)
  const shownInAnalysis = useViewerStore((s) => s.mode) === 'ANALYSIS' && tab !== 'EXPERIMENTS'
  const hasScene = useScenarioStore((s) => s.scene !== null)
  const sceneRevision = useScenarioStore((s) => s.sceneRevision)
  const markViewerStageComplete = useViewerStore((s) => s.markViewerStageComplete)
  useEffect(() => {
    if (shownInAnalysis && hasScene) markViewerStageComplete('ANALYSIS', sceneRevision)
  }, [shownInAnalysis, hasScene, sceneRevision, markViewerStageComplete])
  return (
    <>
      <header
        className="flex items-center justify-between border-b border-rock-700 px-4 py-2"
        data-testid="analysis-workspace"
      >
        <h2 className="plate text-[13px] text-chalk">{tr('Analysis')}</h2>
        <label className="flex items-center gap-1.5 text-[11px] text-chalk-dim">
          <input
            type="checkbox"
            checked={show3d}
            onChange={(e) => setShow3d(e.target.checked)}
            data-testid="analysis-show-3d"
          />
          {tr('Show 3D context')}
        </label>
      </header>
      <PanelTabs
        tabs={ANALYSIS_TABS}
        active={tab}
        onSelect={setTab}
        label="analysis"
        panelId={ANALYSIS_PANEL_ID}
      />
      <div
        id={ANALYSIS_PANEL_ID}
        role="tabpanel"
        aria-labelledby={`${ANALYSIS_PANEL_ID}-tab-${tab}`}
      >
        <AnalysisPanel view={tab} />
        {/* Phase 23C: stays mounted so its list query and result clock keep their lifetime */}
        <SimulationResultsPanel active={tab === 'SIMULATION'} />
        {/* Phase 24D: its chunk is asked for when the tab is first opened, then stays mounted */}
        <ExperimentsMount active={tab === 'EXPERIMENTS'} />
      </div>
    </>
  )
}

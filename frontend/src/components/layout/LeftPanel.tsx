import { useCallback } from 'react'
import { DemoPanel } from '@/components/layout/DemoPanel'
import { DesignWorkspace } from '@/components/layout/DesignWorkspace'
import { ResetFromHere } from '@/components/layout/ResetFromHere'
import { useShellStore } from '@/components/layout/shellStore'
import { SystemsWorkspace } from '@/components/layout/SystemsWorkspace'
import { STAGE_LABEL, stepOf } from '@/components/layout/workflow'
import { AccessPanel } from '@/components/panels/AccessPanel'
import { ExportPanel } from '@/components/panels/ExportPanel'
import { SetupPanel } from '@/components/panels/ScenarioPanel'
import { LazySection, type LazyLoader } from '@/components/ui/LazySection'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useViewerStore } from '@/stores/viewerStore'
import { tr } from '@/i18n/t'

/** Hardening PR-10: the Analysis workspace is shown only in the Analysis step
 * and is one of the two static routes to the charting library (the other is
 * the 4D results card), so it loads when the step is first opened. */
const loadAnalysisWorkspace: LazyLoader = () =>
  import('@/components/layout/AnalysisWorkspace').then((m) => ({ default: m.AnalysisWorkspace }))

/**
 * Hardening H1 §4.2 — the CONTROLS column: the current stage's parameters
 * and its ONE primary action, then "Reset from here".
 *
 * Every feature panel stays MOUNTED here for every stage (one container,
 * one set of hooks each, exactly as before the shell): a staged card renders
 * its action into the controls host above and its status / metrics /
 * failure / details into the results column. The workspace follows the
 * current STEP (not the view mode), so the 4D view of a Systems stage keeps
 * its cards. The Analysis workspace is the exception — it is a full-window
 * workspace rendered in the centre by `App`, never a column.
 *
 * Hardening PR-2 H4 — demo mode: while a baked demo is open the column shows
 * the `DemoPanel` (viewer-only: no generation controls, no "Reset from
 * here") instead of the controls host, except on the Export stage, whose
 * action stays available for a demo. The feature panels stay MOUNTED: their
 * results halves keep rendering into the right column.
 *
 * Hardening PR-3 — the column can be hidden from the ribbon's View tab
 * (`visible`): it is display-only hiding, never an unmount, so every mounted
 * feature panel keeps its job poll, query and effect lifetime.
 */
export function LeftPanel({ visible = true }: { visible?: boolean }) {
  const stage = useViewerStore((s) => s.stage)
  const demo = useScenarioStore((s) => s.demo !== null)
  const demoControls = demo && stage !== 'EXPORT'
  // the workspace of the current STEP stays mounted in every view (3D / 4D):
  // the 4D view of a Systems stage still shows the Systems cards
  const step = stepOf(stage)
  const setControlsHost = useShellStore((s) => s.setControlsHost)
  const host = useCallback((el: HTMLElement | null) => setControlsHost(el), [setControlsHost])
  return (
    <aside
      className={`${visible ? 'flex' : 'hidden'} w-[320px] shrink-0 flex-col overflow-y-auto border-r border-rock-700/70 bg-rock-800`}
      data-testid="controls-column"
      data-visible={visible}
    >
      <header className="flex items-center justify-between border-b border-rock-700/70 bg-rock-900/40 px-4 py-2">
        <h2 className="plate text-[11px] tracking-[0.14em] text-chalk-dim">
          {demo ? tr('Demo') : tr('Controls')}
        </h2>
        <span className="readout text-[10px] text-mute">{tr(STAGE_LABEL[stage])}</span>
      </header>
      {demoControls ? (
        <DemoPanel />
      ) : (
        <div ref={host} data-testid="controls-host" className="flex-1" />
      )}
      {stage === 'ANALYSIS' && !demo ? (
        <p className="px-4 py-3 text-[11px] leading-relaxed text-mute">
          {tr(
            'Analysis is a read-only projection of the generated mine — there is nothing to generate here. The workspace opens in the centre.',
          )}
        </p>
      ) : null}
      {demo ? null : <ResetFromHere />}
      {/* mounted feature panels (their cards portal into the two columns) */}
      <div data-testid="workflow-panels">
        <SetupPanel />
        {/* PR #54 review B3: Setup › Access — the shaft declaration, before the layout */}
        <AccessPanel />
        {step === 'SYSTEMS' ? <SystemsWorkspace /> : null}
        {step === 'SYSTEMS' || step === 'ANALYSIS' ? null : <DesignWorkspace />}
        <ExportPanel />
      </div>
    </aside>
  )
}

/** the centre workspace of the Analysis step (PR-1: the existing Analysis
 * panel placed full-window; charts follow in PR-2).
 *
 * This is only the FRAME. Round 3 B1 / rule 191: the Analysis stage is
 * completed by the workspace being actually SHOWN over a scene, and since
 * PR-10 the workspace arrives through a dynamic import — so the completion
 * lives in `AnalysisWorkspace` itself (R0 review B1), which exists only once
 * its chunk has loaded and its content has been committed. The frame being
 * mounted proves nothing: while the chunk is on its way it shows a loading
 * line, and when the chunk cannot be loaded it shows the failure with a way
 * back (`LazySection`, R0 review B2) — neither completes the stage. */
export function AnalysisCenter({ split = false }: { split?: boolean }) {
  return (
    <div
      className={`absolute inset-y-0 right-0 z-10 overflow-y-auto bg-rock-900 ${
        split ? 'w-[58%] border-l border-rock-700' : 'left-0'
      }`}
      data-testid="analysis-center"
      data-split={split}
    >
      <div
        className={`mx-auto border-x border-rock-700 bg-rock-800 ${split ? '' : 'max-w-[1180px]'}`}
      >
        <LazySection
          area="analysis"
          title="The Analysis workspace could not be loaded"
          load={loadAnalysisWorkspace}
        />
      </div>
    </div>
  )
}

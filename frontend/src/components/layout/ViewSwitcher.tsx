import { useSyncExternalStore } from 'react'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useTimelineStore } from '@/stores/timelineStore'
import { useViewerStore } from '@/stores/viewerStore'
import type { ViewMode } from '@/types/workflow'
import {
  temporalReadinessMessage,
  temporalWalkthroughReadiness,
  walkthroughReadiness,
} from '@/walkthrough/readiness'
import { firstWalkableDay } from '@/walkthrough/temporalPlan'
import {
  liveCharacterControllers,
  subscribeCharacterControllers,
} from '@/walkthrough/characterController'
import { WalkEntryNotice, WalkRuntimeNotice } from '@/walkthrough/WalkRuntimeNotice'
import { tr } from '@/i18n/t'

const VIEWS: { id: ViewMode; label: string }[] = [
  { id: '3D', label: '3D' },
  { id: '4D', label: '4D' },
  { id: 'WALK', label: 'Walk' },
]

/**
 * Hardening H1 §4.1 — 3D | 4D | Walk are VIEW modes of the viewport, not
 * workflow steps, so they live over the canvas and not in the ribbon. Walk
 * keeps its readiness gate: from 4D the TEMPORAL readiness at the current
 * day (rule 111), otherwise the static walkthrough readiness. Switching the
 * view never changes the stage, generates or mutates anything.
 *
 * R0 review B2: a Walk entry whose runtime chunk could not be loaded returns
 * to the view it came from; the notice under the switcher says so and offers
 * the same entry again (through the same readiness gate) or a manual reload.
 *
 * Acceptance A2: why Walk cannot be entered is READ under the switcher, not
 * only found in the tooltip of a disabled button (which a touch screen and a
 * keyboard never show). In 4D, a day before the first ramp segment is
 * complete offers the step to the first day that can be walked — the day is
 * the schedule's own (`firstWalkableDay`), nothing is computed here. An entry
 * that failed after it was made says at which stage and why.
 */
export function ViewSwitcher() {
  const view = useViewerStore((s) => s.viewMode())
  const mode = useViewerStore((s) => s.mode)
  const setViewMode = useViewerStore((s) => s.setViewMode)
  const scene = useScenarioStore((s) => s.scene)
  const scenario = useScenarioStore((s) => s.scenario)
  const currentDay = useTimelineStore((s) => s.currentDay)
  const setCurrentDay = useTimelineStore((s) => s.setCurrentDay)
  const readiness =
    mode === '4D'
      ? temporalWalkthroughReadiness(scene, currentDay, scenario?.ramp ?? null)
      : walkthroughReadiness(scene)
  const walkTooltip = temporalReadinessMessage(readiness)
  // follow-up A2: the character controllers that exist right now — one while
  // a body is in Walk, none outside it (read by the browser tests: a
  // controller that was never given back would show here)
  const walkControllers = useSyncExternalStore(
    subscribeCharacterControllers,
    liveCharacterControllers,
    liveCharacterControllers,
  )
  // the first day Walk can be entered from 4D, when the current day is too early
  const walkableDay =
    mode === '4D' && readiness === 'NO_COMPLETED_SEGMENT'
      ? firstWalkableDay(scene?.timeline, scene?.smoothedDecline)
      : null
  const blocked = view !== 'WALK' && scene && walkTooltip ? walkTooltip : null
  return (
    <div className="pointer-events-none absolute right-3 top-3 z-20 flex max-w-[calc(100%-1.5rem)] flex-col items-end gap-2">
      <div
        className="pointer-events-auto flex rounded-md border border-rock-600/80 bg-rock-800/85 p-0.5 shadow-float backdrop-blur"
        role="group"
        aria-label={tr('view mode')}
        data-testid="view-switcher"
        data-walk-controllers={walkControllers}
      >
        {VIEWS.map((v) => {
          const active = v.id === view
          const walkDisabled = v.id === 'WALK' && readiness !== 'READY' && !active
          return (
            <button
              key={v.id}
              type="button"
              onClick={() => setViewMode(v.id)}
              aria-pressed={active}
              disabled={walkDisabled}
              aria-describedby={v.id === 'WALK' && blocked ? 'walk-blocked-reason' : undefined}
              title={v.id === 'WALK' && walkTooltip ? tr(walkTooltip) : undefined}
              data-view={v.id}
              className={[
                'plate rounded-sm px-2.5 py-0.5 text-[12px] transition-colors disabled:cursor-not-allowed disabled:opacity-40',
                active
                  ? 'bg-rock-700 text-lamp'
                  : 'text-chalk-dim hover:bg-rock-700/60 hover:text-chalk',
              ].join(' ')}
            >
              {tr(v.label)}
            </button>
          )
        })}
      </div>
      {blocked ? (
        <WalkBlockedNotice
          reason={readiness}
          message={blocked}
          walkableDay={walkableDay}
          onGoToDay={setCurrentDay}
        />
      ) : null}
      {view === 'WALK' ? null : (
        <>
          <WalkRuntimeNotice
            canRetry={readiness === 'READY'}
            retryHint={walkTooltip ? tr(walkTooltip) : undefined}
            onRetry={() => setViewMode('WALK')}
          />
          <WalkEntryNotice
            canRetry={readiness === 'READY'}
            retryHint={walkTooltip ? tr(walkTooltip) : undefined}
            onRetry={() => setViewMode('WALK')}
          />
        </>
      )}
    </div>
  )
}

/** why Walk cannot be entered from here, as readable text; in 4D with the
 * step to the first day that can be walked. Markup only (no store). */
export function WalkBlockedNotice({
  reason,
  message,
  walkableDay,
  onGoToDay,
}: {
  /** the readiness verdict (`readiness.ts`) */
  reason: string
  /** its English sentence (an i18n key) */
  message: string
  /** 4D, too early: the first day the schedule has a complete ramp segment */
  walkableDay: number | null
  onGoToDay: (day: number) => void
}) {
  return (
    <div
      id="walk-blocked-reason"
      className="pointer-events-auto flex w-[260px] max-w-full flex-col gap-1.5 rounded-md border border-rock-600/80 bg-rock-800/85 px-2.5 py-1.5 text-[11px] leading-snug text-chalk-dim shadow-float backdrop-blur"
      data-testid="walk-blocked"
      data-reason={reason}
    >
      <p>
        <span className="plate mr-1.5 text-mute">{tr('Walk')}</span>
        {tr(message)}
      </p>
      {walkableDay !== null ? (
        <button
          type="button"
          onClick={() => onGoToDay(walkableDay)}
          data-action="go-to-walkable-day"
          data-day={walkableDay}
          className="plate self-start rounded-md border border-lamp/80 px-2 py-0.5 text-left text-[11px] text-lamp transition-colors hover:bg-lamp hover:text-rock-950"
        >
          {tr('Go to day {day}, the first day Walk can be entered', {
            day: walkableDay.toFixed(1),
          })}
        </button>
      ) : null}
    </div>
  )
}

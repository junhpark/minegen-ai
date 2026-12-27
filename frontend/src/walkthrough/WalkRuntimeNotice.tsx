import {
  PART_FAILED_TEXT,
  RELOAD_HINT_TEXT,
  reloadPage,
  RETRY_FAILED_TEXT,
} from '@/components/ui/chunkFailure'
import { tr } from '@/i18n/t'
import {
  dismissWalkRuntimeFailure,
  useWalkRuntimeFailure,
  type WalkRuntimeFailure,
} from './lazyRuntime'

const BUTTON =
  'plate rounded-md border px-2.5 py-1 text-[12px] transition-colors disabled:cursor-not-allowed disabled:opacity-40'

/** the notice as markup (no store): what failed, the browser's reason and
 * the explicit recoveries. None of its buttons is a workflow `primary`. */
export function WalkRuntimeNoticeBody({
  failure,
  canRetry,
  retryHint,
  onRetry,
  onDismiss,
}: {
  failure: WalkRuntimeFailure
  /** Walk can be entered from the current view (its readiness gate) */
  canRetry: boolean
  /** why it cannot — the Walk button's own readiness message */
  retryHint?: string | undefined
  onRetry: () => void
  onDismiss: () => void
}) {
  return (
    <section
      role="alert"
      className="pointer-events-auto absolute right-3 top-12 z-20 flex w-[320px] flex-col gap-2 rounded-md border border-danger/60 bg-rock-800/95 p-3 shadow-float backdrop-blur"
      data-testid="walk-unavailable"
      data-attempts={failure.attempts}
    >
      <h3 className="plate text-[12px] text-danger">{tr('Walk could not be loaded')}</h3>
      <p className="text-[11px] leading-relaxed text-chalk-dim">{tr(PART_FAILED_TEXT)}</p>
      {failure.detail ? (
        <p className="readout break-words text-[10px] text-mute">{failure.detail}</p>
      ) : null}
      {failure.attempts > 1 ? (
        <p className="text-[11px] text-danger">{tr(RETRY_FAILED_TEXT)}</p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onRetry}
          disabled={!canRetry}
          title={canRetry ? undefined : retryHint}
          data-action="retry"
          className={`${BUTTON} border-lamp/80 text-lamp hover:bg-lamp hover:text-rock-950`}
        >
          {tr('Try Walk again')}
        </button>
        <button
          type="button"
          onClick={reloadPage}
          data-action="reload"
          className={`${BUTTON} border-rock-600 text-chalk-dim hover:bg-rock-700 hover:text-chalk`}
        >
          {tr('Reload page')}
        </button>
        <button
          type="button"
          onClick={onDismiss}
          data-action="dismiss"
          className={`${BUTTON} border-rock-600 text-chalk-dim hover:bg-rock-700 hover:text-chalk`}
        >
          {tr('Dismiss')}
        </button>
      </div>
      <p className="text-[10px] leading-relaxed text-mute">{tr(RELOAD_HINT_TEXT)}</p>
    </section>
  )
}

/**
 * Hardening PR-10 (R0 review B2) — shown over the viewport, under the view
 * switcher, after a Walk entry could not load the Walk runtime and returned
 * to the view it came from. "Try Walk again" is the same entry the Walk
 * button makes (a new import attempt, the same readiness gate). The view
 * switcher shows the notice outside Walk only, so it is out of the way while
 * an attempt runs; it is cleared when the runtime arrives or when it is
 * dismissed, and it never re-enters Walk by itself.
 */
export function WalkRuntimeNotice({
  canRetry,
  retryHint,
  onRetry,
}: {
  canRetry: boolean
  retryHint?: string | undefined
  onRetry: () => void
}) {
  const failure = useWalkRuntimeFailure()
  if (failure === null) return null
  return (
    <WalkRuntimeNoticeBody
      failure={failure}
      canRetry={canRetry}
      retryHint={retryHint}
      onRetry={onRetry}
      onDismiss={dismissWalkRuntimeFailure}
    />
  )
}

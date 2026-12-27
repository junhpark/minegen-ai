import { Component, lazy, Suspense, useState, type ComponentType, type ReactNode } from 'react'
import {
  ChunkLoadError,
  failureDetail,
  PART_FAILED_TEXT,
  PART_STOPPED_TEXT,
  RELOAD_HINT_TEXT,
  reloadPage,
  RETRY_FAILED_TEXT,
} from '@/components/ui/chunkFailure'
import { tr } from '@/i18n/t'

/** a dynamic import of ONE component, in the shape `React.lazy` takes */
export type LazyLoader = () => Promise<{ default: ComponentType }>

interface BoundaryProps {
  children: ReactNode
  fallback: (error: unknown) => ReactNode
}

interface BoundaryState {
  failed: boolean
  error: unknown
}

/** the error boundary of one lazy section: what it catches stays in the section */
class SectionBoundary extends Component<BoundaryProps, BoundaryState> {
  override state: BoundaryState = { failed: false, error: null }

  static getDerivedStateFromError(error: unknown): BoundaryState {
    return { failed: true, error }
  }

  override render(): ReactNode {
    return this.state.failed ? this.props.fallback(this.state.error) : this.props.children
  }
}

/** shown while the section's chunk is on its way — never the section itself,
 * so nothing that means "the user saw it" may hang on this */
export function LazyPending({ area }: { area: string }) {
  return (
    <p className="px-4 py-3 text-[11px] text-mute" data-testid="lazy-pending" data-area={area}>
      {tr('Loading…')}
    </p>
  )
}

/** the failure of one section, in the section's own place: what failed, the
 * browser's reason, and the two explicit recoveries (`chunkFailure.ts`). A
 * refused download and an exception while rendering are told apart — only
 * the first is called a download. Neither button is a workflow action, so
 * neither is a `primary`. */
export function LazyFailure({
  area,
  title,
  error,
  attempt,
  onRetry,
}: {
  area: string
  title: string
  error: unknown
  /** 0 on the first failure; a failed retry counts up */
  attempt: number
  onRetry: () => void
}) {
  const detail = failureDetail(error)
  const download = error instanceof ChunkLoadError
  return (
    <section
      role="alert"
      className="flex flex-col gap-2 border-b border-rock-700 px-4 py-3"
      data-testid="lazy-error"
      data-area={area}
      data-attempt={attempt}
      data-cause={download ? 'download' : 'render'}
    >
      <h3 className="plate text-[12px] text-danger">{tr(title)}</h3>
      <p className="text-[11px] leading-relaxed text-chalk-dim">
        {tr(download ? PART_FAILED_TEXT : PART_STOPPED_TEXT)}
      </p>
      {detail ? <p className="readout break-words text-[10px] text-mute">{detail}</p> : null}
      {attempt > 0 ? <p className="text-[11px] text-danger">{tr(RETRY_FAILED_TEXT)}</p> : null}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onRetry}
          data-action="retry"
          className="plate rounded-md border border-lamp/80 px-3 py-1 text-[12px] text-lamp transition-colors hover:bg-lamp hover:text-rock-950"
        >
          {tr('Retry')}
        </button>
        <button
          type="button"
          onClick={reloadPage}
          data-action="reload"
          className="plate rounded-md border border-rock-600 px-3 py-1 text-[12px] text-chalk-dim transition-colors hover:bg-rock-700 hover:text-chalk"
        >
          {tr('Reload page')}
        </button>
      </div>
      <p className="text-[10px] leading-relaxed text-mute">{tr(RELOAD_HINT_TEXT)}</p>
    </section>
  )
}

/** ONE attempt: a new lazy component over a new `import()` call, whose
 * refusal is tagged as a failed download */
function attemptOf(load: LazyLoader): ComponentType {
  return lazy(() =>
    load().catch((error: unknown) => {
      throw new ChunkLoadError(error)
    }),
  )
}

/**
 * Hardening PR-10 (R0 review B2) — the ONE way the shell mounts a lazily
 * loaded section (the Analysis workspace, the 4D results card).
 *
 * A dynamic import can be refused: the connection drops, or a deployment
 * replaces the chunk this page asks for. `Suspense` covers the wait, not the
 * refusal — a rejected `React.lazy` throws while rendering, and with no
 * boundary of its own that unmounts the whole application. Here the failure
 * stays in the section: the rest of the shell (navigation, the open mine,
 * the other panels, the timeline) keeps working, and the section shows what
 * happened with a way back.
 *
 * `React.lazy` keeps a rejected import for good, so EVERY ATTEMPT GETS ITS
 * OWN lazy component — Retry is a new `import()` call, never a re-render of
 * the old rejection. Nothing retries on its own.
 *
 * The boundary also keeps an exception thrown while the section RENDERS
 * inside the section; a refused import is tagged (`ChunkLoadError`) so the
 * two are told apart. `load` must be a stable (module-level) function.
 */
export function LazySection({
  area,
  title,
  load,
}: {
  /** names the section in the DOM (`data-area`) */
  area: string
  /** the English source string of the failure heading */
  title: string
  load: LazyLoader
}) {
  const [current, setCurrent] = useState(() => ({ attempt: 0, Loaded: attemptOf(load) }))
  const { attempt, Loaded } = current
  return (
    <SectionBoundary
      key={attempt}
      fallback={(error) => (
        <LazyFailure
          area={area}
          title={title}
          error={error}
          attempt={attempt}
          onRetry={() => setCurrent((c) => ({ attempt: c.attempt + 1, Loaded: attemptOf(load) }))}
        />
      )}
    >
      <Suspense fallback={<LazyPending area={area} />}>
        <Loaded />
      </Suspense>
    </SectionBoundary>
  )
}

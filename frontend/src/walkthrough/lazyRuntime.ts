import {
  Component as ReactComponent,
  createElement,
  lazy,
  useEffect,
  useState,
  type ComponentType,
  type ReactNode,
} from 'react'
import { useGLTF } from '@react-three/drei'
import { create } from 'zustand'
import { failureDetail } from '@/components/ui/chunkFailure'
import type { WalkthroughRuntimeProps } from './WalkthroughRuntime'
import { useWalkReadiness } from './walkReadiness'

/**
 * Hardening PR-10 — the Walk runtime behind a dynamic import.
 *
 * `WalkthroughRuntime` is the only module that reaches the physics engine
 * (`@react-three/rapier` → `@dimforge/rapier3d-compat`, whose WASM is inlined
 * as base64). Imported statically by the canvas it was 2.26 MB of the 3.16 MB
 * entry chunk — 71 % of what every visitor downloaded and parsed before the
 * first paint, for a mode entered explicitly and only once a ramp mesh
 * exists. Behind this boundary the entry chunk no longer contains it
 * (`src/entryChunk.test.ts` keeps it that way).
 *
 * Nothing about Walk changes: the same component mounts with the same props.
 *
 * R0 review B2 — a chunk that cannot be fetched (a dropped connection, a
 * redeployed build) fails CLOSED and stays RECOVERABLE:
 *  - the entry leaves Walk through the exit a geometry failure already uses,
 *    back to the view it was entered from — never a viewport without a
 *    camera controller;
 *  - the failure is SHOWN (`WalkRuntimeNotice`) with the two explicit
 *    recoveries of `chunkFailure.ts`;
 *  - EVERY ENTRY IS A NEW ATTEMPT. The previous implementation kept ONE
 *    module-level `React.lazy`, which resolved to the fail-closed component
 *    on the first failure and then kept it for the life of the page: a second
 *    entry made no request and left again. Now each ENTRY (one stay in Walk)
 *    has its own lazy component over its own `import()` call — exactly one:
 *    see `entryBoundary`;
 *  - nothing retries on its own: an attempt is the prefetch (once per mine
 *    that becomes walkable) or a user entering Walk.
 */
type Runtime = ComponentType<WalkthroughRuntimeProps>

/** the module shape the loader needs (the real import, or a test's stand-in) */
export interface WalkRuntimeModule {
  WalkthroughRuntime: Runtime
}

/** a Walk entry that could not load the runtime, as shown to the user */
export interface WalkRuntimeFailure {
  /** consecutive failed ENTRIES (a silent prefetch never counts) */
  attempts: number
  /** the reason as the browser reported it */
  detail: string | null
}

interface WalkRuntimeStatus {
  failure: WalkRuntimeFailure | null
}

/**
 * The loader as a unit: the loaded runtime, the attempts and the failure the
 * shell shows. A factory so the attempt / failure / recovery contract is
 * testable against a stand-in import (`lazyRuntime.test.ts`).
 */
export function createWalkRuntimeLoader(importRuntime: () => Promise<WalkRuntimeModule>) {
  /** the runtime, once its chunk has been fetched and evaluated */
  let loaded: Runtime | null = null
  /** failed entries since the last success (survives a dismissed notice) */
  let failedEntries = 0
  let prefetching = false
  const status = create<WalkRuntimeStatus>(() => ({ failure: null }))

  const arrived = (m: WalkRuntimeModule): Runtime => {
    loaded = m.WalkthroughRuntime
    failedEntries = 0
    // Walk is available again: a notice from an earlier entry is obsolete
    status.setState({ failure: null })
    return loaded
  }

  return {
    status,
    loaded: (): Runtime | null => loaded,
    /** a USER entry: one new import attempt; a failure is recorded for the
     * notice and re-thrown to the caller. Called while React renders the
     * entry's lazy component, so the status only ever changes from the
     * import's own callbacks, never synchronously here. */
    enter: (): Promise<Runtime> =>
      importRuntime().then(arrived, (error: unknown) => {
        failedEntries += 1
        status.setState({ failure: { attempts: failedEntries, detail: failureDetail(error) } })
        throw error
      }),
    /** fetch and evaluate the chunk ahead of the first entry. A failed
     * prefetch is not an error and is not shown: the entry makes its own
     * attempt and fails closed there. */
    prefetch: (): void => {
      if (loaded !== null || prefetching) return
      prefetching = true
      void importRuntime()
        .then(arrived, () => undefined)
        .finally(() => {
          prefetching = false
        })
    },
    dismiss: (): void => status.setState({ failure: null }),
  }
}

const loader = createWalkRuntimeLoader(() => import('./WalkthroughRuntime'))

/**
 * The lazy boundary of ONE Walk entry, by the entry's identity.
 *
 * It cannot be created by the component that renders it. A subtree that
 * suspends while it MOUNTS keeps no state: React renders it again from
 * nothing when the import settles, and a lazy component built during render
 * would be built again — a second `import()`, which suspends again, and so
 * on: with a chunk that cannot be fetched that is a request loop that never
 * leaves Walk (observed in the failure-injection run). So the boundary lives
 * here, keyed by the entry id the canvas assigns (one per mount of the
 * runtime, held in committed state): every render of the same entry gets the
 * same lazy component, and the next entry gets a new one.
 */
let boundary: { entry: number; Component: Runtime } | null = null

/** Fail closed: leave Walk through the geometry-failure exit, back to the
 * view it was entered from. The failure itself is already recorded by the
 * attempt that produced this component. */
function RuntimeUnavailable({ onGeometryError, entry }: WalkthroughRuntimeProps): null {
  useEffect(() => {
    // acceptance A2: the entry failed, and says why (the loader's own notice
    // carries the browser's reason and the number of attempts)
    useWalkReadiness.getState().fail(entry, 'RUNTIME_NOT_LOADED')
    onGeometryError()
  }, [onGeometryError, entry])
  return null
}

/**
 * Acceptance A2 — an exception thrown while the runtime of an entry renders
 * (a mesh file the loader could not read, a collider that could not be
 * built) ends THAT entry: the reason is recorded, Walk is left through the
 * exit every failure uses, and the canvas keeps its scene. Without it the
 * error reached the canvas root and took the viewport with it.
 */
class WalkEntryBoundary extends ReactComponent<
  { entry: number; meshUrls: readonly string[]; onFailed: () => void; children?: ReactNode },
  { failed: boolean }
> {
  override state = { failed: false }

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true }
  }

  override componentDidCatch(error: unknown): void {
    // the loader keeps a failed address: without this the next entry would
    // throw the remembered error without asking the server again
    for (const url of this.props.meshUrls) useGLTF.clear(url)
    useWalkReadiness.getState().fail(this.props.entry, 'MESH_NOT_LOADED', failureDetail(error))
    this.props.onFailed()
  }

  override render(): ReactNode {
    return this.state.failed ? null : this.props.children
  }
}

/** ONE lazy component over ONE new import attempt per entry, however often
 * React renders the mounting entry */
function entryBoundary(entry: number): Runtime {
  if (boundary?.entry !== entry) {
    boundary = {
      entry,
      Component: lazy<Runtime>(() =>
        loader.enter().then(
          (Loaded): { default: Runtime } => ({ default: Loaded }),
          (): { default: Runtime } => ({ default: RuntimeUnavailable }),
        ),
      ),
    }
  }
  return boundary.Component
}

/**
 * Mounts the runtime: DIRECTLY when its chunk is already here — the usual
 * case, it is prefetched as soon as the mine is walkable — and through the
 * entry's lazy boundary (the canvas' `Suspense`) otherwise. A lazy component
 * suspends once on its first render even when its module is loaded, and every
 * suspension delays the reveal of what follows; measured, that extra round
 * made entering Walk about a second slower than the static import it
 * replaced. The choice is made ONCE per mount: changing the component type
 * under a running walk would remount the player — so a recovery never
 * touches a mounted runtime, it is always the NEXT entry.
 *
 * `entry` is the identity of this Walk entry (see `entryBoundary`).
 */
export function WalkthroughRuntime(props: WalkthroughRuntimeProps) {
  const { entry, onGeometryError, meshUrl, developmentMeshUrl } = props
  const [Component] = useState<Runtime>(() => loader.loaded() ?? entryBoundary(entry))
  return createElement(
    WalkEntryBoundary,
    {
      entry,
      meshUrls: developmentMeshUrl === null ? [meshUrl] : [meshUrl, developmentMeshUrl],
      onFailed: onGeometryError,
    },
    createElement(Component, props),
  )
}

/** Fetch and evaluate the runtime chunk ahead of the first entry (called once
 * the mine is walkable). */
export function preloadWalkthroughRuntime(): void {
  loader.prefetch()
}

/** the Walk entry that could not load the runtime, or null */
export function useWalkRuntimeFailure(): WalkRuntimeFailure | null {
  return loader.status((s) => s.failure)
}

/** the user closed the notice (the next entry is still a new attempt) */
export function dismissWalkRuntimeFailure(): void {
  loader.dismiss()
}

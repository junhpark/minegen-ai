import { createElement, lazy, useEffect, useState, type ComponentType } from 'react'
import type { WalkthroughRuntimeProps } from './WalkthroughRuntime'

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
 */
type Runtime = ComponentType<WalkthroughRuntimeProps>

/** the runtime, once its chunk has been fetched and evaluated */
let loaded: Runtime | null = null

const load = () =>
  import('./WalkthroughRuntime').then((m) => {
    loaded = m.WalkthroughRuntime
    return m
  })

/** Fail closed: a runtime chunk that cannot be fetched (a redeployed build, a
 * dropped connection) leaves Walk through the exit a geometry failure already
 * uses, back to the view it was entered from — never a viewport without a
 * camera controller. */
function RuntimeUnavailable({ onGeometryError }: WalkthroughRuntimeProps): null {
  useEffect(() => {
    onGeometryError()
  }, [onGeometryError])
  return null
}

const Deferred = lazy<Runtime>(() =>
  load().then(
    (m): { default: Runtime } => ({ default: m.WalkthroughRuntime }),
    (): { default: Runtime } => ({ default: RuntimeUnavailable }),
  ),
)

/**
 * Mounts the runtime: DIRECTLY when its chunk is already here — the usual
 * case, it is prefetched as soon as the mine is walkable — and through the
 * lazy boundary (the canvas' `Suspense`) otherwise. A lazy component suspends
 * once on its first render even when its module is loaded, and every
 * suspension delays the reveal of what follows; measured, that extra round
 * made entering Walk about a second slower than the static import it
 * replaced. The choice is made ONCE per mount: changing the component type
 * under a running walk would remount the player.
 */
export function WalkthroughRuntime(props: WalkthroughRuntimeProps) {
  const [Component] = useState<Runtime>(() => loaded ?? Deferred)
  return createElement(Component, props)
}

/** Fetch and evaluate the runtime chunk ahead of the first entry (called once
 * the mine is walkable). A failed prefetch is not an error: the mount retries
 * the import and fails closed there. */
export function preloadWalkthroughRuntime(): void {
  void load().catch(() => undefined)
}

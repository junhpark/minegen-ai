/**
 * Walkthrough availability gate (rules 99/103): first-person mode requires
 * the authoritative Phase 06 tunnel mesh and a usable effective decline for
 * the deterministic spawn. Pure and directly testable.
 */
import type { WorldScene } from '@/types/scene'
import { resolveActiveRampIndices } from './temporalPlan'
import { WALKTHROUGH_CONFIG } from './config'
import { resolveWalkthroughSpawn } from './spawn'

export type WalkthroughReadiness =
  | 'READY'
  | 'NO_SCENE'
  | 'TUNNEL_NOT_GENERATED'
  | 'TUNNEL_FAILED'
  | 'SMOOTHED_NOT_AVAILABLE'
  | 'INVALID_SPAWN_GEOMETRY'

export function walkthroughReadiness(scene: WorldScene | null | undefined): WalkthroughReadiness {
  if (!scene) return 'NO_SCENE'
  const tunnel = scene.tunnelMesh
  if (!tunnel) return 'TUNNEL_NOT_GENERATED'
  if (tunnel.status !== 'SUCCESS' || !tunnel.meshUrl) return 'TUNNEL_FAILED'
  const smoothed = scene.smoothedDecline
  // SUCCESS_WITH_FALLBACK still owns consumable effective centerlines (the
  // tunnel itself was generated from them), so it is walkable too
  if (!smoothed || smoothed.status === 'FAILED') return 'SMOOTHED_NOT_AVAILABLE'
  if (resolveWalkthroughSpawn(smoothed, WALKTHROUGH_CONFIG) === null) {
    return 'INVALID_SPAWN_GEOMETRY'
  }
  return 'READY'
}

/**
 * Why Walk cannot be entered, one sentence per reason. The sentences are the
 * ENGLISH SOURCE STRINGS of the UI (rule 225): this module stays pure and
 * returns them as they are, and whoever shows one passes it through `tr()`
 * (the view switcher, the ribbon's Walk tool). Each sentence of this table
 * and of `TEMPORAL_READINESS_MESSAGES` below therefore needs its entry in
 * `i18n/ko.ts`; `ViewSwitcher.test.tsx` walks both tables and fails on a
 * reason without one.
 */
export const READINESS_MESSAGES: Record<Exclude<WalkthroughReadiness, 'READY'>, string> = {
  NO_SCENE: 'Load a scenario first',
  TUNNEL_NOT_GENERATED: 'Generate a successful tunnel mesh first',
  TUNNEL_FAILED: 'Generate a successful tunnel mesh first',
  SMOOTHED_NOT_AVAILABLE: 'Generate a smoothed decline first',
  INVALID_SPAWN_GEOMETRY: 'Smoothed decline geometry cannot host a walkthrough spawn',
}

/**
 * Layers that stay visible inside the immersive walkthrough view — the
 * AUTHORITY set, never an intersection with the user's stored toggles.
 * Browser-acceptance hotfix §7: terrain rendered huge occluding surfaces in
 * first person, so ONLY the excavation environment survives. Phase 20D.2
 * (rule 187): the walkthrough shows exactly the excavation geometry whose
 * collision it mounts — the ramp tunnel always, the development excavation
 * meshes when their physics is mounted (STATIC_FINAL: the final layout;
 * TIMELINE_SNAPSHOT, PR-4 W1a: the ACTIVE pieces only, the final layout
 * never leaks into a historical snapshot) — so "collider active but
 * geometry invisible" and "toggle off → boundary gone" are both impossible
 * by construction. Other modes are untouched.
 */
export function walkthroughAuthorityLayers(
  walkthroughContext: 'STATIC_FINAL' | 'TIMELINE_SNAPSHOT' | null,
  developmentPhysicsMounted: boolean,
): ReadonlySet<string> {
  // the development mesh is shown exactly when its physics is mounted — in
  // STATIC_FINAL as the full final layout, in a TIMELINE_SNAPSHOT (PR-4
  // W1a) as the ACTIVE pieces the temporal development layer renders; an
  // unknown context never shows it
  if (walkthroughContext !== null && developmentPhysicsMounted) {
    return new Set(['tunnelMesh', 'developmentMesh'])
  }
  return new Set(['tunnelMesh'])
}

/**
 * Layers that a temporal view must never render (Phase 17.1 §2). The raw
 * Hybrid-A* search path is a DESIGN-mode diagnostic: in 4D and in a
 * TIMELINE_SNAPSHOT walkthrough it draws the un-developed search geometry
 * on top of the decline that is actually developed at the current day, so
 * it is suppressed regardless of the stored toggle (rule 11).
 */
const TEMPORAL_SUPPRESSED = new Set(['rawSearchPath'])

/**
 * Derived visibility (§15, Phase 17.1 §2): mode-dependent overlays are
 * suppressed WITHOUT mutating the user's stored `visibleLayers`, so the
 * DESIGN-mode preference is intact on the way back out of 4D.
 */
export function deriveVisibleLayers<T extends string>(
  mode: string,
  visible: Set<T>,
  walkthroughContext: 'STATIC_FINAL' | 'TIMELINE_SNAPSHOT' | null = null,
  developmentPhysicsMounted = false,
): Set<T> {
  if (mode === 'WALKTHROUGH') {
    // rule 187: the walkable excavation is always shown, whatever the stored
    // toggles say (stored preferences are never mutated, only bypassed here)
    return new Set([
      ...walkthroughAuthorityLayers(walkthroughContext, developmentPhysicsMounted),
    ] as T[])
  }
  if (mode === '4D') {
    const out = new Set<T>()
    for (const layer of visible) if (!TEMPORAL_SUPPRESSED.has(layer)) out.add(layer)
    return out
  }
  return visible
}

export type TemporalReadiness =
  | WalkthroughReadiness
  | 'TIMELINE_NOT_AVAILABLE'
  | 'TEMPORAL_MAPPING_INVALID'
  | 'NO_COMPLETED_SEGMENT'
  | 'SCENARIO_RAMP_UNAVAILABLE'

/**
 * TIMELINE_SNAPSHOT readiness (§11): static Phase 13 readiness first, then
 * the authoritative RAMP mapping must validate at the snapshot day with at
 * least segment 0 ACTIVE. Runtime GLB identity is re-validated on mount;
 * this gate needs no loaded mesh.
 */
export function temporalWalkthroughReadiness(
  scene: WorldScene | null | undefined,
  snapshotDay: number,
  ramp: { tunnelWidth: number; tunnelHeight: number } | null | undefined,
): TemporalReadiness {
  const base = walkthroughReadiness(scene)
  if (base !== 'READY') return base
  // PR #12 blocker 3: the temporal frontier needs Scenario-authored ramp
  // dimensions — guessed defaults are forbidden, so fail closed here
  if (
    !ramp ||
    !Number.isFinite(ramp.tunnelWidth) ||
    ramp.tunnelWidth <= 0 ||
    !Number.isFinite(ramp.tunnelHeight) ||
    ramp.tunnelHeight <= 0
  ) {
    return 'SCENARIO_RAMP_UNAVAILABLE'
  }
  if (!scene?.timeline || scene.timeline.status !== 'SUCCESS') return 'TIMELINE_NOT_AVAILABLE'
  const mapped = resolveActiveRampIndices(scene.timeline, scene.smoothedDecline, snapshotDay)
  if (typeof mapped === 'string') return 'TEMPORAL_MAPPING_INVALID'
  if (mapped.indices.length === 0) return 'NO_COMPLETED_SEGMENT'
  return 'READY'
}

export const TEMPORAL_READINESS_MESSAGES: Record<
  Exclude<TemporalReadiness, 'READY' | Exclude<WalkthroughReadiness, 'READY'>>,
  string
> = {
  TIMELINE_NOT_AVAILABLE: 'Generate a successful timeline first',
  SCENARIO_RAMP_UNAVAILABLE: 'Scenario ramp dimensions are unavailable',
  TEMPORAL_MAPPING_INVALID: 'Timeline does not map onto the decline segments',
  NO_COMPLETED_SEGMENT: 'No completed decline segment is available at this day.',
}

export function temporalReadinessMessage(r: TemporalReadiness): string | undefined {
  if (r === 'READY') return undefined
  if (r in READINESS_MESSAGES)
    return READINESS_MESSAGES[r as Exclude<WalkthroughReadiness, 'READY'>]
  return TEMPORAL_READINESS_MESSAGES[r as keyof typeof TEMPORAL_READINESS_MESSAGES]
}

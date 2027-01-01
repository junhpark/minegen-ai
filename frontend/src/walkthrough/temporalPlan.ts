/**
 * Temporal walkthrough plan resolver (rules 111–117).
 *
 * Maps the authoritative Phase 10 timeline onto Phase 05/06 decline
 * segments for a captured snapshot day. Timeline is the ONLY time source:
 * each RAMP DevelopmentTimeline resolves through geometryRef
 * (artifact 'decline_smoothed.json', segmentIndex) — positional or lexical
 * inference is forbidden (rule 113). Walkability is conservative
 * (rule 114): NOT_BUILT / DEVELOPING are not walkable; a segment becomes
 * physically traversable exactly at its ACTIVE transition via the Phase 10
 * exact-boundary stateAt(). Any missing, malformed, duplicate,
 * out-of-range or identity-inconsistent mapping fails CLOSED (rule 117) —
 * the frontend never guesses a temporal segment association.
 */
import { stateAt } from '@/timeline/evaluate'
import {
  rampSegmentId,
  type SmoothedDeclinePayload,
  type TimelinePayload,
  type WorldScene,
} from '@/types/scene'
import type { TunnelRuntimeGeometry } from './tunnelRuntimeGeometry'

export const SMOOTHED_ARTIFACT = 'decline_smoothed.json'
export const LAYOUT_V2_SELECTED_ARTIFACT = 'layout_v2_selected.json'

/**
 * The derived artifact that OWNS the effective ramp's segment geometry
 * (rule 149). A legacy Phase 05 artifact without provenance fields is owned
 * by decline_smoothed.json; every other effective ramp declares its owner.
 * RAMP geometryRefs must point at exactly this artifact (rule 113).
 */
export function rampOwningArtifact(smoothed: Pick<SmoothedDeclinePayload, 'owningArtifact'>) {
  return smoothed.owningArtifact ?? SMOOTHED_ARTIFACT
}

export interface TemporalFrontier {
  /** last ACTIVE segment id owning the barrier */
  segmentId: string
  segmentIndex: number
}

export interface TemporalWalkthroughPlan {
  status: 'VALID' | 'INVALID'
  reason: string | null
  snapshotDay: number
  activeSegmentIds: string[]
  activeSegmentIndices: number[]
  allSegmentsActive: boolean
  lastActiveSegmentIndex: number | null
  frontier: TemporalFrontier | null
}

function invalid(snapshotDay: number, reason: string): TemporalWalkthroughPlan {
  return {
    status: 'INVALID',
    reason,
    snapshotDay,
    activeSegmentIds: [],
    activeSegmentIndices: [],
    allSegmentsActive: false,
    lastActiveSegmentIndex: null,
    frontier: null,
  }
}

/**
 * Validate the RAMP timeline → smoothed-segment mapping and return the
 * ACTIVE segment indices at `day` (ascending), or a string reason.
 * Shared by readiness (no GLB needed) and the full runtime plan.
 */
export function resolveActiveRampIndices(
  timeline: TimelinePayload | null | undefined,
  smoothed: SmoothedDeclinePayload | null | undefined,
  day: number,
): { indices: number[]; total: number } | string {
  if (!Number.isFinite(day)) return 'snapshot day is not finite'
  if (!timeline || timeline.status !== 'SUCCESS') return 'timeline is not available'
  const segments = smoothed?.segments
  if (!segments || segments.length === 0) return 'smoothed decline is not available'
  const ramps = timeline.developments.filter((d) => d.edgeType === 'RAMP')
  if (ramps.length !== segments.length) {
    return `RAMP development count ${ramps.length} != smoothed segment count ${segments.length}`
  }
  const owner = rampOwningArtifact(smoothed)
  const seen = new Set<number>()
  const active: number[] = []
  for (const dev of ramps) {
    const ref = dev.geometryRef
    if (ref.artifact !== owner) {
      return `RAMP ${dev.edgeId} owns artifact ${ref.artifact}, expected ${owner}`
    }
    const i = ref.segmentIndex
    if (!Number.isInteger(i) || i < 0 || i >= segments.length) {
      return `RAMP ${dev.edgeId} segmentIndex ${i} out of range`
    }
    if (seen.has(i)) return `duplicate segmentIndex ${i}`
    seen.add(i)
    if (stateAt(dev.initialState, dev.transitions, day) === 'ACTIVE') active.push(i)
  }
  // every index exactly once is implied by count equality + uniqueness
  active.sort((a, b) => a - b)
  // ACTIVE indices must form a contiguous prefix [0..k] (rule/§10)
  for (let k = 0; k < active.length; k++) {
    if (active[k] !== k) {
      return `ACTIVE segments are not a portal-prefix: [${active.join(',')}]`
    }
  }
  return { indices: active, total: segments.length }
}

/**
 * Acceptance A2: the first timeline day on which Walk can be entered from 4D —
 * the day the PORTAL segment of the ramp becomes ACTIVE — or null when the
 * schedule does not map onto the ramp (the entry is then refused for that
 * reason on every day). Read from the backend's own state transitions; no
 * day is computed.
 */
export function firstWalkableDay(
  timeline: TimelinePayload | null | undefined,
  smoothed: SmoothedDeclinePayload | null | undefined,
): number | null {
  if (!timeline || timeline.status !== 'SUCCESS' || !smoothed?.segments.length) return null
  const owner = rampOwningArtifact(smoothed)
  const portal = timeline.developments.find(
    (d) =>
      d.edgeType === 'RAMP' && d.geometryRef.artifact === owner && d.geometryRef.segmentIndex === 0,
  )
  const day = portal?.transitions.find((t) => t.state === 'ACTIVE')?.day
  if (day === undefined || !Number.isFinite(day)) return null
  const mapped = resolveActiveRampIndices(timeline, smoothed, day)
  return typeof mapped === 'string' || mapped.indices.length === 0 ? null : day
}

/** Active segment IDS (levelId) without needing the loaded GLB — used by
 * the temporal VISUAL layer; runtime identity is validated separately. */
export function temporalActiveSegmentIds(
  timeline: TimelinePayload | null | undefined,
  smoothed: SmoothedDeclinePayload | null | undefined,
  day: number,
): string[] | null {
  const r = resolveActiveRampIndices(timeline, smoothed, day)
  if (typeof r === 'string') return null
  return r.indices.map((i) => rampSegmentId(smoothed!.segments[i]!))
}

export function resolveTemporalWalkthroughPlan(
  timeline: TimelinePayload | null | undefined,
  smoothed: SmoothedDeclinePayload | null | undefined,
  runtime: TunnelRuntimeGeometry,
  snapshotDay: number,
): TemporalWalkthroughPlan {
  const mapped = resolveActiveRampIndices(timeline, smoothed, snapshotDay)
  if (typeof mapped === 'string') return invalid(snapshotDay, mapped)
  const segments = smoothed!.segments
  if (runtime.segments.length !== segments.length) {
    return invalid(
      snapshotDay,
      `runtime segment count ${runtime.segments.length} != smoothed ${segments.length}`,
    )
  }
  // exact runtime identity validation (rule 113): GLB primitive segmentId
  // is the Phase 05 levelId, index-aligned
  for (let i = 0; i < segments.length; i++) {
    if (runtime.segments[i]!.segmentId !== rampSegmentId(segments[i]!)) {
      return invalid(
        snapshotDay,
        `runtime segment ${i} id ${runtime.segments[i]!.segmentId} != ramp segment id ${rampSegmentId(segments[i]!)}`,
      )
    }
  }
  const ids = runtime.segments.map((s) => s.segmentId)
  if (new Set(ids).size !== ids.length) return invalid(snapshotDay, 'duplicate runtime segmentId')
  const { indices, total } = mapped
  const allSegmentsActive = indices.length === total
  const lastActiveSegmentIndex = indices.length > 0 ? indices[indices.length - 1]! : null
  const frontier =
    !allSegmentsActive && lastActiveSegmentIndex !== null
      ? { segmentId: ids[lastActiveSegmentIndex]!, segmentIndex: lastActiveSegmentIndex }
      : null
  return {
    status: 'VALID',
    reason: null,
    snapshotDay,
    activeSegmentIds: indices.map((i) => ids[i]!),
    activeSegmentIndices: indices,
    allSegmentsActive,
    lastActiveSegmentIndex,
    frontier,
  }
}

/**
 * Content identity of the artifacts a temporal session depends on
 * (rule 112, PR #12 blocker 2). Built from stable authored values —
 * timeline.sourceRevision, the tunnel mesh URL and the smoothed segment
 * identity list — so a no-op scene refetch keeps the same identity while
 * any real regeneration changes it. Null when a required artifact is
 * missing.
 */
export function temporalSessionIdentity(scene: WorldScene | null | undefined): string | null {
  const timeline = scene?.timeline
  const smoothed = scene?.smoothedDecline
  const tunnel = scene?.tunnelMesh
  if (!timeline || timeline.status !== 'SUCCESS') return null
  if (!smoothed || !smoothed.segments || smoothed.segments.length === 0) return null
  if (!tunnel || tunnel.status !== 'SUCCESS' || !tunnel.meshUrl) return null
  const segKey = smoothed.segments
    .map((s) => `${rampSegmentId(s)}:${s.effectiveCenterline?.pointCount ?? 0}`)
    .join(',')
  return `${timeline.sourceRevision}|${tunnel.meshUrl}|${segKey}`
}

/**
 * Acceptance A2 — whether a Walk ENTRY is ready to be walked.
 *
 * "Walk can be entered" (`readiness.ts`: a ramp mesh, a usable centerline, a
 * spawn) and "this entry is ready" are two facts. Between them the runtime
 * chunk and the mesh files are loaded, the physics world and its colliders
 * are built, the body is placed at the spawn and the physics world steps for
 * the first time. Until then there is no position to show and no input to
 * act on: the HUD used to read the telemetry's initial zero vector as a place
 * ("RL 0 m · CH 2491 m" on the reference mine), and a key pressed early was
 * dropped with the first physics step — or, held, moved the body later by the
 * keyboard's auto-repeat.
 *
 * ONE place holds the state of the entry; the canvas, the runtime, the
 * player, the input handler, the minimap and the HUD read or report into it.
 * It is decided by what HAPPENED (a component mounted with valid geometry,
 * the physics world stepped with the body in it) — never by a waiting time
 * and never by whether a coordinate is zero: the origin is a valid place.
 *
 * Every report carries the ENTRY it belongs to. A report of an earlier entry
 * — a late callback of an entry that failed or was left — is not applied.
 * Ephemeral view state: nothing here is an engineering fact or is persisted.
 */
import { create } from 'zustand'

/** what one entry passes through, in order */
export type WalkStage =
  /** the Walk runtime (the physics engine) and the mesh files are loading */
  | 'LOADING'
  /** the geometry is valid; the physics world and its colliders are being built */
  | 'PHYSICS'
  /** the body is in the physics world at the spawn; waiting for the world to step */
  | 'SPAWN'

export const WALK_STAGES: readonly WalkStage[] = ['LOADING', 'PHYSICS', 'SPAWN']

/** English source strings (i18n keys) */
export const WALK_STAGE_TEXT: Record<WalkStage, string> = {
  LOADING: 'Loading the Walk runtime and the mesh files',
  PHYSICS: 'Building the collision geometry',
  SPAWN: 'Placing the body at the start point',
}

export type WalkContext = 'STATIC_FINAL' | 'TIMELINE_SNAPSHOT'

/** why an entry could not be made ready, or stopped being walkable */
export type WalkFailureReason =
  | 'RUNTIME_NOT_LOADED'
  | 'MESH_NOT_LOADED'
  | 'RAMP_MESH_INVALID'
  | 'DEVELOPMENT_MESH_INVALID'
  | 'SPAWN_UNAVAILABLE'
  | 'SNAPSHOT_INVALID'
  | 'OPENINGS_NOT_CLOSED'
  | 'PREREQUISITE_LOST'
  /** follow-up A2: a physics step or a frame of the body threw */
  | 'PHYSICS_FAILED'

/** English source strings (i18n keys) */
export const WALK_FAILURE_TEXT: Record<WalkFailureReason, string> = {
  RUNTIME_NOT_LOADED: 'The Walk runtime could not be downloaded.',
  MESH_NOT_LOADED: 'A mesh file Walk needs could not be loaded.',
  RAMP_MESH_INVALID:
    'The ramp mesh file does not have the structure Walk builds its collision from. Regenerate the ramp tunnel mesh.',
  DEVELOPMENT_MESH_INVALID:
    'The level development mesh file does not have the structure Walk builds its collision from. Regenerate the development mesh.',
  SPAWN_UNAVAILABLE: 'The ramp centerline has no usable start point for the body.',
  SNAPSHOT_INVALID:
    'The schedule of this day does not map onto the ramp and development meshes, so the excavated part cannot be told from the rest.',
  OPENINGS_NOT_CLOSED:
    'The ramp has openings onto level accesses that have no walkable mesh, and they could not be closed. Generate the level development mesh.',
  PREREQUISITE_LOST:
    'The mine changed while Walk was open: what Walk was entered on is no longer there.',
  PHYSICS_FAILED:
    'The movement of the body could not be computed, so the body was stopped and Walk was left. The first error is written below.',
}

export type WalkReadiness =
  | { phase: 'IDLE' }
  | { phase: 'PREPARING'; entry: number; context: WalkContext; stage: WalkStage; sinceMs: number }
  | { phase: 'READY'; entry: number; context: WalkContext; seconds: number }

export interface WalkFailure {
  entry: number
  context: WalkContext
  /** the stage the entry was in when it failed; null when it was ready */
  stage: WalkStage | null
  reason: WalkFailureReason
  /** the browser's or the resolver's own words, shown verbatim */
  detail: string | null
}

interface WalkReadinessStore {
  state: WalkReadiness
  /** the entry that failed — kept after Walk was left, until dismissed or the
   * next entry starts */
  failure: WalkFailure | null
  /** a movement key is being held that went down before the entry was ready */
  heldKeys: boolean
  /** an entry starts (or a later report finds it has not been started yet) */
  begin: (entry: number, context: WalkContext, nowMs: number) => void
  /** the entry reached `stage`; never backwards, never for another entry */
  reach: (entry: number, context: WalkContext, stage: WalkStage, nowMs: number) => void
  /** the physics world stepped with the body at a valid place */
  ready: (entry: number, context: WalkContext, nowMs: number) => void
  fail: (entry: number, reason: WalkFailureReason, detail?: string | null) => void
  /** Walk was left */
  end: (entry: number) => void
  setHeldKeys: (entry: number, held: boolean) => void
  dismissFailure: () => void
  reset: () => void
}

/** a report of an entry OLDER than the one the store holds is not applied */
function isStale(state: WalkReadiness, entry: number, lastEnded: number): boolean {
  if (entry <= lastEnded) return true
  return state.phase !== 'IDLE' && entry < state.entry
}

export const useWalkReadiness = create<WalkReadinessStore>((set, get) => {
  /** the newest entry that was left or failed: nothing of it is applied again */
  let lastEnded = 0
  const preparing = (
    entry: number,
    context: WalkContext,
    stage: WalkStage,
    nowMs: number,
  ): WalkReadiness => ({ phase: 'PREPARING', entry, context, stage, sinceMs: nowMs })
  return {
    state: { phase: 'IDLE' },
    failure: null,
    heldKeys: false,
    begin: (entry, context, nowMs) => {
      const { state } = get()
      if (isStale(state, entry, lastEnded)) return
      if (state.phase !== 'IDLE' && state.entry === entry) return
      // a new entry: the failure of an earlier one is no longer the news
      set({ state: preparing(entry, context, 'LOADING', nowMs), failure: null, heldKeys: false })
    },
    reach: (entry, context, stage, nowMs) => {
      const { state } = get()
      if (isStale(state, entry, lastEnded)) return
      if (state.phase === 'IDLE' || state.entry !== entry) {
        set({ state: preparing(entry, context, stage, nowMs), failure: null, heldKeys: false })
        return
      }
      if (state.phase !== 'PREPARING') return
      if (WALK_STAGES.indexOf(stage) <= WALK_STAGES.indexOf(state.stage)) return
      set({ state: { ...state, stage } })
    },
    ready: (entry, context, nowMs) => {
      const { state } = get()
      if (isStale(state, entry, lastEnded)) return
      if (state.phase === 'READY' && state.entry === entry) return
      const since = state.phase === 'PREPARING' && state.entry === entry ? state.sinceMs : nowMs
      set({
        state: { phase: 'READY', entry, context, seconds: Math.max(0, (nowMs - since) / 1000) },
        failure: null,
      })
    },
    fail: (entry, reason, detail = null) => {
      const { state } = get()
      if (isStale(state, entry, lastEnded)) return
      if (state.phase === 'IDLE' || state.entry !== entry) return
      lastEnded = Math.max(lastEnded, entry)
      set({
        state: { phase: 'IDLE' },
        heldKeys: false,
        failure: {
          entry,
          context: state.context,
          stage: state.phase === 'PREPARING' ? state.stage : null,
          reason,
          detail,
        },
      })
    },
    end: (entry) => {
      const { state } = get()
      if (state.phase === 'IDLE' || state.entry !== entry) return
      lastEnded = Math.max(lastEnded, entry)
      set({ state: { phase: 'IDLE' }, heldKeys: false })
    },
    setHeldKeys: (entry, held) => {
      const { state, heldKeys } = get()
      if (state.phase === 'IDLE' || state.entry !== entry || heldKeys === held) return
      set({ heldKeys: held })
    },
    dismissFailure: () => set({ failure: null }),
    reset: () => {
      lastEnded = 0
      set({ state: { phase: 'IDLE' }, failure: null, heldKeys: false })
    },
  }
})

/** is `entry` the entry that is ready */
export function isWalkReady(state: WalkReadiness, entry: number): boolean {
  return state.phase === 'READY' && state.entry === entry
}

/**
 * Acceptance follow-up (PR #73, A2) — who owns the Walk body's character
 * controller, when the body may be called walkable, and what happens when a
 * physics step throws.
 *
 * The controller is an object of the physics engine: it is made in the
 * engine's memory and must be given back. It used to be MADE while the player
 * component rendered (`useMemo`) and GIVEN BACK by the cleanup of a separate
 * effect. Under React's StrictMode — the development server — an effect of a
 * component that mounts is set up, cleaned up and set up again: the cleanup
 * gave the controller back, the second setup made none, and every physics
 * step then called a controller that was gone ("Cannot read properties of
 * undefined (reading 'computeColliderMovement')", about fifty times a second).
 * The step counter behind "ready" never advanced, so the entry stayed at
 * "Placing the body at the start point" for good. The production bundle runs
 * no such second pass, which is why only the development server showed it.
 *
 * ONE function makes the controller and returns the function that gives THAT
 * controller back (`mountCharacterController`): an effect that is set up,
 * cleaned up and set up again ends with one live controller in the slot.
 * Nothing of the engine is made while a component renders. No React and no
 * physics engine is imported here — the lifecycle is tested on its own.
 */
import type { LocomotionConfig } from './navigation'

/** the part of a physics world this module needs */
export interface ControllerWorld<C> {
  createCharacterController(offset: number): C
  removeCharacterController(controller: C): void
}

/** the part of a character controller that is configured here */
export interface ConfigurableController {
  setUp(up: { x: number; y: number; z: number }): void
  setSlideEnabled(enabled: boolean): void
  setMaxSlopeClimbAngle(angle: number): void
  setMinSlopeSlideAngle(angle: number): void
  setApplyImpulsesToDynamicBodies(enabled: boolean): void
  enableAutostep(maxHeight: number, minWidth: number, includeDynamicBodies: boolean): void
  enableSnapToGround(distance: number): void
}

/** the gap the controller keeps between the body and what it slides along, m */
export const CONTROLLER_SKIN_M = 0.05

// --------------------------------------------------------------------------- //
// the census: controllers made here and not yet given back
// --------------------------------------------------------------------------- //
let live = 0
const censusListeners = new Set<() => void>()

/** how many controllers exist right now — one while a body is in Walk, none
 * outside it; more than one is a controller that was never given back */
export function liveCharacterControllers(): number {
  return live
}

export function subscribeCharacterControllers(listener: () => void): () => void {
  censusListeners.add(listener)
  return () => {
    censusListeners.delete(listener)
  }
}

function counted(delta: number): void {
  live += delta
  for (const listener of censusListeners) listener()
}

/** tests only: forget what earlier tests made */
export function resetCharacterControllerCensus(): void {
  live = 0
}

// --------------------------------------------------------------------------- //
// the lifecycle
// --------------------------------------------------------------------------- //
function radians(degrees: number): number {
  return (degrees * Math.PI) / 180
}

/**
 * Make the controller of one body for `locomotion`, put it in `slot`, and
 * return what gives it back. Written to be the whole body of ONE effect:
 *
 *     useEffect(() => mountCharacterController(world, locomotion, ref), [world, locomotion])
 *
 * The returned function removes THIS controller from the world it was made in
 * and empties the slot only if the slot still holds it — a later mount's
 * controller is never cleared by an earlier mount's cleanup. Calling it twice
 * gives the controller back once.
 */
export function mountCharacterController<C extends ConfigurableController>(
  world: ControllerWorld<C>,
  locomotion: LocomotionConfig,
  slot: { current: C | null },
): () => void {
  const controller = world.createCharacterController(CONTROLLER_SKIN_M)
  try {
    controller.setUp({ x: 0, y: 1, z: 0 })
    controller.setSlideEnabled(true)
    controller.setMaxSlopeClimbAngle(radians(locomotion.maxSlopeClimbDeg))
    controller.setMinSlopeSlideAngle(radians(locomotion.minSlopeSlideDeg))
    controller.setApplyImpulsesToDynamicBodies(false)
    if (locomotion.autostepMaxHeightM > 0) {
      controller.enableAutostep(locomotion.autostepMaxHeightM, locomotion.autostepMinWidthM, false)
    }
    if (locomotion.snapToGroundM > 0) controller.enableSnapToGround(locomotion.snapToGroundM)
  } catch (error) {
    // a controller that could not be configured is not left behind
    world.removeCharacterController(controller)
    throw error
  }
  slot.current = controller
  counted(+1)
  let given = false
  return () => {
    if (given) return
    given = true
    if (slot.current === controller) slot.current = null
    world.removeCharacterController(controller)
    counted(-1)
  }
}

// --------------------------------------------------------------------------- //
// a step that throws is reported once and not called again
// --------------------------------------------------------------------------- //
export interface StepGuard {
  /** a step threw: nothing is run any more */
  readonly failed: boolean
  /** run `step` (named `where` in a failure report) unless one has failed;
   * true when it ran to its end */
  run(step: () => void, where?: string): boolean
}

/** the browser's own words for what was thrown */
export function failureText(error: unknown): string {
  if (error instanceof Error) return error.message || error.name
  return String(error)
}

/**
 * The physics step and the frame of one body run through one guard. The FIRST
 * exception is handed to `onFirstFailure` (with the step's name) and every
 * later call is skipped: a body whose step cannot be computed is stopped and
 * said to have failed — it is not retried fifty times a second.
 */
export function createStepGuard(
  onFirstFailure: (where: string, error: unknown) => void,
): StepGuard {
  let failed = false
  return {
    get failed() {
      return failed
    },
    run(step: () => void, where = 'step'): boolean {
      if (failed) return false
      try {
        step()
        return true
      } catch (error) {
        failed = true
        onFirstFailure(where, error)
        return false
      }
    },
  }
}

// --------------------------------------------------------------------------- //
// when a body may be called walkable
// --------------------------------------------------------------------------- //
/** physics steps THIS controller must have computed with the body before the
 * entry is ready: the spawn pose is applied in the first, so the second is
 * the first that moved the body from where it really is */
export const STEPS_BEFORE_WALKABLE = 2

export interface BodyFacts {
  /** the controller of this mount exists (it was not given back) */
  controller: boolean
  /** the rigid body and its collider are in the physics world */
  body: boolean
  collider: boolean
  /** the key listeners of this entry are attached */
  input: boolean
  /** a step or a frame of this body threw */
  failed: boolean
  /** physics steps in which the controller computed a movement of the body */
  steps: number
  /** the body's eye point, as the frame that is being drawn read it */
  eye: readonly [number, number, number] | null
  /** where that frame put the camera */
  camera: readonly [number, number, number] | null
  /** how far from the eye the camera of this view can be, m */
  cameraReachM: number
}

export type NotWalkable =
  | 'FAILED'
  | 'NO_CONTROLLER'
  | 'NO_BODY'
  | 'NO_COLLIDER'
  | 'NO_INPUT'
  | 'NOT_STEPPED'
  | 'NO_POSITION'
  | 'CAMERA_ELSEWHERE'

function finite(point: readonly [number, number, number]): boolean {
  return Number.isFinite(point[0]) && Number.isFinite(point[1]) && Number.isFinite(point[2])
}

/**
 * Why the body is not walkable yet — `null` when it is. Decided by what
 * EXISTS and what HAPPENED, never by time: a controller, a body, a collider
 * and attached input; real physics steps computed by that controller; a
 * finite position; and a camera that the frame put where this body is (a
 * camera still at its 3D place is not a view of the body). The origin is a
 * valid place.
 */
export function whyNotWalkable(facts: BodyFacts): NotWalkable | null {
  if (facts.failed) return 'FAILED'
  if (!facts.controller) return 'NO_CONTROLLER'
  if (!facts.body) return 'NO_BODY'
  if (!facts.collider) return 'NO_COLLIDER'
  if (!facts.input) return 'NO_INPUT'
  if (facts.steps < STEPS_BEFORE_WALKABLE) return 'NOT_STEPPED'
  if (facts.eye === null || facts.camera === null) return 'NO_POSITION'
  if (!finite(facts.eye) || !finite(facts.camera)) return 'NO_POSITION'
  const distance = Math.hypot(
    facts.camera[0] - facts.eye[0],
    facts.camera[1] - facts.eye[1],
    facts.camera[2] - facts.eye[2],
  )
  if (!(distance <= facts.cameraReachM)) return 'CAMERA_ELSEWHERE'
  return null
}

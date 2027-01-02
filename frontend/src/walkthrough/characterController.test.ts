/**
 * Acceptance follow-up (PR #73, A2): the controller of the Walk body is made
 * and given back by ONE function, so an effect that React's StrictMode sets
 * up, cleans up and sets up again ends with one live controller — and a step
 * that throws is reported once and not called again.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import {
  CONTROLLER_SKIN_M,
  STEPS_BEFORE_WALKABLE,
  createStepGuard,
  failureText,
  liveCharacterControllers,
  mountCharacterController,
  resetCharacterControllerCensus,
  subscribeCharacterControllers,
  whyNotWalkable,
  type BodyFacts,
} from './characterController'
import { DRONE_LOCOMOTION, PERSON_LOCOMOTION, VEHICLE_LOCOMOTION } from './navigation'

/** a controller as the physics engine hands it out: using one that was given
 * back throws what the browser threw ("… reading 'computeColliderMovement'") */
class FakeController {
  raw: { computeColliderMovement: () => void } | undefined = { computeColliderMovement: () => {} }
  calls: string[] = []
  setUp() {
    this.calls.push('setUp')
  }
  setSlideEnabled(on: boolean) {
    this.calls.push(`slide:${on}`)
  }
  setMaxSlopeClimbAngle(a: number) {
    this.calls.push(`climb:${a.toFixed(4)}`)
  }
  setMinSlopeSlideAngle(a: number) {
    this.calls.push(`slideAngle:${a.toFixed(4)}`)
  }
  setApplyImpulsesToDynamicBodies(on: boolean) {
    this.calls.push(`impulses:${on}`)
  }
  enableAutostep(h: number, w: number, dynamic: boolean) {
    this.calls.push(`autostep:${h}:${w}:${dynamic}`)
  }
  enableSnapToGround(d: number) {
    this.calls.push(`snap:${d}`)
  }
  computeColliderMovement() {
    // the engine's wrapper: `this.raw.computeColliderMovement(...)`
    this.raw!.computeColliderMovement()
  }
}

class FakeWorld {
  made: FakeController[] = []
  removed: FakeController[] = []
  offsets: number[] = []
  createCharacterController(offset: number): FakeController {
    this.offsets.push(offset)
    const c = new FakeController()
    this.made.push(c)
    return c
  }
  removeCharacterController(c: FakeController): void {
    if (c.raw === undefined) throw new Error('controller removed twice')
    c.raw = undefined
    this.removed.push(c)
  }
  get live(): number {
    return this.made.length - this.removed.length
  }
}

beforeEach(() => resetCharacterControllerCensus())

describe('the controller lifecycle', () => {
  it('mounts one configured controller and gives that one back', () => {
    const world = new FakeWorld()
    const slot: { current: FakeController | null } = { current: null }
    const release = mountCharacterController(world, PERSON_LOCOMOTION, slot)
    expect(world.offsets).toEqual([CONTROLLER_SKIN_M])
    expect(slot.current).toBe(world.made[0])
    expect(slot.current!.calls).toContain('setUp')
    expect(slot.current!.calls).toContain('slide:true')
    expect(slot.current!.calls).toContain('impulses:false')
    expect(liveCharacterControllers()).toBe(1)
    release()
    expect(slot.current).toBeNull()
    expect(world.removed).toEqual([world.made[0]])
    expect(liveCharacterControllers()).toBe(0)
    // a cleanup that runs twice gives the controller back once
    release()
    expect(world.removed).toHaveLength(1)
    expect(liveCharacterControllers()).toBe(0)
  })

  it('leaves ONE live controller after a setup, a cleanup and a second setup (StrictMode)', () => {
    const world = new FakeWorld()
    const slot: { current: FakeController | null } = { current: null }
    // what React does to the effect of a component that mounts in StrictMode
    const effect = () => mountCharacterController(world, PERSON_LOCOMOTION, slot)
    const firstCleanup = effect()
    firstCleanup()
    const secondCleanup = effect()
    expect(world.live).toBe(1)
    expect(liveCharacterControllers()).toBe(1)
    const controller = slot.current
    expect(controller).not.toBeNull()
    // the controller a physics step reads is one that still exists
    expect(() => controller!.computeColliderMovement()).not.toThrow()
    // … which the controller of the first setup is not: this is the call that
    // threw in every physics step when the controller was made while rendering
    expect(() => world.made[0]!.computeColliderMovement()).toThrow(/computeColliderMovement/)
    secondCleanup()
    expect(world.live).toBe(0)
    expect(slot.current).toBeNull()
    expect(liveCharacterControllers()).toBe(0)
  })

  it('an earlier cleanup that runs late does not empty the slot of a later mount', () => {
    const world = new FakeWorld()
    const slot: { current: FakeController | null } = { current: null }
    const first = mountCharacterController(world, PERSON_LOCOMOTION, slot)
    const second = mountCharacterController(world, VEHICLE_LOCOMOTION, slot)
    first()
    expect(slot.current).toBe(world.made[1])
    expect(liveCharacterControllers()).toBe(1)
    second()
    expect(slot.current).toBeNull()
  })

  it('configures each mode from its own locomotion settings', () => {
    const world = new FakeWorld()
    const slot: { current: FakeController | null } = { current: null }
    for (const locomotion of [PERSON_LOCOMOTION, VEHICLE_LOCOMOTION, DRONE_LOCOMOTION]) {
      const release = mountCharacterController(world, locomotion, slot)
      const calls = slot.current!.calls
      expect(calls.some((c) => c.startsWith('autostep:'))).toBe(locomotion.autostepMaxHeightM > 0)
      expect(calls.some((c) => c.startsWith('snap:'))).toBe(locomotion.snapToGroundM > 0)
      release()
    }
    expect(world.live).toBe(0)
  })

  it('a controller that cannot be configured is not left behind', () => {
    const world = new FakeWorld()
    const slot: { current: FakeController | null } = { current: null }
    const broken = world.createCharacterController.bind(world)
    world.createCharacterController = (offset: number) => {
      const c = broken(offset)
      c.setSlideEnabled = () => {
        throw new Error('engine refused')
      }
      return c
    }
    expect(() => mountCharacterController(world, PERSON_LOCOMOTION, slot)).toThrow('engine refused')
    expect(world.live).toBe(0)
    expect(slot.current).toBeNull()
    expect(liveCharacterControllers()).toBe(0)
  })

  it('tells its listeners when the number of live controllers changes', () => {
    const world = new FakeWorld()
    const slot: { current: FakeController | null } = { current: null }
    const seen: number[] = []
    const stop = subscribeCharacterControllers(() => seen.push(liveCharacterControllers()))
    const release = mountCharacterController(world, PERSON_LOCOMOTION, slot)
    release()
    stop()
    mountCharacterController(world, PERSON_LOCOMOTION, slot)()
    expect(seen).toEqual([1, 0])
  })
})

describe('a step that throws', () => {
  it('is reported once with its name, and nothing is run after it', () => {
    const reports: string[] = []
    const guard = createStepGuard((where, error) => reports.push(`${where}: ${failureText(error)}`))
    let ran = 0
    expect(guard.run(() => void (ran += 1), 'physics step')).toBe(true)
    expect(guard.failed).toBe(false)
    const gone = new FakeController()
    gone.raw = undefined
    expect(guard.run(() => gone.computeColliderMovement(), 'physics step')).toBe(false)
    expect(guard.failed).toBe(true)
    // fifty steps a second used to throw fifty errors a second
    for (let i = 0; i < 50; i += 1) {
      expect(guard.run(() => void (ran += 1), 'physics step')).toBe(false)
      expect(guard.run(() => gone.computeColliderMovement(), 'frame')).toBe(false)
    }
    expect(ran).toBe(1)
    expect(reports).toHaveLength(1)
    expect(reports[0]).toMatch(/^physics step: .*computeColliderMovement/)
  })

  it('reads what was thrown, whatever it was', () => {
    expect(failureText(new TypeError('no controller'))).toBe('no controller')
    expect(failureText(new Error(''))).toBe('Error')
    expect(failureText('plain words')).toBe('plain words')
    expect(failureText(undefined)).toBe('undefined')
  })
})

describe('when a body may be called walkable', () => {
  const WALKABLE: BodyFacts = {
    controller: true,
    body: true,
    collider: true,
    input: true,
    failed: false,
    steps: STEPS_BEFORE_WALKABLE,
    eye: [10, 301.6, -20],
    camera: [13, 303, -24],
    cameraReachM: 8,
  }

  it('is walkable when everything exists, the world stepped and the camera is at the body', () => {
    expect(whyNotWalkable(WALKABLE)).toBeNull()
    // the origin is a place like any other
    expect(whyNotWalkable({ ...WALKABLE, eye: [0, 0, 0], camera: [0, 0, 0] })).toBeNull()
  })

  it('names the first thing that is missing', () => {
    expect(whyNotWalkable({ ...WALKABLE, failed: true })).toBe('FAILED')
    expect(whyNotWalkable({ ...WALKABLE, controller: false })).toBe('NO_CONTROLLER')
    expect(whyNotWalkable({ ...WALKABLE, body: false })).toBe('NO_BODY')
    expect(whyNotWalkable({ ...WALKABLE, collider: false })).toBe('NO_COLLIDER')
    expect(whyNotWalkable({ ...WALKABLE, input: false })).toBe('NO_INPUT')
    expect(whyNotWalkable({ ...WALKABLE, steps: STEPS_BEFORE_WALKABLE - 1 })).toBe('NOT_STEPPED')
    expect(whyNotWalkable({ ...WALKABLE, eye: null })).toBe('NO_POSITION')
    expect(whyNotWalkable({ ...WALKABLE, camera: null })).toBe('NO_POSITION')
    expect(whyNotWalkable({ ...WALKABLE, eye: [Number.NaN, 0, 0] })).toBe('NO_POSITION')
    expect(whyNotWalkable({ ...WALKABLE, camera: [0, Number.POSITIVE_INFINITY, 0] })).toBe(
      'NO_POSITION',
    )
  })

  it('is not walkable by waiting: steps without a controller are no steps', () => {
    // the entry that never became ready on the development server: the body
    // and its collider were there, the controller was not, nothing was computed
    expect(whyNotWalkable({ ...WALKABLE, controller: false, steps: 0 })).toBe('NO_CONTROLLER')
    expect(whyNotWalkable({ ...WALKABLE, steps: 0 })).toBe('NOT_STEPPED')
  })

  it('a camera that is still where the 3D view left it is not a view of the body', () => {
    expect(whyNotWalkable({ ...WALKABLE, camera: [-900, 1000, 1100] })).toBe('CAMERA_ELSEWHERE')
    expect(whyNotWalkable({ ...WALKABLE, camera: [10, 301.6, -12], cameraReachM: 8 })).toBeNull()
    expect(whyNotWalkable({ ...WALKABLE, camera: [10, 301.6, -11.9], cameraReachM: 8 })).toBe(
      'CAMERA_ELSEWHERE',
    )
  })
})

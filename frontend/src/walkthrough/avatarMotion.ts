/**
 * How the avatar MODELS move (presentation only — rules 99 / 101): which gait
 * clip plays at which ground speed and how far a wheel turns. Pure: no three.js
 * objects, no store. Nothing here feeds back into the body — the kinematic
 * controller owns position and speed, the model only follows them.
 */

/** What the player body did in the last physics step, read by the models. */
export interface AvatarMotion {
  /** horizontal ground speed, m/s (magnitude) */
  speedMps: number
  /** signed speed along the body heading, m/s (+ forward, − reverse) */
  forwardMps: number
}

/** Ground speed at which the clips of `models/miner.glb` plant a foot without
 * sliding, m/s — measured on the authored clips (the planted sole's backward
 * speed), not a biomechanics figure. */
export const WALK_CLIP_MPS = 1.06
export const RUN_CLIP_MPS = 3.0
/** walk ⇄ run crossover band, m/s */
export const RUN_BLEND_FROM_MPS = 1.9
export const RUN_BLEND_TO_MPS = 2.8
/** below this speed the miner stands, m/s */
export const IDLE_MAX_MPS = 0.15
/** clip playback is never sped up beyond this (a sprint slides a little
 * rather than flicker) */
export const MAX_CLIP_RATE = 1.9

export interface GaitBlend {
  idle: number
  walk: number
  run: number
  /** playback rates of the walk / run clips */
  walkRate: number
  runRate: number
}

const clamp01 = (x: number) => Math.min(Math.max(x, 0), 1)

/** Clip weights (sum 1) and playback rates for a ground speed. */
export function gaitFor(speedMps: number): GaitBlend {
  const v = Math.abs(speedMps)
  const moving = clamp01(v / IDLE_MAX_MPS - 1)
  const run = moving * clamp01((v - RUN_BLEND_FROM_MPS) / (RUN_BLEND_TO_MPS - RUN_BLEND_FROM_MPS))
  return {
    idle: 1 - moving,
    walk: moving - run,
    run,
    walkRate: Math.min(v / WALK_CLIP_MPS, MAX_CLIP_RATE),
    runRate: Math.min(v / RUN_CLIP_MPS, MAX_CLIP_RATE),
  }
}

/** Frame-rate independent approach factor toward a target (time constant, s). */
export function approach(dtSeconds: number, timeConstantS: number): number {
  return 1 - Math.exp(-dtSeconds / timeConstantS)
}

/** Wheel rotation about the body's +X for a signed travel: rolling forward
 * (−Z) carries the top of the wheel forward, a NEGATIVE turn about +X. */
export function wheelTurn(forwardMps: number, dtSeconds: number, wheelRadiusM: number): number {
  return (-forwardMps * dtSeconds) / wheelRadiusM
}

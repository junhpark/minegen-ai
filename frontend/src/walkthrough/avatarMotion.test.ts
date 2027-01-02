import { describe, expect, it } from 'vitest'
import {
  MAX_CLIP_RATE,
  RUN_CLIP_MPS,
  WALK_CLIP_MPS,
  approach,
  gaitFor,
  wheelTurn,
} from './avatarMotion'
import { PERSON_CONFIG } from './navigation'

describe('avatar motion (presentation only)', () => {
  it('weights always sum to one and stay in [0, 1]', () => {
    for (let v = 0; v <= 10; v += 0.05) {
      const g = gaitFor(v)
      expect(g.idle + g.walk + g.run).toBeCloseTo(1, 12)
      for (const w of [g.idle, g.walk, g.run]) {
        expect(w).toBeGreaterThanOrEqual(0)
        expect(w).toBeLessThanOrEqual(1)
      }
    }
  })

  it('stands still, walks, then runs; the clip rate follows the ground speed', () => {
    expect(gaitFor(0).idle).toBe(1)
    expect(gaitFor(WALK_CLIP_MPS)).toMatchObject({ idle: 0, walk: 1, run: 0, walkRate: 1 })
    expect(gaitFor(RUN_CLIP_MPS)).toMatchObject({ idle: 0, walk: 0, run: 1, runRate: 1 })
    expect(gaitFor(-RUN_CLIP_MPS)).toEqual(gaitFor(RUN_CLIP_MPS))
  })

  it("the app's two person speeds both play the run clip, never above the rate cap", () => {
    const walk = gaitFor(PERSON_CONFIG.walkSpeedMps)
    expect(walk.run).toBe(1)
    expect(walk.runRate).toBeCloseTo(4 / 3, 12)
    expect(gaitFor(PERSON_CONFIG.runSpeedMps).runRate).toBe(MAX_CLIP_RATE)
  })

  it('wheels roll without slip: one circumference forward is one negative turn', () => {
    const r = 0.85
    expect(wheelTurn(2 * Math.PI * r, 1, r)).toBeCloseTo(-2 * Math.PI, 12)
    expect(wheelTurn(-1, 0.5, r)).toBeCloseTo(0.5 / r, 12)
  })

  it('the cross-fade is frame-rate independent', () => {
    let a = 0
    for (let i = 0; i < 10; i++) a += (1 - a) * approach(0.01, 0.12)
    expect(a).toBeCloseTo(approach(0.1, 0.12), 12)
  })
})

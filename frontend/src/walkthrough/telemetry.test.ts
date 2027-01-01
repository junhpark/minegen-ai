/**
 * Acceptance A2 — the telemetry has no position until the player wrote one.
 * The zero vector it starts with is not a place the body has been; the
 * origin, once written, is.
 */
import { describe, expect, it } from 'vitest'
import { createTelemetry } from './telemetry'

describe('walkthrough telemetry validity', () => {
  it('starts without a position', () => {
    const t = createTelemetry()
    expect(t.valid).toBe(false)
  })

  it('a written position is valid — the origin included', () => {
    const t = createTelemetry()
    t.write(0, 0, 0, 0, 0, 'PERSON')
    expect(t.valid).toBe(true)
    expect(t.mine()).toEqual([0, -0, 0])
  })

  it('maps Three coordinates back to mine coordinates', () => {
    const t = createTelemetry()
    t.write(120, 245.5, -310, 1.2, 1.4, 'VEHICLE')
    expect(t.mine()).toEqual([120, 310, 245.5])
    expect(t.mode).toBe('VEHICLE')
    expect(t.speed).toBe(1.4)
  })

  it('a new entry has no position of the one before it', () => {
    const t = createTelemetry()
    t.write(120, 245.5, -310, 1.2, 1.4, 'PERSON')
    t.reset()
    expect(t.valid).toBe(false)
    expect([t.x, t.y, t.z, t.speed, t.headingYaw]).toEqual([0, 0, 0, 0, 0])
  })
})

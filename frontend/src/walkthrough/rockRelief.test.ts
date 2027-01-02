import { describe, expect, it } from 'vitest'
import { APRON, RELIEF, type ReliefPatch, type ReliefSource, RockRelief } from './rockRelief'
import { ROUND_FLARE_M, WALL_RELIEF_M } from './rockSurface'

const FLOOR_U = 0.72

/** A straight drive along +y: two walls and a flat back, floor u >= 0.72. */
function drive(from: number, to: number, x0 = 0): ReliefSource {
  const ring = [
    { x: 2.5, z: 0, u: 0, n: [1, 0, 0] },
    { x: 2.5, z: 4, u: 0.22, n: [1, 0, 1] },
    { x: -2.5, z: 4, u: 0.5, n: [-1, 0, 1] },
    { x: -2.5, z: 0, u: FLOOR_U, n: [-1, 0, 0] },
    { x: -2.5, z: 0, u: FLOOR_U, n: [0, 0, -1] },
    { x: 2.5, z: 0, u: 1, n: [0, 0, -1] },
  ]
  const positions: number[] = []
  const normals: number[] = []
  const uvs: number[] = []
  const indices: number[] = []
  const K = ring.length
  for (let y = from, r = 0; y <= to; y += 1, r++) {
    for (const p of ring) {
      positions.push(x0 + p.x, y, p.z)
      const l = Math.hypot(...p.n)
      normals.push(...p.n.map((v) => v / l))
      uvs.push(p.u, y)
    }
    if (y === from) continue
    for (const k of [0, 1, 2, 4]) {
      const a = (r - 1) * K + k
      indices.push(a, a + 1, a + K, a + 1, a + K + 1, a + K)
    }
  }
  return {
    positions: new Float32Array(positions),
    normals: new Float32Array(normals),
    uvs: new Float32Array(uvs),
    indices: new Uint32Array(indices),
  }
}
const area = (p: ReliefPatch) => {
  let sum = 0
  for (let t = 0; t < p.indices.length; t += 3) {
    if (p.hold[p.indices[t]!] === APRON) continue
    const [a, b, c] = [0, 1, 2].map((k) => {
      const i = 3 * p.indices[t + k]!
      return [p.positions[i]!, p.positions[i + 1]!, p.positions[i + 2]!] as const
    })
    const u = a!.map((v, k) => b![k]! - v)
    const w = a!.map((v, k) => c![k]! - v)
    sum +=
      Math.hypot(
        u[1]! * w[2]! - u[2]! * w[1]!,
        u[2]! * w[0]! - u[0]! * w[2]!,
        u[0]! * w[1]! - u[1]! * w[0]!,
      ) / 2
  }
  return sum
}
const rows = (p: ReliefPatch) =>
  Array.from(p.hold, (hold, i) => ({
    x: p.positions[3 * i]!,
    y: p.positions[3 * i + 1]!,
    z: p.positions[3 * i + 2]!,
    hold,
    normal: [...p.normals.subarray(3 * i, 3 * i + 3)],
    shift: [...p.shift.subarray(3 * i, 3 * i + 3)],
  }))

describe('wall relief mesh', () => {
  const source = drive(0, 30)
  const relief = new RockRelief([source], FLOOR_U, 18)
  const patches = relief.cells.map((c) => relief.build(c))

  it('cuts exactly the walls and the back, not the emitted floor', () => {
    expect(patches.reduce((n, p) => n + area(p), 0)).toBeCloseTo(30 * (4 + 5 + 4), 2)
  })

  it('no edge is longer than the relief needs', () => {
    for (const p of patches) {
      for (let t = 0; t < p.indices.length; t += 3) {
        if (p.hold[p.indices[t]!] === APRON) continue
        for (let k = 0; k < 3; k++) {
          const a = 3 * p.indices[t + k]!
          const b = 3 * p.indices[t + ((k + 1) % 3)]!
          expect(
            Math.hypot(...[0, 1, 2].map((d) => p.positions[a + d]! - p.positions[b + d]!)),
          ).toBeLessThanOrEqual(RELIEF.edgeM + 1e-5)
        }
      }
    }
  })

  it('stays on the profile at the ends, free in between, less so near the floor', () => {
    for (const v of patches.flatMap(rows)) {
      if (v.hold === APRON) continue
      if (v.y < 1e-6 || v.y > 30 - 1e-6) expect(v.hold).toBe(0)
      if (v.z > 1 && v.y > 2 && v.y < 28) expect(v.hold).toBe(1)
      if (v.z < 1e-6) expect(v.hold).toBeLessThan(0.5)
      // only the foot moves by itself: a little into the floor
      expect(v.shift[0]).toBe(0)
      expect(v.shift[1]).toBe(0)
      expect(v.shift[2]).toBeCloseTo(v.z < 1e-6 ? -RELIEF.sunkM : 0, 6)
    }
  })

  it('the floor goes on under both walls, further than they can be broken out', () => {
    const apron = patches.flatMap(rows).filter((v) => v.hold === APRON)
    expect(Math.max(...apron.map((v) => v.x))).toBeCloseTo(2.5 + RELIEF.apronM, 5)
    expect(Math.min(...apron.map((v) => v.x))).toBeCloseTo(-2.5 - RELIEF.apronM, 5)
    expect(RELIEF.apronM).toBeGreaterThan(WALL_RELIEF_M + ROUND_FLARE_M)
    for (const v of apron) expect(Math.abs(v.z)).toBeLessThan(0.02)
  })

  it('neighbouring cells agree on every point they share', () => {
    const seen = new Map<string, string>()
    let shared = 0
    for (const p of patches) {
      const mine = new Map<string, string>()
      for (const v of rows(p)) {
        if (v.hold === APRON) continue
        mine.set(
          [v.x, v.y, v.z].map((n) => n.toFixed(4)).join(),
          [v.hold, ...v.normal].map((n) => n.toFixed(4)).join(),
        )
      }
      for (const [at, value] of mine) {
        const other = seen.get(at)
        if (other !== undefined) {
          shared += 1
          expect(value).toBe(other)
        }
        seen.set(at, value)
      }
    }
    expect(shared).toBeGreaterThan(20)
  })

  it('leaves the source buffers alone and honours hidden ranges', () => {
    expect(source.positions).toEqual(drive(0, 30).positions)
    expect(new RockRelief([{ ...source, ranges: [] }], FLOOR_U, 18).cells).toHaveLength(0)
  })

  it('a wall keeps its place behind a mounted device', () => {
    const r = new RockRelief([source], FLOOR_U, 18, [[2.5, 10, 2]])
    const near = r.cells
      .flatMap((c) => rows(r.build(c)))
      .filter((v) => Math.hypot(v.x - 2.5, v.y - 10, v.z - 2) < 0.1)
    expect(near.length).toBeGreaterThan(0)
    for (const v of near) expect(v.hold).toBeLessThan(0.05)
  })
})

it('where two drives meet, both walls are broken back into the rock between them', () => {
  // a wall along y at x = 0 (void at x < 0) ends where a wall along x at y = 0
  // (void at y < 0) starts, a lip apart: the rock is the quadrant x > 0, y > 0
  const wall = (corner: number[][], n: number[]): ReliefSource => ({
    positions: new Float32Array(corner.flat()),
    normals: new Float32Array(corner.flatMap(() => n)),
    uvs: new Float32Array(corner.flatMap((c) => [0.1 + c[2]! / 40, c[0]! + c[1]!])),
    indices: new Uint32Array([0, 1, 2, 0, 2, 3]),
  })
  const a = wall(
    [
      [0, 0, 0],
      [0, 3, 0],
      [0, 3, 3],
      [0, 0, 3],
    ],
    [1, 0, 0],
  )
  const b = wall(
    [
      [0.1, 0, 0],
      [3, 0, 0],
      [3, 0, 3],
      [0.1, 0, 3],
    ],
    [0, 1, 0],
  )
  const relief = new RockRelief([a, b], FLOOR_U, 18)
  const all = relief.cells.flatMap((c) => rows(relief.build(c)))
  const edge = all.filter((v) => v.z > 1 && v.z < 2 && v.y < 1e-6 && v.x < 0.1001)
  expect(edge.length).toBeGreaterThan(4)
  for (const v of edge) {
    expect(v.shift[0]).toBeCloseTo(v.shift[1]!, 5)
    expect(v.shift[0]! * Math.SQRT2).toBeGreaterThan(RELIEF.cornerM[0] - 1e-6)
    expect(v.shift[0]! * Math.SQRT2).toBeLessThan(RELIEF.cornerM[1] + 1e-6)
  }
  for (const v of all) expect(Math.min(v.shift[0]!, v.shift[1]!)).toBeGreaterThanOrEqual(0)
})

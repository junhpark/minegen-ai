import {
  BufferAttribute,
  BufferGeometry,
  DoubleSide,
  Group,
  Mesh,
  MeshBasicMaterial,
  Raycaster,
  Vector3,
} from 'three'
import { describe, expect, it } from 'vitest'
import { compactColliderUnits } from './colliderTransport'
import type { ColliderUnit } from './tunnelRuntimeGeometry'

/** a shared buffer of `count` vertices with recognisable coordinates */
function sharedBuffer(count: number): Float32Array {
  const out = new Float32Array(count * 3)
  for (let v = 0; v < count; v++) {
    out[v * 3] = v + 0.25
    out[v * 3 + 1] = -v * 1.5
    out[v * 3 + 2] = Math.fround(v / 7)
  }
  return out
}

/** the corner coordinates of every triangle, in order — what actually collides */
function corners(unit: ColliderUnit): number[] {
  const out: number[] = []
  for (const v of unit.indices) {
    out.push(unit.vertices[v * 3]!, unit.vertices[v * 3 + 1]!, unit.vertices[v * 3 + 2]!)
  }
  return out
}

describe('compactColliderUnits (hardening PR-10)', () => {
  const buffer = sharedBuffer(1000)
  const all = Uint32Array.from([
    // unit A: two triangles sharing an edge, far into the buffer
    900, 901, 902, 902, 901, 903,
    // unit B: reuses A's vertices 901 / 902 and repeats one of its own
    5, 902, 901, 5, 7, 5,
    // unit C: one triangle
    0, 999, 500,
  ])
  const units: ColliderUnit[] = [
    { id: 'A', vertices: buffer, indices: all.subarray(0, 6), segmentId: 'seg-a' },
    { id: 'B', vertices: buffer, indices: all.subarray(6, 12), segmentId: null },
    { id: 'C', vertices: buffer, indices: all.subarray(12, 15), segmentId: null },
  ]

  it('keeps every triangle: the same corners, in the same order, bit for bit', () => {
    const compact = compactColliderUnits(units)
    expect(compact.map((u) => u.id)).toEqual(['A', 'B', 'C'])
    expect(compact.map((u) => u.segmentId)).toEqual(['seg-a', null, null])
    compact.forEach((unit, n) => {
      expect(unit.indices.length).toBe(units[n]!.indices.length)
      expect(corners(unit)).toEqual(corners(units[n]!))
    })
  })

  it('sends only the vertices a unit references, in first-use order', () => {
    const [a, b, c] = compactColliderUnits(units)
    expect(Array.from(a!.indices)).toEqual([0, 1, 2, 2, 1, 3])
    expect(a!.vertices.length).toBe(4 * 3)
    // B shares vertices with A but is numbered on its own
    expect(Array.from(b!.indices)).toEqual([0, 1, 2, 0, 3, 0])
    expect(b!.vertices.length).toBe(4 * 3)
    expect(Array.from(b!.vertices.subarray(0, 3))).toEqual(Array.from(buffer.subarray(15, 18)))
    expect(Array.from(c!.indices)).toEqual([0, 1, 2])
    expect(c!.vertices.length).toBe(3 * 3)
    // nothing is a view of the shared buffer or of the source index array
    for (const unit of [a!, b!, c!]) {
      expect(unit.vertices.buffer).not.toBe(buffer.buffer)
      expect(unit.indices.buffer).not.toBe(all.buffer)
    }
  })

  it('leaves the units as they were (shared buffer, source index windows)', () => {
    const before = units.map((u) => ({ vertices: u.vertices, indices: Array.from(u.indices) }))
    compactColliderUnits(units)
    units.forEach((u, n) => {
      expect(u.vertices).toBe(buffer)
      expect(Array.from(u.indices)).toEqual(before[n]!.indices)
    })
    expect(Array.from(buffer)).toEqual(Array.from(sharedBuffer(1000)))
  })

  it('handles units over different buffers, an empty unit and a full one', () => {
    const other = sharedBuffer(4).map((x) => x + 100)
    const everything = Uint32Array.from([0, 1, 2, 1, 3, 2])
    const compact = compactColliderUnits([
      units[0]!,
      { id: 'other', vertices: other, indices: everything, segmentId: null },
      { id: 'empty', vertices: buffer, indices: new Uint32Array(0), segmentId: null },
      units[2]!,
    ])
    expect(corners(compact[1]!)).toEqual(
      corners({ id: 'other', vertices: other, indices: everything, segmentId: null }),
    )
    expect(compact[1]!.vertices.length).toBe(other.length)
    expect(compact[2]!.vertices.length).toBe(0)
    expect(compact[2]!.indices.length).toBe(0)
    expect(corners(compact[3]!)).toEqual(corners(units[2]!))
  })

  it('occludes exactly as the shared-buffer meshes did: the same nearest hit for every ray', () => {
    // a square tube along +x, 12 rings of 4 vertices, one unit per ring
    // interval — the shape of the ramp's segment units over one shared buffer
    const rings = 12
    const tube = new Float32Array(rings * 4 * 3)
    for (let r = 0; r < rings; r++) {
      const corners = [
        [-2, 0],
        [2, 0],
        [2, 4],
        [-2, 4],
      ] as const
      corners.forEach(([z, y], k) => {
        tube.set([r * 5, y + 0.1 * r, z], (r * 4 + k) * 3)
      })
    }
    const tubeUnits: ColliderUnit[] = []
    for (let r = 0; r + 1 < rings; r++) {
      const idx: number[] = []
      for (let k = 0; k < 4; k++) {
        const a = r * 4 + k
        const b = r * 4 + ((k + 1) % 4)
        idx.push(a, b, a + 4, b, b + 4, a + 4)
      }
      tubeUnits.push({
        id: `S${r}`,
        vertices: tube,
        indices: Uint32Array.from(idx),
        segmentId: null,
      })
    }
    // the occlusion meshes of WalkthroughInteraction, built from either form
    const meshes = (source: readonly ColliderUnit[]): Group => {
      const group = new Group()
      const material = new MeshBasicMaterial({ side: DoubleSide })
      for (const unit of source) {
        const g = new BufferGeometry()
        g.setAttribute('position', new BufferAttribute(unit.vertices, 3))
        g.setIndex(new BufferAttribute(unit.indices, 1))
        group.add(new Mesh(g, material))
      }
      return group
    }
    const shared = meshes(tubeUnits)
    const compact = meshes(compactColliderUnits(tubeUnits))
    const raycaster = new Raycaster()
    raycaster.far = 30
    let hits = 0
    let misses = 0
    let seed = 12345
    const random = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0
      return seed / 4294967296
    }
    for (let n = 0; n < 400; n++) {
      // eye points inside the tube, and some outside it looking away
      const origin = new Vector3(random() * 60 - 3, random() * 6 - 1, random() * 6 - 3)
      const dir = new Vector3(random() - 0.5, random() - 0.5, random() - 0.5).normalize()
      raycaster.set(origin, dir)
      const a = raycaster.intersectObject(shared, true)[0]?.distance ?? null
      const b = raycaster.intersectObject(compact, true)[0]?.distance ?? null
      expect(b).toBe(a)
      if (a === null) misses += 1
      else hits += 1
    }
    expect(hits).toBeGreaterThan(100)
    expect(misses).toBeGreaterThan(10)
    // what the compaction buys the ray: a unit's bounding sphere is its own
    // interval, not the whole tube
    const whole = (shared.children[0] as Mesh).geometry
    const own = (compact.children[0] as Mesh).geometry
    whole.computeBoundingSphere()
    own.computeBoundingSphere()
    expect(own.boundingSphere!.radius).toBeLessThan(whole.boundingSphere!.radius / 4)
  })

  it('refuses an index outside the vertex buffer instead of sending garbage', () => {
    const bad: ColliderUnit = {
      id: 'bad',
      vertices: buffer,
      indices: Uint32Array.from([0, 1, 1000]),
      segmentId: null,
    }
    expect(() => compactColliderUnits([bad])).toThrow(/bad: index 1000 outside 1000 vertices/)
  })
})

/**
 * Wall relief around the viewer (Walk only): the excavation walls within reach
 * are cut finer so the vertex shader of `rockSurface.ts` can break them out of
 * the design profile — OUTWARD only, so the void is never narrower than what
 * the colliders, which stay on the emitted meshes, allow.
 *
 * VISUAL ONLY and ephemeral: nothing here is an artifact, a measured overbreak
 * or an excavation volume, and the source buffers are only read. The relief
 * goes back to zero at every end of a tube and at mounted devices, so nothing
 * tears or floats; where two drives meet, both walls leave the corner together,
 * rounded back into the rock; and the floor is carried on under the walls.
 *
 * Coordinates are those of the source buffers (mine, Z-up).
 */

import { Mesh, type Object3D } from 'three'

/** the indexed triangles of one excavation primitive that are on show */
export interface ReliefSource {
  positions: ArrayLike<number>
  /** unit normals pointing away from the void */
  normals: ArrayLike<number>
  /** Phase 06 UV contract: u = perimeter fraction (floor last), v = chainage m */
  uvs: ArrayLike<number>
  indices: ArrayLike<number>
  /** [first index, index count] windows; the whole index when absent */
  ranges?: readonly (readonly [number, number])[]
}

export interface ReliefPatch {
  positions: Float32Array
  normals: Float32Array
  uvs: Float32Array
  /** 0 = stays on the design profile … 1 = free to break out; APRON = floor */
  hold: Float32Array
  /** extra way a wall is broken back where two drives meet, m */
  shift: Float32Array
  indices: Uint32Array
}

/** `hold` of the strip that carries the floor on under a wall */
export const APRON = -1

export const RELIEF = {
  /** edge of the cubes the walls are cut and dropped in */
  cellM: 12,
  /** longest edge of the finer mesh */
  edgeM: 0.36,
  /** the relief rises over this distance from the floor (from `footShare`), an
   * opening and a device */
  footM: 0.6,
  footShare: 0.35,
  openingM: 1.0,
  /** a corner between two drives is broken back by this much (least, most) */
  cornerM: [0.12, 0.38],
  /** how far the floor goes on under a wall, and how deep a wall stands in it */
  apronM: 1.1,
  sunkM: 0.04,
  deviceM: 1.0,
} as const

/** neighbours that decide whether an edge of a cell is open, m */
const MARGIN_M = 4
/** the emitted walls of two meeting drives overlap by a tolerance lip (rule
 * 187): their edges are never further apart than this, m */
const LIP_M = 0.45
/** positions closer than this are one point, m */
const WELD_M = 1 / 512

/** the wall triangles of the loaded excavation GLBs that are on show */
export function reliefSources(
  root: Object3D,
  shown: (extras: { segmentId?: unknown; pieceId?: unknown }) => boolean,
): ReliefSource[] {
  const out: ReliefSource[] = []
  root.traverse((o) => {
    if (!(o instanceof Mesh)) return
    const geometry = (o as Mesh).geometry
    const extras = geometry.userData as { role?: unknown; ranges?: unknown; segmentId?: unknown }
    if (extras.role !== 'SEGMENT' && extras.role !== 'DEVELOPMENT') return
    const { position, normal, uv } = geometry.attributes
    const index = geometry.getIndex()
    if (!position || !normal || !uv || !index) return
    const ranges: [number, number][] =
      extras.role === 'SEGMENT'
        ? shown(extras)
          ? [[0, index.count]]
          : []
        : (
            (extras.ranges ?? []) as { pieceId: string; indexOffset: number; indexCount: number }[]
          ).flatMap((r) => (shown(r) ? [[r.indexOffset, r.indexCount] as [number, number]] : []))
    if (ranges.length === 0) return
    out.push({
      positions: position.array,
      normals: normal.array,
      uvs: uv.array,
      indices: index.array,
      ranges,
    })
  })
  return out
}

const ramp = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t))

/** smooth 0..1 noise of a position, one value about every 0.7 m */
function lump(x: number, y: number, z: number): number {
  const p = [x / 0.7, y / 0.7, z / 0.7]
  const i = p.map(Math.floor)
  const f = p.map((v, k) => ramp(v - i[k]!))
  let out = 0
  for (let c = 0; c < 8; c++) {
    const o = [c & 1, (c >> 1) & 1, c >> 2]
    const h = Math.sin(
      (i[0]! + o[0]!) * 12.9898 + (i[1]! + o[1]!) * 78.233 + (i[2]! + o[2]!) * 37.719,
    )
    const w = o.reduce((n, v, k) => n * (v ? f[k]! : 1 - f[k]!), 1)
    out += w * (((h * 43758.5453) % 1) + 1) * 0.5
  }
  return out
}

interface Edge {
  /** triangles that share it */
  n: number
  a: number
  b: number
  /** lies on the floor line */
  foot: boolean
  source: ReliefSource
  /** of a triangle of the cell being cut */
  owned: boolean
  /** u of the floor line, v of both ends */
  footU: number
  va: number
  vb: number
}

/** parameter of the last `toSegment` (kept out of its result: it runs for
 * every vertex × open edge) */
let along = 0
/** squared distance from a point to segment a–b (corner indices into `w`) */
function toSegment(w: readonly number[], a: number, b: number, x: number, y: number, z: number) {
  const ax = x - w[3 * a]!
  const ay = y - w[3 * a + 1]!
  const az = z - w[3 * a + 2]!
  const dx = w[3 * b]! - w[3 * a]!
  const dy = w[3 * b + 1]! - w[3 * a + 1]!
  const dz = w[3 * b + 2]! - w[3 * a + 2]!
  const t = (ax * dx + ay * dy + az * dz) / (dx * dx + dy * dy + dz * dz || 1)
  along = t < 0 ? 0 : t > 1 ? 1 : t
  const ex = ax - along * dx
  const ey = ay - along * dy
  const ez = az - along * dz
  return ex * ex + ey * ey + ez * ez
}

/** the boxes around `edges` within `reach`: [min xyz, max xyz] each */
function boxesOf(w: readonly number[], edges: readonly Edge[], reach: number): Float64Array {
  const out = new Float64Array(6 * edges.length)
  edges.forEach(({ a, b }, e) => {
    for (let k = 0; k < 3; k++) {
      out[6 * e + k] = Math.min(w[3 * a + k]!, w[3 * b + k]!) - reach
      out[6 * e + 3 + k] = Math.max(w[3 * a + k]!, w[3 * b + k]!) + reach
    }
  })
  return out
}
const inBox = (box: Float64Array, e: number, x: number, y: number, z: number) =>
  z > box[6 * e + 2]! &&
  z < box[6 * e + 5]! &&
  x > box[6 * e]! &&
  x < box[6 * e + 3]! &&
  y > box[6 * e + 1]! &&
  y < box[6 * e + 4]!

interface Cell {
  key: string
  centre: [number, number, number]
  /** [source, first index of the triangle], flattened */
  triangles: number[]
}

export class RockRelief {
  readonly cells: readonly Cell[]
  private readonly byKey = new Map<string, Cell>()

  constructor(
    private readonly sources: readonly ReliefSource[],
    /** u at which the floor starts, and metres per u (`drivePerimeter`) */
    private readonly floorStartU: number,
    private readonly perimeterM: number,
    private readonly devices: readonly (readonly [number, number, number])[] = [],
  ) {
    const S = RELIEF.cellM
    sources.forEach((src, si) => {
      for (const [start, count] of src.ranges ?? [[0, src.indices.length] as const]) {
        for (let t = start; t < start + count; t += 3) {
          const a = src.indices[t]!
          const b = src.indices[t + 1]!
          const c = src.indices[t + 2]!
          // the floor is what faces down, away from the void (the same test as in
          // the shader: u alone is some cm off on the coarser secondary profiles)
          if ([a, b, c].some((i) => src.normals[3 * i + 2]! < -0.7)) continue
          const u = (src.uvs[2 * a]! + src.uvs[2 * b]! + src.uvs[2 * c]!) / 3
          if (u >= floorStartU) continue // the risers of a sill
          const at = [0, 1, 2].map((k) =>
            Math.floor(
              (src.positions[3 * a + k]! + src.positions[3 * b + k]! + src.positions[3 * c + k]!) /
                (3 * S),
            ),
          )
          const key = at.join()
          let cell = this.byKey.get(key)
          if (!cell) {
            cell = {
              key,
              centre: [(at[0]! + 0.5) * S, (at[1]! + 0.5) * S, (at[2]! + 0.5) * S],
              triangles: [],
            }
            this.byKey.set(key, cell)
          }
          cell.triangles.push(si, t)
        }
      }
    })
    this.cells = [...this.byKey.values()]
  }

  /** Cut one cell. Everything a shared edge or corner decides depends only on
   * that edge or corner, so neighbouring cells meet exactly. */
  build(cell: Cell): ReliefPatch {
    const S = RELIEF.cellM
    const ox = cell.centre[0] - S / 2 - 2 * MARGIN_M
    const oy = cell.centre[1] - S / 2 - 2 * MARGIN_M
    const oz = cell.centre[2] - S / 2 - 2 * MARGIN_M
    const point = (src: ReliefSource, i: number) => {
      const x = Math.round((src.positions[3 * i]! - ox) / WELD_M)
      const y = Math.round((src.positions[3 * i + 1]! - oy) / WELD_M)
      const z = Math.round((src.positions[3 * i + 2]! - oz) / WELD_M)
      return (x * 32768 + y) * 32768 + z
    }
    // points and edges of this cell's walls and of those just around it
    const points = new Map<number, number>()
    const sum: number[] = []
    const where: number[] = []
    const edges = new Map<number, Edge>()
    const own: { src: ReliefSource; i: number; p: number }[] = []
    const half = S / 2 + MARGIN_M
    for (let gx = -1; gx <= 1; gx++) {
      for (let gy = -1; gy <= 1; gy++) {
        for (let gz = -1; gz <= 1; gz++) {
          const near = this.byKey.get(
            [cell.centre[0] + gx * S, cell.centre[1] + gy * S, cell.centre[2] + gz * S]
              .map((c) => Math.floor(c / S))
              .join(),
          )
          if (!near) continue
          for (let k = 0; k < near.triangles.length; k += 2) {
            const src = this.sources[near.triangles[k]!]!
            const t = near.triangles[k + 1]!
            const corner = [src.indices[t]!, src.indices[t + 1]!, src.indices[t + 2]!]
            if (
              near !== cell &&
              [0, 1, 2].some(
                (axis) =>
                  Math.abs(
                    corner.reduce((n, i) => n + src.positions[3 * i + axis]!, 0) / 3 -
                      cell.centre[axis]!,
                  ) > half,
              )
            ) {
              continue
            }
            const ids = corner.map((i) => {
              const key = point(src, i)
              let id = points.get(key)
              if (id === undefined) {
                id = points.size
                points.set(key, id)
                sum.push(0, 0, 0)
                where.push(
                  src.positions[3 * i]!,
                  src.positions[3 * i + 1]!,
                  src.positions[3 * i + 2]!,
                )
              }
              for (let axis = 0; axis < 3; axis++) sum[3 * id + axis]! += src.normals[3 * i + axis]!
              return id
            })
            for (let e = 0; e < 3; e++) {
              const a = ids[e]!
              const b = ids[(e + 1) % 3]!
              if (a === b) continue
              const key = Math.min(a, b) * 2097152 + Math.max(a, b)
              const edge = edges.get(key)
              if (edge) {
                edge.n += 1
              } else {
                const atFoot = (i: number) =>
                  src.uvs[2 * i]! < 1e-3 || src.uvs[2 * i]! > this.floorStartU - 0.005
                edges.set(key, {
                  n: 1,
                  a,
                  b,
                  foot: atFoot(corner[e]!) && atFoot(corner[(e + 1) % 3]!),
                  source: src,
                  owned: near === cell,
                  footU: src.uvs[2 * corner[e]!]!,
                  va: src.uvs[2 * corner[e]! + 1]!,
                  vb: src.uvs[2 * corner[(e + 1) % 3]! + 1]!,
                })
              }
            }
            if (near === cell) corner.forEach((i, c) => own.push({ src, i, p: ids[c]! }))
          }
        }
      }
    }
    // the cell's own corners, with one normal per point
    const px: number[] = []
    const nx: number[] = []
    const ux: number[] = []
    let tris: number[] = []
    const made = new Map<string, number>()
    for (const { src, i, p } of own) {
      const key = `${p}:${src.uvs[2 * i]}:${src.uvs[2 * i + 1]}`
      let id = made.get(key)
      if (id === undefined) {
        id = made.size
        made.set(key, id)
        px.push(where[3 * p]!, where[3 * p + 1]!, where[3 * p + 2]!)
        const l = Math.hypot(sum[3 * p]!, sum[3 * p + 1]!, sum[3 * p + 2]!) || 1
        nx.push(sum[3 * p]! / l, sum[3 * p + 1]! / l, sum[3 * p + 2]! / l)
        ux.push(src.uvs[2 * i]!, src.uvs[2 * i + 1]!)
      }
      tris.push(id)
    }
    // halve every edge that is too long until none is
    const limit = RELIEF.edgeM ** 2
    for (let pass = 0; pass < 8; pass++) {
      const mid = new Map<number, number>()
      const split = (a: number, b: number): number => {
        const d =
          (px[3 * a]! - px[3 * b]!) ** 2 +
          (px[3 * a + 1]! - px[3 * b + 1]!) ** 2 +
          (px[3 * a + 2]! - px[3 * b + 2]!) ** 2
        if (d <= limit) return -1
        const key = Math.min(a, b) * 2097152 + Math.max(a, b)
        let id = mid.get(key)
        if (id === undefined) {
          id = px.length / 3
          mid.set(key, id)
          for (let k = 0; k < 3; k++) {
            px.push((px[3 * a + k]! + px[3 * b + k]!) / 2)
            nx.push((nx[3 * a + k]! + nx[3 * b + k]!) / 2)
          }
          ux.push((ux[2 * a]! + ux[2 * b]!) / 2, (ux[2 * a + 1]! + ux[2 * b + 1]!) / 2)
        }
        return id
      }
      const next: number[] = []
      for (let t = 0; t < tris.length; t += 3) {
        let [a, b, c] = [tris[t]!, tris[t + 1]!, tris[t + 2]!]
        let [ab, bc, ca] = [split(a, b), split(b, c), split(c, a)]
        const n = Number(ab >= 0) + Number(bc >= 0) + Number(ca >= 0)
        if (n === 0) next.push(a, b, c)
        else if (n === 3) next.push(a, ab, ca, ab, b, bc, ca, bc, c, ab, bc, ca)
        else {
          // turn the triangle so the odd edge out is ab
          while (n === 1 ? ab < 0 : ab >= 0) {
            ;[a, b, c] = [b, c, a]
            ;[ab, bc, ca] = [bc, ca, ab]
          }
          if (n === 1) next.push(a, ab, c, ab, b, c)
          else next.push(c, ca, bc, a, b, bc, a, bc, ca)
        }
      }
      tris = next
      if (mid.size === 0) break
    }
    for (let i = 0; i < sum.length; i += 3) {
      const l = Math.hypot(sum[i]!, sum[i + 1]!, sum[i + 2]!) || 1
      for (let k = 0; k < 3; k++) sum[i + k]! /= l
    }
    const open = [...edges.values()].filter((e) => e.n === 1)
    const walls = this.fit(px, nx, where, sum, open)
    // the floor goes on under the walls: overbreak has a floor too
    const hold = [...walls.hold]
    const normals = [...walls.normals]
    const shift = [...walls.shift]
    for (const e of open) {
      if (!e.foot || !e.owned) continue
      const first = hold.length
      const right = e.footU < this.floorStartU / 2
      for (const id of [e.a, e.b]) {
        const l = Math.hypot(sum[3 * id]!, sum[3 * id + 1]!) || 1
        for (const d of [-0.05, RELIEF.apronM]) {
          px.push(
            where[3 * id]! + (sum[3 * id]! / l) * d,
            where[3 * id + 1]! + (sum[3 * id + 1]! / l) * d,
            where[3 * id + 2]! - 0.01,
          )
          const u = d / this.perimeterM
          ux.push(right ? 1 + u : this.floorStartU - u, id === e.a ? e.va : e.vb)
          normals.push(0, 0, -1)
          shift.push(0, 0, 0)
          hold.push(APRON)
        }
      }
      // wound like the emitted floor: its front looks down, away from the void
      const side = (i: number, k: number) => px[3 * (first + i) + k]! - px[3 * first + k]!
      const down = side(1, 0) * side(2, 1) - side(1, 1) * side(2, 0) < 0
      if (down) tris.push(first, first + 1, first + 2, first + 1, first + 3, first + 2)
      else tris.push(first, first + 2, first + 1, first + 1, first + 2, first + 3)
    }
    return {
      positions: new Float32Array(px),
      normals: new Float32Array(normals),
      uvs: new Float32Array(ux),
      hold: new Float32Array(hold),
      shift: new Float32Array(shift),
      indices: new Uint32Array(tris),
    }
  }

  /** What the open edges and the devices leave of the relief, and the corners
   * between two drives. */
  private fit(
    px: readonly number[],
    nx: readonly number[],
    where: readonly number[],
    normalAt: readonly number[],
    open: readonly Edge[],
  ): Pick<ReliefPatch, 'hold' | 'shift' | 'normals'> {
    const count = px.length / 3
    const hold = new Float32Array(count).fill(1)
    const shift = new Float32Array(px.length)
    const normals = new Float32Array(nx)
    const feet = open.filter((e) => e.foot)
    const rims = open.filter((e) => !e.foot)
    const footBox = boxesOf(where, feet, RELIEF.footM)
    const rimBox = boxesOf(where, rims, RELIEF.openingM)
    // both walls of a corner lean the same way: into the rock between them
    const corners = new Map<number, readonly [number, number, number] | null>()
    const cornerAt = (id: number, source: ReliefSource) => {
      const known = corners.get(id)
      if (known !== undefined) return known
      const [x, y, z] = [where[3 * id]!, where[3 * id + 1]!, where[3 * id + 2]!]
      let best = LIP_M ** 2
      let c: [number, number, number] | null = null
      for (const rim of rims) {
        if (rim.source === source) continue
        const d2 = toSegment(where, rim.a, rim.b, x, y, z)
        if (d2 >= best) continue
        best = d2
        const t = along
        const v = [0, 1, 2].map(
          (k) =>
            normalAt[3 * id + k]! +
            normalAt[3 * rim.a + k]! * (1 - t) +
            normalAt[3 * rim.b + k]! * t,
        )
        const l = Math.hypot(...v)
        c = l > 0.2 ? [v[0]! / l, v[1]! / l, v[2]! / l] : null
      }
      corners.set(id, c)
      return c
    }
    for (let i = 0; i < count; i++) {
      const [x, y, z] = [px[3 * i]!, px[3 * i + 1]!, px[3 * i + 2]!]
      let foot = RELIEF.footM ** 2
      for (let e = 0; e < feet.length; e++) {
        if (!inBox(footBox, e, x, y, z)) continue
        foot = Math.min(foot, toSegment(where, feet[e]!.a, feet[e]!.b, x, y, z))
      }
      const low = RELIEF.footShare + (1 - RELIEF.footShare) * ramp(Math.sqrt(foot) / RELIEF.footM)
      if (foot < 1e-6) shift[3 * i + 2] = -RELIEF.sunkM
      let rim = RELIEF.openingM ** 2
      let at: { e: Edge; t: number } | null = null
      for (let e = 0; e < rims.length; e++) {
        if (!inBox(rimBox, e, x, y, z)) continue
        const d2 = toSegment(where, rims[e]!.a, rims[e]!.b, x, y, z)
        if (d2 < rim) {
          rim = d2
          at = { e: rims[e]!, t: along }
        }
      }
      const inner = ramp(Math.sqrt(rim) / RELIEF.openingM)
      let free = low * inner
      for (const [dx, dy, dz] of this.devices) {
        const d = Math.hypot(x - dx, y - dy, z - dz)
        if (d < RELIEF.deviceM) free = Math.min(free, ramp(d / RELIEF.deviceM))
      }
      hold[i] = free
      if (!at) continue
      const a = cornerAt(at.e.a, at.e.source)
      const b = cornerAt(at.e.b, at.e.source)
      if (!a || !b) continue
      const lead = (1 - inner) * low
      const [least, most] = RELIEF.cornerM
      const q = [0, 1, 2].map(
        (k) => where[3 * at.e.a + k]! * (1 - at.t) + where[3 * at.e.b + k]! * at.t,
      )
      const depth = lead * (least + (most - least) * lump(q[0]!, q[1]!, q[2]!))
      for (let k = 0; k < 3; k++) {
        const c = a[k]! * (1 - at.t) + b[k]! * at.t
        shift[3 * i + k]! += depth * c
        normals[3 * i + k] = nx[3 * i + k]! * (1 - 0.5 * lead) + c * 0.5 * lead
      }
    }
    return { hold, shift, normals }
  }
}

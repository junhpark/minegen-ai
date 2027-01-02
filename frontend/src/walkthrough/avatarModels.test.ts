/**
 * Contract of the avatar GLB files, measured on the files themselves: they stay
 * inside the collider they dress, in the body convention (+Y up, −Z forward,
 * origin on the floor), and carry the nodes and clips the app drives.
 */
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { Box3, Matrix4, Quaternion, Vector3 } from 'three'
import { CAB_GLASS_NODE, CAB_NODE, WHEEL_NODE } from './avatarAssets'
import { firstPersonEyeOffset } from './cameraView'
import { PERSON_CONFIG } from './navigation'
import { VEHICLE_PRESETS, type VehiclePresetId } from './vehicle'

interface GltfNode {
  name?: string
  mesh?: number
  skin?: number
  children?: number[]
  translation?: number[]
  rotation?: number[]
  scale?: number[]
  matrix?: number[]
}
interface GltfAccessor {
  bufferView: number
  byteOffset?: number
  componentType: number
  normalized?: boolean
  count: number
  min: number[]
  max: number[]
}
interface Gltf {
  scene: number
  scenes: { nodes: number[] }[]
  nodes: GltfNode[]
  meshes: { primitives: { attributes: Record<string, number>; indices: number }[] }[]
  accessors: GltfAccessor[]
  bufferViews: { byteOffset?: number; byteStride?: number }[]
  skins?: { joints: number[]; inverseBindMatrices: number }[]
  animations?: { name: string }[]
  extensionsRequired?: string[]
  images?: { uri?: string }[]
}

const FILES: Record<VehiclePresetId | 'MINER', string> = {
  MINER: 'miner',
  UG_ADT_45T: 'ug-adt-45t',
  UG_ADT_60T: 'ug-adt-60t',
  RDT_40T: 'rdt-40t',
}
/** decoders `GLTFLoader` carries itself — nothing is fetched from another host */
const SELF_CONTAINED = ['KHR_mesh_quantization']
/** 2 mm: the quantisation step of the largest body */
const TOLERANCE_M = 0.002

function load(name: string): { gltf: Gltf; bin: DataView; bytes: number } {
  const path = fileURLToPath(new URL(`./models/${name}.glb`, import.meta.url))
  const file = readFileSync(path)
  const view = new DataView(file.buffer, file.byteOffset, file.byteLength)
  expect(view.getUint32(0, true)).toBe(0x46546c67) // 'glTF'
  const jsonLength = view.getUint32(12, true)
  const json = new TextDecoder().decode(file.subarray(20, 20 + jsonLength))
  const binStart = 20 + jsonLength + 8
  return {
    gltf: JSON.parse(json) as Gltf,
    bin: new DataView(file.buffer, file.byteOffset + binStart, file.byteLength - binStart),
    bytes: file.byteLength,
  }
}

function localMatrix(n: GltfNode): Matrix4 {
  if (n.matrix) return new Matrix4().fromArray(n.matrix)
  return new Matrix4().compose(
    new Vector3().fromArray(n.translation ?? [0, 0, 0]),
    new Quaternion().fromArray(n.rotation ?? [0, 0, 0, 1]),
    new Vector3().fromArray(n.scale ?? [1, 1, 1]),
  )
}

/** world matrix of every node, by index */
function worldMatrices(gltf: Gltf): Matrix4[] {
  const out: Matrix4[] = []
  const visit = (i: number, parent: Matrix4) => {
    const n = gltf.nodes[i]!
    out[i] = parent.clone().multiply(localMatrix(n))
    for (const c of n.children ?? []) visit(c, out[i])
  }
  for (const r of gltf.scenes[gltf.scene]!.nodes) visit(r, new Matrix4())
  return out
}

/** the accessor's authored bounds, denormalised */
function accessorBox(a: GltfAccessor): Box3 {
  const s = a.normalized ? (a.componentType === 5122 ? 1 / 32767 : 1 / 127) : 1
  return new Box3(
    new Vector3().fromArray(a.min).multiplyScalar(s),
    new Vector3().fromArray(a.max).multiplyScalar(s),
  )
}

/** bounds of the drawn surface; a skinned mesh is placed by its first joint
 * (rest pose: joint world × inverse bind is the same for every joint) */
function bounds(gltf: Gltf, bin: DataView): Box3 {
  const world = worldMatrices(gltf)
  const box = new Box3()
  gltf.nodes.forEach((n, i) => {
    if (n.mesh === undefined) return
    let m = world[i]!
    if (n.skin !== undefined) {
      const skin = gltf.skins![n.skin]!
      const acc = gltf.accessors[skin.inverseBindMatrices]!
      const start = (gltf.bufferViews[acc.bufferView]!.byteOffset ?? 0) + (acc.byteOffset ?? 0)
      const ibm = new Matrix4().fromArray(
        Array.from({ length: 16 }, (_, k) => bin.getFloat32(start + 4 * k, true)),
      )
      m = world[skin.joints[0]!]!.clone().multiply(ibm)
    }
    for (const p of gltf.meshes[n.mesh]!.primitives) {
      box.union(accessorBox(gltf.accessors[p.attributes.POSITION!]!).applyMatrix4(m))
    }
  })
  return box
}

function triangles(gltf: Gltf): number {
  let t = 0
  for (const n of gltf.nodes) {
    if (n.mesh === undefined) continue
    for (const p of gltf.meshes[n.mesh]!.primitives) t += gltf.accessors[p.indices]!.count / 3
  }
  return t
}

/** every drawn vertex of the nodes `keep` accepts, in the file's world frame */
function vertices(gltf: Gltf, bin: DataView, keep: (name: string) => boolean): Vector3[] {
  const world = worldMatrices(gltf)
  const out: Vector3[] = []
  gltf.nodes.forEach((n, i) => {
    if (n.mesh === undefined || !keep(n.name ?? '')) return
    for (const p of gltf.meshes[n.mesh]!.primitives) {
      const a = gltf.accessors[p.attributes.POSITION!]!
      expect(a.componentType).toBe(5122) // SHORT, normalised (KHR_mesh_quantization)
      const view = gltf.bufferViews[a.bufferView]!
      const start = (view.byteOffset ?? 0) + (a.byteOffset ?? 0)
      const stride = view.byteStride ?? 6
      for (let k = 0; k < a.count; k++) {
        const at = (c: number) => bin.getInt16(start + k * stride + 2 * c, true) / 32767
        out.push(new Vector3(at(0), at(1), at(2)).applyMatrix4(world[i]!))
      }
    }
  })
  return out
}

describe('avatar model files', () => {
  it('are self-contained (no decoder, no external image) and light', () => {
    for (const name of Object.values(FILES)) {
      const { gltf, bytes } = load(name)
      expect(
        (gltf.extensionsRequired ?? []).filter((e) => !SELF_CONTAINED.includes(e)),
        name,
      ).toEqual([])
      expect((gltf.images ?? []).every((i) => i.uri === undefined)).toBe(true)
      expect(bytes, name).toBeLessThan(4_000_000)
      expect(triangles(gltf), name).toBeLessThan(40_000)
    }
  })

  it('the miner stands on the floor inside the person body height and carries the gait clips', () => {
    const { gltf, bin } = load(FILES.MINER)
    const b = bounds(gltf, bin)
    expect(b.min.y).toBeCloseTo(0, 2)
    expect(b.max.y).toBeLessThanOrEqual(PERSON_CONFIG.bodyHeightM)
    expect(b.max.y).toBeGreaterThan(PERSON_CONFIG.bodyHeightM - 0.02)
    expect(gltf.animations!.map((a) => a.name).sort()).toEqual(['Idle', 'Run', 'Walk'])
    // faces −Z: the cap lamp sits ahead of the head joint
    const world = worldMatrices(gltf)
    const at = (name: string) =>
      new Vector3().setFromMatrixPosition(world[gltf.nodes.findIndex((n) => n.name === name)]!)
    expect(at('CapLampSocket').z).toBeLessThan(at('Head').z - 0.05)
  })

  it('every truck fills its planning box without leaving it', () => {
    for (const p of VEHICLE_PRESETS) {
      const { gltf, bin } = load(FILES[p.id])
      const b = bounds(gltf, bin)
      expect(b.min.y, p.id).toBeGreaterThanOrEqual(-TOLERANCE_M)
      expect(b.max.y, p.id).toBeLessThanOrEqual(p.heightM + TOLERANCE_M)
      expect(b.max.y, p.id).toBeGreaterThan(p.heightM - 0.02)
      for (const [lo, hi, size] of [
        [b.min.x, b.max.x, p.widthM],
        [b.min.z, b.max.z, p.lengthM],
      ] as const) {
        expect(lo, p.id).toBeGreaterThanOrEqual(-size / 2 - TOLERANCE_M)
        expect(hi, p.id).toBeLessThanOrEqual(size / 2 + TOLERANCE_M)
        expect(hi - lo, p.id).toBeGreaterThan(size * 0.97)
      }
    }
  })

  it('wheels stand on the floor at the preset radius, the cab surrounds the driver eye', () => {
    for (const p of VEHICLE_PRESETS) {
      const { gltf } = load(FILES[p.id])
      const world = worldMatrices(gltf)
      const wheels = gltf.nodes
        .map((n, i) => [n.name ?? '', world[i]!] as const)
        .filter(([name]) => WHEEL_NODE.test(name))
      expect(wheels, p.id).toHaveLength(p.articulated ? 4 : 6)
      for (const [, m] of wheels) {
        expect(new Vector3().setFromMatrixPosition(m).y, p.id).toBeCloseTo(p.wheelRadiusM, 3)
      }
      expect(gltf.nodes.some((n) => n.name === CAB_GLASS_NODE)).toBe(true)
      const i = gltf.nodes.findIndex((n) => n.name === CAB_NODE)
      const cab = new Box3()
      for (const q of gltf.meshes[gltf.nodes[i]!.mesh!]!.primitives) {
        cab.union(accessorBox(gltf.accessors[q.attributes.POSITION!]!).applyMatrix4(world[i]!))
      }
      const eye = new Vector3().fromArray(firstPersonEyeOffset('VEHICLE', p))
      eye.y += p.heightM / 2 // body frame → floor frame
      expect(cab.containsPoint(eye), p.id).toBe(true)
    }
  })

  it('the cab view stays clear: nothing but the hidden cab is in the frame at level pitch, 10° down or 20° up', () => {
    const DEG = Math.PI / 180
    const tanV = Math.tan(22.5 * DEG) // the 45° / 1600 × 950 camera of `cameraView.test.ts`
    const tanH = (tanV * 1600) / 950
    for (const p of VEHICLE_PRESETS) {
      const { gltf, bin } = load(FILES[p.id])
      const shown = vertices(gltf, bin, (n) => n !== CAB_NODE && n !== CAB_GLASS_NODE)
      const eye = new Vector3().fromArray(firstPersonEyeOffset('VEHICLE', p))
      eye.y += p.heightM / 2
      for (const pitch of [0, -10 * DEG, 20 * DEG]) {
        const inFrame = shown.filter((v) => {
          const d = v.clone().sub(eye)
          const depth = -d.z * Math.cos(pitch) + d.y * Math.sin(pitch)
          const up = d.y * Math.cos(pitch) + d.z * Math.sin(pitch)
          return depth > 0 && Math.abs(d.x) < depth * tanH && Math.abs(up) < depth * tanV
        })
        expect(inFrame.length, `${p.id} at ${(pitch / DEG).toFixed(0)}°`).toBe(0)
      }
    }
  })
})

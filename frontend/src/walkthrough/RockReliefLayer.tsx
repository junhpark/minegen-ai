import { useEffect, useMemo } from 'react'
import { useFrame } from '@react-three/fiber'
import {
  BufferAttribute,
  BufferGeometry,
  Group,
  type IUniform,
  Mesh,
  Vector3,
  type Vector4,
} from 'three'
import { RELIEF, type ReliefSource, RockRelief } from './rockRelief'
import { createReliefMaterial, REACH_HEIGHT_WEIGHT } from './rockSurface'

/** the walls are uneven this far around the camera — beyond it the lamps reach
 * little — and cut cells are kept a little longer, so turning back is free */
const REACH_M = 48
const KEEP_M = 72
/** time spent cutting walls per frame, ms (at least one cell) */
const BUDGET_MS = 5
/** a triangle belongs to the cell of its centre and may stick out this far */
const OVERHANG_M = 1.8

/**
 * The uneven walls around the viewer (`rockRelief.ts`). Cells are cut as the
 * viewer comes near and dropped behind; the reach never passes the nearest cell
 * that is not cut yet, and where it ends the excavation mesh takes over on the
 * same line — no cell is ever missing. Presentation only: no collider, no
 * selection, nothing stored.
 */
export function RockReliefLayer({
  uniforms,
  sources,
  devices,
}: {
  uniforms: Record<string, IUniform>
  sources: readonly ReliefSource[]
  /** mounted devices (mine coordinates): the wall stays on the profile there */
  devices: readonly (readonly [number, number, number])[]
}) {
  const relief = useMemo(() => {
    const drive = uniforms.uRockDrive!.value as Vector4
    return new RockRelief(sources, drive.y, drive.x, devices)
  }, [sources, devices, uniforms])
  const group = useMemo(() => new Group(), [])
  const material = useMemo(() => createReliefMaterial(uniforms), [uniforms])
  const cut = useMemo(() => new Map<string, Mesh>(), [])
  useEffect(
    () => () => {
      uniforms.uReliefReach!.value = 0
      for (const mesh of cut.values()) {
        group.remove(mesh)
        mesh.geometry.dispose()
      }
      cut.clear()
      material.dispose()
    },
    [relief, material, cut, group, uniforms],
  )
  const local = useMemo(() => new Vector3(), [])
  useFrame(({ camera }) => {
    group.updateWorldMatrix(true, false)
    local.copy(camera.position)
    group.worldToLocal(local)
    const at = [local.x, local.y, local.z] as const
    // distance from the camera to the nearest point a cell's walls can reach
    // (the metric of the shader: height weighs more)
    const gap = (c: readonly number[]) => {
      const [x, y, z] = at.map((p, k) =>
        Math.max(0, Math.abs(p - c[k]!) - RELIEF.cellM / 2 - OVERHANG_M),
      )
      return Math.hypot(x!, y!, z! * REACH_HEIGHT_WEIGHT)
    }
    const wanted: { cell: (typeof relief.cells)[number]; d: number }[] = []
    for (const cell of relief.cells) {
      const d = gap(cell.centre)
      const mesh = cut.get(cell.key)
      if (mesh && d > KEEP_M) {
        group.remove(mesh)
        mesh.geometry.dispose()
        cut.delete(cell.key)
      } else if (!mesh && d < REACH_M) wanted.push({ cell, d })
    }
    wanted.sort((a, b) => a.d - b.d)
    const until = performance.now() + BUDGET_MS
    let next = 0
    while (next < wanted.length && (next === 0 || performance.now() < until)) {
      const { cell } = wanted[next++]!
      const patch = relief.build(cell)
      const geometry = new BufferGeometry()
      geometry.setAttribute('position', new BufferAttribute(patch.positions, 3))
      geometry.setAttribute('normal', new BufferAttribute(patch.normals, 3))
      geometry.setAttribute('uv', new BufferAttribute(patch.uvs, 2))
      geometry.setAttribute('reliefHold', new BufferAttribute(patch.hold, 1))
      geometry.setAttribute('reliefShift', new BufferAttribute(patch.shift, 3))
      geometry.setIndex(new BufferAttribute(patch.indices, 1))
      geometry.computeBoundingSphere()
      geometry.boundingSphere!.radius += 1 // the shader moves the walls out
      const mesh = new Mesh(geometry, material)
      mesh.raycast = () => undefined
      cut.set(cell.key, mesh)
      group.add(mesh)
    }
    ;(uniforms.uReliefCentre!.value as Vector3).copy(camera.position)
    uniforms.uReliefReach!.value = Math.min(REACH_M, wanted[next]?.d ?? REACH_M)
  })
  return (
    <group rotation={[-Math.PI / 2, 0, 0]}>
      <primitive object={group} />
    </group>
  )
}

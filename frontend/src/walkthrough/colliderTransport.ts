import type { ColliderUnit } from './tunnelRuntimeGeometry'

/**
 * Hardening PR-10 — what a collider unit hands to the physics engine and to
 * the interaction raycaster.
 *
 * The runtime geometry keeps ONE transformed vertex buffer per GLB and every
 * collider unit addresses it through its own index window (rules 100 / 104,
 * `buildColliderUnits` / `buildDevelopmentColliderUnits`). That is the right
 * model for the units, and the wrong payload for their consumers: a trimesh
 * collider is created from `(vertices, indices)`, and the physics binding
 * copies the WHOLE vertex array for every collider it creates. With the
 * default mine's development GLB (288,308 vertices) one collider per active
 * piece — a TIMELINE_SNAPSHOT walk late in the schedule mounts several
 * hundred — is several hundred copies of a 3.5 MB buffer, each of which
 * references a few hundred vertices of it. A three.js mesh built on the
 * shared buffer has the same problem in another form: its bounding sphere is
 * the whole tunnel, so a ray can never skip it.
 *
 * `compactColliderUnits` is the transport form: per unit, exactly the
 * vertices its triangles reference, in first-use order, and the indices
 * re-pointed at them. Triangle order, winding and every coordinate (the same
 * float32 bits) are unchanged, so the solid that collides and occludes is the
 * same solid; only vertices no triangle of the unit uses are left behind.
 * The units themselves — their ids, their shared buffer, their source index
 * windows — are not modified.
 */
export function compactColliderUnits(units: readonly ColliderUnit[]): ColliderUnit[] {
  // one scratch per source vertex buffer, stamped per unit, so consecutive
  // units over the same buffer need no refill
  const scratch = new Map<Float32Array, { slot: Uint32Array; stamp: Uint32Array }>()
  return units.map((unit, n) => {
    const source = unit.vertices
    const count = source.length / 3
    let s = scratch.get(source)
    if (!s) {
      s = { slot: new Uint32Array(count), stamp: new Uint32Array(count) }
      scratch.set(source, s)
    }
    const { slot, stamp } = s
    const mark = n + 1
    const length = unit.indices.length
    const indices = new Uint32Array(length)
    const vertices = new Float32Array(Math.min(count, length) * 3)
    let used = 0
    for (let i = 0; i < length; i++) {
      const v = unit.indices[i]!
      if (v >= count) {
        throw new RangeError(`collider ${unit.id}: index ${v} outside ${count} vertices`)
      }
      if (stamp[v] !== mark) {
        stamp[v] = mark
        slot[v] = used
        vertices[used * 3] = source[v * 3]!
        vertices[used * 3 + 1] = source[v * 3 + 1]!
        vertices[used * 3 + 2] = source[v * 3 + 2]!
        used += 1
      }
      indices[i] = slot[v]!
    }
    return { ...unit, vertices: vertices.slice(0, used * 3), indices }
  })
}

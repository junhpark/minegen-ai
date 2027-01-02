import { CuboidCollider, RigidBody } from '@react-three/rapier'
import type { ApertureBarrierPiece } from './apertureBarrier'

/**
 * Aperture barriers (Phase 20D.2, rule 187): fixed runtime cuboids along the
 * ramp wall line over every declared RAMP_ACCESS aperture behind which
 * nothing is collided — every aperture of a TIMELINE_SNAPSHOT whose branch is
 * not ACTIVE at that day, and (acceptance A2) every aperture of a
 * STATIC_FINAL walk that has no development mesh — plus the same subtle dark
 * face the frontier barrier uses: "the branch is not walkable here".
 * Access-control geometry only: never a bulkhead, never excavation geometry,
 * never persisted.
 */
export function ApertureBarrierSet({ pieces }: { pieces: readonly ApertureBarrierPiece[] }) {
  return (
    <>
      {pieces.map((p) => (
        <RigidBody
          key={p.colliderId}
          type="fixed"
          colliders={false}
          name={p.colliderId}
          position={p.positionThree}
          quaternion={p.quaternion}
        >
          <CuboidCollider args={p.halfExtents} />
          <mesh>
            <boxGeometry
              args={[p.halfExtents[0] * 2, p.halfExtents[1] * 2, p.halfExtents[2] * 2]}
            />
            <meshStandardMaterial color="#2a251f" roughness={1} metalness={0} />
          </mesh>
        </RigidBody>
      ))}
    </>
  )
}

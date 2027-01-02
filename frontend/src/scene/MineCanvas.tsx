import { Canvas } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { CameraPresets } from './CameraPresets'
import { MineScene } from './MineScene'
import { CoordinateReadout } from './CoordinateReadout'
import { mineToThree } from '@/geometry/coordinateTransform'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useViewerStore } from '@/stores/viewerStore'
import { temporalWalkthroughReadiness, walkthroughReadiness } from '@/walkthrough/readiness'
import { MineViewportShell } from './MineViewportShell'
import './sameOriginAssets'
import { resolveSelectedObject } from '@/walkthrough/selectionResolver'
import { temporalSessionIdentity } from '@/walkthrough/temporalPlan'
import { WalkthroughInspector } from '@/walkthrough/WalkthroughInspector'
import { WalkthroughHUD } from '@/walkthrough/WalkthroughHUD'
import { preloadWalkthroughRuntime, WalkthroughRuntime } from '@/walkthrough/lazyRuntime'
import { API_BASE_URL } from '@/api/client'
import { WALKTHROUGH_DPR } from '@/walkthrough/config'
import { MinimapOverlay } from '@/walkthrough/MinimapOverlay'
import { isWalkReady, useWalkReadiness } from '@/walkthrough/walkReadiness'
import { createTelemetry } from '@/walkthrough/telemetry'
import { buildMinimapModel } from '@/walkthrough/minimap'
import { resolveTeleportTargets } from '@/walkthrough/teleport'
import { temporalActiveSegmentIds } from '@/walkthrough/temporalPlan'
import { resolveDevelopmentPhysics } from '@/walkthrough/colliderPolicy'
import { temporalActiveDevelopment } from '@/walkthrough/temporalDevelopmentPlan'
import type { TeleportTarget } from '@/walkthrough/teleport'

/**
 * R3F canvas host. Camera positions are specified in mine coordinates and
 * converted once, here, at the rendering boundary.
 *
 * Camera-control ownership (§14): EXACTLY one controller is mounted —
 * OrbitControls in orbit camera mode, the walkthrough runtime in
 * walkthrough camera mode. They never coexist.
 */
export function MineCanvas() {
  const scenario = useScenarioStore((s) => s.scenario)
  const scene = useScenarioStore((s) => s.scene)
  const cameraMode = useViewerStore((s) => s.cameraMode)
  const mode = useViewerStore((s) => s.mode)
  const setMode = useViewerStore((s) => s.setMode)
  const baseZ = scenario?.terrain.baseElevation ?? 300
  const [target, setTarget] = useState<[number, number, number]>(mineToThree(0, 0, baseZ))
  const perfRef = useRef<HTMLDivElement | null>(null)
  const telemetry = useMemo(() => createTelemetry(), [])
  const teleportFn = useRef<((target: TeleportTarget) => void) | null>(null)
  const registerTeleport = useCallback((fn: ((target: TeleportTarget) => void) | null) => {
    teleportFn.current = fn
  }, [])
  const navigationMode = useViewerStore((s) => s.navigationMode)
  const setNavigationMode = useViewerStore((s) => s.setNavigationMode)
  const vehiclePreset = useViewerStore((s) => s.vehiclePreset)
  const setVehiclePreset = useViewerStore((s) => s.setVehiclePreset)
  const walkCameraView = useViewerStore((s) => s.walkCameraView)
  const setWalkCameraView = useViewerStore((s) => s.setWalkCameraView)
  const walkthroughContext = useViewerStore((s) => s.walkthroughContext)
  const walkthroughSnapshotDay = useViewerStore((s) => s.walkthroughSnapshotDay)
  const walkthroughReturnMode = useViewerStore((s) => s.walkthroughReturnMode)
  const walkthroughSnapshotIdentity = useViewerStore((s) => s.walkthroughSnapshotIdentity)
  const [focusedKind, setFocusedKind] = useState<'MESH_ROUTER' | 'GAS_SENSOR' | null>(null)
  const selectedObjectId = useViewerStore((s) => s.selectedObjectId)
  const select = useViewerStore((s) => s.select)

  // re-aim at the orebody when a world arrives
  useEffect(() => {
    if (scene) setTarget(mineToThree(...scene.orebody.center))
  }, [scene])

  // defensive gate (§13/§25): if walkthrough prerequisites disappear while
  // the mode is active, release cleanly back to the entry mode — no crash.
  // TIMELINE_SNAPSHOT additionally requires a valid temporal mapping.
  const temporal = walkthroughContext === 'TIMELINE_SNAPSHOT'
  const readiness =
    temporal && walkthroughSnapshotDay !== null
      ? temporalWalkthroughReadiness(scene, walkthroughSnapshotDay, scenario?.ramp ?? null)
      : walkthroughReadiness(scene)
  // rule 112: a temporal session never re-snapshots — if the captured
  // artifact identity no longer matches the live scene, exit to 4D
  const sessionStale =
    temporal &&
    walkthroughSnapshotIdentity !== null &&
    temporalSessionIdentity(scene) !== walkthroughSnapshotIdentity
  useEffect(() => {
    if (mode === 'WALKTHROUGH' && (readiness !== 'READY' || sessionStale)) {
      // acceptance A2: what Walk was entered on is gone — said, then left
      const walk = useWalkReadiness.getState()
      if (walk.state.phase !== 'IDLE') {
        walk.fail(
          walk.state.entry,
          'PREREQUISITE_LOST',
          sessionStale ? 'the schedule or the ramp was replaced' : readiness,
        )
      }
      // the store captured the return view at entry: 4D, or the 3D view of
      // the current stage's controls (hardening H1 §4.1)
      setMode(walkthroughReturnMode)
    }
  }, [mode, readiness, sessionStale, setMode, walkthroughReturnMode])
  useEffect(() => {
    if (cameraMode !== 'walkthrough') setFocusedKind(null)
  }, [cameraMode])
  // §28 stale-selection cleanup (frontend only): if artifact regeneration
  // or a scenario change removes the selected object, clear the canonical
  // selection so no card can show data from a vanished asset
  const resolvedSelection = resolveSelectedObject(scene, selectedObjectId)
  useEffect(() => {
    if (selectedObjectId && resolvedSelection === null) select(null)
  }, [selectedObjectId, resolvedSelection, select])
  const leaveWalkthrough = useCallback(
    () => setMode(walkthroughReturnMode),
    [setMode, walkthroughReturnMode],
  )

  const walkActiveIds =
    temporal && walkthroughSnapshotDay !== null && scene?.smoothedDecline
      ? temporalActiveSegmentIds(scene.timeline, scene.smoothedDecline, walkthroughSnapshotDay)
      : null
  // Phase 20D.2 (rule 187): STATIC_FINAL walks the emitted development GLB;
  // a TIMELINE_SNAPSHOT (PR-4 W1a) walks its ACTIVE pieces
  const developmentPhysics = resolveDevelopmentPhysics(
    temporal ? 'TIMELINE_SNAPSHOT' : 'STATIC_FINAL',
    scene?.developmentMesh ?? null,
  )
  // PR-4 W1a / W3: the ACTIVE development pieces and open accesses of the
  // snapshot day (GLB-free projection of the runtime's plan) for the minimap
  // and the level-entry teleports
  const temporalDevelopment = useMemo(
    () =>
      temporal && walkthroughSnapshotDay !== null && scene
        ? temporalActiveDevelopment(
            scene.timeline,
            scene.levels,
            scene.levelAccesses,
            walkthroughSnapshotDay,
          )
        : null,
    [temporal, walkthroughSnapshotDay, scene],
  )
  const walkActivePieceIds = useMemo(
    () => (temporal ? new Set(temporalDevelopment?.activePieceIds ?? []) : null),
    [temporal, temporalDevelopment],
  )
  // levels whose access excavation is collided: every OK access in a
  // STATIC_FINAL walk with the development mesh, the ACTIVE accesses of a
  // snapshot (rule 220 branch teleport)
  const mountedLevelIds = useMemo(() => {
    if (!developmentPhysics.mount) return new Set<string>()
    if (temporal) return new Set(temporalDevelopment?.openAccessLevelIds ?? [])
    return new Set(
      (scene?.levelAccesses?.status === 'SUCCESS' ? scene.levelAccesses.accesses : [])
        .filter((a) => a.status === 'OK')
        .map((a) => a.levelId),
    )
  }, [developmentPhysics.mount, temporal, temporalDevelopment, scene])
  // teleport targets over the currently walkable centerline + mounted levels
  const teleportTargets = useMemo(() => {
    if (!scene?.smoothedDecline) return []
    const model = buildMinimapModel(scene.smoothedDecline, walkActiveIds)
    return resolveTeleportTargets(scene, model.chainagePoints, mountedLevelIds)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scene, temporal, walkthroughSnapshotDay, mountedLevelIds])
  const walkable =
    cameraMode === 'walkthrough' &&
    readiness === 'READY' &&
    scene?.tunnelMesh?.meshUrl &&
    scene.smoothedDecline
  // hardening PR-10: the Walk runtime (the physics engine) is a separate
  // chunk; it is fetched as soon as the mine can be walked, so entering Walk
  // does not wait for it
  const walkAvailable = walkthroughReadiness(scene) === 'READY'
  useEffect(() => {
    if (walkAvailable) preloadWalkthroughRuntime()
  }, [walkAvailable])
  // R0 review B2: one Walk ENTRY — one mount of the runtime — has one
  // identity, held in committed state (a mounting subtree that suspends keeps
  // none of its own). The runtime's lazy boundary is keyed by it, so every
  // render of an entry shares ONE import attempt and the next entry makes a
  // new one — never the outcome of the previous entry
  const walkMounted = Boolean(walkable)
  const [walkEntry, setWalkEntry] = useState({ id: 0, mounted: false })
  if (walkEntry.mounted !== walkMounted) {
    setWalkEntry({ id: walkMounted ? walkEntry.id + 1 : walkEntry.id, mounted: walkMounted })
  }
  // acceptance A2: the state of THIS entry — preparing (which stage), ready,
  // or failed — in one place for the runtime, the input, the minimap and the HUD
  const walkState = useWalkReadiness((s) => s.state)
  const walkHeldKeys = useWalkReadiness((s) => s.heldKeys)
  const walkReady = isWalkReady(walkState, walkEntry.id)
  const walkPreparing =
    walkState.phase === 'PREPARING' && walkState.entry === walkEntry.id ? walkState.stage : null
  useEffect(() => {
    if (!walkEntry.mounted) return
    const entry = walkEntry.id
    // nothing written before this entry is a position of it
    telemetry.reset()
    useWalkReadiness
      .getState()
      .begin(entry, temporal ? 'TIMELINE_SNAPSHOT' : 'STATIC_FINAL', performance.now())
    return () => useWalkReadiness.getState().end(entry)
    // the context of an entry is fixed when it is made (rule 112)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [walkEntry.id, walkEntry.mounted, telemetry])

  return (
    <MineViewportShell
      overlayContent={
        cameraMode === 'walkthrough' &&
        walkthroughContext !== 'TIMELINE_SNAPSHOT' &&
        resolvedSelection &&
        resolvedSelection.kind !== 'ACCESS_CANDIDATE' ? (
          <WalkthroughInspector selection={resolvedSelection} onClear={() => select(null)} />
        ) : null
      }
      lockSurfaceContent={
        <>
          <Canvas
            camera={{
              position: mineToThree(-900, -1100, baseZ + 700),
              fov: 45,
              near: 1,
              far: 20000,
            }}
            dpr={cameraMode === 'walkthrough' ? WALKTHROUGH_DPR : [1, 2]}
            gl={{ antialias: true }}
          >
            <color attach="background" args={['#0f1316']} />
            <MineScene />
            {cameraMode === 'orbit' ? <CameraPresets onTarget={setTarget} /> : null}
            {walkable ? (
              <WalkthroughRuntime
                entry={walkEntry.id}
                meshUrl={`${API_BASE_URL}${scene.tunnelMesh!.meshUrl}`}
                developmentMeshUrl={
                  developmentPhysics.mount ? `${API_BASE_URL}${developmentPhysics.meshUrl}` : null
                }
                scene={scene}
                context={temporal ? 'TIMELINE_SNAPSHOT' : 'STATIC_FINAL'}
                snapshotDay={walkthroughSnapshotDay}
                ramp={scenario?.ramp ?? null}
                perfRef={perfRef}
                telemetry={telemetry}
                registerTeleport={registerTeleport}
                onFocusChange={setFocusedKind}
                onGeometryError={leaveWalkthrough}
              />
            ) : cameraMode === 'orbit' ? (
              <OrbitControls
                makeDefault
                target={target}
                enableDamping
                dampingFactor={0.08}
                onChange={(e) => {
                  const t = e?.target.target
                  if (t) setTarget([t.x, t.y, t.z])
                }}
              />
            ) : null}
          </Canvas>
          {cameraMode === 'walkthrough' ? (
            <>
              <WalkthroughHUD
                focusedKind={temporal ? null : focusedKind}
                snapshotDay={temporal ? walkthroughSnapshotDay : null}
                navigationMode={navigationMode}
                onNavigationMode={setNavigationMode}
                vehiclePreset={vehiclePreset}
                onVehiclePreset={setVehiclePreset}
                cameraView={walkCameraView}
                onCameraView={setWalkCameraView}
                teleportTargets={teleportTargets}
                onTeleport={(t) => teleportFn.current?.(t)}
                perfRef={perfRef}
                ready={walkReady}
                preparingStage={walkPreparing}
                heldKeys={walkHeldKeys}
                rampOnly={!developmentPhysics.mount}
              />
              {scene?.smoothedDecline ? (
                <MinimapOverlay
                  scene={scene}
                  activeSegmentIds={walkActiveIds}
                  activePieceIds={walkActivePieceIds}
                  telemetry={telemetry}
                  ready={walkReady}
                />
              ) : null}
            </>
          ) : (
            <CoordinateReadout threeTarget={target} />
          )}
        </>
      }
    />
  )
}

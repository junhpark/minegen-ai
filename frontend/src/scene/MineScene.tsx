import { Suspense, useCallback, useState } from 'react'
import { API_BASE_URL } from '@/api/client'
import { Grid } from '@react-three/drei'
import { MineLabel3D } from './labels/MineLabel3D'
import { mineToThree } from '@/geometry/coordinateTransform'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useSliceStore } from '@/stores/sliceStore'
import { useViewerStore } from '@/stores/viewerStore'
import { deriveVisibleLayers } from '@/walkthrough/readiness'
import { resolveDevelopmentPhysics } from '@/walkthrough/colliderPolicy'
import { temporalActiveSegmentIds } from '@/walkthrough/temporalPlan'
import { TemporalTunnelLayer } from '@/walkthrough/TemporalTunnelLayer'
import { TemporalDevelopmentLayer } from '@/walkthrough/TemporalDevelopmentLayer'
import { AccessTargetsLayer } from './AccessTargetsLayer'
import { FaultLayer } from './FaultLayer'
import { OrebodyLayer } from './OrebodyLayer'
import { RawDeclineLayer } from './RawDeclineLayer'
import { LayoutSelectedLayer } from '@/scene/LayoutSelectedLayer'
import { LevelAccessLayer } from '@/scene/LevelAccessLayer'
import { SmoothedDeclineLayer } from './SmoothedDeclineLayer'
import { TunnelMeshLayer } from './TunnelMeshLayer'
import { DevelopmentMeshLayer } from './DevelopmentMeshLayer'
import { MeshAsset, type MeshAssetRef } from './MeshAsset'
import { LevelDevelopmentLayer } from './LevelDevelopmentLayer'
import { NetworkLayer } from './NetworkLayer'
import { ShaftLayer } from './ShaftLayer'
import { ProductionLayer } from './ProductionLayer'
import { TimelineDevelopmentLayer } from './TimelineDevelopmentLayer'
import { TemporalExcavationLayer } from './TemporalExcavationLayer'
import { excavationMountPlan } from '@/timeline/excavationReveal'
import { TimelineProductionLayer } from './TimelineProductionLayer'
import { CommunicationRouterLayer } from './CommunicationRouterLayer'
import { CommunicationCoverageLayer } from './CommunicationCoverageLayer'
import { communicationLayersActive, sensorLayersActive } from '@/infrastructure/view'
import { SensorLayer } from './SensorLayer'
import { SensorCoverageLayer } from './SensorCoverageLayer'
import { staticExcavationVisibleIn4D } from '@/timeline/evaluate'
import { RockQualitySliceLayer } from './RockQualitySliceLayer'
import { TerrainLayer } from './TerrainLayer'
import { useResultsStore } from '@/stores/resultsStore'
import { VentilationResultLayer } from './VentilationResultLayer'
import { OperationsResultLayer } from './OperationsResultLayer'

/**
 * Mine scene. Layers are siblings toggled by the viewer store; each layer
 * converts mine → Three.js coordinates at its own boundary and nowhere else.
 * The reference grid sits at the terrain reference elevation and the
 * E / N / UP triad marks the world corner so coordinate errors are visible.
 */
export function MineScene() {
  const scenario = useScenarioStore((s) => s.scenario)
  const scene = useScenarioStore((s) => s.scene)
  const storedVisible = useViewerStore((s) => s.visibleLayers)
  const mode = useViewerStore((st) => st.mode)
  const walkthroughContext = useViewerStore((st) => st.walkthroughContext)
  // §15: walkthrough derives an immersive view; stored layers are untouched.
  // Phase 20D.2 (rule 187): the SAME predicate that mounts the development
  // physics (MineCanvas) decides whether its geometry is shown here, so
  // visual and collidable excavation always coincide
  const developmentPhysics = resolveDevelopmentPhysics(
    walkthroughContext === 'TIMELINE_SNAPSHOT' ? 'TIMELINE_SNAPSHOT' : 'STATIC_FINAL',
    scene?.developmentMesh ?? null,
  )
  const visible = deriveVisibleLayers(
    mode,
    storedVisible,
    walkthroughContext,
    mode === 'WALKTHROUGH' && developmentPhysics.mount,
  )
  const walkthroughActive = mode === 'WALKTHROUGH'
  // Phase 23C: result overlays are frontend-only frames of the ACTIVE results
  const ventilationOverlay = useResultsStore((st) => st.ventilationOverlay)
  const operationsOverlay = useResultsStore((st) => st.operationsOverlay)
  const walkthroughSnapshotDay = useViewerStore((st) => st.walkthroughSnapshotDay)
  // §13: TIMELINE_SNAPSHOT never renders the full static tunnel GLB
  const temporalWalk = walkthroughActive && walkthroughContext === 'TIMELINE_SNAPSHOT'
  const temporalIds =
    temporalWalk && walkthroughSnapshotDay !== null
      ? temporalActiveSegmentIds(scene?.timeline, scene?.smoothedDecline, walkthroughSnapshotDay)
      : null
  const timelineActive = mode === '4D' && scene?.timeline?.status === 'SUCCESS'
  // Phase 20B.2-F: edge ids the progressive excavation layer covers (their
  // centerlines are not duplicated); empty when the layer is not mounted
  const [excavationCovered, setExcavationCovered] = useState<ReadonlySet<string>>(() => new Set())
  const onExcavationCoverage = useCallback(
    (ids: string[]) =>
      setExcavationCovered((prev) =>
        prev.size === ids.length && ids.every((id) => prev.has(id)) ? prev : new Set(ids),
      ),
    [],
  )
  // 20B.3-1.2: ramp reveal ↔ `tunnelMesh`, development reveal ↔
  // `developmentMesh`, independently (either alone still reveals as mesh)
  const excavationPlan = excavationMountPlan({
    timelineActive,
    hasSmoothed: !!scene?.smoothedDecline,
    rampMeshAvailable: scene?.tunnelMesh?.status === 'SUCCESS' && !!scene.tunnelMesh.meshUrl,
    developmentMeshAvailable:
      scene?.developmentMesh?.status === 'SUCCESS' && !!scene.developmentMesh.meshUrl,
    tunnelMeshVisible: visible.has('tunnelMesh'),
    developmentMeshVisible: visible.has('developmentMesh'),
    // PR-2 H2-SH: the shaft excavation reveal has its own toggle
    shaftMeshAvailable: scene?.shaftMesh?.status === 'SUCCESS' && !!scene.shaftMesh.meshUrl,
    shaftMeshVisible: visible.has('shaftMesh'),
  })
  // PR-2 H2-SH: the shaft is shown as its excavation mesh when the sweep is
  // available and toggled on, else as the shafts.json centerlines (never both)
  const shaftMeshShown =
    scene?.shaftMesh?.status === 'SUCCESS' && !!scene.shaftMesh.meshUrl && visible.has('shaftMesh')
  const excavation4D = excavationPlan.mounted
  // acceptance A1: the files the 4D reveal draws, for the load-state report
  const excavationAssets: MeshAssetRef[] = []
  if (excavationPlan.ramp && scene?.tunnelMesh?.meshUrl) {
    excavationAssets.push({
      slot: 'tunnelMesh',
      url: `${API_BASE_URL}${scene.tunnelMesh.meshUrl}`,
      expectedBytes: null,
    })
  }
  if (excavationPlan.development && scene?.developmentMesh?.meshUrl) {
    excavationAssets.push({
      slot: 'developmentMesh',
      url: `${API_BASE_URL}${scene.developmentMesh.meshUrl}`,
      expectedBytes: scene.developmentMesh.glbBytes ?? null,
    })
  }
  if (excavationPlan.shaft && scene?.shaftMesh?.meshUrl) {
    excavationAssets.push({
      slot: 'shaftMesh',
      url: `${API_BASE_URL}${scene.shaftMesh.meshUrl}`,
      expectedBytes: null,
    })
  }
  // rules 88/91: INFRASTRUCTURE mode only; routers are never shown as
  // time-valid installed assets in 4D (installation timing is not modeled)
  const communicationActive = communicationLayersActive(mode, scene?.communication ?? null)
  // rules 97/98: INFRASTRUCTURE mode only; sensors are never shown as
  // time-valid installed assets in 4D (installation timing is not modeled)
  const sensorsActive = sensorLayersActive(mode, scene?.sensors ?? null)
  const showStatic = staticExcavationVisibleIn4D(timelineActive)
  const slice = useSliceStore((s) => s.slice)

  const sizeX = scenario?.world.sizeX ?? 1200
  const sizeY = scenario?.world.sizeY ?? 1200
  const baseZ = scenario?.terrain.baseElevation ?? 300
  const activeSlice = slice ?? scene?.rockQuality.defaultSlice ?? null

  return (
    <>
      {/* Phase 20B.2-D: ORBIT / 4D readability is a LIGHTING change only —
          the shared TUNNEL_MATERIAL / applyRockTexture path and the Phase 15
          walkthrough rig (0.32 ambient + hemisphere) are untouched. The
          orbit rig gains a sky/ground hemisphere and a stronger low fill so
          the excavation meshes (lit mostly from below the terrain) read
          against the dark background. */}
      {/* 20B.3: walkthrough ambient 0.32 → 0.24 and hemisphere 0.4 → 0.3
          compensate the lightened shared material (headlamp rig too) */}
      <ambientLight intensity={walkthroughActive ? 0.24 : 0.55} />
      {walkthroughActive ? (
        <hemisphereLight args={['#8f99a3', '#3a332b', 0.3]} />
      ) : (
        <>
          <hemisphereLight args={['#aab4bf', '#4a423a', 0.45]} />
          <directionalLight position={mineToThree(-400, -600, baseZ + 900)} intensity={1.3} />
          <directionalLight position={mineToThree(500, 300, baseZ - 800)} intensity={0.55} />
          <directionalLight position={mineToThree(-700, 500, baseZ - 400)} intensity={0.35} />
        </>
      )}

      {!walkthroughActive && (!scene || !visible.has('terrain')) ? (
        <group position={mineToThree(0, 0, baseZ)}>
          <Grid
            args={[sizeX, sizeY]}
            cellSize={50}
            sectionSize={250}
            cellColor="#2c353e"
            sectionColor="#3c4751"
            fadeDistance={4000}
            fadeStrength={1}
            infiniteGrid={false}
          />
        </group>
      ) : null}

      {scene && visible.has('terrain') ? <TerrainLayer terrain={scene.terrain} /> : null}
      {scene && visible.has('orebody') ? <OrebodyLayer orebody={scene.orebody} /> : null}
      {scene && visible.has('faults') ? <FaultLayer faults={scene.faults} /> : null}
      {scene && activeSlice && visible.has('rockQuality') ? (
        <RockQualitySliceLayer slice={activeSlice} />
      ) : null}
      {scene?.accessTargets && visible.has('accessTargets') ? (
        <AccessTargetsLayer targets={scene.accessTargets} />
      ) : null}
      {scene?.tunnelMesh?.status === 'SUCCESS' &&
      scene.tunnelMesh.meshUrl &&
      visible.has('tunnelMesh') ? (
        temporalWalk ? (
          temporalIds !== null ? (
            <Suspense fallback={null}>
              <TemporalTunnelLayer
                url={`${API_BASE_URL}${scene.tunnelMesh.meshUrl}`}
                activeSegmentIds={temporalIds}
                allSegmentsActive={
                  temporalIds.length === (scene.smoothedDecline?.segments.length ?? -1)
                }
              />
            </Suspense>
          ) : null
        ) : showStatic ? (
          <MeshAsset
            assets={[
              {
                slot: 'tunnelMesh',
                url: `${API_BASE_URL}${scene.tunnelMesh.meshUrl}`,
                expectedBytes: null,
              },
            ]}
          >
            <TunnelMeshLayer url={`${API_BASE_URL}${scene.tunnelMesh.meshUrl}`} />
          </MeshAsset>
        ) : null
      ) : null}
      {scene?.developmentMesh?.status === 'SUCCESS' &&
      scene.developmentMesh.meshUrl &&
      visible.has('developmentMesh') ? (
        temporalWalk ? (
          temporalIds !== null && walkthroughSnapshotDay !== null ? (
            // PR-4 W1a: the ACTIVE development pieces of the snapshot day — the
            // same plan the runtime mounts its colliders from (rule 187)
            <Suspense fallback={null}>
              <TemporalDevelopmentLayer
                url={`${API_BASE_URL}${scene.developmentMesh.meshUrl}`}
                timeline={scene.timeline}
                levels={scene.levels}
                levelAccesses={scene.levelAccesses}
                network={scene.network}
                smoothed={scene.smoothedDecline}
                snapshotDay={walkthroughSnapshotDay}
                activeRampSegmentIds={temporalIds}
              />
            </Suspense>
          ) : null
        ) : showStatic ? (
          <MeshAsset
            assets={[
              {
                slot: 'developmentMesh',
                url: `${API_BASE_URL}${scene.developmentMesh.meshUrl}`,
                expectedBytes: scene.developmentMesh.glbBytes ?? null,
              },
            ]}
          >
            <DevelopmentMeshLayer url={`${API_BASE_URL}${scene.developmentMesh.meshUrl}`} />
          </MeshAsset>
        ) : null
      ) : null}
      {showStatic && scene?.levels && (visible.has('levels') || visible.has('crosscuts')) ? (
        <LevelDevelopmentLayer
          levels={scene.levels}
          showDrifts={visible.has('levels')}
          showCrosscuts={visible.has('crosscuts')}
        />
      ) : null}
      {showStatic && shaftMeshShown && scene?.shaftMesh?.meshUrl ? (
        <Suspense fallback={null}>
          <DevelopmentMeshLayer url={`${API_BASE_URL}${scene.shaftMesh.meshUrl}`} />
        </Suspense>
      ) : null}
      {showStatic && scene?.shafts && visible.has('shafts') && !shaftMeshShown ? (
        <ShaftLayer shafts={scene.shafts} />
      ) : null}
      {scene?.network && visible.has('network') ? <NetworkLayer network={scene.network} /> : null}
      {scene && ventilationOverlay && visible.has('ventilationResult') ? (
        <VentilationResultLayer overlay={ventilationOverlay} />
      ) : null}
      {scene &&
      operationsOverlay &&
      (visible.has('operationsHeatmap') || visible.has('operationsVehicles')) ? (
        <OperationsResultLayer
          overlay={operationsOverlay}
          showHeatmap={visible.has('operationsHeatmap')}
          showVehicles={visible.has('operationsVehicles')}
        />
      ) : null}
      {communicationActive && scene?.communication && visible.has('routers') ? (
        <CommunicationRouterLayer communication={scene.communication} />
      ) : null}
      {communicationActive && scene?.communication && visible.has('coverage') ? (
        <CommunicationCoverageLayer communication={scene.communication} />
      ) : null}
      {sensorsActive && scene?.sensors && visible.has('sensors') ? (
        <SensorLayer sensors={scene.sensors} />
      ) : null}
      {sensorsActive && scene?.sensors && visible.has('sensorCoverage') ? (
        <SensorCoverageLayer sensors={scene.sensors} />
      ) : null}
      {excavation4D && scene?.timeline && scene.smoothedDecline ? (
        <MeshAsset assets={excavationAssets}>
          <TemporalExcavationLayer
            rampUrl={excavationPlan.ramp ? (scene.tunnelMesh?.meshUrl ?? null) : null}
            developmentUrl={
              excavationPlan.development ? (scene.developmentMesh?.meshUrl ?? null) : null
            }
            shaftUrl={excavationPlan.shaft ? (scene.shaftMesh?.meshUrl ?? null) : null}
            timeline={scene.timeline}
            smoothed={scene.smoothedDecline}
            levels={scene.levels ?? null}
            levelAccesses={scene.levelAccesses ?? null}
            shafts={scene.shafts ?? null}
            onCoverage={onExcavationCoverage}
          />
        </MeshAsset>
      ) : null}
      {timelineActive && scene?.timeline && scene.smoothedDecline && scene.levels ? (
        <TimelineDevelopmentLayer
          timeline={scene.timeline}
          smoothed={scene.smoothedDecline}
          levels={scene.levels}
          levelAccesses={scene.levelAccesses}
          shafts={scene.shafts ?? null}
          skipEdgeIds={excavation4D ? excavationCovered : null}
        />
      ) : null}
      {timelineActive && scene?.timeline && scene.stopes ? (
        <TimelineProductionLayer timeline={scene.timeline} production={scene.stopes} />
      ) : null}
      {showStatic && scene?.stopes && visible.has('stopes') ? (
        <ProductionLayer production={scene.stopes} />
      ) : null}
      {showStatic && scene?.smoothedDecline && visible.has('smoothedDecline') ? (
        <SmoothedDeclineLayer smoothed={scene.smoothedDecline} />
      ) : null}
      {showStatic &&
      scene?.layoutV2Selected &&
      scene.rampSource.activeSource !== 'LAYOUT_V2' &&
      visible.has('layoutV2') ? (
        <LayoutSelectedLayer selected={scene.layoutV2Selected} />
      ) : null}
      {showStatic && scene?.levelAccesses && visible.has('levelAccesses') ? (
        <LevelAccessLayer accesses={scene.levelAccesses} />
      ) : null}
      {scene?.decline && visible.has('rawSearchPath') ? (
        <RawDeclineLayer decline={scene.decline} />
      ) : null}

      {walkthroughActive ? null : (
        <AxisTriad origin={[-sizeX / 2, -sizeY / 2, baseZ]} length={150} />
      )}
    </>
  )
}

interface AxisTriadProps {
  origin: [number, number, number]
  length: number
}

/** E / N / Up triad, drawn in mine coordinates and converted at the boundary. */
function AxisTriad({ origin, length }: AxisTriadProps) {
  const [ox, oy, oz] = origin
  const axes: { label: string; end: [number, number, number]; color: string }[] = [
    { label: 'E', end: [ox + length, oy, oz], color: '#d9655a' },
    { label: 'N', end: [ox, oy + length, oz], color: '#4fb3a5' },
    { label: 'UP', end: [ox, oy, oz + length], color: '#f0b84a' },
  ]
  const o = mineToThree(ox, oy, oz)
  return (
    <group>
      {axes.map((a) => {
        const e = mineToThree(...a.end)
        return (
          <group key={a.label}>
            <line>
              <bufferGeometry>
                <bufferAttribute
                  attach="attributes-position"
                  args={[new Float32Array([...o, ...e]), 3]}
                />
              </bufferGeometry>
              <lineBasicMaterial color={a.color} />
            </line>
            <MineLabel3D
              position={e}
              fontSize={18}
              color={a.color}
              anchorX="center"
              anchorY="middle"
            >
              {a.label}
            </MineLabel3D>
          </group>
        )
      })}
    </group>
  )
}

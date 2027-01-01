import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { JobProgress } from '@/components/panels/JobProgress'
import { api, API_BASE_URL, ApiError } from '@/api/client'
import { developmentMeshScope } from '@/components/panels/developmentMeshScope'
import { levelCoverageLines } from '@/components/panels/levelCoverage'
import { meshSceneLine, type MeshSceneLine } from '@/components/panels/meshSceneState'
import { useMeshJob } from '@/components/panels/useMeshJob'
import type { DesignTab } from '@/components/panels/workflowTabs'
import { ActionButton } from '@/components/ui/ActionButton'
import { artifactTone, nextActionVariant } from '@/components/ui/presentation'
import { Metrics } from '@/components/ui/MetricRow'
import { StageSlot, WorkflowCard } from '@/components/ui/WorkflowCard'
import { MethodChangeDialog } from '@/components/panels/MethodChangeDialog'
import { MiningMethodCard } from '@/components/panels/MiningMethodCard'
import { FILL_CYCLE_LABEL } from '@/components/panels/miningDraft'
import {
  dependentStageNotice,
  productionSupportChoice,
  productionSupportNotice,
  wordedText,
} from '@/components/panels/productionSupport'
import { presetLabel } from '@/scenario/builder'
import {
  PRODUCTION_ACTION,
  PRODUCTION_UNIT_NOUN,
  productionKindOf,
  productionSummary,
} from '@/scene/production'
import { useMeshAssetStore } from '@/scene/meshAssets'
import { activateScenarioRevision } from '@/stores/scenarioSession'
import {
  afterCapabilityGraphRegen,
  afterDevelopmentMeshRegen,
  afterLevelsRegen,
  afterNetworkRegen,
  afterShaftMeshRegen,
  afterShaftsRegen,
  afterStopesRegen,
  afterTimelineRegen,
} from '@/scene/invalidation'
import { useFillCycleOfferStore } from '@/stores/fillCycleOfferStore'
import type { FillCycleChoice } from '@/types/analysis'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useViewerStore } from '@/stores/viewerStore'
import type { MiningConfig, ScenarioCreate, ScenarioPreset } from '@/types/api'
import type {
  CapabilityGraphPayload,
  DevelopmentMeshReport,
  JobRecord,
  LevelsPayload,
  MiningMethodSummary,
  NetworkPayload,
  ProductionKind,
  ProductionPayload,
  ProductionSupportTable,
  ShaftMeshReport,
  ShaftsPayload,
  TimelinePayload,
  TunnelMeshReport,
} from '@/types/scene'
import { tr } from '@/i18n/t'

/**
 * Mine development over the ACTIVE Effective Ramp. Phase 20E splits the
 * single long section into the Develop / Network / Mining workflow contexts
 * of the Design tabs; the component itself stays mounted for every tab so
 * every job poll, effect and mutation keeps exactly the pre-20E lifetime and
 * switching a tab performs no request (§19).
 *
 * Orchestration only lives here (mutations, job polling, scene
 * invalidation); `DesignPanelBody` below is pure presentation. Every value
 * is echoed from the backend and every disabled condition is the pre-20E
 * one, passed down unchanged.
 */
export function DesignPanel({ view }: { view: DesignTab }) {
  const scene = useScenarioStore((s) => s.scene)
  const scenarioDoc = useScenarioStore((s) => s.scenario)
  // Phase 17.1 §1: derived results are written through `applyScene`, which
  // re-reads the scene INSIDE the store and drops any write whose epoch is
  // no longer active.
  const applyScene = useScenarioStore((s) => s.applyScene)
  const epoch = useScenarioStore((s) => s.epoch)
  // acceptance B2: a fill cycle handed over from the comparison is the method
  // card's draft for ONE scenario revision (this identity) — never applied here
  const scenarioIdentity = `${scenarioDoc?.id ?? ''}:${epoch}`
  const fillCycleOffer = useFillCycleOfferStore((s) => s.offer)
  const clearFillCycleOffer = useFillCycleOfferStore((s) => s.clearOffer)
  const setLayerVisible = useViewerStore((s) => s.setLayerVisible)
  const setScene = useScenarioStore((s) => s.setScene)
  // Phase 20A: `smoothedDecline` is the ACTIVE effective ramp (legacy or layout-v2)
  const smoothed = scene?.smoothedDecline ?? null
  const rampSource = scene?.rampSource.activeSource ?? 'LEGACY'
  const tunnel = scene?.tunnelMesh ?? null
  const developmentMesh = scene?.developmentMesh ?? null
  const rampReady = smoothed !== null && smoothed.status !== 'FAILED'
  // Phase 06 tunnel-mesh job: submit → poll → apply tunnelMesh report
  const tunnelMeshJob = useMeshJob('tunnel', 'MESH', api.submitTunnel)
  useEffect(() => {
    const rec = tunnelMeshJob.job
    if (rec?.status === 'SUCCEEDED' && rec.result) {
      applyScene(epoch, (current) =>
        current.tunnelMesh === rec.result
          ? current
          : { ...current, tunnelMesh: rec.result as TunnelMeshReport },
      )
      setLayerVisible('tunnelMesh', true)
    }
  }, [tunnelMeshJob.job, epoch, applyScene, setLayerVisible])

  // Phase 08 levels: synchronous deterministic developments (rules 71–74).
  const levels = scene?.levels ?? null
  const generateLevels = useMutation({
    mutationFn: async () => {
      if (!scene) throw new Error('activate a ramp first')
      return api.generateLevels(scene.scenarioId)
    },
    onSuccess: (payload: LevelsPayload) => {
      // rules 74/79: levels regeneration invalidates development mesh +
      // network + stopes (tunnel kept)
      applyScene(epoch, (current) => afterLevelsRegen(current, payload))
      setLayerVisible('levels', true)
      setLayerVisible('crosscuts', true)
    },
  })

  // closeout v3 §4: development mesh job (LEVEL_ACCESS / DRIFT / CROSSCUT)
  const devMeshJob = useMeshJob('developmentMesh', 'DEVELOPMENT_MESH', api.submitDevelopmentMesh)
  useEffect(() => {
    const rec = devMeshJob.job
    if (rec?.status === 'SUCCEEDED' && rec.result) {
      applyScene(epoch, (current) =>
        current.developmentMesh === rec.result
          ? current
          : afterDevelopmentMeshRegen(current, rec.result as DevelopmentMeshReport),
      )
      setLayerVisible('developmentMesh', true)
    }
  }, [devMeshJob.job, epoch, applyScene, setLayerVisible])

  // Phase 09 → 21B/C production: ONE active production artifact for the
  // scenario's mining method (stopes / cuts + backfills / rooms + pillars),
  // generated through the method-generic route (rules 75–80).
  const production = scene?.stopes ?? null
  const miningMethod = scene?.miningMethod ?? null
  // acceptance A3: the presets a closed production can be planned with — read
  // only when the scene says production is closed for this orebody and method
  const supportTable = useQuery({
    queryKey: ['mining', 'production-support'],
    queryFn: api.getProductionSupport,
    staleTime: Infinity,
    enabled: scene?.miningMethod?.productionSupport?.supported === false,
  })
  const generateProduction = useMutation({
    mutationFn: async () => {
      if (!scene) throw new Error('generate levels first')
      return api.generateProduction(scene.scenarioId)
    },
    onSuccess: (payload: ProductionPayload) => {
      applyScene(epoch, (current) => afterStopesRegen(current, payload))
      setLayerVisible('stopes', true)
    },
  })

  // Phase 21B/C method change = scenario PUT (rule 40: every derived artifact
  // is invalidated by the backend) followed by world regeneration — the world
  // is a pure function of the persisted document (rule 119), so the same seed
  // reproduces it — and a scene reload. The frontend submits explicit
  // parameters only (rule 124).
  // hardening H1 §4.3: a method change on a mine with a world is confirmed
  // first (the dialog lists the backend reset plan); the PUT runs on confirm
  // review round 2 B1: every opening of the confirmation is a new attempt,
  // so the dialog reads the reset plan afresh (never a cached answer)
  const [pendingMethod, setPendingMethod] = useState<{
    mining: MiningConfig
    attempt: number
  } | null>(null)
  const methodAttempt = useRef(0)
  const openMethodChange = (mining: MiningConfig) => {
    methodAttempt.current += 1
    setPendingMethod({ mining, attempt: methodAttempt.current })
  }
  const applyMethod = useMutation({
    mutationFn: async (mining: MiningConfig) => {
      if (!scene || !scenarioDoc) throw new Error('load a scenario first')
      const id = scenarioDoc.id
      const { methodParameters, ...miningBase } = mining
      // the persisted document minus its identity fields is the PUT body
      const body: Record<string, unknown> = {
        ...scenarioDoc,
        mining: methodParameters ? { ...miningBase, methodParameters } : miningBase,
      }
      delete body.id
      delete body.schemaVersion
      const updated = await api.replaceScenario(id, body as unknown as ScenarioCreate)
      // the PUT replaced the document: a NEW scenario revision (epoch + 1,
      // scene / jobs / slice / day cursor cleared) so a result of the previous
      // revision still in flight is dropped, never applied to this one
      const started = activateScenarioRevision(updated)
      await api.generateWorld(id)
      const next = await api.getScene(id)
      setScene(next, started)
      return updated
    },
  })

  // Phase 10 timeline: deterministic precedence-only baseline (rules 81–86).
  const timeline = scene?.timeline ?? null
  const network = scene?.network ?? null
  const generateTimeline = useMutation({
    mutationFn: async () => {
      if (!scene) throw new Error('generate the network and stopes first')
      return api.generateTimeline(scene.scenarioId)
    },
    onSuccess: (payload: TimelinePayload) => {
      applyScene(epoch, (current) => afterTimelineRegen(current, payload))
    },
  })

  // Phase 20C.2B shafts (rules 182–184): optional infrastructure planned
  // against the level developments; regenerating them invalidates the
  // network and everything below it.
  const shafts = scene?.shafts ?? null
  const shaftSpecCount = scenarioDoc?.shafts?.specs.length ?? 0
  const generateShafts = useMutation({
    mutationFn: async () => {
      if (!scene) throw new Error('generate levels first')
      return api.generateShafts(scene.scenarioId)
    },
    onSuccess: (payload: ShaftsPayload) => {
      applyScene(epoch, (current) => afterShaftsRegen(current, payload))
      setLayerVisible('shafts', true)
    },
  })
  // PR #54 review B3: the shaft DECLARATION (`scenario.shafts`) is a Setup
  // decision — Setup › Access (`AccessPanel`) — so applying it never resets a
  // finished design from here; this stage only PLANS the declared shafts and
  // sweeps their mesh.
  // hardening PR-2 H2-SH: the shaft excavation sweep — a leaf of the shafts
  const shaftMesh = scene?.shaftMesh ?? null
  const generateShaftMesh = useMutation({
    mutationFn: async () => {
      if (!scene) throw new Error('plan shafts first')
      return api.generateShaftMesh(scene.scenarioId)
    },
    onSuccess: (payload: ShaftMeshReport) => {
      applyScene(epoch, (current) => afterShaftMeshRegen(current, payload))
      setLayerVisible('shaftMesh', true)
    },
  })

  // Phase 20C.2B capability graph (rule 185): semantics over the network
  const capabilityGraph = scene?.capabilityGraph ?? null
  const generateCapabilityGraph = useMutation({
    mutationFn: async () => {
      if (!scene) throw new Error('generate the network first')
      return api.generateCapabilityGraph(scene.scenarioId)
    },
    onSuccess: (payload: CapabilityGraphPayload) => {
      applyScene(epoch, (current) => afterCapabilityGraphRegen(current, payload))
    },
  })

  // Phase 07/08 network
  const generateNetwork = useMutation({
    mutationFn: async () => {
      if (!scene) throw new Error('generate levels first')
      return api.generateNetwork(scene.scenarioId)
    },
    onSuccess: (payload) => {
      applyScene(epoch, (current) => afterNetworkRegen(current, payload))
      setLayerVisible('network', true)
    },
  })

  // acceptance A1: what the scene did with the generated files, and the
  // viewer state that explains a mesh that is correctly not drawn
  const meshSlots = useMeshAssetStore((s) => s.slots)
  const retryMeshLoad = useMeshAssetStore((s) => s.retry)
  const visibleLayers = useViewerStore((s) => s.visibleLayers)
  const viewerMode = useViewerStore((s) => s.mode)
  const sceneShown = viewerMode !== 'ANALYSIS'
  // a job the server forgot: READ what it has now — never a regeneration
  const readMeshState = useMutation({
    mutationFn: async (which: 'tunnel' | 'developmentMesh') => {
      if (!scene) throw new Error('open a mine first')
      const started = epoch
      const fresh = await api.getScene(scene.scenarioId)
      applyScene(started, (current) => ({
        ...current,
        tunnelMesh: fresh.tunnelMesh,
        developmentMesh: fresh.developmentMesh,
      }))
      if (which === 'tunnel') tunnelMeshJob.dismissLost()
      else devMeshJob.dismissLost()
    },
  })

  const levelsReady = levels !== null && levels.status !== 'FAILED'
  // the development mesh sweeps whatever the owning artifacts hold: level
  // accesses (layout-v2) and/or level developments — an implicit body with
  // no level development (typed boundary) still gets its access branches
  const developmentMeshReady =
    levelsReady || (rampSource === 'LAYOUT_V2' && scene?.levelAccesses != null)

  /** Phase 20E: the error of the workflow context the user is acting in.
   * The set of mutations is unchanged; only their display is grouped. */
  const message = (e: unknown): string | null =>
    e instanceof ApiError ? `${e.code}: ${e.message}` : e ? (e as Error).message : null
  const developError =
    message(generateLevels.error) ??
    message(devMeshJob.error) ??
    message(tunnelMeshJob.error) ??
    message(generateShafts.error) ??
    message(generateShaftMesh.error)
  const networkError = message(generateNetwork.error) ?? message(generateCapabilityGraph.error)
  const miningError =
    message(generateProduction.error) ??
    message(applyMethod.error) ??
    message(generateTimeline.error)

  return (
    <>
      {scenarioDoc ? (
        <MethodChangeDialog
          scenarioId={scenarioDoc.id}
          mining={pendingMethod?.mining ?? null}
          attempt={pendingMethod?.attempt ?? 0}
          hasWorld={scene !== null}
          onCancel={() => setPendingMethod(null)}
          onConfirm={(mining) => {
            setPendingMethod(null)
            applyMethod.mutate(mining)
          }}
        />
      ) : null}
      <DesignPanelBody
        view={view}
        rampSource={rampSource}
        candidateId={smoothed?.candidateId ?? null}
        rampReady={rampReady}
        levels={levels}
        levelsPending={generateLevels.isPending}
        levelsEnabled={rampReady && !generateLevels.isPending}
        onGenerateLevels={() => generateLevels.mutate()}
        developmentMesh={developmentMesh}
        developmentMeshJob={devMeshJob.job}
        developmentMeshBusy={devMeshJob.busy}
        developmentMeshEnabled={
          developmentMeshReady && !devMeshJob.busy && !generateLevels.isPending
        }
        onGenerateDevelopmentMesh={devMeshJob.start}
        developmentMeshFollow={{
          receivedAtMs: devMeshJob.receivedAtMs,
          pollFailing: devMeshJob.pollFailing,
          awaiting: devMeshJob.awaiting,
          submitting: devMeshJob.startPending,
          lost: devMeshJob.lost,
          onReadServerState: () => readMeshState.mutate('developmentMesh'),
          readingServerState: readMeshState.isPending,
        }}
        developmentMeshScene={meshSceneLine({
          url:
            developmentMesh?.status === 'SUCCESS' && developmentMesh.meshUrl
              ? `${API_BASE_URL}${developmentMesh.meshUrl}`
              : null,
          state: meshSlots.developmentMesh,
          layerVisible: visibleLayers.has('developmentMesh'),
          temporal: viewerMode === '4D',
          sceneShown,
        })}
        onRetryDevelopmentMeshLoad={() => retryMeshLoad('developmentMesh')}
        tunnel={tunnel}
        tunnelJob={tunnelMeshJob.job}
        tunnelBusy={tunnelMeshJob.busy}
        tunnelEnabled={rampReady && !tunnelMeshJob.busy}
        onGenerateTunnel={tunnelMeshJob.start}
        tunnelFollow={{
          receivedAtMs: tunnelMeshJob.receivedAtMs,
          pollFailing: tunnelMeshJob.pollFailing,
          awaiting: tunnelMeshJob.awaiting,
          submitting: tunnelMeshJob.startPending,
          lost: tunnelMeshJob.lost,
          onReadServerState: () => readMeshState.mutate('tunnel'),
          readingServerState: readMeshState.isPending,
        }}
        tunnelScene={meshSceneLine({
          url:
            tunnel?.status === 'SUCCESS' && tunnel.meshUrl
              ? `${API_BASE_URL}${tunnel.meshUrl}`
              : null,
          state: meshSlots.tunnelMesh,
          layerVisible: visibleLayers.has('tunnelMesh'),
          temporal: viewerMode === '4D',
          sceneShown,
        })}
        onRetryTunnelLoad={() => retryMeshLoad('tunnelMesh')}
        shafts={shafts}
        shaftSpecCount={shaftSpecCount}
        shaftsPending={generateShafts.isPending}
        shaftsEnabled={levelsReady && !generateShafts.isPending && !generateLevels.isPending}
        onGenerateShafts={() => generateShafts.mutate()}
        shaftMesh={shaftMesh}
        shaftMeshPending={generateShaftMesh.isPending}
        shaftMeshEnabled={
          shafts !== null &&
          shafts.status === 'SUCCESS' &&
          (shafts.metrics?.shaftCount ?? 0) > 0 &&
          !generateShaftMesh.isPending &&
          !generateShafts.isPending
        }
        onGenerateShaftMesh={() => generateShaftMesh.mutate()}
        network={network}
        networkPending={generateNetwork.isPending}
        networkEnabled={
          rampReady && levelsReady && !generateNetwork.isPending && !generateLevels.isPending
        }
        onGenerateNetwork={() => generateNetwork.mutate()}
        capabilityGraph={capabilityGraph}
        capabilityPending={generateCapabilityGraph.isPending}
        capabilityEnabled={
          network !== null &&
          network.status !== 'FAILED' &&
          !generateCapabilityGraph.isPending &&
          !generateNetwork.isPending
        }
        onGenerateCapabilityGraph={() => generateCapabilityGraph.mutate()}
        miningMethod={miningMethod}
        scenarioIdentity={scenarioIdentity}
        fillCycleOffer={fillCycleOffer?.identity === scenarioIdentity ? fillCycleOffer : null}
        onFillCycleOfferTaken={clearFillCycleOffer}
        methodPending={applyMethod.isPending}
        methodEnabled={scenarioDoc !== null && scene !== null && !applyMethod.isPending}
        onApplyMethod={(mining) => (scene ? openMethodChange(mining) : applyMethod.mutate(mining))}
        production={production}
        productionSupportTable={supportTable.data}
        productionPending={generateProduction.isPending}
        productionEnabled={
          levelsReady &&
          miningMethod?.implementationStatus === 'IMPLEMENTED' &&
          // acceptance A3: the backend's verdict for this orebody and method
          miningMethod.productionSupport?.supported !== false &&
          !generateProduction.isPending &&
          !generateLevels.isPending &&
          !applyMethod.isPending
        }
        onGenerateProduction={() => generateProduction.mutate()}
        timeline={timeline}
        timelinePending={generateTimeline.isPending}
        timelineEnabled={
          network !== null &&
          network.status !== 'FAILED' &&
          production !== null &&
          production.status !== 'FAILED' &&
          !generateTimeline.isPending &&
          !generateProduction.isPending &&
          !generateNetwork.isPending
        }
        onGenerateTimeline={() => generateTimeline.mutate()}
        developError={developError}
        networkError={networkError}
        miningError={miningError}
      />
    </>
  )
}

/** how a mesh job is being followed (acceptance A1, `useMeshJob`) */
export interface MeshJobFollow {
  receivedAtMs: number | undefined
  pollFailing: boolean
  /** a job was submitted and no status of it has been read yet */
  awaiting: boolean
  /** the submission itself is on its way: no record shown is this job's */
  submitting: boolean
  /** the server no longer knows the job that was being followed */
  lost: boolean
  onReadServerState: () => void
  readingServerState: boolean
}

/**
 * Acceptance A1 — everything a mesh card says below its button: the job while
 * it runs (or after it failed), a job the server forgot, and — once the
 * server has published a mesh — what the SCENE did with the file. The server
 * finishing and the mesh being on the screen are separate lines.
 */
export function MeshJobState({
  job,
  busy,
  follow,
  scene,
  onRetryLoad,
  testId,
}: {
  job: JobRecord | null
  busy: boolean
  follow: MeshJobFollow | undefined
  scene: MeshSceneLine | null
  onRetryLoad: (() => void) | undefined
  testId: string
}) {
  // while a submission is on its way, the record the panel still holds is the
  // job BEFORE it: a finished (or failed) job is not shown over a new request
  const submitting = follow?.submitting ?? false
  const showJob = job !== null && !submitting && (busy || job.status === 'FAILED')
  const tone =
    scene?.tone === 'failed'
      ? 'text-danger'
      : scene?.tone === 'ok'
        ? 'text-ore'
        : scene?.tone === 'busy'
          ? 'text-lamp'
          : 'text-mute'
  // submitted, and nothing is known of it yet: said, not left as a free button
  const awaiting = !submitting && job === null && (follow?.awaiting ?? false)
  if (!showJob && !submitting && !awaiting && !follow?.lost && scene === null) return null
  return (
    <div data-testid={testId}>
      {submitting ? (
        <p
          className="readout mt-2 text-[11px] text-chalk-dim"
          role="status"
          data-testid="job-submitting"
        >
          {tr('Submitting the job to the server…')}
        </p>
      ) : null}
      {showJob ? (
        <JobProgress
          job={job}
          {...(follow?.receivedAtMs !== undefined ? { receivedAtMs: follow.receivedAtMs } : {})}
          pollFailing={follow?.pollFailing ?? false}
        />
      ) : null}
      {awaiting ? (
        <div
          className="readout mt-2 text-[11px] text-chalk-dim"
          role="status"
          data-testid="job-awaiting-status"
        >
          <p>{tr('The job was submitted. Reading its status from the server…')}</p>
          {follow?.pollFailing ? (
            <p className="mt-1 text-warn" data-testid="job-progress-poll-failing">
              {tr(
                'The status check is not answering and is being retried. This says nothing about the job: it may still be running.',
              )}
            </p>
          ) : null}
        </div>
      ) : null}
      {follow?.lost ? (
        <div className="readout mt-2 text-[11px] text-warn" role="status" data-testid="job-lost">
          <p>
            {tr(
              'The server no longer knows the job that was being followed (it was restarted; running jobs are kept in memory only). Nothing is regenerated by reading: the mesh on the server is what the last finished generation published.',
            )}
          </p>
          <button
            type="button"
            className="plate mt-1 rounded-sm border border-edge px-2 py-0.5 hover:border-lamp disabled:opacity-50"
            onClick={follow.onReadServerState}
            disabled={follow.readingServerState}
          >
            {tr('Read the server’s current state')}
          </button>
        </div>
      ) : null}
      {!busy && scene ? (
        <div
          className={`readout mt-2 text-[11px] ${tone}`}
          role={scene.tone === 'failed' ? 'alert' : 'status'}
          data-testid="mesh-scene-state"
          data-mesh-scene-tone={scene.tone}
        >
          <p>{tr(scene.text, scene.vars)}</p>
          {scene.detail ? <p className="text-mute">{scene.detail}</p> : null}
          {scene.needsRegeneration ? (
            <p className="text-mute">{tr('Loading the file again cannot repair this.')}</p>
          ) : null}
          {scene.action === 'RETRY_LOAD' && onRetryLoad ? (
            <button
              type="button"
              className="plate mt-1 rounded-sm border border-edge px-2 py-0.5 hover:border-lamp"
              onClick={onRetryLoad}
            >
              {tr('Load the file again')}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

export interface DesignPanelBodyProps {
  /** which Design workflow context to render (§4) */
  view: DesignTab
  rampSource: 'LEGACY' | 'LAYOUT_V2'
  candidateId: string | null
  rampReady: boolean

  levels: LevelsPayload | null
  levelsPending: boolean
  levelsEnabled: boolean
  onGenerateLevels: () => void

  developmentMesh: DevelopmentMeshReport | null
  developmentMeshJob: JobRecord | null
  developmentMeshBusy: boolean
  developmentMeshEnabled: boolean
  onGenerateDevelopmentMesh: () => void
  /** acceptance A1: how the job is being followed, and the mesh in the scene */
  developmentMeshFollow?: MeshJobFollow
  developmentMeshScene?: MeshSceneLine | null
  onRetryDevelopmentMeshLoad?: () => void

  tunnel: TunnelMeshReport | null
  tunnelJob: JobRecord | null
  tunnelBusy: boolean
  tunnelEnabled: boolean
  onGenerateTunnel: () => void
  tunnelFollow?: MeshJobFollow
  tunnelScene?: MeshSceneLine | null
  onRetryTunnelLoad?: () => void

  shafts: ShaftsPayload | null
  shaftSpecCount: number
  shaftsPending: boolean
  shaftsEnabled: boolean
  onGenerateShafts: () => void
  /** PR-2 H2-SH: the shaft excavation mesh (barrel · caps · drives) */
  shaftMesh: ShaftMeshReport | null
  shaftMeshPending: boolean
  shaftMeshEnabled: boolean
  onGenerateShaftMesh: () => void

  network: NetworkPayload | null
  networkPending: boolean
  networkEnabled: boolean
  onGenerateNetwork: () => void

  capabilityGraph: CapabilityGraphPayload | null
  capabilityPending: boolean
  capabilityEnabled: boolean
  onGenerateCapabilityGraph: () => void

  /** Phase 21B/C method card (null only while no scene is loaded) */
  miningMethod: MiningMethodSummary | null
  /** identity of the scenario REVISION the card edits (`id:epoch`) — its draft
   * never survives a scenario switch or a document replacement */
  scenarioIdentity: string
  methodPending: boolean
  methodEnabled: boolean
  onApplyMethod: (mining: MiningConfig) => void
  /** acceptance B2: the fill cycle handed over from the comparison for this
   * scenario revision — the method card takes it as an unapplied draft */
  fillCycleOffer?: { choice: FillCycleChoice; serial: number } | null
  onFillCycleOfferTaken?: ((serial: number) => void) | undefined
  /** the ACTIVE production artifact, typed by method */
  production: ProductionPayload | null
  /** acceptance A3: the registry's production-support table (the presets a
   * closed production can be planned with); absent until it is needed */
  productionSupportTable?: ProductionSupportTable | null | undefined
  productionPending: boolean
  productionEnabled: boolean
  onGenerateProduction: () => void

  timeline: TimelinePayload | null
  timelinePending: boolean
  timelineEnabled: boolean
  onGenerateTimeline: () => void

  developError: string | null
  networkError: string | null
  miningError: string | null
}

/**
 * Pure presentation of the mine-development state (testable without a store
 * or a query client). It renders ONE workflow context at a time and computes
 * no engineering value: every number is a backend field and every disabled
 * condition arrives as a prop.
 */
export function DesignPanelBody(p: DesignPanelBodyProps) {
  if (p.view === 'LAYOUT') return null
  return (
    <>
      {p.view === 'DEVELOP' ? <DevelopView {...p} /> : null}
      {p.view === 'NETWORK' ? <NetworkView {...p} /> : null}
      {p.view === 'MINING' ? <MiningView {...p} /> : null}
    </>
  )
}

/** Shown once per workflow context while no design is active (§11: a
 * prerequisite the user must act on is never hidden). */
function NoDesignNotice({ rampReady }: { rampReady: boolean }) {
  if (rampReady) return null
  return (
    <p className="border-b border-rock-700 px-4 py-2 text-[11px] leading-relaxed text-chalk-dim">
      {tr(
        'No active design yet — generate mine-layout candidates in the Layout tab and activate one.',
      )}
    </p>
  )
}

function ErrorLine({ text }: { text: string | null }) {
  if (!text) return null
  return (
    <p role="alert" className="border-b border-rock-700 px-4 py-2 text-[11px] text-danger">
      {text}
    </p>
  )
}

function DevelopView(p: DesignPanelBodyProps) {
  const { levels, developmentMesh, tunnel, shafts } = p
  const m = levels?.metrics ?? null
  // closeout v4 §1.1: an access-only sweep is a legitimate result, not a
  // missing level mesh — say so instead of leaving the user to infer it
  const devScope = developmentMeshScope(developmentMesh, levels)
  const byKind = developmentMesh?.byKind ?? null
  return (
    <>
      <StageSlot stages={['LEVELS', 'EXCAVATION', 'SHAFTS']}>
        <NoDesignNotice rampReady={p.rampReady} />
        <ErrorLine text={p.developError} />
      </StageSlot>

      <WorkflowCard
        stage="LEVELS"
        title={tr('Level development')}
        tone={artifactTone(levels, p.levelsPending)}
        info="Drifts and crosscuts on each required level, anchored exactly at the level entry that the ramp's level access reaches. The backend owns the geometry; this panel echoes it."
        summary={
          m ? (
            <>
              {m.driftPieceCount} drift pieces · {m.crosscutCount} crosscuts
            </>
          ) : null
        }
        failure={levels && levels.status !== 'SUCCESS' ? levels.failureReason : null}
        notice={
          levelCoverageLines(levels).length > 0 ? (
            <div data-testid="level-coverage">
              {levelCoverageLines(levels).map((line) => (
                <div key={line}>{line}</div>
              ))}
            </div>
          ) : null
        }
        action={
          <ActionButton
            variant={nextActionVariant(levels !== null, p.levelsEnabled)}
            disabled={!p.levelsEnabled}
            onClick={p.onGenerateLevels}
          >
            {p.levelsPending
              ? 'Laying out levels…'
              : levels
                ? 'Regenerate level development'
                : 'Generate level development'}
          </ActionButton>
        }
        details={
          levels ? (
            <Metrics
              rows={[
                m ? { label: 'Drifts', value: `${m.totalDriftLength3d.toFixed(0)} m` } : null,
                m ? { label: 'Crosscuts', value: `${m.totalCrosscutLength3d.toFixed(0)} m` } : null,
                m ? { label: 'Stations / level', value: m.stationsPerLevel } : null,
                m ? { label: 'Station pitch', value: `${m.stationPitch.toFixed(0)} m` } : null,
                {
                  label: 'Entries',
                  value:
                    levels.entrySource === 'LEVEL_ACCESS'
                      ? 'level-access terminals'
                      : 'legacy ramp segment ends',
                },
                levels.productionDevelopment &&
                levels.productionDevelopment.status !== 'IMPLEMENTED'
                  ? {
                      label: 'Production development',
                      value: `${levels.productionDevelopment.status} (${levels.productionDevelopment.method})`,
                    }
                  : null,
                { label: 'Geometry', value: levels.developmentGeometry },
              ]}
            />
          ) : null
        }
      />

      <WorkflowCard
        stage="EXCAVATION"
        title={tr('Development mesh')}
        tone={artifactTone(developmentMesh, p.developmentMeshBusy)}
        info="The excavation volume of the level access, drift and crosscut centerlines, swept with the same gravity-aligned profile as the ramp tunnel. Junction openings are typed local cuts; there is no general boolean union yet, so a neighbouring tube's inner wall can stay visible at a turnout."
        summary={
          byKind ? (
            <>
              {byKind.LEVEL_ACCESS.developmentCount} access · {byKind.DRIFT.developmentCount} drift
              · {byKind.CROSSCUT.developmentCount} crosscut
            </>
          ) : null
        }
        failure={
          developmentMesh && developmentMesh.status !== 'SUCCESS'
            ? developmentMesh.failureReason
            : null
        }
        notice={
          devScope.accessOnly ? (
            <>
              {devScope.headline}
              <span className="block text-mute">{devScope.detail}</span>
            </>
          ) : null
        }
        action={
          <ActionButton
            variant={
              tunnel === null
                ? 'secondary'
                : nextActionVariant(developmentMesh !== null, p.developmentMeshEnabled)
            }
            disabled={!p.developmentMeshEnabled}
            onClick={p.onGenerateDevelopmentMesh}
          >
            {p.developmentMeshBusy
              ? 'Sweeping development mesh…'
              : developmentMesh
                ? 'Regenerate development mesh'
                : 'Generate development mesh'}
          </ActionButton>
        }
        progress={
          <MeshJobState
            job={p.developmentMeshJob}
            busy={p.developmentMeshBusy}
            follow={p.developmentMeshFollow}
            scene={p.developmentMeshScene ?? null}
            onRetryLoad={p.onRetryDevelopmentMeshLoad}
            testId="development-mesh-state"
          />
        }
        details={
          developmentMesh ? (
            <Metrics
              rows={[
                {
                  label: 'Triangles',
                  value: (developmentMesh.triangleCount ?? 0).toLocaleString(),
                },
                { label: 'Draw calls', value: developmentMesh.primitiveCount ?? 0 },
                {
                  label: 'Mesh size',
                  value: `${((developmentMesh.glbBytes ?? 0) / 1024).toFixed(0)} kB`,
                },
                {
                  label: 'Generated in',
                  value: `${(developmentMesh.generationSeconds ?? 0).toFixed(1)} s`,
                },
              ]}
            />
          ) : null
        }
      />

      <WorkflowCard
        stage="EXCAVATION"
        title={tr('Ramp tunnel mesh')}
        tone={artifactTone(tunnel, p.tunnelBusy)}
        info={tr(
          'The ramp excavation volume: a closed tube swept along the validated ramp centerline with a gravity-aligned floor, so the profile never banks. Nominal volume is the profile area times the 3-D centerline length; the closed-mesh signed volume is computed separately as a quality check.',
        )}
        summary={tunnel ? <TunnelSummary tunnel={tunnel} /> : null}
        failure={tunnel && tunnel.status !== 'SUCCESS' ? tunnel.failureReason : null}
        action={
          <ActionButton
            variant={nextActionVariant(tunnel !== null, p.tunnelEnabled)}
            disabled={!p.tunnelEnabled}
            onClick={p.onGenerateTunnel}
          >
            {p.tunnelBusy
              ? 'Sweeping ramp tunnel mesh…'
              : tunnel
                ? 'Regenerate ramp tunnel mesh'
                : 'Generate ramp tunnel mesh'}
          </ActionButton>
        }
        progress={
          <MeshJobState
            job={p.tunnelJob}
            busy={p.tunnelBusy}
            follow={p.tunnelFollow}
            scene={p.tunnelScene ?? null}
            onRetryLoad={p.onRetryTunnelLoad}
            testId="tunnel-mesh-state"
          />
        }
        details={
          tunnel ? (
            <Metrics
              rows={[
                { label: 'Rings', value: tunnel.ringCount },
                { label: 'Triangles', value: tunnel.triangleCount?.toLocaleString() ?? '—' },
                {
                  label: 'Nominal volume',
                  value:
                    tunnel.nominalExcavationVolume === undefined
                      ? '—'
                      : `${tunnel.nominalExcavationVolume.toFixed(0)} m³`,
                },
                {
                  label: 'Mesh volume Δ',
                  value:
                    tunnel.volumeDifferencePct === undefined || tunnel.volumeDifferencePct === null
                      ? '—'
                      : `${tunnel.volumeDifferencePct.toFixed(3)} %`,
                },
                {
                  label: 'Wall area',
                  value:
                    tunnel.excavationSurfaceArea === undefined
                      ? '—'
                      : `${tunnel.excavationSurfaceArea.toFixed(0)} m²`,
                },
              ]}
            />
          ) : null
        }
      />

      <WorkflowCard
        stage="SHAFTS"
        title={tr('Shafts')}
        tone={artifactTone(shafts, p.shaftsPending)}
        info="Optional vertical infrastructure declared in Setup › Access (never a ramp layout family). This stage PLANS the declared shafts against the level development: each gets a collar on the terrain, one station per required level welded onto an existing level node, and a sump bottom; the shaft mesh below sweeps the plan. Changing the declaration itself is a Setup decision (it rewrites the scenario and resets the design). The ramp always remains the mine's primary access."
        summary={
          shafts?.metrics ? (
            <>
              {shafts.metrics.shaftCount} shaft{shafts.metrics.shaftCount === 1 ? '' : 's'} ·{' '}
              {shafts.metrics.stationCount} stations ·{' '}
              {shafts.metrics.totalShaftLength3d.toFixed(0)} m sunk
            </>
          ) : null
        }
        failure={shafts && shafts.status === 'FAILED' ? shafts.failureReason : null}
        notice={
          p.shaftSpecCount === 0 ? (
            <>
              {tr(
                'No shaft declared — the mine stays ramp-only. To add one, choose Ramp + Shaft in Setup › Access (that rewrites the scenario and resets the design).',
              )}
            </>
          ) : null
        }
        action={
          <ActionButton
            variant={nextActionVariant(shafts !== null, p.shaftsEnabled)}
            disabled={!p.shaftsEnabled || p.shaftSpecCount === 0}
            onClick={p.onGenerateShafts}
          >
            {p.shaftsPending
              ? 'Planning shafts…'
              : shafts
                ? 'Regenerate shafts'
                : `Plan shafts (${String(p.shaftSpecCount)} declared)`}
          </ActionButton>
        }
        details={
          shafts ? (
            <ul className="flex flex-col gap-y-1">
              {shafts.shafts.map((sh) => (
                <li key={sh.shaftId} className="text-mute">
                  <div className={sh.status === 'OK' ? 'text-chalk-dim' : 'text-danger'}>
                    {sh.shaftId} · {sh.role.toLowerCase()} ·{' '}
                    {sh.collarSource === 'EXPLICIT' ? tr('explicit collar') : tr('default collar')}
                    {sh.status === 'OK' ? '' : ` · ${sh.failureCode ?? 'FAILED'}`}
                  </div>
                  {sh.status === 'OK' ? (
                    <div className="break-words">
                      stations {sh.stations.map((st) => st.levelId).join(' ')} ·{' '}
                      {sh.capabilities.length} capabilities · collar z {sh.collar[2].toFixed(0)} m ·
                      bottom z {sh.bottom[2].toFixed(0)} m
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null
        }
      />

      <WorkflowCard
        stage="SHAFTS"
        title={tr('Shaft excavation')}
        tone={artifactTone(p.shaftMesh, p.shaftMeshPending)}
        info="The excavation sweep of the planned shafts: a circular barrel on the vertical axis with a collar cap and a sump cap, plus one station drive per level, all on the shafts' own centerlines. It is a derivative of the shaft plan — re-planning the shafts deletes it — and it invalidates nothing else. No cage or hoist is modelled and the shaft is not a walkthrough space."
        summary={
          p.shaftMesh?.status === 'SUCCESS' ? (
            <>
              {p.shaftMesh.shaftCount ?? 0} barrel{(p.shaftMesh.shaftCount ?? 0) === 1 ? '' : 's'} ·{' '}
              {p.shaftMesh.stationAccessCount ?? 0} station drives ·{' '}
              {(p.shaftMesh.nominalExcavationVolume ?? 0).toFixed(0)} m³ nominal
            </>
          ) : null
        }
        failure={p.shaftMesh?.status === 'FAILED' ? p.shaftMesh.failureReason : null}
        notice={
          shafts === null ? (
            <>{tr('Plan the shafts first — the sweep follows the planned geometry.')}</>
          ) : shafts.status !== 'SUCCESS' ? (
            <>The shaft plan is FAILED; only validated shafts are swept.</>
          ) : null
        }
        action={
          <ActionButton
            variant={nextActionVariant(p.shaftMesh !== null, p.shaftMeshEnabled)}
            disabled={!p.shaftMeshEnabled}
            onClick={p.onGenerateShaftMesh}
          >
            {p.shaftMeshPending
              ? 'Sweeping shafts…'
              : p.shaftMesh
                ? 'Regenerate shaft mesh'
                : 'Generate shaft mesh'}
          </ActionButton>
        }
        details={
          p.shaftMesh?.status === 'SUCCESS' ? (
            <ul className="flex flex-col gap-y-1">
              {(p.shaftMesh.shafts ?? []).map((sh) => (
                <li key={sh.shaftId} className="text-mute">
                  <div className="text-chalk-dim">
                    {sh.shaftId} · ⌀{sh.diameter.toFixed(1)} m ·{' '}
                    {sh.barrel
                      ? `${String(sh.barrel.ringCount)} rings · ${sh.barrel.triangleCount.toLocaleString()} tris · ${sh.barrel.topology.watertight && sh.barrel.topology.manifold ? tr('watertight') : tr('open')}`
                      : 'no barrel'}
                  </div>
                  <div className="break-words">
                    {sh.stationAccesses.length} drives ·{' '}
                    {sh.barrel ? `mesh volume Δ ${sh.barrel.volumeDifferencePct.toFixed(3)} %` : ''}
                  </div>
                </li>
              ))}
              {(p.shaftMesh.limitations ?? []).map((l) => (
                <li key={l} className="break-words text-[10px]">
                  {l}
                </li>
              ))}
            </ul>
          ) : null
        }
      />
    </>
  )
}

function TunnelSummary({ tunnel }: { tunnel: TunnelMeshReport }) {
  if (tunnel.status !== 'SUCCESS') return null
  const closed = tunnel.watertight && tunnel.manifold && tunnel.geometricallyClosed
  // Phase 20D.1: the emitted tube is open ONLY at its typed junction
  // apertures — a normal, connected state, not a defect
  const connected =
    tunnel.watertight &&
    tunnel.manifold &&
    tunnel.baseSweepGeometricallyClosed &&
    (tunnel.junctions?.removedTriangles ?? 0) > 0
  return (
    <>
      {tunnel.ringCount} rings · {tunnel.triangleCount?.toLocaleString() ?? '—'} tris ·{' '}
      {closed ? (
        <span className="text-lamp">{tr('watertight')}</span>
      ) : connected ? (
        <span className="text-lamp">
          junction-connected · {tunnel.junctions!.openedEndpointCount} apertures
        </span>
      ) : (
        <span className="text-danger">{tr('open')}</span>
      )}
    </>
  )
}

function NetworkView(p: DesignPanelBodyProps) {
  const { network, capabilityGraph } = p
  const nm = network?.metrics ?? null
  const advisory = network?.surfacePathAdvisory?.[0] ?? null
  const cm = capabilityGraph?.metrics ?? null
  const egress = capabilityGraph?.egressAdvisory ?? null
  return (
    <>
      <StageSlot stages={['NETWORK', 'CAPABILITY']}>
        <NoDesignNotice rampReady={p.rampReady} />
        <ErrorLine text={p.networkError} />
      </StageSlot>

      <WorkflowCard
        stage="NETWORK"
        title={tr('Mine network')}
        tone={artifactTone(network, p.networkPending)}
        info={tr(
          'Where connections exist: the mine as a graph of portals, ramp junctions, level entries, junctions, stope accesses and shaft nodes, joined by ramp, level-access, drift, crosscut and shaft edges. It answers connectivity and surface-egress questions and is the topology the schedule and the infrastructure planning build on. It is rebuilt from the authoritative centerlines rather than incrementally patched.',
        )}
        summary={
          nm && network?.validation ? (
            <>
              {nm.nodeCount} nodes · {nm.edgeCount} edges ·{' '}
              {network.validation.connected ? (
                <span className="text-lamp">{tr('connected')}</span>
              ) : (
                <span className="text-danger">{tr('split')}</span>
              )}
            </>
          ) : null
        }
        failure={network && network.status !== 'SUCCESS' ? network.failureReason : null}
        action={
          <ActionButton
            variant={nextActionVariant(network !== null, p.networkEnabled)}
            disabled={!p.networkEnabled}
            onClick={p.onGenerateNetwork}
          >
            {p.networkPending
              ? 'Building network…'
              : network
                ? tr('Rebuild network')
                : tr('Build network')}
          </ActionButton>
        }
        details={
          network ? (
            <Metrics
              rows={[
                nm ? { label: 'Ramps', value: `${nm.totalRampLength3d.toFixed(0)} m` } : null,
                nm
                  ? {
                      label: 'Drop from portal',
                      value: `${nm.verticalDropFromPortal.toFixed(0)} m`,
                    }
                  : null,
                advisory
                  ? {
                      label: 'Surface paths (advisory)',
                      value: `${String(Math.min(...advisory.perNode.map((e) => e.independentSurfacePaths)))} / ${String(advisory.requiredPaths)}`,
                    }
                  : null,
                nm?.shaftCount
                  ? {
                      label: 'Shafts',
                      value: `${nm.shaftCount} · ${nm.shaftStationCount ?? 0} stations`,
                    }
                  : null,
                nm?.shaftCount
                  ? {
                      label: 'Shaft length',
                      value: `${(nm.totalShaftLength3d ?? 0).toFixed(0)} m axis · ${(nm.totalShaftStationAccessLength3d ?? 0).toFixed(0)} m drives`,
                    }
                  : null,
              ]}
            />
          ) : null
        }
      />

      <WorkflowCard
        stage="CAPABILITY"
        title={tr('Capabilities')}
        tone={artifactTone(capabilityGraph, p.capabilityPending)}
        info="What each connection MAY be used for — personnel, haulage, ventilation path, utilities, emergency egress — as typed tags over the network's node and edge ids. It is a separate layer from the network's geometry and topology, and it is never a capacity: tonnes per hour, people per hour, airflow and hoist cycles are not modelled. Dual egress is reported as a design advisory only, never as regulatory compliance."
        summary={
          cm ? (
            <>
              {cm.edgeCount} edges classified · required paths {cm.requiredPathsSatisfiedCount}/
              {cm.requiredPathCount}
            </>
          ) : null
        }
        failure={
          capabilityGraph && capabilityGraph.status !== 'SUCCESS'
            ? capabilityGraph.failureReason
            : null
        }
        action={
          <ActionButton
            variant={nextActionVariant(capabilityGraph !== null, p.capabilityEnabled)}
            disabled={!p.capabilityEnabled}
            onClick={p.onGenerateCapabilityGraph}
          >
            {p.capabilityPending
              ? 'Assigning capabilities…'
              : capabilityGraph
                ? 'Rebuild capabilities'
                : 'Build capabilities'}
          </ActionButton>
        }
        details={
          capabilityGraph ? (
            <>
              {cm ? (
                <div className="mb-1 flex flex-wrap gap-x-3 text-mute">
                  {Object.entries(cm.edgesPerCapability).map(([cap, n]) => (
                    <span key={cap}>
                      {cap.toLowerCase().replace(/_/g, ' ')} {n}
                    </span>
                  ))}
                </div>
              ) : null}
              <Metrics
                rows={[
                  cm ? { label: 'Surface nodes', value: cm.surfaceNodeCount } : null,
                  egress
                    ? {
                        label: `Egress advisory (${egress.requiredRoutes} edge-disjoint)`,
                        value: `${egress.perNode.filter((e) => e.meetsCriterion).length} / ${egress.perNode.length} nodes`,
                      }
                    : null,
                  egress ? { label: 'Surface', value: egress.surfaceNodeIds.join(', ') } : null,
                ]}
              />
            </>
          ) : null
        }
      />
    </>
  )
}

function MiningView(p: DesignPanelBodyProps) {
  const { production, timeline, miningMethod } = p
  const tm = timeline?.metrics ?? null
  // the production KIND comes from the payload's own method when one exists,
  // else from the scenario's persisted method (both backend discriminators);
  // null = the active method has no production implementation
  const kind: ProductionKind | null = production
    ? productionKindOf(production)
    : (miningMethod?.productionKind ?? null)
  const implemented = miningMethod?.implementationStatus === 'IMPLEMENTED'
  const summary =
    production && production.status === 'SUCCESS' ? productionSummary(production) : null
  // acceptance A3: whether this method generates production for this orebody
  // is the backend's verdict; the cards say it BEFORE anything is asked for
  const support = miningMethod?.productionSupport ?? null
  const productionClosed = support !== null && !support.supported
  const closedNotice = productionSupportNotice(support)
  const choice = productionSupportChoice(support, p.productionSupportTable, (preset) =>
    presetLabel(preset as ScenarioPreset),
  )
  const scheduleNotice = dependentStageNotice(support, 'SCHEDULE')
  return (
    <>
      <StageSlot stages={['METHOD', 'PRODUCTION', 'SCHEDULE']}>
        <NoDesignNotice rampReady={p.rampReady} />
        <ErrorLine text={p.miningError} />
      </StageSlot>
      {miningMethod ? (
        <MiningMethodCard
          identity={p.scenarioIdentity}
          summary={miningMethod}
          pending={p.methodPending}
          enabled={p.methodEnabled}
          onApply={p.onApplyMethod}
          fillCycleOffer={p.fillCycleOffer ?? null}
          onFillCycleOfferTaken={p.onFillCycleOfferTaken}
        />
      ) : null}

      <WorkflowCard
        stage="PRODUCTION"
        title={tr('Production')}
        tone={artifactTone(production, p.productionPending)}
        info="The planned production volumes of the scenario's mining method — longhole stopes between adjacent levels, Cut & Fill lifts of cuts with their 1:1 backfills, or Room & Pillar rooms (heading and benches) with retained pillars — as orebody-aligned prisms the backend generated from the level development. Volume, tonnes and the grade proxy are deterministic planning quantities — never resources, reserves, a feasibility grade or a geotechnical pillar design."
        summary={summary}
        failure={production && production.status !== 'SUCCESS' ? production.failureReason : null}
        notice={
          closedNotice ? (
            <span data-testid="production-support-notice" data-code={support?.code}>
              {wordedText(closedNotice, tr)}
              {choice ? ` ${wordedText(choice, tr)}` : null}
            </span>
          ) : miningMethod && !implemented ? (
            `${miningMethod.displayName} production is not implemented in this version: no production geometry is generated and nothing is substituted from another method.`
          ) : null
        }
        action={
          <ActionButton
            variant={nextActionVariant(production !== null, p.productionEnabled)}
            disabled={!p.productionEnabled || !implemented || kind === null || productionClosed}
            onClick={p.onGenerateProduction}
          >
            {p.productionPending
              ? 'Generating…'
              : !implemented || kind === null
                ? 'Not implemented'
                : productionClosed
                  ? 'Not available for this orebody'
                  : PRODUCTION_ACTION[kind]}
          </ActionButton>
        }
        details={production ? <Metrics rows={productionRows(production)} /> : null}
      />

      <WorkflowCard
        stage="SCHEDULE"
        title={tr('Schedule')}
        tone={artifactTone(timeline, p.timelinePending)}
        info={tr(
          'An earliest-start baseline over a precedence-only task graph: each task starts when its dependencies end. There are no resource limits and no optimization, so it is a synthetic planning baseline — never a production forecast. It overlays temporal state on the existing geometry and owns no geometry itself.',
        )}
        summary={
          tm ? (
            <>
              {tm.taskCount} tasks · end day {tm.endDay.toFixed(0)}
            </>
          ) : null
        }
        failure={timeline && timeline.status !== 'SUCCESS' ? timeline.failureReason : null}
        notice={
          scheduleNotice ? (
            <span data-testid="schedule-support-notice">{wordedText(scheduleNotice, tr)}</span>
          ) : null
        }
        action={
          <ActionButton
            variant={nextActionVariant(timeline !== null, p.timelineEnabled)}
            disabled={!p.timelineEnabled}
            onClick={p.onGenerateTimeline}
          >
            {p.timelinePending
              ? 'Scheduling…'
              : timeline
                ? 'Reschedule development'
                : 'Schedule development'}
          </ActionButton>
        }
        details={
          timeline ? (
            <Metrics
              rows={[
                tm ? { label: 'Development tasks', value: tm.developmentTaskCount } : null,
                tm
                  ? {
                      label: `Production tasks (${kind ? PRODUCTION_UNIT_NOUN[kind] : 'production units'})`,
                      value: tm.productionTaskCount ?? tm.stopeTaskCount,
                    }
                  : null,
                tm
                  ? {
                      label: 'First stoping',
                      value:
                        tm.firstStopingDay !== null ? `day ${tm.firstStopingDay.toFixed(0)}` : '—',
                    }
                  : null,
                // E1 (rule 232): only a PANEL_LIFT_V2 schedule carries cycles
                tm && tm.fillCycleCount !== undefined
                  ? {
                      label: 'Fill cycles (one preparation and one cure each)',
                      value: tm.fillCycleCount,
                    }
                  : null,
              ]}
            />
          ) : null
        }
      />
    </>
  )
}

/** Detailed production numbers per kind — every value is a backend metric. */
function productionRows(
  production: ProductionPayload,
): ({ label: string; value: string } | null)[] {
  const m = production.metrics
  if (!m) return []
  const mm3 = (v: number) => `${(v / 1e6).toFixed(2)} Mm³`
  const mt = (v: number) => `${(v / 1e6).toFixed(2)} Mt`
  if (production.method === 'CUT_AND_FILL' && 'cutCount' in m) {
    return [
      { label: 'Cuts / backfills', value: `${m.cutCount} / ${m.backfillCount}` },
      { label: 'Blocks / panels', value: `${m.blockCount} / ${m.panelCount}` },
      { label: 'Lifts', value: `${m.liftCount} over ${m.levelIntervalCount} intervals` },
      {
        label: 'Cemented sill mats',
        value: `${m.cementedBackfillCount} (${mm3(m.cementedBackfillVolumeM3)})`,
      },
      { label: 'Rib pillars (retained)', value: `${m.ribPillarCount}` },
      { label: 'Mean lift height', value: `${m.actualMeanLiftHeight.toFixed(2)} m` },
      { label: 'Mean cut length', value: `${m.actualMeanCutLength.toFixed(2)} m` },
      { label: 'Mean panel length', value: `${m.actualMeanPanelLength.toFixed(2)} m` },
      { label: 'Geometric volume', value: mm3(m.totalGeometricVolumeM3) },
      { label: 'Tonnes (planning)', value: mt(m.totalTonnes) },
      { label: 'Grade proxy', value: m.weightedMeanGradeProxy?.toFixed(2) ?? '—' },
      ...fillCycleRows(production, m.cutCount),
    ]
  }
  if (production.method === 'ROOM_AND_PILLAR' && 'roomCount' in m) {
    return [
      { label: 'Rooms', value: `${m.roomCount}` },
      { label: 'Headings / benches', value: `${m.headingCount} / ${m.benchCount}` },
      { label: 'Pillars (retained)', value: `${m.pillarCount}` },
      { label: 'Mined volume', value: mm3(m.totalMinedVolumeM3) },
      { label: 'Pillar volume', value: mm3(m.totalPillarVolumeM3) },
      { label: 'Extraction fraction (geometric)', value: m.geometricExtractionFraction.toFixed(2) },
      { label: 'Tonnes (planning)', value: mt(m.totalMinedTonnes) },
      { label: 'Grade proxy', value: m.weightedMeanGradeProxy?.toFixed(2) ?? '—' },
    ]
  }
  if ('stopeCount' in m) {
    return [
      { label: 'Geometric volume', value: mm3(m.totalGeometricVolumeM3) },
      { label: 'Tonnes (planning)', value: mt(m.totalTonnes) },
      { label: 'Grade proxy', value: m.weightedMeanGradeProxy?.toFixed(2) ?? '—' },
    ]
  }
  return []
}

/**
 * E1 (rule 232) — the fill cycle the production was generated under: every
 * value is the backend's persisted `fillCyclePlan` (or its absence, which is
 * the per-cut cycle); nothing is grouped or counted here.
 */
function fillCycleRows(
  production: ProductionPayload,
  cutCount: number,
): { label: string; value: string }[] {
  if (production.method !== 'CUT_AND_FILL') return []
  const plan = production.fillCyclePlan
  if (!plan) {
    return [
      { label: 'Fill cycle', value: FILL_CYCLE_LABEL.PER_CUT_V1 },
      { label: 'Fill cycles', value: tr('{n} (one per cut)', { n: cutCount }) },
    ]
  }
  const sillCure = production.sequencing?.sillMatCureDays
  return [
    { label: 'Fill cycle', value: FILL_CYCLE_LABEL.PANEL_LIFT_V2 },
    {
      label: 'Fill cycles',
      value: tr('{n} for {cuts} cuts (up to {max} cuts per cycle)', {
        n: plan.cycleCount,
        cuts: cutCount,
        max: plan.maxCutsPerCycle,
      }),
    },
    {
      label: 'Longest cycle (strike)',
      value: tr('{actual} m of the declared {limit} m', {
        actual: plan.maxCycleStrikeLength.toFixed(2),
        limit: plan.maxCycleStrikeM,
      }),
    },
    {
      label: 'Largest cycle void',
      value: `${plan.maxCycleVolumeM3.toFixed(0)} m³`,
    },
    {
      label: 'Preparation per cycle',
      value: tr('{n} days', { n: plan.preparationDaysPerCycle }),
    },
    {
      label: 'Cure by fill class',
      value: tr('{cemented} cemented (sill mat cure {days} days) · {plain} plain (backfill cure)', {
        cemented: plan.cementedCycleCount,
        days: sillCure ?? '—',
        plain: plan.cycleCount - plan.cementedCycleCount,
      }),
    },
  ]
}

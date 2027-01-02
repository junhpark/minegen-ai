import { Component, Suspense, useEffect, useMemo, useRef, type ReactNode } from 'react'
import { useFrame } from '@react-three/fiber'
import { useGLTF } from '@react-three/drei'
import {
  AnimationMixer,
  type AnimationAction,
  type BufferGeometry,
  type Material,
  Mesh,
  MeshBasicMaterial,
  type MeshStandardMaterial,
  type Object3D,
  ShaderChunk,
  type WebGLProgramParametersWithUniforms,
} from 'three'
import { clone as cloneSkinned } from 'three/examples/jsm/utils/SkeletonUtils.js'
import { PersonAvatar, TruckAvatar } from './avatars'
import { approach, gaitFor, wheelTurn, type AvatarMotion } from './avatarMotion'
import { GHOST_OPACITY } from './cameraView'
import {
  CAB_GLASS_NODE,
  CAB_NODE,
  MINER_MODEL_URL,
  VEHICLE_MODEL_URLS,
  WHEEL_NODE,
} from './avatarAssets'
import type { VehiclePreset } from './vehicle'

/**
 * Modelled avatars: a rigged miner and one dump truck per vehicle preset.
 *
 * The GLBs are same-origin static assets of the walkthrough chunk, in the body
 * convention of `avatars.tsx` except for the origin: +Y up, −Z forward, origin
 * ON THE FLOOR under the collider centre (the components shift it by half the
 * body height). Their envelope never exceeds the collider (`avatarModels.test.ts`
 * measures the files). Generic designs on the planning dimensions — never a
 * product model. Presentation only: the kinematic body, collider, spawn, chase
 * line and cab eye are untouched.
 *
 * The procedural avatars stay as the fallback: drawn while a GLB loads and
 * when it cannot be fetched, so Walk never depends on an asset.
 */

/** time constant of the gait cross-fade, s */
const GAIT_FADE_S = 0.12
/** the ghost's silhouette: grazing faces approach this opacity */
const GHOST_RIM_OPACITY = 0.8
/** lamps stay readable on the ghost */
const GHOST_LAMP_OPACITY = 0.95

/**
 * The body's own headlamp beam never lights the body that carries it. The beam
 * (`WalkthroughHeadlamp`, the walkthrough's only spot light) leaves the lamp
 * point without shadows, so a limb or a leaning back just ahead of it would
 * blow out to the lamp colour from a few centimetres. The avatar's materials
 * therefore skip spot lights; the camera fill and the ambient light them.
 */
function skipOwnBeam(shader: WebGLProgramParametersWithUniforms): void {
  shader.fragmentShader = shader.fragmentShader.replace(
    '#include <lights_fragment_begin>',
    ShaderChunk.lights_fragment_begin.replaceAll('NUM_SPOT_LIGHTS', '0'),
  )
}

class ModelBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { failed: boolean }
> {
  override state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  override render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}

function MinerModel({
  bodyHeightM,
  motion,
}: {
  bodyHeightM: number
  motion: { current: AvatarMotion }
}) {
  const gltf = useGLTF(MINER_MODEL_URL)
  const miner = useMemo(() => {
    const root = cloneSkinned(gltf.scene)
    const materials: Material[] = []
    root.traverse((o) => {
      o.frustumCulled = false // the skinned bounds are those of the rest pose
      if (!(o instanceof Mesh)) return
      const mesh = o as Mesh<BufferGeometry, Material>
      mesh.material = mesh.material.clone()
      mesh.material.onBeforeCompile = skipOwnBeam
      mesh.material.customProgramCacheKey = () => 'minegen-no-own-beam'
      materials.push(mesh.material)
    })
    const mixer = new AnimationMixer(root)
    const action = (name: string): AnimationAction => {
      const clip = gltf.animations.find((a) => a.name === name)
      if (!clip) throw new Error(`miner.glb has no clip ${name}`)
      const a = mixer.clipAction(clip)
      a.setEffectiveWeight(name === 'Idle' ? 1 : 0)
      return a.play()
    }
    return {
      root,
      mixer,
      materials,
      idle: action('Idle'),
      walk: action('Walk'),
      run: action('Run'),
    }
  }, [gltf])
  useEffect(
    () => () => {
      miner.mixer.stopAllAction()
      miner.mixer.uncacheRoot(miner.root)
      for (const m of miner.materials) m.dispose() // textures stay cached
    },
    [miner],
  )
  useFrame((_, dt) => {
    const gait = gaitFor(motion.current.speedMps)
    const k = approach(dt, GAIT_FADE_S)
    const fade = (a: AnimationAction, target: number) =>
      a.setEffectiveWeight(a.getEffectiveWeight() + (target - a.getEffectiveWeight()) * k)
    fade(miner.idle, gait.idle)
    fade(miner.walk, gait.walk)
    fade(miner.run, gait.run)
    miner.walk.setEffectiveTimeScale(gait.walkRate)
    miner.run.setEffectiveTimeScale(gait.runRate)
    miner.mixer.update(dt)
  })
  return <primitive object={miner.root} position={[0, -bodyHeightM / 2, 0]} />
}

/** Depth-only pass drawn before the ghost colour: the translucent body shows
 * its nearest surface once instead of every overlapping part. */
const GHOST_DEPTH = new MeshBasicMaterial({ colorWrite: false, transparent: true })

/** Translucent variant of a model material; grazing faces stay denser so the
 * body keeps a legible outline at `GHOST_OPACITY`. */
function ghostMaterial(source: MeshStandardMaterial): MeshStandardMaterial {
  const m = source.clone()
  const lamp = source.emissive.getHex() !== 0
  m.transparent = true
  m.depthWrite = false
  m.opacity = lamp ? GHOST_LAMP_OPACITY : GHOST_OPACITY
  if (!lamp) {
    m.onBeforeCompile = (shader) => {
      skipOwnBeam(shader)
      shader.fragmentShader = shader.fragmentShader.replace(
        '#include <opaque_fragment>',
        `#include <opaque_fragment>
        float ghostRim = 1.0 - abs(dot(normalize(vNormal), normalize(vViewPosition)));
        gl_FragColor.a = mix(gl_FragColor.a, ${GHOST_RIM_OPACITY.toFixed(2)}, ghostRim * ghostRim * ghostRim);`,
      )
    }
    m.customProgramCacheKey = () => 'minegen-ghost-rim'
  }
  return m
}

interface TruckInstance {
  root: Object3D
  cab: Object3D[]
  wheels: Object3D[]
  dispose: () => void
}

function instantiateTruck(source: Object3D, ghost: boolean): TruckInstance {
  const root = source.clone(true)
  const cab: Object3D[] = []
  const wheels: Object3D[] = []
  const meshes: Mesh<BufferGeometry, Material>[] = []
  root.traverse((o) => {
    if (WHEEL_NODE.test(o.name)) wheels.push(o)
    if (o instanceof Mesh) meshes.push(o as Mesh<BufferGeometry, Material>)
  })
  // the cab glass adds nothing to a translucent body
  if (ghost) root.getObjectByName(CAB_GLASS_NODE)?.removeFromParent()
  for (const name of [CAB_NODE, CAB_GLASS_NODE]) {
    const o = root.getObjectByName(name)
    if (o) cab.push(o)
  }
  const cloned = new Map<Material, MeshStandardMaterial>()
  if (ghost) {
    for (const mesh of meshes) {
      const original = mesh.material as MeshStandardMaterial
      let g = cloned.get(original)
      if (!g) {
        g = ghostMaterial(original)
        cloned.set(original, g)
      }
      mesh.material = g
      mesh.renderOrder = 2
      const depth = new Mesh(mesh.geometry, GHOST_DEPTH)
      depth.renderOrder = 1
      mesh.add(depth)
    }
  }
  return {
    root,
    cab,
    wheels,
    dispose: () => cloned.forEach((m) => m.dispose()), // geometry / textures stay cached
  }
}

function TruckModel({
  preset,
  ghost,
  cabVisible,
  motion,
}: {
  preset: VehiclePreset
  ghost: boolean
  cabVisible: boolean
  motion: { current: AvatarMotion }
}) {
  const gltf = useGLTF(VEHICLE_MODEL_URLS[preset.id])
  const truck = useMemo(() => instantiateTruck(gltf.scene, ghost), [gltf, ghost])
  useEffect(() => () => truck.dispose(), [truck])
  useEffect(() => {
    for (const o of truck.cab) o.visible = cabVisible
  }, [truck, cabVisible])
  const turn = useRef(0)
  useFrame((_, dt) => {
    turn.current =
      (turn.current + wheelTurn(motion.current.forwardMps, dt, preset.wheelRadiusM)) % (2 * Math.PI)
    for (const w of truck.wheels) w.rotation.x = turn.current
  })
  return <primitive object={truck.root} position={[0, -preset.heightM / 2, 0]} />
}

/** The miner (rigged model, procedural fallback), origin at the body centre. */
export function MinerAvatar(props: { bodyHeightM: number; motion: { current: AvatarMotion } }) {
  const fallback = <PersonAvatar bodyHeightM={props.bodyHeightM} />
  return (
    <ModelBoundary fallback={fallback}>
      <Suspense fallback={fallback}>
        <MinerModel {...props} />
      </Suspense>
    </ModelBoundary>
  )
}

/** The preset's truck (model, procedural fallback), origin at the body centre. */
export function VehicleAvatar(props: {
  preset: VehiclePreset
  ghost: boolean
  cabVisible: boolean
  motion: { current: AvatarMotion }
}) {
  const { preset, ghost, cabVisible } = props
  const fallback = <TruckAvatar preset={preset} ghost={ghost} cabVisible={cabVisible} />
  return (
    <ModelBoundary key={preset.id} fallback={fallback}>
      <Suspense fallback={fallback}>
        <TruckModel {...props} />
      </Suspense>
    </ModelBoundary>
  )
}

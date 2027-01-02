import { useEffect, useState } from 'react'
import { type IUniform, TextureLoader } from 'three'
import { useScenarioStore } from '@/stores/scenarioStore'
import {
  installRockSurface,
  prepareRockTexture,
  ROCK_TEXTURE_KEYS,
  rockSurfaceUniforms,
  type RockTextureKey,
  type RockTextures,
} from './rockSurface'
import { CAP_MATERIAL, TUNNEL_MATERIAL } from './tunnelMaterials'
import wallAlbedo from './textures/wall-albedo.webp?url'
import wallNormal from './textures/wall-normal.webp?url'
import wallOrh from './textures/wall-orh.webp?url'
import floorAlbedo from './textures/floor-albedo.webp?url'
import floorNormal from './textures/floor-normal.webp?url'
import floorOrh from './textures/floor-orh.webp?url'
import detail from './textures/rock-detail.webp?url'

const URLS: Readonly<Record<RockTextureKey, string>> = {
  wallAlbedo,
  wallNormal,
  wallOrh,
  floorAlbedo,
  floorNormal,
  floorOrh,
  detail,
}

/** one download per page; a failed one is asked for again on the next entry */
let pending: Promise<RockTextures> | null = null
function loadRockTextures(): Promise<RockTextures> {
  if (pending) return pending
  const loader = new TextureLoader()
  const load = Promise.all(
    ROCK_TEXTURE_KEYS.map(
      async (key) => [key, prepareRockTexture(key, await loader.loadAsync(URLS[key]))] as const,
    ),
  ).then((entries) => Object.fromEntries(entries) as RockTextures)
  load.catch(() => {
    pending = null
  })
  pending = load
  return load
}

/**
 * The rock surface for as long as Walk is mounted (`rockSurface.ts`). The
 * shared tunnel material keeps the canvas texture until every image is in and
 * goes back to it on leaving; GPU copies are released then, the decoded images
 * stay for the next entry. Without a tunnel profile, or when an image cannot
 * be fetched, Walk simply keeps the canvas texture. Returns the uniforms while
 * the surface is installed (the relief around the viewer shares them).
 */
export function useRockSurface(): Record<string, IUniform> | null {
  const [installed, setInstalled] = useState<Record<string, IUniform> | null>(null)
  const seed = useScenarioStore((s) => s.scenario?.seed ?? 1)
  const widthM = useScenarioStore((s) => s.scenario?.ramp.tunnelWidth ?? 0)
  const heightM = useScenarioStore((s) => s.scenario?.ramp.tunnelHeight ?? 0)
  const wallHeightM = useScenarioStore((s) => s.scenario?.tunnelProfile.wallHeight ?? 0)
  useEffect(() => {
    if (!(widthM > 0 && wallHeightM > 0 && heightM > wallHeightM)) return
    let undo: (() => void) | null = null
    let left = false
    loadRockTextures().then(
      (textures) => {
        if (left) return
        const uniforms = rockSurfaceUniforms(textures, seed, { widthM, heightM, wallHeightM })
        const restore = [
          installRockSurface(TUNNEL_MATERIAL, uniforms),
          installRockSurface(CAP_MATERIAL, uniforms, 'FACE'),
        ]
        setInstalled(uniforms)
        undo = () => {
          setInstalled(null)
          for (const undoOne of restore) undoOne()
          for (const key of ROCK_TEXTURE_KEYS) textures[key].dispose()
        }
      },
      (error: unknown) =>
        console.warn('rock surface not loaded; keeping the canvas texture', error),
    )
    return () => {
      left = true
      undo?.()
    }
  }, [seed, widthM, heightM, wallHeightM])
  return installed
}

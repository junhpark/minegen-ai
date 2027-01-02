import { readdirSync, statSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { MeshStandardMaterial, ShaderLib, type Texture, type Vector4 } from 'three'
import {
  createReliefMaterial,
  DEFAULT_ROCK_LOOK,
  drivePerimeter,
  installRockSurface,
  patchRockShader,
  prepareRockTexture,
  ROCK_TEXTURE_KEYS,
  rockSurfaceUniforms,
  type RockTextures,
} from './rockSurface'

const DEFAULT_DRIVE = { widthM: 5, heightM: 5, wallHeightM: 2.5 }
const textures = Object.fromEntries(
  ROCK_TEXTURE_KEYS.map((k) => [k, { name: k } as unknown as Texture]),
) as RockTextures
const physical = () => ({
  uniforms: {},
  vertexShader: ShaderLib.physical.vertexShader,
  fragmentShader: ShaderLib.physical.fragmentShader,
})

describe('rock surface layout (Phase 06 UV contract)', () => {
  it('the default 5 × 5 m drive starts its floor at u = 0.72', () => {
    const d = drivePerimeter(DEFAULT_DRIVE)
    expect(d.perimeterM).toBeCloseTo(5 + 5 + 2.5 * Math.PI, 9)
    expect(d.floorStartU).toBeCloseTo(0.72, 3)
  })

  it('flat and tall crowns follow R = (a² + rise²) / 2·rise', () => {
    // flat: a = 3, rise = 1 → R = 5, half angle asin(0.6)
    expect(drivePerimeter({ widthM: 6, heightM: 4, wallHeightM: 3 }).perimeterM).toBeCloseTo(
      12 + 10 * Math.asin(0.6),
      9,
    )
    // tall: a = 2, rise = 4 → R = 2.5, the arc runs past the semicircle
    expect(drivePerimeter({ widthM: 4, heightM: 6, wallHeightM: 2 }).perimeterM).toBeCloseTo(
      8 + 5 * (Math.PI - Math.asin(0.8)),
      9,
    )
  })

  it('same seed → same placement, another seed → another one', () => {
    const offset = (seed: number) =>
      (rockSurfaceUniforms(textures, seed, DEFAULT_DRIVE).uRockDrive!.value as Vector4).w
    expect(offset(42)).toBe(offset(42))
    expect(offset(43)).not.toBe(offset(42))
  })
})

describe('rock surface program', () => {
  it('finds every three.js chunk it replaces and wires its uniforms', () => {
    const shader = physical()
    const uniforms = rockSurfaceUniforms(textures, 1, DEFAULT_DRIVE)
    patchRockShader(shader, uniforms)
    expect(shader.uniforms).toMatchObject(uniforms)
    for (const name of Object.keys(uniforms)) expect(shader.fragmentShader).toContain(name)
    expect(shader.vertexShader).toContain('vRockUv = uv;')
    expect(shader.fragmentShader).not.toContain('#include <map_fragment>')
  })

  it('tubes, uneven walls and end faces are three variants of one program', () => {
    const uniforms = rockSurfaceUniforms(textures, 1, DEFAULT_DRIVE)
    for (const role of ['TUBE', 'RELIEF', 'FACE'] as const) {
      const shader = physical()
      patchRockShader(shader, uniforms, role)
      expect(shader.vertexShader.startsWith(`#define ROCK_${role}\n`)).toBe(true)
      expect(shader.fragmentShader.startsWith(`#define ROCK_${role}\n`)).toBe(true)
    }
    const keys = [new MeshStandardMaterial(), new MeshStandardMaterial()].map((m, i) => {
      installRockSurface(m, uniforms, i ? 'FACE' : 'TUBE')
      return m.customProgramCacheKey()
    })
    expect(new Set([...keys, createReliefMaterial(uniforms).customProgramCacheKey()]).size).toBe(3)
    // until the walls around the viewer are cut, the emitted mesh draws them all
    expect(uniforms.uReliefReach!.value).toBe(0)
  })

  it('a renamed chunk fails loudly instead of drawing a half-patched wall', () => {
    const shader = { ...physical(), fragmentShader: 'void main() {}' }
    expect(() => patchRockShader(shader, {})).toThrow(/shader chunk missing/)
  })

  it('undo leaves the shared material as it was', () => {
    const material = new MeshStandardMaterial()
    const key = material.customProgramCacheKey()
    const undo = installRockSurface(material, rockSurfaceUniforms(textures, 1, DEFAULT_DRIVE))
    expect(material.customProgramCacheKey()).not.toBe(key)
    undo()
    // the overrides are gone: the prototype's methods apply again
    expect(Object.keys(material)).not.toContain('onBeforeCompile')
    expect(Object.keys(material)).not.toContain('customProgramCacheKey')
    expect(material.customProgramCacheKey()).toBe(key)
  })

  it('image rows run along +v and only the colour maps are sRGB', () => {
    const t = () => ({ flipY: true, colorSpace: '' }) as unknown as Texture
    expect(prepareRockTexture('wallNormal', t())).toMatchObject({ flipY: false, colorSpace: '' })
    expect(prepareRockTexture('floorAlbedo', t()).colorSpace).toBe('srgb')
  })
})

it('the texture set stays light and the default look in range', () => {
  const dir = fileURLToPath(new URL('./textures/', import.meta.url))
  const files = readdirSync(dir)
  expect(files).toHaveLength(ROCK_TEXTURE_KEYS.length)
  expect(files.reduce((n, f) => n + statSync(dir + f).size, 0)).toBeLessThan(4_000_000)
  for (const v of [DEFAULT_ROCK_LOOK.wetness, DEFAULT_ROCK_LOOK.tracks]) {
    expect(v).toBeGreaterThanOrEqual(0)
    expect(v).toBeLessThanOrEqual(1)
  }
})

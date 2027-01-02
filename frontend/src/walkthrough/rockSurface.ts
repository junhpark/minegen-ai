/**
 * Rock surface of the walked excavation: blast-broken walls and a trodden
 * haulage floor, drawn by the SHARED tunnel material while Walk is mounted.
 * Around the viewer the walls are also pushed out by the same height map
 * (`rockRelief.ts`, `RockReliefLayer.tsx`), so what looks uneven is uneven.
 *
 * VISUAL ONLY — generated surfaces, not mapped discontinuities, DFN, RMR, a
 * scan, measured overbreak or any geological claim; water stains are
 * decoration, not inflow. The excavation meshes, colliders and the backend UVs
 * are untouched: the surface is laid out in METRES from the Phase 06 UV
 * contract (u = perimeter fraction with the floor last, v = chainage in
 * metres), so a tile has the same size on every profile. The scenario seed
 * offsets it: same scenario, same appearance.
 *
 * ORBIT / 4D keep the canvas texture (`rockTexture.ts`) and its readability
 * tuning (20B.3); `installRockSurface` returns the undo.
 */
import {
  DoubleSide,
  type IUniform,
  MeshStandardMaterial,
  RepeatWrapping,
  SRGBColorSpace,
  type Texture,
  Vector3,
  Vector4,
  type WebGLProgramParametersWithUniforms,
} from 'three'
import { mulberry32 } from './rockTexture'

export interface RockLook {
  /** share of the walls that looks wet, 0..1 */
  wetness: number
  /** how far the walls are broken out, 0 = smooth drive, 1 = up to WALL_RELIEF_M */
  relief: number
  /** wheel tracks worn into the floor, 0..1 */
  tracks: number
  /** overall brightness of the rock */
  gain: number
}
export const DEFAULT_ROCK_LOOK: RockLook = { wetness: 0.5, relief: 0.8, tracks: 0.7, gain: 1.05 }

/** metres covered by one repeat of the wall / floor textures */
export const WALL_TILE_M = 8
export const FLOOR_TILE_M = 2.5
export const DETAIL_TILE_M = 0.7
/** metres between the lowest and the highest point of the wall height map */
export const WALL_RELIEF_M = 0.6
/** the drive flares toward the end of each blast round by up to this much */
export const ROUND_FLARE_M = 0.12
/** height counts this much more than plan distance in the relief's reach: a
 * ramp is seen along its whole length, the next level never */
export const REACH_HEIGHT_WEIGHT = 3
/** mip level of the wall height map that matches the relief mesh (≈ 0.15 m) */
const RELIEF_LOD = 5.2

/** wall, floor × albedo (sRGB), normal, ORH (occlusion, roughness, height);
 * detail = grain seen from close by (normal x y, tint) */
export const ROCK_TEXTURE_KEYS = [
  'wallAlbedo',
  'wallNormal',
  'wallOrh',
  'floorAlbedo',
  'floorNormal',
  'floorOrh',
  'detail',
] as const
export type RockTextureKey = (typeof ROCK_TEXTURE_KEYS)[number]
export type RockTextures = Record<RockTextureKey, Texture>

/** Row j of the image is v = j (flipY off), so the normal map's green axis
 * points along +v, the chainage direction. */
export function prepareRockTexture(key: RockTextureKey, texture: Texture): Texture {
  texture.wrapS = RepeatWrapping
  texture.wrapT = RepeatWrapping
  texture.flipY = false
  texture.anisotropy = 8
  if (key.endsWith('Albedo')) texture.colorSpace = SRGBColorSpace
  return texture
}

export interface DriveProfile {
  widthM: number
  heightM: number
  wallHeightM: number
}

/** Perimeter (m) of the horseshoe and the u at which its floor starts — the
 * arithmetic of `design/profile.py` (circular crown over vertical walls). */
export function drivePerimeter({ widthM, heightM, wallHeightM }: DriveProfile): {
  perimeterM: number
  floorStartU: number
} {
  const a = widthM / 2
  const rise = heightM - wallHeightM
  const radius = (a * a + rise * rise) / (2 * rise)
  const half = Math.asin(Math.min(1, a / radius))
  const arc = 2 * radius * (rise > radius ? Math.PI - half : half)
  const perimeterM = widthM + 2 * wallHeightM + arc
  return { perimeterM, floorStartU: 1 - widthM / perimeterM }
}

const NOISE = /* glsl */ `
uniform sampler2D uWallOrh;
uniform vec4 uRockDrive; // perimeter m, floor start u, floor width m, seed offset m
uniform vec4 uRockLook;  // wetness, relief, tracks, gain
uniform vec3 uReliefCentre; // world; inside uReliefReach the relief mesh draws the walls
uniform float uReliefReach; // m
#ifdef ROCK_RELIEF
varying float vApron; // 1 on the floor carried on under the walls
#endif
#ifdef ROCK_FACE
varying vec3 vFaced; // world normal of the plane
#endif
#ifdef ROCK_TUBE
varying float vDown; // 1 on the emitted floor: what faces down, away from the void
#endif
varying vec2 vRockUv;
varying vec3 vRockWorld; // on the design profile, before the wall is pushed out
varying vec3 vRockEye;

float rkHash(vec2 p) {
  vec3 q = fract(vec3(p.xyx) * 0.1031);
  q += dot(q, q.yzx + 33.33);
  return fract((q.x + q.y) * q.z);
}
float rkNoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = p - i;
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(rkHash(i), rkHash(i + vec2(1.0, 0.0)), f.x),
             mix(rkHash(i + vec2(0.0, 1.0)), rkHash(i + vec2(1.0, 1.0)), f.x), f.y);
}
// Two differently placed copies of a tile, chosen by a slow noise: the repeat
// never lines up into a pattern. xy, zw = their offsets, returned = blend 0..1.
float rkPlace(float pick, out vec4 places) {
  float k = pick * 7.0;
  float i = floor(k);
  places = vec4(fract(sin(vec2(3.1, 7.7) * i) * 43.7), fract(sin(vec2(3.1, 7.7) * (i + 1.0)) * 43.7));
  return k - i;
}
float rkPick(vec2 q) { return rkNoise(q * 0.16 + 11.0); }
float rkAway(vec3 world) { return length((world - uReliefCentre) * vec3(1.0, ${REACH_HEIGHT_WEIGHT.toFixed(1)}, 1.0)); }
// How far a blast round has opened at q: the holes lean outward, so the drive
// widens over some 3.6 m and steps back where the next round starts.
float rkFlare(vec2 q) {
  float k = (q.y + 1.7 * (rkNoise(vec2(q.x * 0.55, q.y * 0.30)) - 0.5)) / 3.6;
  float t = fract(k);
  return ${ROUND_FLARE_M.toFixed(2)} * (0.35 + 0.65 * rkHash(vec2(floor(k), 17.0))) * t * (1.0 - smoothstep(0.90, 1.0, t));
}`

const VERTEX_PARS = /* glsl */ `
#ifdef ROCK_RELIEF
attribute float reliefHold;
attribute vec3 reliefShift;
#endif${NOISE}
// metres the wall is broken out beyond the design profile, always >= 0
float rkBreak(vec2 q) {
  vec4 at;
  float b = rkPlace(rkPick(q), at);
  vec2 st = q / ${WALL_TILE_M.toFixed(1)};
  float ha = textureLod(uWallOrh, st + at.xy, ${RELIEF_LOD.toFixed(1)}).b;
  float hb = textureLod(uWallOrh, st + at.zw, ${RELIEF_LOD.toFixed(1)}).b;
  float h = mix(ha, hb, smoothstep(0.35, 0.65, b + 0.5 * (hb - ha)));
  return uRockLook.y * (${WALL_RELIEF_M.toFixed(2)} * (1.0 - h) + rkFlare(q));
}`

const VERTEX_MAIN = /* glsl */ `
#include <begin_vertex>
{
  vRockUv = uv;
#ifdef ROCK_FACE
  vFaced = mat3(modelMatrix) * normal;
#endif
#ifdef ROCK_TUBE
  vDown = step(0.7, -(mat3(modelMatrix) * normal).y);
#endif
  vec4 rockWorld = modelMatrix * vec4(position, 1.0);
  vRockWorld = rockWorld.xyz;
  vRockEye = (viewMatrix * rockWorld).xyz;
#ifdef ROCK_RELIEF
  float edge = rkAway(rockWorld.xyz) / max(uReliefReach, 0.001);
  float keep = 1.0 - smoothstep(0.80, 0.98, edge);
  vApron = step(reliefHold, -0.5);
  transformed += keep * step(0.001, uRockLook.y) * reliefShift;
  if (keep * reliefHold > 0.0) transformed += normalize(normal) * keep * reliefHold * rkBreak(vec2(uv.x * uRockDrive.x, uv.y) + uRockDrive.w);
#endif
}`

const FRAGMENT_PARS = /* glsl */ `
uniform sampler2D uWallAlbedo;
uniform sampler2D uWallNormal;
uniform sampler2D uFloorAlbedo;
uniform sampler2D uFloorNormal;
uniform sampler2D uFloorOrh;
uniform sampler2D uDetail;${NOISE}
vec3 rockNormal = vec3(0.0, 0.0, 1.0);
float rockRoughness = 0.9;
float rockAo = 1.0;
vec2 rockAt = vec2(0.0); // where on the rock, m

float rkFbm(vec2 p) {
  return 0.55 * rkNoise(p) + 0.29 * rkNoise(p * 2.03 + 7.1) + 0.16 * rkNoise(p * 4.1 + 3.7);
}

struct RockTap { vec3 albedo; vec3 normal; vec3 orh; };

// The two copies are joined along their relief.
RockTap rkTap(sampler2D albedo, sampler2D normalTex, sampler2D orh, vec2 st, vec2 dx, vec2 dy, float pick) {
  vec4 at;
  float k = rkPlace(pick, at);
  vec2 a = st + at.xy;
  vec2 b = st + at.zw;
  vec3 oa = textureGrad(orh, a, dx, dy).rgb;
  vec3 ob = textureGrad(orh, b, dx, dy).rgb;
  float w = smoothstep(0.35, 0.65, k + 0.5 * (ob.b - oa.b));
  RockTap t;
  t.albedo = mix(textureGrad(albedo, a, dx, dy).rgb, textureGrad(albedo, b, dx, dy).rgb, w);
  t.normal = mix(textureGrad(normalTex, a, dx, dy).rgb, textureGrad(normalTex, b, dx, dy).rgb, w) * 2.0 - 1.0;
  t.orh = mix(oa, ob, w);
  return t;
}
mat3 rkTangentFrame(vec3 eye, vec3 n, vec2 p) {
  vec3 q0 = dFdx(eye);
  vec3 q1 = dFdy(eye);
  vec2 s0 = dFdx(p);
  vec2 s1 = dFdy(p);
  vec3 q1p = cross(q1, n);
  vec3 q0p = cross(n, q0);
  vec3 t = q1p * s0.x + q0p * s1.x;
  vec3 b = q1p * s0.y + q0p * s1.y;
  float d = max(dot(t, t), dot(b, b));
  float s = d == 0.0 ? 0.0 : inversesqrt(d);
  return mat3(t * s, b * s, n);
}`

// Inside the relief's reach its mesh draws the walls and this one only the
// floor; both test the same undisplaced position, so they meet without a gap.
const WHO_DRAWS = /* glsl */ `
#include <clipping_planes_fragment>
{
  float reach = rkAway(vRockWorld) - uReliefReach;
#ifdef ROCK_RELIEF
  if (reach >= 0.0) discard;
#elif defined(ROCK_TUBE)
  if (reach < 0.0 && vDown < 0.001 && vRockUv.x < uRockDrive.y) discard;
#endif
}`

const SURFACE = /* glsl */ `
{
  float perimeter = uRockDrive.x;
  float floorU = uRockDrive.y;
  float width = uRockDrive.z;
#ifdef ROCK_FACE
  // the end of a heading has no drive UVs: upright metres on its own plane
  vec3 faced = normalize(vFaced);
  vec3 level = abs(faced.y) > 0.9 ? vec3(1.0, 0.0, 0.0) : normalize(vec3(faced.z, 0.0, -faced.x));
  rockAt = vec2(vRockWorld.y, dot(vRockWorld, level));
#else
  rockAt = vec2(vRockUv.x * perimeter, vRockUv.y); // metres around, metres along
#endif
  vec2 m = rockAt;
  // One footprint for both directions: seen along the drive, detail finer than
  // the longer side of a pixel would only survive as streaks around the profile.
  vec2 dm0 = dFdx(m);
  vec2 dm1 = dFdy(m);
  float print = 0.7 * max(length(dm0), length(dm1));
  dm0 = vec2(print, 0.0);
  dm1 = vec2(0.0, print);
  float away = length(vViewPosition);
  vec2 q = m + uRockDrive.w;
#if defined(ROCK_RELIEF)
  float onFloor = vApron;
#elif defined(ROCK_FACE)
  float onFloor = 0.0;
#else
  float onFloor = max(step(0.001, vDown), step(floorU, vRockUv.x));
#endif
  // height above the floor along the wall, and the floor coordinate carried on past its edge
  float rightFoot = vRockUv.x * perimeter;
  float leftFoot = (floorU - vRockUv.x) * perimeter;
#ifdef ROCK_FACE
  float foot = 9.0;
#else
  float foot = min(rightFoot, leftFoot);
#endif
  float across = onFloor > 0.5 ? (vRockUv.x - floorU) * perimeter : (rightFoot < leftFoot ? width + rightFoot : -leftFoot);
  float rubble = rkFbm(vec2(q.y * 1.9, 4.0 + across * 2.3));
  float toe = (1.0 - onFloor) * (1.0 - smoothstep(0.10, 0.75, foot + (rubble - 0.5) * 0.7)); // mud splashed up the wall
  float macro = rkFbm(q * 0.23);
  float gain = uRockLook.w * mix(0.80, 1.18, macro);

  vec3 albedo = vec3(0.0);
  vec3 nrm = vec3(0.0);
  vec3 orh = vec3(0.0);
  float wet = 0.0;
  if (onFloor < 0.5) {
    RockTap wall = rkTap(uWallAlbedo, uWallNormal, uWallOrh, q / ${WALL_TILE_M.toFixed(1)}, dm0 / ${WALL_TILE_M.toFixed(1)}, dm1 / ${WALL_TILE_M.toFixed(1)}, rkPick(q));
    // seepage runs down the wall in bands, stronger in the hollows
    float band = rkFbm(vec2(q.y * 0.42, q.x * 0.07 + 5.0));
    float patchy = rkFbm(q * vec2(0.55, 1.3) + 31.0);
    float lvl = mix(0.80, 0.26, uRockLook.x);
    wet = smoothstep(lvl, lvl + 0.16, band * 0.72 + patchy * 0.34 - 0.10 * wall.orh.b) * step(0.001, uRockLook.x);
    albedo = wall.albedo;
    nrm = wall.normal;
    vec2 flare = vec2(rkFlare(q + vec2(0.05, 0.0)), rkFlare(q + vec2(0.0, 0.05))) - rkFlare(q);
    nrm.xy = (nrm.xy + nrm.z * flare * 20.0) * uRockLook.y * mix(0.9, 0.55, smoothstep(4.0, 30.0, away));
    orh = wall.orh;
    orh.g = mix(orh.g, 0.34 - 0.16 * wall.orh.b, wet * 0.95);
    albedo *= mix(vec3(1.0), vec3(0.34, 0.37, 0.41), wet);
    albedo = mix(albedo, vec3(0.150, 0.118, 0.090) * (0.7 + 0.6 * rubble), 0.62 * toe);
  } else {
    vec2 fq = vec2(across, q.y);
    RockTap f = rkTap(uFloorAlbedo, uFloorNormal, uFloorOrh, fq / ${FLOOR_TILE_M.toFixed(1)}, dm0 / ${FLOOR_TILE_M.toFixed(1)}, dm1 / ${FLOOR_TILE_M.toFixed(1)}, rkNoise(fq * 0.45 + 23.0));
    // two wheel tracks: fines pressed flat, damp where the ground is low
    float x = abs(across - width * 0.5 + 0.22 * (rkNoise(vec2(q.y * 0.16, 2.0)) - 0.5));
    float track = (1.0 - smoothstep(0.16, 0.46, abs(x - 1.05) + 0.12 * (rubble - 0.5))) * uRockLook.z;
    float puddle = smoothstep(0.66, 0.73, rkFbm(vec2(fq.x * 1.1, q.y * 0.45) + 61.0) + 0.05 * (0.5 - f.orh.b) + 0.16 * track + 0.22 * (uRockLook.x - 0.45)) * step(0.001, uRockLook.x);
    vec3 fa = mix(f.albedo, vec3(0.105, 0.082, 0.062), 0.45 * track);
    vec3 fn = mix(f.normal, vec3(0.0, 0.0, 1.0), 0.50 * track);
    fa *= mix(1.0, 0.58, puddle);
    fn = mix(fn, vec3(0.0, 0.0, 1.0), 0.88 * puddle);
    vec3 fo = vec3(mix(f.orh.r, 1.0, puddle), mix(mix(f.orh.g, 0.80, track), 0.58, puddle), f.orh.b);
    fa *= mix(0.66, 1.0, smoothstep(0.0, 0.8, min(across, width - across) + 0.5 * (rubble - 0.5))); // darker into the corner
    albedo = fa;
    nrm = fn;
    orh = fo;
  }
  // grain, only where it can be seen
  float near = (1.0 - smoothstep(1.5, 7.0, away)) * smoothstep(0.45, 0.85, nrm.z); // not drawn out over steep breaks
  if (near > 0.0) {
    vec3 grain = textureGrad(uDetail, m / ${DETAIL_TILE_M.toFixed(1)}, dm0 / ${DETAIL_TILE_M.toFixed(1)}, dm1 / ${DETAIL_TILE_M.toFixed(1)}).rgb;
    nrm.xy += (grain.xy * 2.0 - 1.0) * nrm.z * near * 0.8;
    albedo *= 1.0 + (grain.z - 0.5) * 0.9 * near;
  }
  // averaged normals (distance) spread the highlight instead of sparkling
  float flat_ = 1.0 - clamp(length(nrm), 0.0, 1.0);
  rockNormal = normalize(nrm);
  rockRoughness = clamp(orh.g + 0.55 * flat_, 0.08, 1.0);
  rockAo = orh.r;
  diffuseColor.rgb = albedo * gain * mix(0.62, 1.0, rockAo);
}`

const NORMAL = /* glsl */ `
#include <normal_fragment_maps>
{
  mat3 rockFrame = rkTangentFrame(vRockEye, normal, rockAt);
  rockFrame[0] *= faceDirection;
  rockFrame[1] *= faceDirection;
  // Broken rock sends light back the way it came (its hollows light each
  // other), so a face turned from the lamp beside the eye is never black.
  normal = normalize(normalize(rockFrame * rockNormal) + 0.36 * normalize(vViewPosition));
}`

/** Shader uniforms of a rock surface for a scenario seed and drive profile. */
export function rockSurfaceUniforms(
  textures: RockTextures,
  seed: number,
  profile: DriveProfile,
  look: RockLook = DEFAULT_ROCK_LOOK,
): Record<string, IUniform> {
  const { perimeterM, floorStartU } = drivePerimeter(profile)
  const offsetM = mulberry32(Math.floor(seed) || 1)() * 97
  return {
    uWallAlbedo: { value: textures.wallAlbedo },
    uWallNormal: { value: textures.wallNormal },
    uWallOrh: { value: textures.wallOrh },
    uFloorAlbedo: { value: textures.floorAlbedo },
    uFloorNormal: { value: textures.floorNormal },
    uFloorOrh: { value: textures.floorOrh },
    uDetail: { value: textures.detail },
    uRockDrive: { value: new Vector4(perimeterM, floorStartU, profile.widthM, offsetM) },
    uRockLook: { value: new Vector4(look.wetness, look.relief, look.tracks, look.gain) },
    uReliefCentre: { value: new Vector3() },
    uReliefReach: { value: 0 },
  }
}

/** what a material draws: the emitted tubes, the uneven walls around the viewer
 * (`rockRelief.ts`), or the end faces of headings */
export type RockRole = 'TUBE' | 'RELIEF' | 'FACE'

/** Insert the surface into a MeshStandardMaterial program. */
export function patchRockShader(
  shader: Pick<WebGLProgramParametersWithUniforms, 'uniforms' | 'vertexShader' | 'fragmentShader'>,
  uniforms: Record<string, IUniform>,
  role: RockRole = 'TUBE',
): void {
  const swap = (source: string, chunk: string, replacement: string) => {
    if (!source.includes(chunk)) throw new Error(`three.js shader chunk missing: ${chunk}`)
    return source.replace(chunk, () => replacement)
  }
  Object.assign(shader.uniforms, uniforms)
  let v = swap(shader.vertexShader, '#include <common>', `#include <common>${VERTEX_PARS}`)
  v = swap(v, '#include <begin_vertex>', VERTEX_MAIN)
  let f = swap(shader.fragmentShader, '#include <common>', `#include <common>${FRAGMENT_PARS}`)
  f = swap(f, '#include <clipping_planes_fragment>', WHO_DRAWS)
  f = swap(f, '#include <map_fragment>', SURFACE)
  f = swap(f, '#include <roughnessmap_fragment>', 'float roughnessFactor = rockRoughness;')
  f = swap(f, '#include <normal_fragment_maps>', NORMAL)
  f = swap(
    f,
    '#include <aomap_fragment>',
    `#include <aomap_fragment>
  reflectedLight.indirectDiffuse *= rockAo;
  reflectedLight.directDiffuse *= mix(0.55, 1.0, rockAo);
  // the lamps are tuned for the length of a drive: an arm's length from the
  // wall the eye adapts instead of the rock turning white
  reflectedLight.directDiffuse /= 1.0 + 2.2 * max(reflectedLight.directDiffuse.r, reflectedLight.directDiffuse.g);
  reflectedLight.directSpecular *= rockAo;`,
  )
  // a face is solid rock, also where the overview draws it translucent
  if (role === 'FACE')
    f = swap(
      f,
      'vec4 diffuseColor = vec4( diffuse, opacity );',
      'vec4 diffuseColor = vec4(diffuse, 1.0);',
    )
  const define = `#define ROCK_${role}\n`
  shader.vertexShader = define + v
  shader.fragmentShader = define + f
}

/** The walls around the viewer, pushed out by the height map. Shares the
 * uniforms (and so the placement and the reach) of the surface. */
export function createReliefMaterial(uniforms: Record<string, IUniform>): MeshStandardMaterial {
  const material = new MeshStandardMaterial({ side: DoubleSide, metalness: 0 })
  material.onBeforeCompile = (shader) => patchRockShader(shader, uniforms, 'RELIEF')
  material.customProgramCacheKey = () => 'minegen-rock-relief'
  return material
}

/** Draw `material` as rock until the returned undo runs. */
export function installRockSurface(
  material: MeshStandardMaterial,
  uniforms: Record<string, IUniform>,
  role: RockRole = 'TUBE',
): () => void {
  material.onBeforeCompile = (shader) => patchRockShader(shader, uniforms, role)
  material.customProgramCacheKey = () => `minegen-rock-surface-${role}`
  material.needsUpdate = true
  return () => {
    // both are prototype methods of Material: dropping the overrides restores them
    Reflect.deleteProperty(material, 'onBeforeCompile')
    Reflect.deleteProperty(material, 'customProgramCacheKey')
    material.needsUpdate = true
  }
}

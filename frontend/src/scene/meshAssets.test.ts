import { beforeEach, describe, expect, it } from 'vitest'
import {
  diagnoseMeshFailure,
  glbProblem,
  meshFailureRecovery,
  useMeshAssetStore,
} from './meshAssets'

/** a GLB container header of `length` bytes (no chunks: enough for the checks) */
function glb(length: number, declared = length): ArrayBuffer {
  const bytes = new ArrayBuffer(length)
  const view = new DataView(bytes)
  view.setUint32(0, 0x46546c67, true) // "glTF"
  view.setUint32(4, 2, true)
  view.setUint32(8, declared, true)
  return bytes
}

const answers =
  (status: number, body: ArrayBuffer | null = null): typeof fetch =>
  () =>
    Promise.resolve(new Response(body, { status }))

beforeEach(() => useMeshAssetStore.getState().reset())

describe('mesh asset state (acceptance A1)', () => {
  it('follows one file from loading to shown', () => {
    const store = useMeshAssetStore.getState()
    const attempt = store.begin('developmentMesh', '/m.glb?v=1')
    expect(useMeshAssetStore.getState().slots.developmentMesh).toEqual({
      phase: 'LOADING',
      url: '/m.glb?v=1',
    })
    store.shown('developmentMesh', '/m.glb?v=1', attempt, 1.25)
    expect(useMeshAssetStore.getState().slots.developmentMesh).toEqual({
      phase: 'SHOWN',
      url: '/m.glb?v=1',
      loadSeconds: 1.25,
    })
  })

  it('a late report of an earlier attempt is not applied to the newer one', () => {
    const store = useMeshAssetStore.getState()
    const first = store.begin('developmentMesh', '/m.glb?v=1')
    const second = store.begin('developmentMesh', '/m.glb?v=2')
    expect(second).toBe(first + 1)
    // the first attempt fails late — after the new file started loading
    store.failed('developmentMesh', '/m.glb?v=1', first, 'NOT_FOUND', 'HTTP 404', false)
    expect(useMeshAssetStore.getState().slots.developmentMesh).toEqual({
      phase: 'LOADING',
      url: '/m.glb?v=2',
    })
    store.shown('developmentMesh', '/m.glb?v=1', first, 9)
    expect(useMeshAssetStore.getState().slots.developmentMesh?.phase).toBe('LOADING')
    // slots are independent
    expect(useMeshAssetStore.getState().slots.tunnelMesh).toBeUndefined()
  })

  it('a layer that left the canvas claims nothing — but only for its own file', () => {
    const store = useMeshAssetStore.getState()
    store.begin('tunnelMesh', '/t.glb?v=2')
    store.clear('tunnelMesh', '/t.glb?v=1') // the previous file's layer unmounting late
    expect(useMeshAssetStore.getState().slots.tunnelMesh?.url).toBe('/t.glb?v=2')
    store.clear('tunnelMesh', '/t.glb?v=2')
    expect(useMeshAssetStore.getState().slots.tunnelMesh).toBeUndefined()
  })

  it('asking again is counted per slot', () => {
    const store = useMeshAssetStore.getState()
    store.retry('developmentMesh')
    store.retry('developmentMesh')
    expect(useMeshAssetStore.getState().retries).toEqual({ developmentMesh: 2 })
  })
})

describe('why a generated mesh is not on the screen (acceptance A1)', () => {
  it('recognises a GLB container and its stated length', () => {
    expect(glbProblem(glb(64), 64)).toBeNull()
    expect(glbProblem(glb(64), null)).toBeNull()
    expect(glbProblem(new ArrayBuffer(4), null)).toContain('not a GLB')
    expect(glbProblem(new TextEncoder().encode('{"detail":"nope"}').buffer, null)).toContain('glTF')
    // truncated in transit: the header says more than arrived
    expect(glbProblem(glb(40, 64), null)).toContain('says 64 bytes and has 40')
    // a valid file of another generation
    expect(glbProblem(glb(64), 80)).toContain('report states 80 bytes')
  })

  it('tells a missing file, a refused request, a broken file and a display failure apart', async () => {
    const message = 'Could not load /m.glb: boom'
    await expect(diagnoseMeshFailure('/m.glb', 64, message, answers(404))).resolves.toEqual({
      kind: 'NOT_FOUND',
      detail: 'HTTP 404',
    })
    // the artifact reader answers 409 for a report whose file is gone or torn
    await expect(diagnoseMeshFailure('/m.glb', 64, message, answers(409))).resolves.toMatchObject({
      kind: 'NOT_FOUND',
    })
    await expect(diagnoseMeshFailure('/m.glb', 64, message, answers(401))).resolves.toMatchObject({
      kind: 'NOT_AUTHORIZED',
    })
    await expect(diagnoseMeshFailure('/m.glb', 64, message, answers(403))).resolves.toMatchObject({
      kind: 'NOT_AUTHORIZED',
    })
    await expect(diagnoseMeshFailure('/m.glb', 64, message, answers(502))).resolves.toEqual({
      kind: 'REQUEST_FAILED',
      detail: 'HTTP 502',
    })
    await expect(
      diagnoseMeshFailure('/m.glb', 64, message, () =>
        Promise.reject(new TypeError('Failed to fetch')),
      ),
    ).resolves.toEqual({ kind: 'REQUEST_FAILED', detail: 'Failed to fetch' })
    // an HTML sign-in page answered with 200 is not a mesh
    const html = new TextEncoder().encode('<!doctype html><title>Sign in</title>').buffer
    await expect(
      diagnoseMeshFailure('/m.glb', 64, message, answers(200, html)),
    ).resolves.toMatchObject({ kind: 'CORRUPT' })
    await expect(
      diagnoseMeshFailure('/m.glb', 64, message, answers(200, glb(40, 64))),
    ).resolves.toMatchObject({ kind: 'CORRUPT' })
    // the file is what the report describes: the failure was decoding / drawing
    await expect(
      diagnoseMeshFailure('/m.glb', 64, message, answers(200, glb(64))),
    ).resolves.toEqual({ kind: 'DISPLAY_FAILED', detail: message })
  })

  it('asks the server, not a cache', async () => {
    let seen: RequestInit | undefined
    await diagnoseMeshFailure('/m.glb', null, 'x', (_url, init) => {
      seen = init
      return Promise.resolve(new Response(glb(64), { status: 200 }))
    })
    expect(seen?.cache).toBe('no-store')
  })

  it('only a missing or broken file needs a regeneration; the rest can be asked for again', () => {
    expect(meshFailureRecovery('NOT_FOUND')).toBe('REGENERATE')
    expect(meshFailureRecovery('CORRUPT')).toBe('REGENERATE')
    expect(meshFailureRecovery('REQUEST_FAILED')).toBe('RETRY')
    expect(meshFailureRecovery('NOT_AUTHORIZED')).toBe('RETRY')
    expect(meshFailureRecovery('DISPLAY_FAILED')).toBe('RETRY')
    expect(meshFailureRecovery('OTHER_MESH_FAILED')).toBe('RETRY')
  })
})

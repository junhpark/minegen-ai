import { describe, expect, it } from 'vitest'
import { meshSceneLine } from './meshSceneState'

const base = { url: '/m.glb?v=2', layerVisible: true, temporal: false, sceneShown: true }

describe('the mesh in the scene, as the panel says it (acceptance A1)', () => {
  it('says nothing when the server has no successful mesh', () => {
    expect(meshSceneLine({ ...base, url: null, state: undefined })).toBeNull()
  })

  it('a mesh that is correctly not drawn is a note, never a failure', () => {
    const hidden = meshSceneLine({ ...base, layerVisible: false, state: undefined })
    expect(hidden).toMatchObject({ tone: 'note', action: null, needsRegeneration: false })
    expect(hidden?.text).toContain('layer is switched off')
    const noScene = meshSceneLine({ ...base, sceneShown: false, state: undefined })
    expect(noScene?.tone).toBe('note')
    expect(noScene?.text).toContain('scene is not open')
  })

  it('server finished and shown are two lines of state: loading in between', () => {
    expect(meshSceneLine({ ...base, state: undefined })?.tone).toBe('busy')
    const loading = meshSceneLine({ ...base, state: { phase: 'LOADING', url: base.url } })
    expect(loading).toMatchObject({ tone: 'busy' })
    expect(loading?.text).toContain('Loading the mesh file into the scene')
    const shown = meshSceneLine({
      ...base,
      state: { phase: 'SHOWN', url: base.url, loadSeconds: 1.234 },
    })
    expect(shown).toMatchObject({ tone: 'ok', vars: { seconds: '1.2' } })
    expect(shown?.text).toContain('Shown in the scene')
  })

  it('in 4D a loaded mesh is not claimed to be visible: only what is excavated is drawn', () => {
    const line = meshSceneLine({
      ...base,
      temporal: true,
      state: { phase: 'SHOWN', url: base.url, loadSeconds: 0.5 },
    })
    expect(line?.tone).toBe('ok')
    expect(line?.text).toContain('4D draws only what is excavated on the current day')
  })

  it('the state of the PREVIOUS file says nothing about the new one', () => {
    const line = meshSceneLine({
      ...base,
      state: { phase: 'SHOWN', url: '/m.glb?v=1', loadSeconds: 1 },
    })
    expect(line?.tone).toBe('busy')
  })

  it('a failure names its cause and offers only what can help', () => {
    const failed = (kind: Parameters<typeof state>[0], checking = false) =>
      meshSceneLine({ ...base, state: state(kind, checking) })
    const checking = failed('REQUEST_FAILED', true)
    expect(checking).toMatchObject({ tone: 'failed', action: null })
    expect(checking?.text).toContain('Checking why')
    // gone or broken on the server: loading again cannot help
    for (const kind of ['NOT_FOUND', 'CORRUPT'] as const) {
      expect(failed(kind)).toMatchObject({
        tone: 'failed',
        action: null,
        needsRegeneration: true,
        detail: 'why',
      })
    }
    // in transit, refused, or the browser could not draw it: ask again
    for (const kind of [
      'REQUEST_FAILED',
      'NOT_AUTHORIZED',
      'DISPLAY_FAILED',
      'OTHER_MESH_FAILED',
    ] as const) {
      expect(failed(kind)).toMatchObject({
        tone: 'failed',
        action: 'RETRY_LOAD',
        needsRegeneration: false,
      })
    }
    expect(failed('NOT_FOUND')?.text).not.toBe(failed('CORRUPT')?.text)
    expect(failed('NOT_AUTHORIZED')?.text).toContain('refused')
  })
})

function state(
  kind:
    | 'NOT_FOUND'
    | 'NOT_AUTHORIZED'
    | 'REQUEST_FAILED'
    | 'CORRUPT'
    | 'DISPLAY_FAILED'
    | 'OTHER_MESH_FAILED',
  checking: boolean,
) {
  return { phase: 'FAILED' as const, url: base.url, kind, detail: 'why', checking }
}

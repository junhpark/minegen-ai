/**
 * Acceptance A1 — what the panel says about a generated mesh and the SCENE
 * (pure). The generation report says the server published a file; whether
 * the file is on the screen is a second fact (`scene/meshAssets.ts`), and a
 * mesh that is correctly not drawn — its layer is off, or the 4D day has not
 * reached it — is not a failure.
 */
import { MESH_FAILURE_TEXT, meshFailureRecovery, type MeshAssetState } from '@/scene/meshAssets'

export interface MeshSceneLine {
  tone: 'ok' | 'busy' | 'note' | 'failed'
  /** i18n key with `{…}` placeholders filled from `vars` */
  text: string
  vars?: Record<string, string | number>
  /** the browser's / server's own words, shown verbatim */
  detail: string | null
  /** what the user can do about it from this line */
  action: 'RETRY_LOAD' | null
  /** a failure only regenerating can repair */
  needsRegeneration: boolean
}

export function meshSceneLine(input: {
  /** the report's `meshUrl` made absolute, or null when there is no SUCCESS mesh */
  url: string | null
  state: MeshAssetState | undefined
  layerVisible: boolean
  /** the canvas is in the 4D view */
  temporal: boolean
  /** the canvas is mounted at all (a workspace without the scene has no state) */
  sceneShown: boolean
}): MeshSceneLine | null {
  const { url, state, layerVisible, temporal, sceneShown } = input
  if (url === null) return null
  const line = (
    tone: MeshSceneLine['tone'],
    text: string,
    extra: Partial<MeshSceneLine> = {},
  ): MeshSceneLine => ({
    tone,
    text,
    detail: null,
    action: null,
    needsRegeneration: false,
    ...extra,
  })
  // a state of another file (the previous generation) says nothing about this one
  const own = state && state.url === url ? state : undefined
  if (!own) {
    if (!sceneShown) {
      return line('note', 'Generated on the server. The scene is not open in this view.')
    }
    if (!layerVisible) {
      return line('note', 'Generated on the server. Not drawn: its layer is switched off.')
    }
    return line('busy', 'Generated on the server. Waiting for the scene to ask for the file…')
  }
  if (own.phase === 'LOADING') {
    return line('busy', 'Generated on the server. Loading the mesh file into the scene…')
  }
  if (own.phase === 'SHOWN') {
    return temporal
      ? line(
          'ok',
          'Loaded into the 4D view in {seconds} s. 4D draws only what is excavated on the current day.',
          { vars: { seconds: own.loadSeconds.toFixed(1) } },
        )
      : line('ok', 'Shown in the scene (file loaded in {seconds} s).', {
          vars: { seconds: own.loadSeconds.toFixed(1) },
        })
  }
  if (own.checking) {
    return line('failed', 'The mesh file could not be shown. Checking why…', {
      detail: own.detail,
    })
  }
  const recovery = meshFailureRecovery(own.kind)
  return line('failed', MESH_FAILURE_TEXT[own.kind], {
    detail: own.detail,
    action: recovery === 'RETRY' ? 'RETRY_LOAD' : null,
    needsRegeneration: recovery === 'REGENERATE',
  })
}

/**
 * Acceptance A1 — whether a generated excavation mesh is ON THE SCREEN.
 *
 * "The server finished" and "the mesh is shown" are two facts. Between them
 * the browser downloads the GLB, decodes it, uploads it to the GPU and draws a
 * frame; any of those can fail, and a mesh can also be correctly absent from
 * the view (its layer is off, or nothing of it is excavated yet on the 4D
 * day). This module keeps, per mesh slot and per URL, which of those is true —
 * ephemeral view state, never an engineering fact and never persisted.
 *
 * Pure state + classification; the canvas reports into it
 * (`scene/MeshAsset.tsx`) and the design panel reads it.
 */
import { create } from 'zustand'

export type MeshSlot = 'tunnelMesh' | 'developmentMesh' | 'shaftMesh'

/** why a GLB that the server reported did not reach the screen */
export type MeshFailureKind =
  /** 404 / 409: the server has no such file (any more) */
  | 'NOT_FOUND'
  /** 401 / 403: the request was refused (a forwarded address that needs sign-in) */
  | 'NOT_AUTHORIZED'
  /** another HTTP status, or no answer at all */
  | 'REQUEST_FAILED'
  /** answered, but not a GLB, or not the length the report states */
  | 'CORRUPT'
  /** the file is what the report describes; it failed while being decoded or drawn */
  | 'DISPLAY_FAILED'
  /** this file is intact; another mesh of the same view failed, so the view is not drawn */
  | 'OTHER_MESH_FAILED'

export type MeshAssetState =
  | { phase: 'LOADING'; url: string }
  | { phase: 'SHOWN'; url: string; loadSeconds: number }
  | { phase: 'FAILED'; url: string; kind: MeshFailureKind; detail: string; checking: boolean }

interface MeshAssetStore {
  slots: Partial<Record<MeshSlot, MeshAssetState>>
  /** every attempt to show a URL has its own number: a late report of an
   * earlier attempt (a slow failure after a reload) is not applied */
  attempts: Partial<Record<MeshSlot, number>>
  /** how often the user asked for a slot's file again (the canvas remounts
   * the layer when it changes) */
  retries: Partial<Record<MeshSlot, number>>
  begin: (slot: MeshSlot, url: string) => number
  shown: (slot: MeshSlot, url: string, attempt: number, loadSeconds: number) => void
  failed: (
    slot: MeshSlot,
    url: string,
    attempt: number,
    kind: MeshFailureKind,
    detail: string,
    checking: boolean,
  ) => void
  /** the layer left the canvas (hidden, another mine): nothing is claimed */
  clear: (slot: MeshSlot, url: string) => void
  /** ask for the slot's file again */
  retry: (slot: MeshSlot) => void
  reset: () => void
}

export const useMeshAssetStore = create<MeshAssetStore>((set, get) => ({
  slots: {},
  attempts: {},
  retries: {},
  begin: (slot, url) => {
    const attempt = (get().attempts[slot] ?? 0) + 1
    set((s) => ({
      slots: { ...s.slots, [slot]: { phase: 'LOADING', url } },
      attempts: { ...s.attempts, [slot]: attempt },
    }))
    return attempt
  },
  shown: (slot, url, attempt, loadSeconds) =>
    set((s) =>
      s.attempts[slot] === attempt
        ? { slots: { ...s.slots, [slot]: { phase: 'SHOWN', url, loadSeconds } } }
        : {},
    ),
  failed: (slot, url, attempt, kind, detail, checking) =>
    set((s) =>
      s.attempts[slot] === attempt
        ? { slots: { ...s.slots, [slot]: { phase: 'FAILED', url, kind, detail, checking } } }
        : {},
    ),
  clear: (slot, url) =>
    set((s) => {
      if (s.slots[slot]?.url !== url) return {}
      const slots = { ...s.slots }
      delete slots[slot]
      return { slots }
    }),
  retry: (slot) => set((s) => ({ retries: { ...s.retries, [slot]: (s.retries[slot] ?? 0) + 1 } })),
  reset: () => set({ slots: {}, attempts: {}, retries: {} }),
}))

/** the first bytes of every GLB: "glTF", version 2, total length (LE) */
const GLB_MAGIC = 0x46546c67

/**
 * What is wrong with a GLB the loader could not show, from ONE fresh request
 * for it (`cache: 'no-store'` — the answer of the server now, not of a cache).
 * `expectedBytes` is the length the generation report states.
 */
export async function diagnoseMeshFailure(
  url: string,
  expectedBytes: number | null,
  loaderMessage: string,
  fetchImpl: typeof fetch = fetch,
): Promise<{ kind: MeshFailureKind; detail: string }> {
  let response: Response
  try {
    response = await fetchImpl(url, { cache: 'no-store' })
  } catch (error) {
    return {
      kind: 'REQUEST_FAILED',
      detail: error instanceof Error ? error.message : 'the request did not complete',
    }
  }
  if (response.status === 404 || response.status === 409) {
    return { kind: 'NOT_FOUND', detail: `HTTP ${String(response.status)}` }
  }
  if (response.status === 401 || response.status === 403) {
    return { kind: 'NOT_AUTHORIZED', detail: `HTTP ${String(response.status)}` }
  }
  if (!response.ok) {
    return { kind: 'REQUEST_FAILED', detail: `HTTP ${String(response.status)}` }
  }
  let bytes: ArrayBuffer
  try {
    bytes = await response.arrayBuffer()
  } catch (error) {
    return {
      kind: 'CORRUPT',
      detail: error instanceof Error ? error.message : 'the body could not be read',
    }
  }
  const problem = glbProblem(bytes, expectedBytes)
  if (problem !== null) return { kind: 'CORRUPT', detail: problem }
  return { kind: 'DISPLAY_FAILED', detail: loaderMessage }
}

/** null when `bytes` is a GLB container of the stated length */
export function glbProblem(bytes: ArrayBuffer, expectedBytes: number | null): string | null {
  if (bytes.byteLength < 12) return `${String(bytes.byteLength)} bytes is not a GLB`
  const view = new DataView(bytes)
  if (view.getUint32(0, true) !== GLB_MAGIC) return 'the file does not start with "glTF"'
  const declared = view.getUint32(8, true)
  if (declared !== bytes.byteLength) {
    return `the file says ${String(declared)} bytes and has ${String(bytes.byteLength)}`
  }
  if (expectedBytes !== null && expectedBytes > 0 && expectedBytes !== bytes.byteLength) {
    return `the report states ${String(expectedBytes)} bytes and the file has ${String(bytes.byteLength)}`
  }
  return null
}

/** English source strings (i18n keys) of each failure */
export const MESH_FAILURE_TEXT: Record<MeshFailureKind, string> = {
  NOT_FOUND:
    'The server has no mesh file at this address any more. Regenerate the mesh, or reopen the mine.',
  NOT_AUTHORIZED:
    'The request for the mesh file was refused. On a forwarded address, sign in again or make the port reachable.',
  REQUEST_FAILED: 'The mesh file could not be downloaded.',
  CORRUPT: 'The downloaded file is not the mesh the report describes. Regenerate the mesh.',
  DISPLAY_FAILED: 'The mesh file is intact but could not be decoded or drawn by this browser.',
  OTHER_MESH_FAILED:
    'This mesh file is intact. It is not drawn because another mesh of the same view failed.',
}

/** does Retry (ask for the same file again) have a chance, or is regenerating the only way */
export function meshFailureRecovery(kind: MeshFailureKind): 'RETRY' | 'REGENERATE' {
  return kind === 'NOT_FOUND' || kind === 'CORRUPT' ? 'REGENERATE' : 'RETRY'
}

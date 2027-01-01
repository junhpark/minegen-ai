import { useGLTF } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import { Component, Suspense, useRef, type ReactNode } from 'react'
import {
  diagnoseMeshFailure,
  useMeshAssetStore,
  type MeshFailureKind,
  type MeshSlot,
} from './meshAssets'

/** one generated mesh file a view draws */
export interface MeshAssetRef {
  slot: MeshSlot
  /** the address the loader is given */
  url: string
  /** `glbBytes` of the generation report, when it states one */
  expectedBytes: number | null
}

/**
 * Acceptance A1 — the generated mesh file(s) of ONE view in the canvas, with
 * what happens to them reported to `meshAssets`: LOADING while a GLB is
 * downloaded and decoded (the view suspends), SHOWN after a frame was drawn
 * with it, FAILED with a cause when the loader throws.
 *
 * A failure stays INSIDE this boundary — the rest of the scene keeps
 * rendering — and its cause is found by one fresh request per file
 * (`diagnoseMeshFailure`). A view that draws several files (the 4D
 * excavation reveal) fails as a whole; a file found intact is then reported
 * as not drawn because ANOTHER one failed, never as broken itself.
 *
 * Asking again (`meshAssets.retry`) drops the loader's memory of the address
 * and mounts the view anew.
 */
export function MeshAsset({ assets, children }: { assets: MeshAssetRef[]; children: ReactNode }) {
  const retries = useMeshAssetStore((s) => s.retries)
  const key = assets.map((a) => `${a.slot}|${a.url}|${String(retries[a.slot] ?? 0)}`).join('\n')
  return (
    <MeshAssetBoundary key={key} assets={assets}>
      <Suspense fallback={null}>
        <MeshAssetReporter started={STARTED} assetsKey={key}>
          {children}
        </MeshAssetReporter>
      </Suspense>
    </MeshAssetBoundary>
  )
}

interface Started {
  assets: MeshAssetRef[]
  attempts: number[]
  at: number
}

/** what the boundary of a view started, by the view's key — read by the
 * reporter, which mounts later (once the view stopped suspending) */
const STARTED = new Map<string, Started>()

function keyOf(assets: MeshAssetRef[]): string {
  const retries = useMeshAssetStore.getState().retries
  return assets.map((a) => `${a.slot}|${a.url}|${String(retries[a.slot] ?? 0)}`).join('\n')
}

class MeshAssetBoundary extends Component<
  { assets: MeshAssetRef[]; children: ReactNode },
  { failed: boolean }
> {
  override state = { failed: false }
  private viewKey = ''
  private started: Started | null = null

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true }
  }

  override componentDidMount(): void {
    const store = useMeshAssetStore.getState()
    this.viewKey = keyOf(this.props.assets)
    this.started = {
      assets: this.props.assets,
      attempts: this.props.assets.map((a) => store.begin(a.slot, a.url)),
      at: performance.now(),
    }
    STARTED.set(this.viewKey, this.started)
  }

  override componentDidCatch(error: unknown): void {
    const started = this.started
    if (started === null) return
    const message = error instanceof Error ? error.message : String(error)
    const store = useMeshAssetStore.getState()
    started.assets.forEach((asset, i) => {
      // the loader keeps a failed address: without this the next mount would
      // throw the remembered error without asking the server again
      useGLTF.clear(asset.url)
      store.failed(asset.slot, asset.url, started.attempts[i]!, 'REQUEST_FAILED', message, true)
    })
    void Promise.all(
      started.assets.map((asset) => diagnoseMeshFailure(asset.url, asset.expectedBytes, message)),
    ).then((found) => {
      // a file that is intact did not fail by itself when another one did
      const broken = found.some((f) => f.kind !== 'DISPLAY_FAILED')
      started.assets.forEach((asset, i) => {
        const own = found[i]!
        const kind: MeshFailureKind =
          broken && own.kind === 'DISPLAY_FAILED' ? 'OTHER_MESH_FAILED' : own.kind
        useMeshAssetStore
          .getState()
          .failed(asset.slot, asset.url, started.attempts[i]!, kind, own.detail, false)
      })
    })
  }

  override componentWillUnmount(): void {
    STARTED.delete(this.viewKey)
    const store = useMeshAssetStore.getState()
    for (const asset of this.props.assets) store.clear(asset.slot, asset.url)
  }

  override render(): ReactNode {
    return this.state.failed ? null : this.props.children
  }
}

/** mounted once the view has its GLBs: reports SHOWN after a frame was drawn */
function MeshAssetReporter({
  started,
  assetsKey,
  children,
}: {
  started: Map<string, Started>
  assetsKey: string
  children: ReactNode
}) {
  const frames = useRef(0)
  useFrame(() => {
    // the second frame: the scene was drawn once with the mesh in it
    if (frames.current >= 2) return
    frames.current += 1
    if (frames.current < 2) return
    const view = started.get(assetsKey)
    if (!view) return
    const seconds = (performance.now() - view.at) / 1000
    const store = useMeshAssetStore.getState()
    view.assets.forEach((asset, i) =>
      store.shown(asset.slot, asset.url, view.attempts[i]!, seconds),
    )
  })
  return <>{children}</>
}

# Finding PR-10 — every visitor downloads the Walk physics engine, and a late-day Walk copies the mine hundreds of times

Status: **ADDRESSED in hardening PR-10** (`frontend/src/walkthrough/lazyRuntime.ts`,
`colliderTransport.ts`, `TunnelColliderSet.tsx`, `DevelopmentColliderSet.tsx`,
`WalkthroughInteraction.tsx`, `scene/MineCanvas.tsx`, `components/layout/LeftPanel.tsx`,
`RightPanel.tsx` — loading and transport only; no body, physics, spawn, geometry or
number changes). Rule 230 records the contract; the instruments are
`frontend/src/entryChunk.test.ts` and `frontend/src/walkthrough/colliderTransport.test.ts`.

## What Park asked

"전체적으로 아키텍처를 한번 보고 점검해줘. 전체적으로 프로그램이 무거워 보일 수 있는데,
최적화 혹은 consolidation 할 수 있는 작업을 수행하자." This is the frontend half; the
backend half is `pr9-mesh-speed.md`.

## What was measured before the change

**The bundle.** One production build, bytes attributed per module from its source maps:

| part of the app chunk (`index-*.js`, 3,159,454 bytes) | bytes | share |
| --- | --- | --- |
| physics engine: `@dimforge/rapier3d-compat` 2,237,811 (of which 2,092,532 is the WASM inlined as base64) + `@react-three/rapier` 23,289 | 2,261,100 | 71.6 % |
| charting: `recharts` 260,693 + its dependencies 151,340 | 412,033 | 13.0 % |
| all application source | 484,791 | 15.3 % |

The physics engine is used by Walk only and the charts by the Analysis workspace and the
4D results card only, yet both were fetched and parsed before the first paint. The
repository contained no dynamic `import()`.

**Walk colliders.** A real Chromium against the default mine (seed 42: 13 levels, 455
development pieces, ramp GLB 79,447 vertices, development GLB 288,308 vertices):

| scenario (two runs) | ready after | JS heap |
| --- | --- | --- |
| Walk entered from 3D (STATIC_FINAL: 16 ramp + 5 development colliders) | 3.25 · 2.06 s | 191.3 · 191.5 MB |
| Walk entered from 4D at day 1132.3 of 1133 (TIMELINE_SNAPSHOT: one collider per active piece) | **23.5 · 21.1 s** | **3,697 · 3,683 MB** |

Cause: every collider unit points at the ONE transformed vertex buffer of its GLB and
differs only in its index window. That is the right model for the units (rules 100 / 104)
and the wrong payload for their consumer: the physics binding copies the whole vertex
array for each collider it creates (`react-three-rapier.esm.js::scaleVertices` —
`Array.from(vertices)`). The interaction raycaster's occlusion meshes sat on the same
shared buffer, so every unit's bounding sphere was the whole tunnel and the ray tested
every ramp triangle on every frame.

## What changed

1. **Lazy Walk runtime.** `WalkthroughRuntime` — the only module that reaches the physics
   engine — is mounted through `walkthrough/lazyRuntime.ts`. The chunk is prefetched as
   soon as the mine is walkable and is then mounted directly; the lazy boundary is used
   only while the chunk is still on its way. A chunk that cannot be fetched leaves Walk
   through the existing `onGeometryError` exit. The canvas gets no new `Suspense`
   boundary: a suspension of the runtime is handled by the canvas root, as the physics
   world's own always was.
2. **Lazy Analysis workspace and 4D results card** — the only two static routes to the
   charting library.
3. **Entry-chunk guard.** `entryChunk.test.ts` walks the static import graph from
   `main.tsx` (type-only and dynamic imports are not edges) and fails, naming the path, if
   the physics or charting package becomes statically reachable again.
4. **Collider transport.** `compactColliderUnits` gives each unit the vertices its own
   triangles reference, in first-use order, with indices re-pointed: the same triangles,
   order, winding and float32 bits. The collider sets and the occlusion meshes consume
   this form. The unit builders and their contract (shared buffer, source index windows,
   stable ids) are untouched and their tests unchanged. The ramp units are compacted once
   per geometry, before the active filter, so toggling a segment never hands a remaining
   collider new arrays.

## After the change

| measure | before | after |
| --- | --- | --- |
| app chunk | 3,159,454 B (gzip 1,101,333) | 385,201 B (gzip 119,079) |
| JavaScript fetched before the shell is usable | 4,468,035 B | 1,693,788 B |
| deferred chunks | — | Walk runtime 2,289,078 · charts 392,411 · Analysis 91,777 · 4D results 4,397 |
| Walk from 3D ready (two runs) | 3.25 · 2.06 s · heap 191 MB | 1.96 · 1.39 s · heap 122 MB |
| Walk from 4D, last day, ready (two runs) | 23.5 · 21.1 s · heap 3,697 · 3,683 MB | 3.54 · 2.78 s · heap 122 · 117 MB |
| chainage walked in 6 s of the same input | 10 → 35–36 m | 10 → 35–36 m (the last metre follows frame timing; both values occur on both builds) |
| Analysis charts / Planning NPV / 4D charts | 3 / USD 148,210,094 / 4 | 3 / USD 148,210,094 / 4 |
| page errors | none | none |

Method: `vite preview` of each build against the same backend and a timestamp-preserving
copy of the same mine, one Chromium (software GL, no GPU), the two builds alternating, heap
from `performance.memory.usedJSHeapSize`. "Ready" is the time from the click on WALK to the
level-teleport control and the minimap readout being present.

Two things were tried and dropped because they made entering Walk from 3D slower than the
static import (1.9 → 2.7–3.1 s here): wrapping the runtime in a `Suspense` boundary of its
own inside the canvas, which keeps the scene rendering while the runtime loads (expensive
without a GPU), and mounting through `React.lazy` unconditionally — a lazy component
suspends once on its first render even when its module is already loaded.

## Not changed, recorded as open

* The 4D results charts re-render on every animation frame while the schedule plays
  (`currentDay` is a prop of all four); measured 6.2–7.8 ms per tick in a server-render
  proxy.
* The 4D charts' "current day" marker (`ReferenceLine x={day}` on a categorical axis) only
  renders when the day equals a bucket end exactly, so it is effectively never visible.
  Fixing it changes what the chart shows and is a separate decision.
* The canvas renders continuously while nothing moves (no `frameloop="demand"`), and
  `MineScene` re-renders on every orbit-control event. Not measured here (no GPU).
* The 3D label font is resolved from a CDN at runtime. Reproduced while measuring: with
  that host unreachable, a click on the Saved-mines disclosure does not change its state
  on either build; with the three resolver requests answered locally the same click
  works. Cause not investigated.

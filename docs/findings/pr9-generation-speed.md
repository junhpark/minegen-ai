# Finding PR-9 — generation is slow because numpy is called once per triangle, and max flow once per node

Status: **ADDRESSED in hardening PR-9** (`backend/src/minegen/design/{profile,tunnel_mesh,junctions}.py`,
`network/flow.py`, `network/builder.py`, `capability/builder.py` — overhead only: every emitted
artifact is unchanged). Rule 229 records the contract; the instruments are
`backend/tests/test_mesh_exactness.py` and `backend/tests/test_network_flow.py`.

## What Park asked

"전체적으로 아키텍처를 한번 보고 점검해줘. 전체적으로 프로그램이 무거워 보일 수 있는데,
최적화 혹은 consolidation 할 수 있는 작업을 수행하자." The whole review and what is left open
is `docs/consolidation-baseline.md` §12; this is the backend generation time. The frontend half
is `pr10-frontend-load.md`.

## What was measured before the change

Default mine (seed 42: 13 levels, 247 developments, 496 network edges), every stage regenerated
in process from the saved mine, main `362b0ec`: 200.9 s in total, of which **development mesh
146.0 s (73 %)**, layout search 24.6 s, ramp tunnel mesh 14.7 s, network 6.7 s, capability graph
5.5 s, the other eight stages 3.5 s together.

One development-mesh build under cProfile (281.4 s under the profiler):

| function | calls | cumulative | what it is |
| --- | --- | --- | --- |
| `TubeEnvelope.signed_distance` | 585,070 | 142.2 s (50 %) | the junction clip's bisection, called with one or two points, forty times per crossing |
| `tunnel_mesh._accumulate_normal` | 839,263 | 96.4 s (34 %) | render normals: one numpy round trip per triangle |
| `np.cross` inside them | 1,469,781 | 84.7 s | three `moveaxis` calls around a 3-vector |
| `np.linalg.norm` inside them | 7,302,118 | 34.3 s | argument handling |

Call overhead on tiny arrays, not arithmetic. The network and capability stages were, each,
483 calls of `nx.maximum_flow` — one per underground node, each building a residual network,
running preflow-push through its second phase and building a flow dictionary — to read one
number, the flow value.

## What changed

1. **Batch render normals** (`_accumulate_normals`): the same per-triangle values, accumulated
   in the same order. The scalar `_accumulate_normal` stays as the reference definition.
2. **Row helpers** (`profile.row_norms`, `profile.cross_rows`, `tunnel_mesh._row_dots`): the
   expressions numpy itself evaluates, without the per-call argument handling.
3. **`signed_distance`**: a per-window memo of the interval chords, the method forms of `clip`
   / `argmin`, the span-end test only when a point is at an end interval.
4. **Path counts** (`network/flow.py::edge_disjoint_path_counts`, shared by the two builders
   that each had the same loop): one residual network per build, reused; the value only;
   augmenting paths.

No sampling parameter, tolerance or control flow of the junction clip moved.

## Why this is exact, and what almost was not

The GLB bytes are the artifact revision and the clip compares signed distances with a
tolerance surface, so "close" is not acceptable. Three things were measured on the way:

* `einsum("ij,ij->i", a, b)` and `(a * b).sum(axis=1)` are **not** the 1-D `dot`: they
  associate the three products differently and differ in the last bit for 113,022 and 84,918
  of 400,000 random rows. The stacked `row @ column` product and `np.vecdot` are identical to
  it for all 400,000 at three scales, so `_row_dots` uses the former.
* Memory layout is part of the value. A first version of `cross_rows` returned
  `a[:, yzx] * b[:, zxy] − …` directly: equal values, but a column-permuted layout, and the
  `einsum` that consumes the frame then summed in another order — the digest of 4,000
  `signed_distance` cases changed. Writing into a fresh C-contiguous array, as `np.cross`
  does, restored it.
* `math.acos` is kept (numpy's `arccos` is a different implementation), on the reference's
  own `max(-1.0, min(1.0, x))` expression.

`tests/test_mesh_exactness.py` keeps the pre-change formulations verbatim as oracles and
compares float64 bits, so a numpy upgrade that changed one of the relied-on identities fails
there, by name. The value of a maximum flow is unique; `tests/test_network_flow.py` compares
with the pre-change call on every node of 60 random mines.

## After the change

Same machine, same mine, alternating runs under the same concurrent load (a FULL backend
run):

| stage | main `362b0ec` | PR-9 | artifact |
| --- | --- | --- | --- |
| development mesh (two runs each) | 146.8 · 141.0 s | 84.8 · 83.5 s | `development_mesh.glb` sha256 `e7789c67…` in all four |
| ramp tunnel mesh (two runs each) | 20.8 · 15.0 s | 6.6 · 10.3 s | `tunnel_mesh.glb` `0a4a0cf8…` in all four |
| shaft mesh (two runs each) | 1.44 · 1.24 s | 0.31 · 0.30 s | `shaft_mesh.glb` `1774890c…` in all four |
| network | 6.67 s | 0.18 s | `network.json` byte-identical |
| capability graph | 5.51 s | 0.21 s | of 16,228 values only `metrics.buildSeconds` and the two stat revisions of the network it was rebuilt from differ |
| all thirteen stages (levels onward, then the layout search) | 200.9 s | 103.2 s | — |

The mesh reports differ in `generationSeconds` alone. Under the profiler the development mesh
went 281.4 → 118.4 s: normals 96.4 → 3.0 s, `signed_distance` 142.2 → 78.4 s over the same
585,070 calls.

## Not changed, recorded as open

* What is left of the development mesh is the bisection itself: 9,862 bisections × 40
  iterations, one or two points per call. Evaluating many quads in one call would cut it
  further, but it restructures the clip and `einsum` results can depend on the batch shape,
  so byte identity would have to be proved again.
* The layout search (20–25 s) spends its time evenly in the per-level access search
  (`access._search_level` 897 calls, `build_connector` 49,014, `nearest_on_polyline` 26,808);
  not touched.

# Algorithms (v0.1)

This file is the index of numerical methods. Each phase appends its section.
Keep pseudocode here in sync with code; CLAUDE.md rules 21–27 are binding.

## Phase 01 — coordinate utilities

- `strike_dip_frame(strike_deg, dip_deg) -> (u, v, w)`:
  orebody-local right-handed frame; `w` points to the footwall side.
- `world_to_local / local_to_world`: rigid transform into/out of that frame.
- `gravity_aligned_frame(tangent) -> (right, forward, up)`:
  tunnel sweep frame, rule 26.
- `grade_limited_length(dz, max_gradient)`: heuristic lower bound, rule 25.

## Phase 02 / 18 — synthetic world

All fields are NumPy arrays on the numerical field lattice
(``world/field_grid.py``, ``FieldGrid``): x, y centered; z from
``base_elevation − depth`` to ``base_elevation + relief`` — the top is taken
from *configuration* so the shape is identical for every seed of a scenario
(seed-to-seed comparisons are element-wise meaningful). Cells are sampling
support only — never mining blocks or SMUs (rule 127).

### Terrain (``world/terrain.py``)
Seeded fBm value noise: ``octaves`` lattices of ``4·2^k`` cells, cubic
upsampled (``scipy.ndimage.zoom``), summed with amplitude ``0.5^k``, then
normalized so ``mean = base_elevation`` and ``max − min = relief``.
Bilinear sampling for the per-cell terrain-support fraction.

### Orebody (``world/orebody.py``, ``world/warped_vein.py``)
Three bodies in the strike/dip frame (rule 28), one honest contract split
(rule 134):

* TABULAR — analytic slab; ``contains`` is an exact half-extent test,
  ``signed_distance`` the exact oriented-box SDF, box mesh with outward CCW
  winding. ``TabularOrebody.footwall_point(u, v, offset)`` lies ``offset``
  past the footwall contact along ``+w`` (rule 29, used by Phase 03; tabular-
  only, no longer on the generic interface).
* ELLIPSOID — analytic geometric reference; exact Euclidean SDF (largest-root
  equation, deterministic bisection), analytic volume / rotated AABB, UV mesh.
* WARPED_VEIN (Phase 19) — deterministic synthetic irregular IMPLICIT body:
  ``contains := φ <= 0`` on the shape-model-1 function

      s = u/(L/2), t = v/(H/2);  g_X(s,t) = Σ wᵢ cos(π kuᵢ s/2 + φuᵢ) cos(π kvᵢ t/2 + φvᵢ) / Σ|wᵢ|
      u_c(t) = D·g_dev(0,t);  a±(t) = (L/2)(1 + I·g_out(±1,t));  b±(s) = (H/2)(1 + I·g_out(s,±1))
      ξ = (u − u_c)/a_sign(t),  η = v/b_sign(s),  P = (ξ⁴ + η⁴)^{1/4}
      w_mid = A·g_warp(s,t),  m = 1 + V·g_th(s,t)  (≥ 1 − V ≥ pinch floor),  k = 2/edgeTaper
      φ(u,v,w) = ((w − w_mid)/(T/2·m))² + P^k − 1

  i.e. ``|w − w_mid| < (T/2)·m·sqrt(1 − P^k)`` over the asymmetric planform
  ``P < 1`` — warped mid-surface, lateral centreline deviation, four
  independently modulated edges, pinch and swell, tapered terminations,
  single-valued (no overhang), one connected planform (checked at
  realization). Modes have wavenumber ≤ 3 on the body extent (rule 139).
  Bounding box = conservative analytic envelope
  ``|u| ≤ D + (L/2)(1+I), |v| ≤ (H/2)(1+I), |w| ≤ A + (T/2)(1+V)`` rotated to
  world. Volume = deterministic 2-D midpoint quadrature (1 m) of the exact
  w-extent ``2h``; tolerance 5e-3 documented, measured < 1e-4 vs 0.5 m.
  Derived (lazy, rule 138) on its own lattice (``geometryResolution`` in
  plane, ``min(res/4, floor thickness/3)`` across, padded 2 cells, ≤ 6 M
  cells else ``WarpedVeinGeometryBudgetError``): ``approximate_clearance`` =
  signed EDT of the lattice classification + trilinear query + box-distance
  outside the lattice, sign forced to agree with ``contains`` (magnitude
  capped at half a cell where they disagree); ``mesh`` = scikit-image
  marching cubes (Lewiner, ``gradient_direction="descent"`` → outward),
  welded (exact-duplicate merge, degenerate faces dropped), 1 mm rounding.
  Measured (520 × 310 × 16 m nominal, 5 m / 1.25 m lattice, 858 k cells):
  construct + bbox 9 ms, contains 0.67 M pts/s, clearance build 0.17 s,
  mesh 0.03 s → 19 k vertices / 38 k triangles, ≈ 1.2 MB of scene JSON.

### Terrain boundary policy (``world/spatial_fields.py``)
Each cell is sub-sampled ``2×2×2`` against the terrain (terrain sampled once
at every XY sub-position): ``terrain_support`` = share of sub-samples at or
below the surface, persisted as float32. Cells with support ``< 0.5`` are
"unsupported": the rock-quality field carries the ``COLUMN_TOP_FILL`` policy
(an unsupported cell takes the value of the nearest supported cell below it
in its column; the bottom layer is always supported, rule 35), so trilinear
interpolation just under the surface is never pulled toward an arbitrary
above-ground value. The support fraction is also the display mask of every
slice. Nothing classifies rock, ore or air; the analytic orebody alone
decides mineralized membership (rule 129), and ``orebody.volume()`` is the
only volume reported — there is no in-situ ore volume or tonnage
(rule 131).

### Slice display mask (``export/scene_manifest.py``)
A slice ships ``values`` plus a ``mask``. Every field is masked to
terrain-supported cells (``BELOW_TERRAIN``). The grade field is additionally
masked to cells that INTERSECT the analytic orebody solid
(``OREBODY_INTERSECTION_BELOW_TERRAIN``): ``sdf(centre) <= 0`` decides yes,
``sdf(centre) > cell_half_diagonal`` decides no, and the remainder is settled
by a deterministic ``3³`` sub-sample of the cell through ``contains``. An
intersection thinner than the sub-sample spacing is missed, which hides a
cell rather than inventing mineralization. This is a visualization mask; point
membership is ``orebody.contains`` alone (rule 129). Only the requested plane's
centers are built (``FieldGrid.plane_centers``) — never the full ~1 M-cell
``centers()`` array per slice request.

### Batch sampling (``RegularScalarField.sample``)
``sample(points N×3) → N`` float64: trilinear on the cell-center lattice,
coordinates clamped to the outermost centers (no extrapolation), pure NumPy
(rule 128). Measured: ≈ 1 M points in well under a second on the default
world (see ``backend/golden/phase18_bench_after.json``). ``sample_nearest``
serves categorical fields (fault zone).

### Correlated random fields (``world/geology.py``)
White noise → anisotropic Gaussian filter (σ_xy, σ_z) → standardize.
Correlation length L is defined as the lag at which correlation drops to 1/e;
for a Gaussian kernel this gives ``σ = L / 2`` (in voxels: ``L / 2 / spacing``).

- rock quality: ``clip(mean + std·f, min, max)``
- grade: log-normal ``mean · exp(v·f − v²/2)`` — positive, expectation
  exactly ``mean_grade``; ``grade_variability`` is the log-std. Grade uses
  its own correlation lengths (``OrebodyConfig.grade_correlation_length_xy/z``,
  defaults 80/40 m), independent of rock quality.

Each field uses its own RNG sub-stream of the scenario seed.

### Faults (``world/geology.py``)
Scenario-defined planes (not seed-generated). For plane normal ``n``:
``d = dot(p − origin, n)`` (signed). Half-widths (rule 36):
``|d| ≤ core → CORE, influence 1``; ``core < |d| ≤ influence → DAMAGE,
influence linear 1 → 0``; else ``NORMAL, 0``. Multiple faults: nearest plane
wins for ``signed_distance`` / ``nearest_index``; ``influence`` and ``zone``
take the max. ``nearest_index`` is computed but not persisted. These arrays
are measurements for visualization/diagnostics; Phase 03 cost evaluation
queries the analytic ``FaultPlane`` objects directly so per-fault penalties
are exact at arbitrary continuous points.

### Memory (default 1200×1200×600 m world, 10 m lattice)
``120 × 120 × 70 = 1,008,000`` cells, ≈ 21 MB total: float32 rock_quality,
grade, fault_signed_distance, fault_influence, terrain_support (4.0 MB
each); uint8 fault_zone (1.0 MB). ``arrays.npz`` is stamped
``field_artifact_version``; an NPZ without it (a Phase-17 block-model
artifact) is refused, never reinterpreted.
## Phase 03 — design cost evaluator & level access targets

### DesignCostEvaluator (``design/cost_field.py``, rules 41–42)
Continuous query ``evaluate_points(N×3)``; no dense volume.

    rock_quality     ``world.fields.rock_quality.sample(points)`` — batch
                     trilinear on cell centers, coordinates clamped to the center
                     lattice; near-surface values come from the field's
                     COLUMN_TOP_FILL terrain policy (rule 128)
    rock_penalty     w_rock · (100 − rq) / 100                      (w_rock = 2)
    fault_penalty    Σ_f analytic: core_penalty_f if |d_f| ≤ core_f;
                     damage_f · (infl_f − |d_f|)/(infl_f − core_f) in the damage zone
    orebody_distance EXACT analytic SDF (negative inside) — the evaluator accepts
                     only ``AnalyticOrebody`` (``ExactDistanceRequiredError``
                     otherwise, rule 135): an implicit body's approximate
                     clearance never drives the hard buffers
    orebody_penalty  w_ster · max(0, 1 − (sdf − buffer)/range)  (5, buffer 5, range 15)
    total            base(1) + rock + fault + orebody; +inf when invalid

Hard rejections (with reasons): OUTSIDE_WORLD (field-lattice extent),
ABOVE_TERRAIN, INSUFFICIENT_COVER, INSIDE_OREBODY, OREBODY_BUFFER,
RESTRICTED_ZONE (AABB). ``DesignContext`` carries the exclusion rules so
Phase 08 crosscuts can use a context that enters the orebody.
``minimum_cost_per_m`` (= base) is the admissible heuristic multiplier.
Throughput ≈ 0.9 M points/s on the default world.

### Levels & access candidates (``design/targets.py``, rules 43–45)
Levels: ``z_max − top_margin`` stepping down by ``sublevel_interval`` while
``≥ z_min + bottom_margin`` (z from the analytic slab corners).

Candidates per level (``candidate_count`` over ``±span/2`` along strike):

    q       = thickness/2 + footwall_access_offset
    v_coord = (z_level − C.z − q·w.z) / v.z
    P       = C + u_coord·u + v_coord·v + q·w

Exact level elevation and perpendicular offset (errors ~1e-14 m).
Dip-extent check uses the footwall *contact* at that elevation
(``(z − C.z − (t/2)·w.z)/v.z`` within ``±height/2``), not the candidate's own
``v_coord``, which projects up-dip because the offset has a vertical component.
Rejections are retained: OUTSIDE_OREBODY_STRIKE_EXTENT,
OUTSIDE_OREBODY_DIP_EXTENT plus evaluator reasons.
``next_level_accessibility`` = min over next-level candidates of
``decline_heuristic_distance`` (rule 25) — no search.

Portal: if ``scenario.portal`` is null, a placeholder on the surface
``portal_footwall_distance`` (350 m) from the orebody center against the dip
direction, clamped into the world (``portalGenerated = true``).
## Phase 04 — Chained Hybrid-A* Decline Generator

### Motion primitives (``design/motion_primitives.py``, rules 47–51)
Heading = azimuth clockwise from North; `forward = (sin θ, cos θ)`,
`right = (cos θ, −sin θ)`. 16 heading bins → Δθ = 22.5°, `L_h = R·Δθ =
7.0686 m` for every primitive. Steering {L, S, R} × grade {0, −0.5g, −g}
= 9 children; `dz = grade·L_h` (float). Samples every ≤ min(2 m, smallest
fault core half-width) including both ends. Primitives are built once as a
pose-local template and only rotated/translated in `expand()` (bit-identical
to the explicit construction).

Goal connectors (exact, last sample *is* the target): single arc
`k = 2y/(x²+y²)`, then arc-then-straight (turn on the R_min circle until the
heading points at the target — root of `azimuth(T−Q(φ)) − (θ+φ)` by scan +
bisection — then straight). Grade = Δz / total horizontal ∈ [−g_max, 0],
|heading change| ≤ 45°. `dubins_cs_length()` gives the same horizontal length
in closed form and is used as the heuristic's geometric lower bound.

### Hybrid A* (``design/astar_3d.py``, rules 52–57, 66)
State `(x, y, z, heading, cover_established, burial_established)` continuous;
key `(⌊x/5⌋, ⌊y/5⌋, ⌊z/1⌋, round(θ/Δθ) mod 16, cover, burial)`. One batched
evaluator call per expansion (45 centerline points); a primitive is rejected
if any sample is invalid; cost = trapezoid of cost/m over 3D arc length
(+ turn penalty). Cover transition: before `minimum_surface_cover` is first
reached, `INSUFFICIENT_COVER` samples are forgiven; afterwards never.

**Direction-aware excavation-envelope feasibility (rule 66).** Per primitive
sample the actual heading/grade tangent is analytic (constant curvature and
grade: `θ(s) = θ_end − κ·(L_h − s)`), and the K tunnel-profile vertices are
swept with the gravity-aligned frame via the SHARED
``design/profile.boundary_points`` — the identical geometry the Phase 06 mesh
excavates. One extra batched ``envelope_masks`` call per expansion (K × 45
points, boolean masks only): a primitive whose centerline is valid but whose
wall or roof clips a hard exclusion (world XY/bottom, orebody + buffer,
restricted zone) is rejected in the search. Above-terrain envelope points
follow the rule-66 profile-burial transition, tracked as node state: allowed
until the full ring first buries (portal roof), breakthrough afterwards
rejects; the initial state is derived from the start ring, and the exact
transition is re-verified by the Phase 06 gate. The conservative isotropic
`buffer + profileEnvelopeReach` rule is NOT used: it is a sufficient
condition only, and a hard `buffer + reach` standoff was measured to strand
footwall-approach poses at R = 18 m.

    h  = sqrt(max(L_dubinsCS, Δz/g)² + Δz²) · min_cost          (admissible)
    f  = g + ε·h                                                  (ε = 2, heuristic inflation —
                                                                   no formal ε-bound is claimed, rule 55)
    order = (⌊f / bucket⌋, tie_break(pose), f),  bucket = 2·L_h·min_cost
    tie_break (cone):  Δz/g > standoff → |d_h − standoff| (3·R ring)
                       else            → |L_dubinsCS − Δz/g|   (approach cone)

Cell dominance on f (rule 56). Goal shot attempted at pop when d_h ≤ 5·L_h.
States below `target.z − 0.5` are not expanded (monotonic decline).

### Chaining (``design/mine_designer.py``, rules 21–22, 53–54, 66)
Per level every valid candidate (K ≤ 5) is searched from the current terminal
pose; first segment heading = azimuth(portal → candidate), later segments
inherit. Selection = segment cost + next_level_accessibility × min_cost.
Structured `INFEASIBLE` / `NO_VALID_CANDIDATES` / `SKIPPED`.

**Launchability (rule 66).** Every successful non-final arrival must have at
least one legal forward/downward successor primitive under the same
envelope-aware contract; otherwise the candidate is demoted to
`INFEASIBLE` (`termination = NEXT_LAUNCH_INFEASIBLE`).

**Bounded deterministic backtracking.** An arrival can be one-step
launchable yet strand the NEXT level (measured on the default scenario: the
L10 best-scored approach heads into the footwall and kills all five L11
searches at depth 2, while two sibling L10 candidates open every L11 target).
When a level has no feasible candidate, the nearest ancestor level with an
untried candidate advances to its next deterministic pick (score order, ties
by candidate index) and the chain below is re-searched. Each accepted
backtrack consumes one unit of `max_chain_backtracks` (default 24);
exhausting the budget fails the frontier level EXPLICITLY. The search itself
is unchanged: continuous state, deterministic ordering, exact targets,
Rmin/gmax invariant. The default 13-level chain completes with 3 backtracks.

### Measured (default scenario, one fault, 13 levels, K = 5)
Under the envelope-aware contract: 13/13 levels, 3 chain backtracks, wall
63 s; smoothing 13 smoothed / 0 fallback (ΔfieldCost +0.0539 %); centerline
min orebody sdf 8.89 m — envelope-clean under the direction-aware check even
below the isotropic 10 m sufficient bound; Phase 06 SUCCESS with 0 envelope
violations and volume QA 0.31 %. (Pre-envelope baseline for reference:
65/65 searches, 51,631 expansions, wall 32 s.) Small scenario, ε = 1.0 / 1.5:
EXPANSION_LIMIT at 20k (plateau); ε = 2: 3,152 expansions.
## Phase 05 — smoothing + revalidation (`design/smoothing.py`, rules 61–64)

Per selected Phase 04 segment: lossless primitive simplification (equal
curvature+grade runs merge; endpoint/heading error < 1e-9) → junction-aligned
analytic control grid (curvature-adaptive spacing ≤ 0.09·R on arcs, ≤ 5 m on
straights) → iterative constrained smoothing of the control polygon
(J = w_b·bending + w_f·fidelity, gradient descent; endpoints AND the first/
last interior control anchored; corridor projection to the raw polyline;
isotonic z) → grade/radius feasibility projection (deterministic bisection of
the displacement field: on grade-saturated raw segments the feasible
displacement is ≈ 0 and is found up front) → curve construction → full
revalidation → deterministic local repair (blend the violating control window
toward raw by the repair factor; whole-segment revalidation each round; ≤
`maxRepairs`) → explicit RAW_FALLBACK otherwise. A raw segment that itself
fails revalidation makes the phase FAILED, never a fallback.

Curve representation: XY is a clamped cubic Hermite over the 3D chord-length
parameter — boundary tangent DIRECTIONS are the Phase 04 headings (explicit
boundary conditions, never frozen points), interior directions blend the raw
analytic tangents with the centered-difference change of the deformed
polygon, and magnitudes are (1 + θ²/16)/√(1 + g²) (arc-reproduction ×
horizontal-speed correction; unit magnitudes leave a ±1.4 % plan-curvature
oscillation on R_min arcs). z is piecewise-LINEAR in the cumulative
horizontal arc length between controls, so the physical grade of every
interval equals the control secant exactly; the shared boundary grades
(clamped mean of adjacent raw grades, rule 61) are met by projecting the
interior z-profile into the feasible band implied by g_max (reconstruction
excess of O(1e-5) is spread uniformly).

Revalidation (rule 62): sampling min(1 m, smallest fault core half-width);
the same `design/validation.py` sample walk Phase 04 uses (portal rule 52
cover transition included); grade from the curve derivative within
[−g_max − 1e-5, +1e-5]; XY plan radius ≥ R_min − 0.05 m; corridor ≤ 10 m on
final samples; field cost ∫c ds (turn penalties excluded) ≤ raw × 1.05
(rule 63). Every violation counts into the segment report.

### Measured (default scenario, 13 levels, K = 5 decline → smoothing)
See the Phase 05 completion report: all segments SMOOTHED with 0 repairs and
0 fallbacks; max grade 12.0000 %, min plan radius ≥ 17.95 m, per-segment
field-cost delta ≤ +0.1 %, endpoint/heading errors 0.

## Phase 06 — gravity-aligned tunnel sweep (pending)
## Phase 07 — MineNetwork (`network/builder.py`, rules 13, 68–70)

The RAMP subgraph derived from the Phase 05 EFFECTIVE centerline — never
from the mesh. Nodes: one `PORTAL` plus one `LEVEL_ENTRY:<levelId>` per
completed level; coordinates are the effective-centerline endpoints (Phase
05 endpoint preservation makes the last point the exact selected access
target, so `targets.json` is never re-read). Edges: one physical `RAMP`
per effective segment with scalar attributes only — `length3d`,
`meanGradientSigned` (Δz / horizontal length in the canonical
portal→deeper direction, negative descending), `maxAbsGradient`, typed
`crossSection` (width/height/analyticArea), `effectiveSource`,
`fieldCost` (fieldCostSmoothed or fieldCostRaw by source), a
`geometryRef {artifact, segmentIndex}` and typed reserved `simulation`
keys (haulage/ventilation/communication/rockRisk). The polyline lives
solely in `decline_smoothed.json` (rule 68).

`networkx.MultiDiGraph` is the in-memory engine only; the persisted/API
contract is the typed deterministic `derived/network.json`
(status/sourceRevision/nodes/edges/metrics/validation/
surfacePathAdvisory) — never a raw NetworkX serialization. Edge direction
is canonical geometry orientation, not one-way travel; connectivity and
redundancy run on the undirected physical projection: the multigraph
collapses to a capacity graph (parallel physical edges accumulate
capacity) and `independentSurfacePaths` is a max-flow to a virtual
surface source behind all PORTAL-type nodes (rule 69). The
`TWO_EDGE_DISJOINT_SURFACE_PATHS` advisory reports per-level counts
(default chain: 1 everywhere) without any statutory or regulatory
compliance claim (rule 70). Weld errors > 1e-6 m between consecutive
segments or a disconnected physical component FAIL the build explicitly.

Generation is synchronous (rule 60 reserves async jobs for long-running
operations); fingerprint covers `scenario.json` + `decline_smoothed.json`;
the network and the tunnel mesh are siblings — neither invalidates the
other, a new smoothed/upstream artifact deletes both (rule 68).

Measured (default 13-level scenario, Phase 07 RAMP-only baseline —
superseded by the Phase 08 topology below): 14 nodes, 13 RAMP edges, all
`independentSurfacePaths = 1`.
## Phase 08 — levels & crosscuts (`levels/builder.py`, rules 71–74)

Deterministic analytic geometry, no path search. Per completed level, the
strike DRIFT is anchored exactly at the Phase 05 LEVEL_ENTRY (the endpoint
is never moved), aligned in plan with the orebody strike `u` and graded by
`level_drift_gradient` in the canonical +u direction:
`z(u) = z_entry − g·(u − u_entry)`. No claim is made that a graded drift
stays on the exact 3D footwall-offset plane — the actual excavation
envelope is validated with the direction-aware boundary sweep instead.

Planned CROSSCUT stations come from the ANALYTIC orebody strike extent —
never the Phase 03 candidate span (100 m by default vs a 600 m body). v0.1
pitch is `stope_length + minimum_pillar` (35 m), symmetric about `u = 0`,
with `|u| + stope_length/2 + minimum_pillar ≤ half_length` → 17 stations
per level on the default body: a deterministic planned stope-access
lattice for Phase 09, not final stope design. Crosscuts run HORIZONTALLY
(horizontal projection of the footwall→ore direction, not the 3D −w) from
the drift to the first footwall contact, solved analytically against the
footwall face plane; hard gates: start weld ≤ 1e-6 m, terminal |sdf| ≤
1e-6 m, no pre-terminal orebody breach, and `DesignContext.crosscut`
envelope validation (orebody contact permitted; world, terrain and
restricted zones retained). Invalid required development FAILs the
artifact explicitly.

The drift is emitted as PIECES split at every station/entry breakpoint, so
each MineNetwork DRIFT edge maps 1:1 onto a development in `levels.json`
(rule 73). The network is rebuilt from smoothed + levels: JUNCTION per
station (a station coincident with the LEVEL_ENTRY reuses that node),
STOPE_ACCESS per crosscut terminal, and the surface-path advisory now
covers EVERY underground physical node. Default 13-level measured: 441
developments (220 drift pieces + 221 crosscuts), network 455 nodes / 454
edges (13 RAMP + 220 DRIFT + 221 CROSSCUT), single component, max weld
1.4e-14 m, every underground node at one surface path.

## Phase 09 — stopes & mining method (`mining/`, rules 75–80, 192)

Stope generation goes through the ONE mining-method registry (Phase 21A,
rule 192): `mining/methods/registry.py::plan_for(method)` resolves every
`MiningMethodType` explicitly to a `MiningMethodPlan` —
`LongholeOpenStopingPlan` (IMPLEMENTED, wrapping the unchanged
`LongholeOpenStopingStrategy`) or an `UnsupportedMethodPlan` whose
`generate_production` returns the typed UNSUPPORTED_METHOD failure — never a
silent longhole substitute (rule 78) and never a `None` a caller could
default. The same plan tells the level builder WHAT production development
the method needs (`production_development`) and the station lattice it uses
(`ProductionLattice(pitch = stope_length + minimum_pillar, margin =
stope_length / 2 + minimum_pillar)`; `None` → generic backbone only), so
Phase 08 and Phase 09 read one declaration. The level builder owns WHERE
and validity. The generator consumes the validated Phase 08 `levels.json` ONLY
(the station lattice is never recomputed): for every adjacent completed
level pair and station index, the paired CROSSCUT terminals — gated onto the
footwall face and station plane within 1e-6 m — anchor an orebody-aligned
rectangular prism in the analytic local frame: `u ∈ stationU ±
stope_length/2`, `v` between the two terminal local-v coordinates, `w = ±
half_thickness` (rules 75–76). Missing/duplicate/mismatched pairs FAIL the
artifact; required stopes are never silently skipped.

Validation per stope (rule 77): positive dimensions, bounds inside the
analytic extent, hard world/terrain/cover/zone sampling over a deterministic
≤5 m prism lattice (crosscut context: the ore volume itself is legal),
finite metrics, strike pillar ≥ `minimum_pillar` between neighbours plus the
Phase 08 end-pillar contract; vertically adjacent stopes share their
boundary face by construction. `meanGradeProxy` (Phase 18, rule 130) is a
deterministic equal-volume midpoint quadrature (≤ 2.5 m) of the stope
prism ∩ analytic orebody ∩ below terrain, sampling `world.fields.grade`
and averaging — a planning proxy, never a reserve/resource claim, and no
longer an `ore_fraction`-weighted cell mean. Measured (default): 204
stopes = 12 intervals × 17 stations, 1.95 Mm³ / 5.47 Mt, extraction fraction
0.775, exact 5 m strike pillars, all anchors ≤ 1e-6 m; the weighted grade
proxy moved from ≈ 3.99 (Phase-17 cell weighting) to the value recorded in
`backend/golden/phase18_vs_phase17.md`. Stopes are production volumes — never MineNetwork edges; the two
STOPE_ACCESS anchors are the link (rule 76), and Phase 10 owns temporal
states beyond `plannedState = PLANNED` (rule 80).

## Phase 21B/C — Cut & Fill and Room & Pillar production (`mining/methods/`, rules 193–196)

Both methods are TABULAR-only planning geometries built over shared prism
helpers (`methods/solids.py`): `equal_partition(lo, hi, target)` → `n =
ceil(span / target)` equal pieces (never a residual sliver), `build_solid`
(8-corner prism in the analytic u / v / w frame → world vertices, the Phase 09
hard QA: closed manifold, analytic ↔ mesh volume within 1e-6, ≤ 5 m hard
samples through the crosscut-context evaluator, finite) and the rule 130
grade proxy. `MAX_PRODUCTION_SOLIDS = 8000` is a typed complexity limit.

**Cut & Fill** (`methods/cut_fill.py`). For every adjacent completed level
pair (bottom interval first) the down-dip interval `[v_lo, v_hi]` is
partitioned into lifts of ≈ `liftHeightM` VERTICAL height — the local
down-dip target is `liftHeightM / |v_z|`, so the partition is dip-aware —
and the strike extent into cuts of ≈ `cutLengthM`. Cut order is the mining
sequence: lifts bottom → top, cuts along strike in a snake (even lifts
−u → +u, odd lifts +u → −u). Every cut spans the full thickness; its
backfill is a 1:1 semantic record (`BACKFILL:<suffix>` → `sourceCutId`,
`volumeM3`) — the backfill IS the cut void, no second geometry. The
production access is the lower level's central CROSSCUT
(`CROSSCUT:<level>:S+00`, the `FixedAccessPattern`).

**Room & Pillar** (`methods/room_pillar.py`). The panel is the orebody
extent inset by `boundaryPillarM`; along u and v alternating bands of
`roomWidthM` / `pillarWidthM` are laid so that u = 0 and v = 0 fall in a ROOM
band (`band_intervals`). A cell is ROOM iff its u-band OR its v-band is a
room band — the rooms form a grid of intersecting drives — otherwise it is a
PILLAR. Rooms are semantic parents; the extraction units are
`thickness_stages`: HEADING of `headingHeightM` from the footwall side and
`benchCount` benches sharing the remaining thickness (a heading ≥ thickness →
one HEADING). Pillars are retained solids (`tonnesEquivalent`) built without
the excavation evaluator and are never scheduled; nothing here is a
geotechnical pillar design.

**Schedules** (`production_schedule`, executed by `scheduling/builder.py`).
Cut & Fill: PREP → STOPING → MUCKING → BACKFILL → CURE per cut with the Phase
10 rates, one conservative chain (PREP after the access development task
and the previous cut's CURE). Room & Pillar: PREP → STOPING → MUCKING per
extraction unit, HEADING → BENCH_1 → BENCH_2 within a cell, cells ordered by
Manhattan index distance from the central cell (the cell containing u = v =
0), then row, then column; one front. Both are deterministic sequencing
BASELINES (rule 82), never resource optimizations.

**Cut & Fill fill cycles (E1, rule 232).** The per-cut chain above is
`PER_CUT_V1`. Under the explicit `PANEL_LIFT_V2` a cycle is the cuts of one
panel × one lift (key `blockId + panelId + liftIndexInBlock`; one access, one
fill class, contiguous along strike in the snake order, exactly the panel's
mined span; `max(uMax) − min(uMin) ≤ maxCycleStrikeM` or production FAILS):

    PREP(cycle)  →  STOPING(c₀) → MUCKING(c₀) → STOPING(c₁) → MUCKING(c₁) → …
                 →  BACKFILL(c₀) [after EVERY MUCKING] → BACKFILL(c₁) → …
                 →  CURE(cycle)            releaseDay = CURE.endDay

    tasks = 3·N + 2·G        (PER_CUT_V1: 5·N)

`PREP` lasts `preparationDaysPerCycle` (the per-cut
`schedule.stopePreparationDays` is not added), `CURE` lasts `sillMatCureDays`
for a cemented cycle and `schedule.backfillCureDays` otherwise. A PREP waits
for the panel's access crosscut, the previous cycle's CURE in the same panel,
the panel-slot gate (`maxConcurrentPanels`) and the block-order gate, each
expressed on cycle CUREs. With one cut per cycle and equal preparation the
two cycles are the same schedule; re-partitioning a cycle into more cuts
changes no preparation + cure total and no cycle end day (the stoping and
mucking durations are linear in tonnes), only how early the first muck comes
out. Hand check (2 cuts of 100 t / 50 m³, 100 t/day, 100 m³/day, 5 + 7
days): V1 ends on day 29, V2 on day 17.

The volumetric level-development mesh is deliberately DEFERRED: independent
capped tubes overlapped at T-junctions would leave false internal walls at
every crosscut mouth; junction openings belong to a later mesh/walkthrough
step. Phase 08 ships the geometry contract (`levels.json`) and the topology
contract (network) plus centerline/graph visualization only.
## Phase 11 — Communication OSP (rules 87–92)

`communication.json` is a deterministic connected communication placement
baseline for `MESH_ROUTER` only (all other asset types return
`UNSUPPORTED_COMMUNICATION_ASSET_TYPE`). Direct inputs are scenario +
network + owning centerlines (`decline_smoothed.json`, `levels.json`);
stopes/timeline/tunnel are NOT inputs — communication and timeline are
siblings below the network.

Pipeline: network integrity gate (unique ids, exactly one PORTAL, resolvable
endpoints, RAMP/DRIFT/CROSSCUT only — RAISE/SHAFT return
`UNSUPPORTED_COMMUNICATION_EDGE_TYPE`) → owning-geometry resolution
(type↔artifact match, segmentIndex bounds, ≥2 finite points, recomputed
length within 1e-6 m, canonical fromNode→toNode orientation within 1e-6 m)
→ deterministic candidate/demand sampling (every node + interior edge
points at k·spacing strictly inside the edge; stable
`COMM:CAND|DEMAND:NODE:{id}` / `…:EDGE:{id}:P{k}` ids; uniform demand
weights) → network-geodesic distances → coverage/backhaul sets →
connected-greedy solve → PORTAL-rooted BFS backhaul tree → per-demand
serving assignment → §22 hard gates.

**`NETWORK_DISTANCE_THRESHOLD_V0_1` is NOT an RF propagation model.** A
candidate covers a demand iff the shortest PHYSICAL path distance through
the MineNetwork is ≤ coverageRangeM (+1e-6 m tolerance); backhaul uses the
same metric against backhaulRangeM. Two points 5 m apart through rock but
605 m apart along the tunnels have communication distance 605 m (regression
pinned). No RSSI/dBm/frequency/antenna/Fresnel/ray-tracing is computed; the
`CommunicationCoverageModel` strategy (`infrastructure/coverage.py`) owns
the distance→coverage/backhaul conversion, so a calibrated propagation
model can replace `NetworkDistanceThresholdModel` without touching the
builder. All config defaults are synthetic planning/demo assumptions.

**`CONNECTED_GREEDY_PATH_SET_COVER_V0_1` is deterministic and
feasible/connected but NOT guaranteed globally optimal**
(`optimalityClaim = false`). Starting from the mandatory PORTAL root, each
iteration adds the whole shortest candidate-hop path (multi-source BFS,
id-ordered neighbours) maximizing (gain/cost, gain, −cost, smallest id),
where gain counts newly covered demand of ALL new routers on the path — a
pure relay router can be added as part of a path to a useful downstream
router. Unmeetable targets fail typed
(`INFEASIBLE_COMMUNICATION_COVERAGE`). No RNG, no new dependencies.

Accepted default (454 edges / 15,820 m, default config): 547 candidates,
1,063 demands, 100 selected routers (connected-greedy baseline count),
coverage 1.000, serving mean 36.2 m / max 91.3 m, 99 backhaul links,
max 38 hops, ~0.4 s, byte-deterministic modulo sourceRevision.

## Phase 12 — Generic Sensor OSP (rules 93–98)

`sensors.json` is a deterministic monitoring-placement baseline for
`GAS_SENSOR` only (all other asset types return
`UNSUPPORTED_SENSOR_ASSET_TYPE`; RAISE/SHAFT edges return
`UNSUPPORTED_SENSOR_EDGE_TYPE`). Direct inputs are scenario + network +
owning centerlines — communication.json, stopes and timeline are NOT
inputs: communication, sensors and timeline are siblings below the network
(rule 97), so requiring MESH_ROUTER connectivity for a GAS_SENSOR would
silently smuggle in a second unsupported physical assumption.

Shared engineering (rule 93): `InfrastructureNetworkDomain`
(`infrastructure/network_domain.py`) owns MineNetwork integrity gates,
owning-geometry resolution (1e-6 m length sync, canonical fromNode→toNode
orientation), deterministic NODE/EDGE sampling (`SENSOR:CAND|DEMAND:...`
ids with the same endpoint-dedup contract as Phase 11) and the
network-geodesic distance machinery. Both builders consume it; neither
reimplements it.

**`NETWORK_DISTANCE_MONITORING_THRESHOLD_V0_1` is NOT a physical
gas-detection model.** A sensor candidate covers a monitoring demand iff
the shortest PHYSICAL path distance through the MineNetwork is ≤
monitoringRangeM (+1e-6 m). It is a monitoring-LAYOUT spacing proxy —
never Euclidean through rock (605 m-vs-5 m regression pinned), and no
ppm/airflow/diffusion/response-time/probability is computed. The
`SensorCoverageModel` strategy (`infrastructure/coverage.py`) owns the
distance→coverage conversion and is injectable, so a physically grounded
model can replace it without touching `SensorBuilder`.

**`GREEDY_SET_COVER_V0_1` is deterministic but not globally optimal**
(`optimalityClaim = false`). From the EMPTY set it repeatedly selects the
candidate with the highest uncovered-demand gain (unit sensor cost,
uniform demand weights — explicit v0.1 assumptions, rule 96), ties broken
by lexicographically smallest candidate id; unmeetable targets fail typed
(`INFEASIBLE_SENSOR_COVERAGE`). No connectivity requirement exists for
sensors. Assignment eligibility is strategy-owned: each covered demand is
served by its nearest covering sensor, ties by smallest sensor asset id.

Accepted default (454 edges / 15,820 m, default config — same 40/20 m
sampling as Phase 11, hence identical 547 candidates / 1,063 demands): 131
selected sensors (greedy baseline sensor count), coverage 1.000,
monitoring mean 30.1 m / max 60.0 m, ~0.2 s, byte-deterministic modulo
sourceRevision.

## Phase 10 — MineTimeline (rules 81–86)

`timeline.json` lifts the immutable geometry chain onto a relative
continuous day axis (startDay 0, no calendars). A typed `ScheduleConfig`
supplies every rate — transparent synthetic baseline defaults (ramp 4 /
drift 5 / crosscut 4 m/day, prep 5 d, stoping 1000 t/day, mucking
1500 t/day, backfill 500 m³/day, cure 7 d), never hidden constants and
never calibrated productivity claims.

Task graph: exactly one development task per network edge
(`TASK:DEVELOP:{edge.id}`; RAISE/SHAFT fail `UNSUPPORTED_DEVELOPMENT_TYPE`)
and exactly five tasks per stope (PREP → STOPING → MUCKING → BACKFILL →
CURE). RAMP tasks chain sequentially along the topology-validated
portal→deeper decline; each level's developments are rooted at LEVEL_ENTRY
via deterministic duration-weighted Dijkstra on the undirected physical
subgraph, and stope preparation depends on BOTH access crosscuts (rule 85).
The precedence-only earliest-start solve uses deterministic Kahn ordering
with stable task-ID tie-breaking; cycles fail explicitly (rule 82).

Every development carries backend-computed normalized chainage fractions
aligned 1:1 with its owning centerline points, hard-validated against
`edge.length3d` within 1e-6 m (rule 83), plus exact-boundary state
transitions (rule 84). The frontend only evaluates these contracts: partial
chainage clipping with one interpolated cut point, state-driven stope
materials, and 4D-mode suppression of static excavation layers (rule 31).

Default acceptance (accepted Phase 09 topology): 454 development tasks
(13 RAMP + 220 DRIFT + 221 CROSSCUT), 1020 stope tasks (204 × 5), 1474
total; ramp completion day ≈ 959.1, first stoping day ≈ 392.8, baseline
end day ≈ 1106.3 — the duration of the synthetic precedence-only baseline,
not a production forecast.

## Phase 20A — layout-v2 parametric family search (`layout/`, rules 141–152)

Inputs: the authoritative portal (`default_portal`, generic frame use),
the required levels of the ONE existing generator, in-plane orebody
sections at each level (world-origin-anchored 2 m grid classified by
`contains`; access distance = KD-tree nearest inside sample + 24-step
bisection along that segment → an UPPER bound, never optimistic), and a
footwall track = sample-weighted linear fit in z of the per-level footwall
edge references (an implicit body has no global strike; the fit is what
the families follow).

Families (closed form, chord-exact descent so the delivered per-edge
gradient never exceeds g):

- SPIRAL: straight approach → single arc → drifting helix of radius
  `R = ΔZ/(2π·g·n)` whose axis follows the footwall track offset by
  `standoff + R` in the rotated horizontal normal (`entryOrientation`);
  the approach gradient is tuned within `[f·g, g]` so level crossings land
  on the ore-facing angle. Non-uniform level intervals are typed
  infeasible.
- LONGITUDINAL: one-direction along-strike corridor tilted by the footwall
  drift per metre of descent, clipped to the world margin, extended at most
  `longitudinalExtension` past the body.
- SWITCHBACK: `k` legs per level of equal length `ΔZ/(k·g) − π·R_min − s`
  joined by constant-sense minimum-radius hairpins; the pair drift of the
  footwall is absorbed by bulging the hairpin (`R_min + |drift|/2`); a
  landing straight closes the last cycle exactly on the deepest level.
  Phase 20C.1-S hairpin STATION `s`: a declared finite axis
  (`switchback.stationLengthsM`, `None` → `[0, 2 × minimumTurnoutStraightBuffer]`
  = {0, 50 m}; 50 m is a planning default — twice the turnout straight
  buffer so a turnout centred on the station keeps its ± buffer inside the
  straight — never a statutory value). With `s > 0` every hairpin is
  arc(π/2) + straight(`s`) + arc(π/2) (pieces `HAIRPIN_c_IN`, `STATION_c`,
  `HAIRPIN_c_OUT`), the station runs perpendicular to the legs so the leg
  spacing becomes `2·R_min + s` (`derived.legSpacing`), and the station's
  horizontal travel is subtracted from the leg (rule 143 coupling: a station
  makes `LEG_TOO_SHORT` earlier, exactly as the arc does). Candidate ids
  gain `-s<m>` only for `s > 0`, so every pre-20C.1 id is unchanged; station
  candidates compete on the same score with no threshold change.

  Measured (commit S, `golden/phase20c1_s_layout_v2.json`, 92 candidates,
  `phase20c1_s_vs_20b2_layout.json`): every winner, ranking and feasible
  count of the 7 golden cases is unchanged and no metric drifts; the only
  contract change besides the enumeration (68 → 92, cheap-feasible +12 per
  TABULAR case, +6 on GEOMETRY-STRESS) is the GEOMETRY-STRESS shortlist
  order. Station diagnostics are consistent with the plain hairpins they
  replace (TABULAR k1: 16 reversals / 16 hairpin runs / ≈ 3 000° for both
  `s = 0` and `s = 50`; 3D length identical because the station is taken
  from the leg). Every k2 station candidate is `LEG_TOO_SHORT`
  (ΔZ/(2·g) − π·R_min − 50 < 20 m on all cases), and on GEOMETRY-STRESS
  (15 m levels, R_min 20 m) so is every k1 station candidate at g = 0.12
  (leg 125 − 62.8 − 50 = 12.2 m). NO station candidate entered the
  production shortlist of 12 on any case: the stage-3 lower-bound proxy
  ranks it below its plain twin (the far leg sits `s` further from the
  ore, so more levels exceed the stage-2 reach heuristic), and the rule 165
  per-family slot is taken by the plain k1 switchback. The S golden
  therefore still reports GEOMETRY-STRESS = NO_FEASIBLE_CANDIDATE — a
  shortlist starvation, not a geometric constraint: the exhaustive
  diagnostic (`golden/phase20c1_s_stress_station_diagnosis.json`,
  `LayoutV2Search.run(detailed_all=True)`, 51.6 s) validates every
  switchback and finds `SWITCHBACK-k1-p+20-CW-s50-g0.100` FEASIBLE with
  21/21 level accesses (all LS connectors, max access gradient 0.1197 ≤
  0.12, min plan radius 20.0 m, min pillar 11.8 m ≥ 10 m, min plan
  separation 40.1 m ≥ 30 m, max turnout heading change 69.8° ≤ 100°,
  access lengths 43–60 m plus 100.6 m on L21, total score 8.546) — the
  first feasible layout this case has ever had. The other five g = 0.10
  station candidates fail 2–11 levels, all typed `GRADE_LIMIT` (one
  `JUNCTION_SPACING_CONFLICT`), against 8–13 failed levels on their plain
  twins (`TURNOUT_NOT_STRAIGHT` dominant), i.e. the station removes the
  turnout-straightness failure exactly as intended. Getting that candidate
  into the production result is the Phase 20C.1-Q shortlist-yield action,
  not a threshold change here.

Delivered-centerline diagnostics: per-edge gradient, chord-based plan
radius at interior vertices (exact for uniformly sampled arcs), unwrapped
heading change; family signature = cumulative / signed heading change,
turning length (R < 500 m), hairpin runs (same-sense runs ≥ 150°),
reversals (runs within 150°–210°), dominant folded azimuths (15° bins),
turn-direction consistency. Station merge (Phase 20C.1-S,
`analyze_centerline(..., station_merge_max_m)`): two same-sense runs that
are each BELOW 150° and separated only by straight edges totalling at most
the bound are ONE run, so an arc–straight–arc hairpin counts as one
reversal / hairpin run / half-turn pair like the plain hairpin it replaces
(the turning-burden score is not escaped by inserting a station). The
search passes `max(stationLengths) + sampleSpacing`; two full hairpins
around a short leg are never merged (each is already ≥ 150°); `None`
keeps the plain rule. Measured on the TABULAR reference: spirals
show ≈ 2 400–6 200° cumulative change, consistency 1.0, 0 reversals;
2-leg switchbacks 13 reversals; longitudinal ≈ 150° with ≤ 1.

Search: cheap stage on every candidate (grade ≤ g_max + 1e-9, plan radius
≥ R_min − 0.05 m, inside the world, monotonic, all serviceable levels
served), shortlist of 12 by the Phase 20B.1 D cheap LOWER BOUND of the
weighted total (`w_dev·(L/L_ideal + 0.5·meanAccess/reach) +
w_geom·(unusedGrade + 0.5·turningFrac + maxAccess/reach +
20·meanCurvature + 0.05·reversals + 0.02·hairpinRuns +
0.05·equivalentHalfTurns)`; geology, the
access length and the clearance headroom are the omitted non-negative
terms — the rule 165 corrective after the audited proxy missed exhaustive
winners at ranks 40/62 and 22/26; additionally every declared family's
best cheap-feasible candidate holds a shortlist slot, displacing the
proxy tail so the bound stays 12 and the order stays (proxy, family
order, id)), detailed stage through
`design/validation.evaluate_and_validate` + `accepted_mask` (rule 52
portal transition), clearance report under the evaluator's policy,
`design/exposure.measure_exposure`, scores:

    development = L/L_ideal + 0.5·meanAccess/reach
    geology     = 10·coreFrac + 3·damageFrac + 5·poorRockFrac + 0.1·crossings
    geometry    = unusedGrade + 0.5·turningFrac + maxAccess/reach + clearanceHeadroom
                  + 20·meanCurvature(rad/m) + 0.05·reversals + 0.02·hairpinRuns
                  + 0.05·equivalentHalfTurns
                  (Phase 20B.1 D-2: the measured family signature priced in —
                  a priori round coefficients, never reverse-engineered to
                  crown a family. Phase 20B.2-B: equivalentHalfTurns =
                  cumulative |Δheading| (rad) / π is the ABSOLUTE turning
                  burden in 180° units — the audit showed meanCurvature,
                  being length-normalized, let a 34-half-turn helix price
                  0.55 while a 17-half-turn k1 switchback paid 1.12 through
                  the absolute reversal / hairpin counts. The coefficient
                  was fixed before the sensitivity run: 180° of steering
                  costs the same 0.05 as one reversal, so a hairpin (180° +
                  reversal) and one helix loop (360°) both price 0.10. It
                  shares its measurement with meanCurvature (density vs
                  count — reported separately, never a family bonus).
                  Measured 0.5× / 1× / 2× sensitivity on the exhaustive
                  feasible sets (golden/phase20b2_turning_burden_audit.json):
                  TABULAR spiral-vs-k1 flips only above 0.077 (k1 wins at
                  0.10), WARPED-301 above 0.103 (spiral wins at 0.10);
                  at the chosen 0.05 the SPIRAL winners stand and are
                  accepted as-is; no family bonus / penalty / multiplier
                  exists)
    total       = w_dev·development + w_geo·geology + w_geom·geometry

Ranking `(feasible, round(total, 1e-9), family order, id)`. Measured
(defaults, Phase 20B.1 D golden): TABULAR reference 68 candidates,
1 feasible in the bounded search (exhaustive diagnostic: 10), winner
`SPIRAL-n1-CCW-e+0-g0.100` (4 679 m, 13/13 levels, 0 reversals,
0.0232 rad/m, total 3.85 vs 5.05 for the best k1 and 5.86 for the best k2
switchback) in ≈ 27 s; WARPED_VEIN seed 301 3 feasible (exhaustive 16),
winner `SPIRAL-n1-CCW-e+0-g0.120` (14/14 serviceable of 18 required) in
≈ 36 s; geometry-stress (15 m levels, R_min 20 m) SUCCESS with
`SWITCHBACK-k1-p+20-CCW-g0.100` (21/21 accesses, 27 reversals; the k2
variants are infeasible on this geometry); WARPED_VEIN seed 307 honestly
returns NO_FEASIBLE_CANDIDATE (all 68 typed). Shortlist audit (rule 165,
`golden/phase20b1_shortlist_audit.json`): missedWinner = False on all 7
golden cases; missedFamilies = [SWITCHBACK] persists on 4 because stage-4
access feasibility is invisible to any cheap bound (the family slot
validates the family's best cheap candidate, which can fail the detailed
gates while a costlier family member would pass) — a recorded
bounded-shortlist limitation, not relaxed and not outcome-tuned away.
Effective Ramp materialization inserts the exact level-crossing vertices
and splits there; boundary tangents are shared chord directions.

## Phase 20B — ramp junctions and level accesses (`layout/access.py`, rules 153–160)

Anchor: backbone point `E + n·standoff + t·axis` with `t` = the projection
of the ramp's level reference clamped to `[lo + 5 m, hi − 5 m]`; TABULAR
uses `footwall_candidate_position(orebody, 0, z, standoff)` and `u`,
implicit bodies the section covariance eigenvector and the footwall-side
extent along its normal.

Junction lattice: chainages `k·10 m` with `z_ramp − z_L ∈ [−10, +45] m` and
horizontal distance to the anchor ≤ 300 m. Connector (Phase 20B.2-A,
`build_cs_connectors`): ONE-TURN CS from the junction pose (ramp heading
θ0) to the anchor POINT P — for each sense s ∈ {L = +1, R = −1} the turning
circle `C = J − s·R·(sin θ0, −cos θ0)` (math angles), `ℓ = sqrt(|C→P|² −
R²)`, tangent-point angle `γ = atan2(P − C) − s·atan2(ℓ, R)`, sweep
`t = mod2π(s·(γ − γ0))` with `γ0 = θ0 − s·π/2`; the word is `S` when
`t < 1e-9`, `LS`/`RS` otherwise, refused (`None`) when `|C→P| < R` or
`t > MAX_TURNOUT_SWEEP = π`. Both senses are always sampled (every 2 m,
arc points exactly on the circle), a pure straight is reported once, and the
planner judges every delivered polyline. The former Dubins CSC (LSL / RSR /
LSR / RSL to the anchor POSE) forced a second, terminal arc — often a
near-loop — so that the access met the drift heading exactly; that
G1-heading weld was never an engineering requirement (a T/Y junction into
the drift is), so the terminal heading is now the actual final-straight
heading, the weld at the level entry is position-only and
`terminalHeadingMismatchDeg = ∠(terminal heading, drift AXIS) ∈ [0°, 90°]`
is reported per access (never gated). Per-access observability adds
`turnoutArcLength`, `straightLength` and `pathToChordRatio =
horizontalLength / junctionToEntryPlanSep` (a diagnostic — a ratio of 1
is NOT an acceptance criterion). z follows the Phase 20B.x ramp-floor
profile below (before 20B.x it was linear in delivered chord length, one
constant edge gradient `Δz / Σchord`).

Acceptance on the delivered branch: `max |Δz / chord| ≤ g_max + 1e-9` over
every delivered edge (20B.x; before it the single chord gradient), circumradius
≥ R_min − 0.05 m, 15 m ≤ L ≤ 300 m, `evaluate_and_validate` with cover
established (world, terrain, cover, restricted, orebody buffer under the
policy), clearance ≥ required, profile boundary points through
`envelope_masks` (0 hard, 0 above terrain), junction spacing ≥ 40 m.
Phase 20B.1 B hard gates on every candidate (typed, never clamped):
turnout curvature — cumulative |Δheading| of the delivered ramp over
junction ± 25 m ≤ 100° (rejects a turnout inside a near-minimum-radius
turn; a true straight-insert requirement needs Phase 20C family support);
junction → entry PLAN separation ≥ 6 × width (30 m default); rock pillar —
branch-to-ramp excavation separation ≥ 2 × width (10 m default) on samples
beyond the geometry-derived taper `s* = R·arccos(1 − (pillar + width)/R)`
(≈ 25.3 m for the defaults; quarter-turn + straight beyond one radius),
terminal always judged. Since 20B.1-v2 (1.2) that separation is the
DIRECTION-AWARE sampled envelope gap (`layout/access.py::gated_separation`):
for every judged branch sample the closest-centerline pair
(`nearest_on_polyline`) gives `u` = branch → ramp, and each tunnel's
gravity-aligned cross-section contributes its support along `u`
(`profile_support`: the `ProfileShape` vertices at `x·right + y·up` in the
rule-26 frame of that tunnel's tangent) —

    gap = d_centerline − support_branch(+u) − support_ramp(−u)

Horizontal parallel drives read `width/2 + width/2` (the former fixed rule,
unchanged); a drive BELOW another reads `height + 0` (the lower profile
reaches `height` up to the upper floor centerline, which has no downward
extent), and a sloped pair reads `height·cos(slope)`. This is a cross-section
support at the sampled closest pair — not an exact swept-surface /
mesh-to-mesh distance (Phase 20D) — and a sample whose direction to the ramp
runs along its own axis (an access driving straight away from the ramp)
contributes 0 there, which the taper exclusion already covers. The isotropic
`hypot(width/2, height)` on both sides (≈ 11.2 m) is deliberately not used. Selection among the survivors stays
`(access_length_cost(L, P), L, junction chainage, sense S < LS < RS)`
(rule 163; the sense rank is `CONNECTOR_SENSE_ORDER`) — the
length cost is SECONDARY to the gates. A level that fails with junction-
spacing conflicts re-runs its search ignoring only the used spacing as the
B-5 assignment diagnostic (starvation vs geometry); nothing is relaxed for
the recorded result.

Measured (TABULAR reference, 20B.1 defaults): 68 candidates, 2 feasible
under the hard gates, winner `SWITCHBACK-k2-p+20-CW-g0.120` with 13/13
accesses — per level: pillar 10.2–16.1 m, plan separation 33.2–39.4 m,
turnout 23–52° over ± 25 m, branch 66–91 m; stage-4 total ≈ 20 s (the
pillar gate evaluates every surviving connector against the full ramp
polyline). WARPED-301: winner `SPIRAL-n1-CCW-e+0-g0.120`, 14/14 accesses,
pillar 10.1–13.8 m, turnout 81–91° (a gentle helix passes the 100° gate by
design), branch 48–97 m.

### Phase 20B.x — RAMP_ACCESS vertical continuity (`ramp_follow_vertical`, rule 188)

Why. With the 20D.1.2 child-floor clipping in place the emitted geometry
at every RAMP→LEVEL_ACCESS junction was correct (retained child floor
inside the parent 0.00 m², ramp-corridor probes 0), and the physics
acceptance then exposed the DESIGN itself: the branch started at the
junction elevation with one chord gradient (−7.3 % / +0.7 % / −6.8 % on
the TABULAR fixture, −2.4 … −3.2 % on WARPED-301) while the ramp kept
descending at 12 % under the shared corridor, so where the walking surface
hands off from the ramp floor to the access floor (s ≈ 8–10 m along the
branch) the access floor sat ABOVE the ramp floor by a vertical step:
TABULAR L01 +0.30 m, L02 +1.10 m, L03 +0.35 m; WARPED-301 L03 +0.50 m,
L04 +0.52 m, L05–L16 +0.51 … +0.67 m (first LEVEL_ACCESS floor hit minus
the last ramp-floor hit, rays down the emitted GLB at 1 m stations of the
access centerline). A 0.3 m dynamic capsule without autostep does not
climb that.

Rule. The connector keeps its plan geometry (one-turn CS, 2 m stations)
and assigns z in two regimes from the junction outward:

* RAMP-FLOOR FOLLOW: station `k ≥ 1` takes the ramp floor elevation
  beneath it — `z_ramp` interpolated at the nearest point of the PLAN-
  projected ramp polyline (`RampFloorReference.floor_elevation`; the
  gravity-aligned ramp floor is horizontal across its width, so the
  nearest-centerline elevation IS the floor under the branch) — for the
  contiguous run of stations whose plan distance to the ramp centerline is
  `< tunnel_width` and whose projection is interior to the ramp (a
  projection clamped at the window's terminal vertex has no ramp floor
  beneath it: the fixture's L04 junction sits 4.5 m before the ramp end).
  The last station never follows, so the tail always has one edge.
* VERTICAL CURVE + CONSTANT TAIL: from the hand-off station `h` a parabolic
  vertical curve of `L_v = K·|g_t − g_h|` metres (`VERTICAL_CURVE_K` = 100 m
  per unit algebraic grade difference — at most 1 % grade change per metre,
  0.02 per 2 m station = 1.15°, which keeps the 3-D ring turn of a
  minimum-radius turnout, 2 m / 18 m = 6.37°, inside the sweep's 7°
  `ringMaxTurnDeg` contract; the first, kinked implementation measured
  9.64° / 8.89° on the TABULAR fixture's L02 / L04 and the development-mesh
  sweep refused it) carries the grade from the last following edge `g_h` to
  the tail gradient `g_t`, and the constant `g_t` then reaches the entry
  EXACTLY. `g_t` is closed form (`vertical_curve_tail`): with
  `Δ = g_t − g_h` and remaining length `L_r`,
  `dz = g_h·L_r + Δ·L_r − (K/2)·Δ·|Δ|`, the smaller root so `L_v ≤ L_r`;
  when even the whole tail is shorter than that curve the entire tail is the
  parabola (`g_t = 2·dz/L_r − g_h`, reported `verticalCurveLength = L_r`) and
  the hard gradient gate judges the result. The grade profile is monotone
  after the hand-off, so the delivered maximum edge gradient is
  `max(|g_h|, |g_t|)` and a branch has at most one vertical direction change.

Without a reference (`floor=None`, unit tests) the profile is the legacy
chord-exact one bit for bit. The hard gate judges `max |Δz / chord|` over
every delivered edge; the access reports `maxGradient` (that maximum),
`tailGradient`, `rampFloorFollowLength` (hand-off chainage),
`verticalCurveLength` and
`verticalProfile = RAMP_FLOOR_FOLLOW_VERTICAL_CURVE_CONSTANT_TAIL`. The
ramp-floor query is restricted to the junction's own ramp run
(`RampFloorReference.window`: chainage `[junction − width, junction +
2·taper + width]`, ≈ 55 m ≪ half a minimum-radius helix turn): a SPIRAL
stacks its turns on ONE plan circle, and the first, unwindowed plan
nearest point read the turn one pitch above or below the junction on
WARPED-301 (measured 25 / 50 / 125 m 'lips', the helix pitch multiples).
Junction, entry,
plan samples, connector word / pieces / terminal heading, the ramp
centerline and every downstream topology are unchanged (V4: plan samples
and endpoints are bit-identical to the chord-only connector); the same
code path serves the geometric screen and stage 4, TABULAR and WARPED.

What the rule proves and what it does not. Along the traffic centerline
the branch floor lies ON the ramp floor through the overlap, so the
design-side seam step at the hand-off is 0 (tested to 1e-9) and the
per-edge gradient there is `g_ramp · cos φ` (φ = departure angle), never
more than the ramp's. An un-banked (rule 26) branch cross-section can
coincide with the inclined ramp floor only along ONE curve, so the retained
child floor beyond the ramp wall sits above the ramp floor by
`g·(λ − w/2)·tan φ` at the wall crossing of its floor cross-line (λ = plan
offset of the branch centerline): 0 where the centerline itself crosses
the wall, growing to `g·(w/2)·sin φ_h ≈ 0.20 m` at the far end of the
opening (`λ_h = (w/2)(1 + cos φ_h)`, 12 % ramp, R = 18 m, w = 5 m). An exact
wall-line match would require a branch gradient of
`g·(sec φ + (λ − w/2)/(R cos² φ))`, which exceeds `g_max` beyond φ ≈ 20°
(1.14 g at the centerline crossing, 1.5 g at the far end) — the hard gate
forbids it by construction, and a g_max-limited variant that tracks the
wall crossing was evaluated analytically (far-end residual ≈ 0.17 m, i.e.
no material gain for a rule that couples the branch design to `g_max`).
The far-end residual is the recorded limitation; a banked junction floor
belongs to the Phase 20D unified development mesh. The 20D.1.2 clipping is
unchanged: with the branch on the ramp floor the child floor is at or
below the ramp floor inside the ramp footprint (clipped at the ≤ tol
boundary or retained SUNK under the ramp floor, never above it), so the
retained-inside-area / ramp-corridor-probe evidence keeps its zeros.

Golden consequence (layout-v2 suite, `phase20c4_layout_v2.json` → `phase20bx_layout_v2.json`):
TABULAR-REFERENCE, CUT_AND_FILL, WARPED_VEIN-301/307, IRREGULAR and
ACCESS-INFEASIBLE keep their winners and level counts; access lengths move
by ≈ +0.02 m and `winnerMaxAccessGradient` rises from the old chord value
to the ramp-follow value (the branch now carries the ramp's grade through
the overlap). GEOMETRY-STRESS (15 m sublevels, R = 20 m, 10 % ramp, access
`g_max` 0.12) loses its SWITCHBACK winner: 9 of its 21 levels (L01, L03, …
L17) were served by 21–27 m accesses climbing at ≈ 10.2 % straight out of
the junction elevation — the unphysical floor step itself — and once the
branch starts ON the descending ramp floor the same entry cannot be reached
inside 12 %: typed GRADE_LIMIT (25–27 connectors per level), while every
gradient-passing alternative — a 90–160 m descending branch from a junction
above the level — runs alongside the switchback legs and fails the B-2 rock
pillar (17–20 per level); the B-5 diagnostic re-run ignoring junction
spacing finds 0 valid candidates, so greedy starvation is excluded. No
candidate is feasible. This is a HARD CONTRACT change of that stress case
and is reported as such (rule 132); it is not hidden and the rule is not
tuned to keep the old winner (rule 164 precedent). The feasibility
semantics are pinned EXPLICITLY before the baseline moved
(`tests/test_geometry_stress_oracle.py`, slow tier): the old winner is
present and INFEASIBLE for LEVEL_ACCESS_INFEASIBLE only, every failed
level fails on hard gates with GRADE_LIMIT dominant, the pillar refusing
the rest and the B-5 starvation diagnostic at 0, and at the connector
level (same lattice, r_min, g_max, taper) an access the chord-only profile
admitted is refused by the gradient gate because it first descends with
the ramp floor, while every branch the gradient gate still admits fails
`gated_separation` against the pillar requirement. Only then was the
baseline regenerated on the same HEAD
(`python -m minegen.regression layout-v2 --suite full --label phase20bx_layout_v2 --out golden`,
bit-identical to the pre-decision scratch run: 0 contract / 0 metric
differences) and compared
(`layout-v2-compare golden/phase20c4_layout_v2.json golden/phase20bx_layout_v2.json`
→ `golden/phase20bx_vs_20c4_layout.json`, 20 contract-field changes, 85
metric drifts): every winner-preserving fixture keeps winner, feasible
count, level count, status and top-3 ranking, geometry / geology scores
are bit-identical and the score delta is the development term of the
longer branches. WARPED_VEIN-307 keeps its winner, score and 9/9 levels;
three shortlist slots swap because the CONSERVATIVE-side geometric screen
(rule 176, a HEURISTIC there) now blocks 5 / 1 / 4 levels of the departing
candidates under the follow profile, so three zero-blocked candidates take
their slots and stage 4 validates them at 9/9 — the departing ones are
NOT_VALIDATED, never refuted. `phase20c4_layout_v2.json` retired to its
CSV under the retention policy.

The AC-01G characterization freeze (`tests/test_layout_characterization.py`,
LAYER A discrete record + LAYER B same-runner base-vs-HEAD proof) is a second,
independent behaviour pin and moved in a SEPARATE commit, exactly as its own
failure text prescribes (explain, then `scripts/generate_characterization_baseline.py
--force --source-sha <sha>` from a clean `git archive` of the new freeze SHA and
move `BASELINE_GIT_SHA`). Its CI failure on the re-baselined HEAD was the
expected signature of this change, read through the discrete record: on
TABULAR-REFERENCE, WARPED_VEIN-301 and ACCESS-INFEASIBLE the enumeration,
shortlist order, ranking, winner and per-candidate status census are
UNCHANGED; every differing leaf is either a stage-3 access-screen rejection
count (`GRADE_LIMIT` rises — e.g. TABULAR L01 19 → 28 — because a junction
whose branch must first descend with the ramp floor before climbing to the
entry now fails the gradient gate that the chord-only profile admitted;
`INSUFFICIENT_RAMP_PILLAR` falls correspondingly because the gradient gate
runs first and the same junctions no longer reach the pillar gate), the
matching stage-4 `candidatesValid` / rejection counts, or one of the four
additive per-access keys (`verticalProfile`, `rampFloorFollowLength`,
`verticalCurveLength`, `tailGradient`; `keyPathShape` +4, nothing removed).
GEOMETRY-STRESS records the hard-contract change the oracle test pins
(`winnerId` → None, `feasibleCount` 1 → 0, status NO_FEASIBLE_CANDIDATE, the
shortlist re-ordered by the now-blocked levels). The freeze SHA moved from
`3951d98d` to `b13319cf` (the HEAD whose `backend/src` carries rule 188;
the re-freeze commit itself touches no production source, so LAYER B's
archive-vs-HEAD comparison is a same-source identity by construction).

Residual measured on the regenerated acceptance fixtures: WARPED-301 L16
(the junction 8.8 m before the ramp's terminal ring) keeps one child-floor
sliver 0.05 m above the ramp floor at 0.8 m before the terminal plane,
lateral 2.0 m — inside the 20D.1.2 tolerance surface (max intrusion
0.060 m ≤ 0.1 m) and counted by the ramp-corridor probe as 1 non-ramp first
hit of 55; every other RAMP_ACCESS junction probes 0.

## Phase 20B.1 — stand-off / clearance semantics audit (S1) and local refinement

### C-1 distance-concept audit (roadmap item S1, executed here)

Seven DIFFERENT distance concepts, audited call-site by call-site. None is
additive with a path length (rule 168); each row names what the value is
measured FROM and applied TO.

| Concept | Default | Measured from → applied to | Read by | Kind | Finding |
| --- | --- | --- | --- | --- | --- |
| `RampConstraints.clearance` | 3.0 m | (intended: inside-profile operating clearance) | **nothing** | user schema field | UNWIRED — declared, typed in the frontend, consumed nowhere. Documented as RESERVED on the model; wire or remove deliberately (schema change), never silently repurpose. It does NOT duplicate `orebody_exclusion_buffer` in effect because it has no effect. |
| `DesignConfig.orebody_exclusion_buffer` | 5.0 m | orebody surface (signed distance under the active policy) → every centerline sample and every excavation-envelope point | `design/constraints.py` (context), `design/cost_field.py` (hard reject + sterilization ramp), `layout/search.py::required_clearance` | user engineering constraint | the ONE hard orebody buffer |
| layout-v2 required centerline clearance | `buffer + hypot(width/2, height)` ≈ 10.59 m | orebody surface → the FLOOR CENTERLINE, derived so the whole profile envelope stays outside the buffer | stage-4 validation, access planner | derived | consistent envelope basis |
| `ramp.footwall_access_offset` | 20 m | footwall footprint edge (⊥, ore side → out) → legacy rule 43 target line AND the level-development anchor plane | `design/targets.py`, anchor stand-off default | user planning value | the LEVEL-DEVELOPMENT plane |
| `layout.footwall_standoff` | None → `footwall_access_offset + 6 × tunnel_width` = 50 m | footwall footprint edge → the main-ramp CENTERLINE's ore-facing nearest approach (SWITCHBACK near-leg centerline, SPIRAL helix rim, LONGITUDINAL corridor centerline — code semantics; the old docstring said "corridor edge" and was wrong) | `layout/families.py` corridor placement | user override of a derived default | **the audited misuse**: it previously defaulted to the SAME `footwall_access_offset`, putting the permanent ramp corridor IN the level-development plane — measured envelope separation −4.9 m on 12/13 reference levels (commit O). The new default keeps explicit spatial corridor margins (`RAMP_CORRIDOR_MARGIN_WIDTHS = 6` tunnel widths: two half-spans + a two-width pillar + a three-width turnout-taper allowance `R·(1 − cos(s*/R)) ≈ 15 m`, so a post-taper access can hold the full pillar everywhere, not only at its terminal); spatial + spatial, never a path-length sum |
| `access.anchor_standoff` | None → `footwall_access_offset` (raised to `required + errorBound + 1` under a conservative basis) | footwall footprint edge → the LEVEL ENTRY point | `layout/search.py::anchor_standoff` | user override | with the stage-4 REFINED bound the raise shrinks (WARPED 301: 22.36 → 20.0 m) |
| WARPED conservative error bound | `1.5 × ‖lattice spacing‖` (10.77 m coarse / 5.39 m refined ×2) | derivation, not a distance concept: boundary discretization ≤ 1 diagonal + trilinear ≤ 0.5 diagonal | clearance policies | derived, formally conservative | narrowed ONLY by shrinking spacing (C-2), never by lowering 1.5 |
| `preferred_access_length` | None → max(15, 6 × width) = 30 m | PATH LENGTH along the branch | access selection cost | user planning default | not a spatial stand-off; never added to one (rule 168) |

### C-2 stage-4 local clearance refinement (implicit bodies)

Stages 2–3 keep the whole-body lattice (basis `COARSE_CONSERVATIVE`). For
each shortlisted candidate, stage 4 builds ONE local window — the bbox of
(a) centerline samples whose coarse certification falls below the required
clearance and (b) the level-entry corridor (preliminary anchors under the
coarse stand-off) — padded by `required + coarseBound + 2 m`, clipped to
the derived-geometry box, re-sampled at `spacing / clearance_refinement_factor`
(default 2), EDT + the SAME `1.5 × ‖spacing‖` bound (basis
`REFINED_CONSERVATIVE`). A window-boundary clamp (`min(EDT, distance to a
clamped window face)`) keeps the certificate a true lower bound against
solid outside the window; faces at or beyond the analytic local bounds are
never clamped. Outside the window every point keeps its coarse
certification (`max` of two lower bounds). Budget
`clearance_refinement_max_cells` (default 8 M) skips refinement with an
explicit per-candidate diagnostic; measured windows: WARPED-301 winner
26 × 154 × 81 = 324 k cells (~0.35 s), bound 10.77 → 5.39 m, anchor
stand-off 22.36 → 20.0 m, total access 1 025 → 611 m.

One certification per selected design (20B.1-v2 1.1). The candidate-specific
policy is NOT persisted: `LayoutV2Search.candidate_policy(result, id)`
rebuilds it deterministically from the retained stage-4 context (the same
`_candidate_policy` inputs — candidate points, serviceable levels, coarse
policy, config) and fails closed when the rebuilt refinement provenance
(applied / reason / factor / spacing / shape / cells / bound) differs from
the candidate's recorded report. `DesignService._selected_candidate_policy`
resolves the selection (`candidateId + layoutRevision`, stale → 409
`LAYOUT_V2_SELECTION_STALE`), restores the certification from its recipe
(shared search setup + the catalogue centerline of the selected candidate,
`layout.certification.restore_candidate_policy`) and verifies basis,
refinement provenance and error bound against the persisted `clearance`
block (→ 409 `LAYOUT_V2_CLEARANCE_MISMATCH`); it never re-runs the search
and never restores a policy from the recorded numbers (AC-01D). Selection
materialization, the Phase 06 tunnel sweep, the level builder and the
development sweep all take `_active_clearance_policy` — the selected
candidate's certification when LAYOUT_V2 is active, the world policy (EXACT
for analytic bodies, numerically unchanged) for LEGACY. `level_accesses.json`
reports the candidate's actual `clearanceBasis` / `clearanceErrorBound` /
`clearanceRefinement`; the catalogue's top-level `clearanceBasis` keeps its
whole-body search meaning. The shortlist bound is validated to be at least
`len(FAMILY_ORDER)` (1.3) so the per-family reserved slot never exceeds it.

`EXACT` remains the analytic-body basis only; an implicit body is never
labelled EXACT (rule 134) — its bases are COARSE_CONSERVATIVE /
REFINED_CONSERVATIVE, both carrying their actual `latticeSpacing` and
`errorBound` in the candidate report.

## Phase 20C.1 — hairpin station, shortlist yield, WARPED seed survey

### Q — shortlist-yield audit and the geometric access screen (rule 176)

Instrument: `python -m minegen.regression layout-v2-yield` (diagnostic,
`golden/phase20c1_q_yield_before.json` on the commit-S search,
`_after.json` on the commit-Q search). For every golden case and family it
records each cheap-feasible candidate's FAMILY-INTERNAL cheap rank (stage-3
lower-bound proxy), production shortlist membership, exhaustive detailed
outcome, typed failure reasons and per-level access failure reasons, and
per family a Mann–Whitney rank AUC (proxy rank vs detailed pass), the
Spearman correlation of proxy vs detailed total among passes and the family
rank of the best feasible candidate. The decision rule was fixed BEFORE the
numbers (`YIELD_AUC_CORRELATED = 0.6`, `YIELD_MIN_PAIRS = 5`): a correlated
family gets an audited top-N reservation, an uncorrelated one gets its
proxy term fixed.

Measured on the commit-S search (7 cases, 92 candidates each), with the
CORRECTED pair-weighted within-case pooling (closeout A-1; the Q values are
kept in brackets — the pooling bug never touched a per-case AUC):

| family | pooled rank AUC | pairs | cases used | pass / fail | verdict |
|---|---|---|---|---|---|
| SPIRAL | **0.673** (Q reported 0.665) | 196 (was 1 428) | 4 of 7 | 14 / 102 | correlated |
| SWITCHBACK | **0.507** (Q reported 0.489) | 1 119 (was 8 789) | 5 of 7 | 47 / 187 | NOT correlated |
| LONGITUDINAL | — | 0 | 0 of 7 | 0 / 0 | no cheap-feasible candidate on any case |

Both verdicts, and therefore the Q action, are unchanged by the correction:
SPIRAL stays above the a priori 0.6 threshold and SWITCHBACK stays below it
(0.507 is barely better than the 0.5 of a coin). The pair counts shrink
because the discarded pooling counted every cross-case pair — comparing a
rank-1 candidate of one case with a rank-6 candidate of another, which are
different scales.

Among feasible switchbacks the proxy orders the TOTAL well (Spearman
0.93–0.98), so it is a sound score bound; what it cannot see is level-access
feasibility, which decides every switchback detailed failure
(`LEVEL_ACCESS_INFEASIBLE`: TURNOUT_NOT_STRAIGHT 65 / 67 level failures on
WARPED-301 / GEOMETRY-STRESS, GRADE_LIMIT 52 / 84, INSUFFICIENT_RAMP_PILLAR
40 on TABULAR). Consequences before the action: GEOMETRY-STRESS's only
feasible candidate (the commit-S station switchback) sat at family rank
15 / 18 (global 18 / 21) and was never validated (`winnerMissedByShortlist`
= true); WARPED-301's first feasible switchback sat at family rank 5 with 4
switchback slots (`missedFamilies = [SWITCHBACK]`, 9 feasible switchbacks
exhaustive, 0 in production); TABULAR's shortlist validated 12 candidates
of which 5 passed.

Action ("fix the proxy term" branch, no coefficient): the stage-3 order
gains an exact prefix. `geometric_access_screen` runs, for every
cheap-feasible candidate, the evaluator-free stage-4 access gates on the
delivered polyline through the SAME `_search_level` code path
(`geometric_only=True`): the junction lattice, B-3 turnout curvature, B-1
plan separation, connector availability, gradient, length, plan radius and
the B-2 direction-aware rock pillar, with the junction-spacing assignment
ignored and coarse-stand-off anchors. A level with no passing candidate is
BLOCKED. Order = `(blockedLevels, proxy, family, id)`; nothing is rejected,
the bound (12) and the per-family slot (rule 165) are unchanged,
`accessScreen` is shipped per candidate.

What BLOCKED proves is decided by the CLEARANCE POLICY, never by the orebody
type (closeout B), and every screen result declares it as
`accessScreen.authority`. `anchor_standoff` raises the stand-off above the
configured value exactly when `basis != "EXACT"`, so:

- EXACT (`ExactClearance`): the screen anchor IS the stage-4 anchor and the
  gates are the same gates — BLOCKED is a NECESSARY CONDITION, and the
  tabular test pins `blocked ⊆ failed` for every detailed candidate and
  `blocked = 0` for every FEASIBLE one.
- CONSERVATIVE (`ConservativeClearance` / `RefinedConservativeClearance`):
  the screen anchors sit at the COARSE stand-off while stage 4 may refine
  the bound, shrink the stand-off and move the entry — BLOCKED is a
  HEURISTIC. The subset contract is not applied and not tested there; the
  warped test pins only the declared authority and that the prefix still
  rejects nothing.

Measured after (`golden/phase20c1_q_layout_v2.json`,
`phase20c1_q_vs_s_layout.json`, `phase20c1_q_shortlist_audit.json`): winner
unchanged on the 6 previously decided cases with ZERO metric drift (the
KD-tree vertex pre-filter in `nearest_on_polyline` is bit-identical, tested
on random and on-vertex tie queries); GEOMETRY-STRESS becomes SUCCESS in the
PRODUCTION search with `SWITCHBACK-k1-p+20-CW-s50-g0.100` (21 / 21
accesses); feasible counts 5 → 12 (TABULAR, CUT_AND_FILL), 3 → 10
(WARPED-301), 5 → 10 (IRREGULAR); shortlist yield TABULAR 12 / 12 validated
pass (9 switchbacks), WARPED-301 10 / 12, GEOMETRY-STRESS 1 / 12;
`winnerMissedByShortlist` false 7 / 7 and `missedFamilies = []` 7 / 7
(exhaustive feasible 17 / 13 / 1 vs production 12 / 10 / 1 on TABULAR /
301 / STRESS — the remaining gap is the bound, not a missed family or
winner). The screen's family AUC numbers are unchanged by construction (the
proxy itself was not touched). Cost: the screen adds the evaluator-free gate
sweep to stage 2; TABULAR-REFERENCE production search measured 23.4 s
unloaded (stage 1+2 incl. screen 15.5 s, stage 4 7.8 s; 14.2 s before
20C.1, 12 candidates validated instead of 5) — above the ≤ 20 s report
target of the 20C.1 directive, reported as such, not gated.

### W — WARPED_VEIN multi-seed feasibility survey (diagnostic only)

Instrument: `python -m minegen.regression warped-seeds`
(`golden/phase20c1_closeout_warped_seed_survey.json`), the PRODUCTION layout-v2
search on `RANDOM_WARPED_VEIN` seeds 301–332 (32 seeds, one fault, the
fixed list `WARPED_SURVEY_SEEDS`), recording per seed the outcome, the
funnel (cheap-feasible / shortlist / detailed feasible), the dominant typed
failure with its stage (among stage-4 failures when any candidate reached
stage 4), the dominant per-level access failure, the clearance picture
(required vs the best certified conservative minimum, error bound,
COARSE / REFINED basis) and the serviceable / accessible level counts.
Nothing is tuned, changed or persisted by the survey.

Measured (commit W): 32 / 32 seeds realize; **9 / 32 SUCCESS** (301, 305,
317, 318, 319, 326, 328, 329, 332 — 6 spiral winners, 3 switchback) and
23 NO_FEASIBLE_CANDIDATE. Every seed reaches stage 4 with 3–59 cheap-feasible
candidates (12 shortlisted, 3 on seed 302 whose ramps leave the world), so
the funnel is never starved at stage 2. Dominant stage-4 failure on the 23
failing seeds: `LEVEL_ACCESS_INFEASIBLE` 18, `ABOVE_TERRAIN` 5 (the main
ramp breaks the surface — bodies that sit high under relief); the dominant
level-access reason is `GRADE_LIMIT` 17 and `INSUFFICIENT_RAMP_PILLAR` 4
(2 seeds have no access failure at all because no candidate survived the
centerline stage). Clearance is NEVER the binding constraint: the best
certified conservative minimum is 22.7–116.8 m against the 10.59 m
requirement on every seed, with the stage-4 REFINED_CONSERVATIVE basis
(error bound 5.39 m) applied on all 32. Serviceable levels are 7–14 of
9–18 required (implicit bodies leave 1–6 required levels without an
orebody section, reported and excluded per rule 141); the best candidate
reaches 0–14 accessible levels, and on 9 failing seeds it serves all but
1–3 levels. Reading: for irregular bodies the loss is concentrated in the
level-access connector (a one-turn CS branch with a chord-exact gradient
from a junction lattice inside the elevation window to a footwall anchor
placed on the numerical section's principal axis) — the entry's elevation
and horizontal offset from the ramp exceed what 0.12 can bridge inside the
window on 17 seeds. That points at the Phase 20C.2 WARPED level-development
contract (section(z) local frame, anchor placement following the local
trace) and NOT at clearance, the shortlist or the ramp families; no
threshold, policy or default is changed by this phase.

### Closeout B — the screen's authority is the clearance policy's, and it was measured

`python -m minegen.regression layout-v2-screen-audit`
(`golden/phase20c1_closeout_screen_audit.json`) validates EVERY cheap-feasible
candidate (`detailed_all=True`) and counts the levels the stage-2 screen
reported BLOCKED that stage 4 then SERVED — a FALSE BLOCK. Measured:

| case | basis | authority | validated | false blocks | inside the production shortlist |
|---|---|---|---|---|---|
| TABULAR-REFERENCE | EXACT | NECESSARY_CONDITION | 57 | 0 | 0 |
| GEOMETRY-STRESS | EXACT | NECESSARY_CONDITION | 21 | 0 | 0 |
| ACCESS-INFEASIBLE | EXACT | NECESSARY_CONDITION | 57 | 0 | 0 |
| CUT_AND_FILL | EXACT | NECESSARY_CONDITION | 57 | 0 | 0 |
| WARPED_VEIN-301 | COARSE_CONSERVATIVE | HEURISTIC | 48 | 27 | 3 |
| WARPED_VEIN-307 | COARSE_CONSERVATIVE | HEURISTIC | 35 | 2 | 0 |
| IRREGULAR-REACH-EXCEEDED | COARSE_CONSERVATIVE | HEURISTIC | 48 | 27 | 3 |

Zero on every exact case is the necessary-condition contract holding; 56 on
the conservative side is the coarse stand-off being wrong about levels the
refined stage-4 policy can reach. The claim "provably unservable" is
therefore removed from the conservative side of rule 176 and from the code,
`accessScreen.authority` declares which contract applies, and the
`blocked ⊆ failed` test is applied only under EXACT.

Dropping the prefix on the conservative side was then ATTEMPTED (the key
becomes proxy → family → id there) and REVERTED: it fails the family-yield
acceptance
(`golden/phase20c1_closeout_ordering_attempt_shortlist_audit.json`) —
WARPED-301 loses the SWITCHBACK family again (`missedFamilies` [] →
['SWITCHBACK'], production feasible 10 → 3), exactly the regression the Q
screen was introduced to fix; the other three acceptance items held
(`winnerMissedByShortlist` false 7 / 7, GEOMETRY-STRESS SUCCESS with 21 / 21
accesses, the six decided winners unchanged). The prefix is therefore kept
on the conservative side, and the three statements it sits between are kept
apart: the screen never REMOVES a candidate; BLOCKED is not a FEASIBILITY
authority (stage 4 decides); and `screen_blocked` IS still the primary key
of the current bounded search's stage-3 order — a NON-AUTHORITATIVE ORDERING
HEURISTIC, which is exactly what `_shortlist_key` implements. It is not kept
because it costs nothing — it demonstrably mis-blocks 56 times, 6 of them
inside the validated shortlist — but because removing it regresses the
family yield of the current golden suite, and that mis-blocking stays a
documented Phase 20C.2 limitation. Ordering that side without a mis-blocking
heuristic — by improving the stage-3 proxy so it can see level-access
feasibility — is a Phase 20C.2 candidate, recorded, not attempted here. Post-revert the production search is bit-identical to the
merged 20C.1 baseline (`phase20c1_closeout_vs_q_layout.json`: 0 contract
regressions, 0 metric drift).

### Closeout A — the pooled AUC was mis-pooled, and the shortlist test proved nothing

A-1. `audit_yield` concatenated each family's per-case rank lists and scored
one Mann–Whitney AUC over the union. Family-internal ranks restart at 1 in
every case, so that compares different scales (case A's pass rank 2 against
case B's fail rank 5). `pooled_rank_auc` now pools PAIR-WEIGHTED WITHIN CASE
(`Σ wins / Σ pairs` over per-case counts), records `casesUsed` /
`casesWithoutPairs` / `rankPairs`, and is unit-tested against a fixture where
two internally PERFECT cases (AUC 1.0 each) pool to 1.0 correctly while the
concatenated statistic answers 0.75. The corrected numbers are in the table
above: the Q conclusion holds.

A-2. `phase20c1_q_yield_before.json` / `_after.json` are historical artifacts
(the commit-S and commit-Q searches). Re-running the production search now
would fold closeout B into them, so `python -m minegen.regression.repool`
recomputes ONLY the `pooled` block from each file's own per-case rows —
`familyRank` and `detailedPass` are all the Mann–Whitney counts need — and
stamps `pooledCorrection`. Verified: `cases[]` is byte-identical before and
after, the only key changes are `pooled` and the added `pooledCorrection`.

A-3. `test_shortlist_is_ordered_by_screen_then_proxy` ended in
`assert (...) >= worst or c.params.family is not None`; every candidate has a
family, so the clause was always true and the test constrained nothing. It is
replaced by `test_shortlist_is_exactly_the_reconstructed_bounded_selection`,
which re-implements stage 3 from the candidate results (policy-aware key,
bound, rule 165 family reservation, re-sort) and compares candidate ids
exactly, plus a RED-FIXTURE PROOF: with the key reduced to the id, to the
proxy alone, or with the screen prefix inverted — or with the bound off by
one — the same assertion fails.

Follow-up §2: the first version of that reconstruction still had a defect of
its own — it took the stage-3 survivors to be the candidates with no failure
reasons, which silently drops every shortlisted candidate stage 4 marked
INFEASIBLE. It passed only because the EXACT fixture's whole shortlist
happens to be feasible (12 / 12); measured against the audit it would have
been wrong by 2 candidates on WARPED-301 and IRREGULAR, and by 12 on
WARPED-307 and ACCESS-INFEASIBLE. `tests/shortlist_reconstruction.py` now
derives survivors as `stage_reached == DETAILED` (a cheap survivor whatever
stage 4 decided) or `CHEAP + NOT_VALIDATED`, and keeps the discarded filter
beside it so two regressions can prove the difference: a synthetic case
(cheap survivor → shortlisted → FEASIBLE / INFEASIBLE / outside the
shortlist / cheap-INFEASIBLE) where the old filter demonstrably loses the
detailed-INFEASIBLE candidate, and the REAL WARPED-301 result, whose
shortlist contains detailed-INFEASIBLE candidates and which the old filter
reconstructs incorrectly. The A-3 red-fixture proofs still hold.

### Closeout R — the 32-seed survey re-run on the closeout tree

`python -m minegen.regression warped-seeds` was re-run on the closeout-B tree
over the same fixed seeds 301–332
(`golden/phase20c1_closeout_warped_seed_survey.json`, compared in
`phase20c1_closeout_warped_seed_before_after.json`). Closeout B reverted its
ordering change, so the production search is unchanged and an identical
result is the expected — and confirming — outcome. Measured: **32 / 32 seeds
identical** on every tracked field (status, winner, cheap-feasible /
shortlist / detailed-feasible counts, dominant failure and its stage,
dominant level-access reason, serviceable vs accessible levels, clearance
basis / bound / required, per-seed level-access reason histogram). Aggregates
therefore also hold: 9 / 32 SUCCESS, dominant stage-4 failure
`LEVEL_ACCESS_INFEASIBLE` 18 / `ABOVE_TERRAIN` 5, level-access reasons
`GRADE_LIMIT` 695 · `INSUFFICIENT_RAMP_PILLAR` 256 · `TURNOUT_NOT_STRAIGHT`
84 · `OREBODY_CLEARANCE` 55 · `CONNECTOR_UNAVAILABLE` 7 ·
`JUNCTION_SPACING_CONFLICT` 3. Because nothing moved, there is no
`GRADE_LIMIT` change to attribute — and had there been one, the first
explanation would have been a change in which candidates reached stage 4,
not a change in refinement, which closeout B does not touch.

Clearance (R-4, confirmation not suspicion): all 32 seeds report
`bestClearanceBasis = REFINED_CONSERVATIVE` with `refinement.applied = true`,
factor 2, resolved lattice spacing (2.5, 2.5, 0.625) m and per-seed cell
counts spanning 74 400 – 1 251 292. The identical `errorBound` 5.3855 m on
every seed is the CONSEQUENCE of one factor and one resolved spacing, not a
sign that refinement was skipped. No seed is COARSE-only and none has
`applied = false`.

Runtime: the survey took 1 048 s before and 707 s now. Since the search is
byte-identical, that is machine load, not a code effect — the W baseline ran
concurrently with the PR #22 gate and the 22-case legacy golden on the same
four cores. TABULAR-REFERENCE re-measured on the closeout tree: **15.8 s**
unloaded (stage 1 + 2 including the screen 10.1 s), against 23.4 s measured
under load during 20C.1-Q; both are the same code, so the ≤ 20 s target is
not claimed as met by any change in this closeout — runtime work stays a
Phase 20C.2 item.

## Phase 20C.2A — curved WARPED level development (section(z) geometry)

Implicit orebodies (WARPED_VEIN) develop their levels along a CURVED
section-trace backbone instead of the removed whole-section principal-axis
line (rules 177–180 hold the full contract; `layout/sections.py` is the
module).

Pipeline per required level, candidate-independent parts cached once:

1. **Occupancy** — a world-origin-anchored grid at the resolved effective
   spacing (`<= base stand-off / 4`, power-of-two refinement, budgets
   2 M cells/level and 16 M total validated from the projected shape
   BEFORE allocation), evaluated by deterministic chunked
   `Orebody.contains` — the only membership authority.
2. **Components** — 4-connected labelling; ONE dominant component
   (sampleCount desc, centroid.x asc, centroid.y asc); ignored components
   recorded, never merged or developed.
3. **Outer contour** — marching squares on the dominant component
   (largest |shoelace area| loop, CCW-normalized): a grid-resolution
   boundary, never called an exact ore contact; holes are diagnostics.
4. **Footwall trace** — the dominant footwall-side arc of the contour:
   windowed-secant tangents (± base stand-off / 2), outward normals
   verified against `contains` probes, `track.w_h` ONLY as the
   orientation seed. Ambiguity is typed SECTION_FOOTWALL_AMBIGUOUS —
   there is no PCA fallback.
5. **Offset development backbone** — the level set of the DESIGN
   CLEARANCE POLICY (`signed_clearance`) at the anchor stand-off on the
   level plane, restricted to the arc adjacent to the footwall trace and
   oriented along its chainage. The measure matters: an in-plane 2-D
   offset of the section was measured to under-clear a leaning body
   (WARPED-301 L03: conservative clearance −3.2 m and 82 % of the trace
   below the required clearance at a 20 m plan stand-off) and was
   rejected. The delivered trace is uniform-chainage resampled (2 m),
   box-smoothed at the stand-off scale twice (the piecewise-trilinear
   clearance field's level set carries genuine lattice-boundary corners,
   measured up to ~70° / exact duplicate vertices at compressed ends —
   both below the trace's resolution contract), resampled again, and
   RE-VALIDATED typed: finite, minimum length, no self-intersection, and
   clearance ≥ the required design clearance (hard floor; the stand-off
   stays the planning target, reported in `minSmoothedClearance`).
6. **Curved anchor** — NEAREST_TO_RAMP by admissible chainage (end
   margins), heading = local tangent toward the longer usable side; the
   payload carries traceChainage / traceLength / localTangent / inward
   localNormal / oreContact / selectedComponentId / section spacings. A
   section failure travels as a typed AnchorFailure with IDENTICAL
   handling in the geometric access screen and stage 4 (they differ only
   in clearance policy and stand-off; rule 176 authority unchanged).
7. **Level development** (`levels/builder.py`) — dispatch by the
   development-geometry contract (curved anchors present), never
   isinstance; the backbone is rebuilt deterministically under the
   SELECTED candidate's certified policy and must reproduce the persisted
   entry at its recorded chainage within 1e-6 m (SECTION_TRACE_MISMATCH,
   fail closed). Drifts follow the backbone (`level_drift_gradient` along
   chainage from the never-moved entry); LONGHOLE stations use the
   `stope_length + minimum_pillar` pitch on curved chainage symmetric
   about the trace midpoint; crosscuts run horizontally along the LOCAL
   inward normal — the ± perpendicular of the offset trace's local
   tangent, the ore side decided by bounded deterministic `contains()`
   probes. A station inside the ore or with ore on both perpendiculars is
   a typed per-station failure, never a nearest-cell fallback; a station
   where neither perpendicular finds ore within the bounded probe is
   reported and excluded from the required lattice
   (`NO_PERPENDICULAR_ORE_SUPPORT`, rule 141 precedent). Confirmed
   crosscuts end with a `contains()`-bisection terminal — the OUTSIDE
   end of a ≤ 1e-6 m bracket (`terminalContactGap`). All hard gates are
   the TABULAR path's, unchanged; `levels.json` declares
   `developmentGeometry` and the TABULAR path is bit-compatible
   (`TABULAR_RULE_43`). WARPED stopes stay the typed Phase 09 boundary.

Measured (final goldens, `phase20c2a_layout_v2.json` vs the 20C.1
closeout baseline, `phase20c2a_vs_20c1_closeout_layout.json`): every
EXACT case (TABULAR-REFERENCE, GEOMETRY-STRESS, ACCESS-INFEASIBLE,
CUT_AND_FILL) is byte-identical; the 18 contract differences are
confined to the three CONSERVATIVE cases — WARPED-301 and
IRREGULAR-REACH-EXCEEDED keep 10 feasible candidates but the winner
flips SPIRAL-n1-CCW → SPIRAL-n1-CW (L 4418.89 → 4454.96 m) because the
curved anchors move every entry and with it access lengths and scores;
WARPED-307 stays 0-feasible with shifted per-candidate diagnostics.
Levels + development mesh are SUCCESS end-to-end on WARPED-301 under
the unchanged QA gates (max `terminalContactGap` ≤ 1e-12 m across the
A12 supplement).

32-seed survey (`phase20c2a_warped_seed_survey.json`, before/after in
`phase20c2a_warped_seed_before_after.json`): layout success 9/32 →
19/32. 12 seeds flip to SUCCESS; 2 seeds (319, 328) flip to
NO_FEASIBLE_CANDIDATE — the curved anchor sits on the actual local
footwall geometry and on those seeds some entries become unreachable
for the one-turn CS connector (GRADE_LIMIT / CONNECTOR_UNAVAILABLE);
reported, not tuned around. Level development, which before 20C.2A was
the typed UNSUPPORTED boundary on every WARPED scenario (0 by
construction), is SUCCESS on all 19 layout-SUCCESS seeds
(`SECTION_FOOTWALL_OFFSET_TRACE`). Screen audit
(`phase20c2a_screen_audit.json`): EXACT cases keep 0 false blocks
(the rule 176 necessary-condition contract holds); conservative false
blocks 56 → 40 (3 inside the production shortlist) — still the
documented Phase 20C.2 heuristic-ordering limitation.

The trace layer costs one clearance-field grid per (level, policy,
stand-off): WARPED-301 full search 49 s → ~76–87 s under load (the
20C.1 ≤ 20 s TABULAR target is unaffected — TABULAR builds no traces).

PR #24 follow-up (crosscut inward-normal contract + stand-off hard gate).
The delivered crosscut direction is the exact ± horizontal perpendicular
of the offset trace's local tangent (the interim nearest-inside-occupancy-
cell aiming was measured bending end-station crosscuts up to ~59° off
perpendicular and was removed); the planning stand-off floor
(`standoff − 2 × spacing`) on the smoothed trace is now a HARD typed gate
alongside the unchanged engineering `minimum_clearance` floor. Measured
impact: the layout catalogue, the 32-seed LAYOUT survey and the screen
audit are bit-identical (the stand-off gate fired on zero cases/seeds —
every delivered trace already held it); the change lives entirely in
`levels.json`. Under the perpendicular contract 194 planned stations
across the 19 layout-SUCCESS seeds (5 on WARPED-301) have NO
perpendicular ore support and are typed-excluded from the required
lattice (`NO_PERPENDICULAR_ORE_SUPPORT`, rule 141 precedent, recorded
per level in `excludedStations`); level development stays 19/19 SUCCESS
and total crosscut length drops accordingly (e.g. WARPED-301
7 905 → 7 669 m). Some exclusion clusters sit MID-level (e.g. seed 304
L14, seed 327 L02) where the offset arc wraps far from the local ore —
a recorded Phase 20C.2B/20C.3 station-lattice question, not tuned here.

## Phase 20C.2B — vertical shaft planner and capability graph (`shafts/`, `capability/`, rules 182–185)

Enum unification came first: the MineNetwork contract now uses the one
`core/enums.py` NodeType / EdgeType (the network-local subset is gone,
persisted values unchanged; new values SHAFT_COLLAR, SHAFT_BOTTOM,
SHAFT_STATION_ACCESS).

### Shaft planner (`shafts/planner.py`)

Per declared `ShaftSpec`, deterministically:

1. **Target levels** — `levelIds` (every listed level is REQUIRED) or every
   level with a SUCCESS development; unknown ids →
   SHAFT_STATION_LEVEL_MISMATCH; no developed level →
   SHAFT_NO_SERVICEABLE_LEVELS.
2. **Collar plan position** — explicit `collar {x, y}`, or the default
   `centroid + (max(0, maxᵢ n·(pᵢ − centroid)) + collarStandoff) · n` with
   `n = unit(centroid(target-level entries) − orebody plan centre)` and
   `pᵢ` every level-development sample: the collar sits `collarStandoff`
   beyond the footwall-most development extent along the away-from-ore
   direction, so the axis is ≥ `collarStandoff` in plan from every
   development by construction (the footwall side of a dipping body stays
   the footwall side at depth). Measured on WARPED-301: a plain
   centroid + 40 m rule put the axis 0.93 m from the L05 drift (the
   development-clearance gate below caught it); the extent rule is clear
   of every development but, because the curved backbone migrates
   laterally with depth, its deepest station drive measures 203.4 m against
   the 200 m `maximumStationAccessLength` ceiling — a typed
   SHAFT_STATION_CONNECTION_INFEASIBLE, recorded, not tuned around. The
   WARPED-301 E2E therefore exercises directive option A (an explicit
   collar 80 m along the away direction: clearance 20.6 m, all 14 stations
   OK). A depth-aware default is a recorded Phase 20C.2C candidate. Elevation = `Terrain.sample`; outside the
   terrain grid → SHAFT_TERRAIN_INVALID, outside the world →
   SHAFT_COLLAR_OUT_OF_BOUNDS. No search, no optimization.
3. **Connection target per level** — the EXISTING network breakpoint of the
   level (LEVEL_ENTRY + drift piece endpoints, `level_breakpoints`) with the
   minimum plan distance to the axis (ties: lower `u`, then order). The
   station sits on the axis at the target's elevation (≥ 1 diameter below
   the collar; distinct, descending elevations).
4. **Bottom** = lowest station − `bottomSumpDepth`; below the model floor →
   SHAFT_BOTTOM_OUT_OF_BOUNDS.
5. **Axis + envelope validation** — samples at `min(1 m, smallest fault core
   half-width)`; 8-point circular rings at the radius; the shared
   `DesignCostEvaluator.evaluate_points` under `DesignContext.shaft`
   (buffer hard, cover 0). Reason precedence INSIDE_OREBODY →
   SHAFT_OREBODY_INTERSECTION, OREBODY_BUFFER → SHAFT_CLEARANCE_VIOLATION,
   RESTRICTED_ZONE → SHAFT_RESTRICTED_ZONE_INTERSECTION, OUTSIDE_WORLD →
   SHAFT_BOTTOM_OUT_OF_BOUNDS; ring samples above terrain are permitted
   only within one diameter of the collar (SHAFT_TERRAIN_INVALID deeper).
6. **Development clearance** — the EXACT minimum PLAN point-to-segment
   distance from the axis to every level-development centerline segment
   CLIPPED to the shaft's depth band (`plan_distance_to_polyline`: each
   segment is restricted to the parameter interval whose z lies inside the
   band, then the 2-D point-to-segment distance is evaluated on the clipped
   segment — a vertex-only distance would miss a segment passing the axis
   between two samples and would mis-clip an inclined segment that straddles
   the band boundary) must be ≥ radius + tunnel_width/2 + pillar (`minimumShaftSeparation`,
   default 2 × tunnel width — the rule 171 B-2 pillar); a violation is
   SHAFT_CLEARANCE_VIOLATION naming the nearest development (directive §10
   "minimum required infrastructure clearance"); the default placement
   satisfies it by construction, an explicit collar is judged by it.
7. **Station drives** — a straight line station → target; horizontal length
   ≥ radius + width/2 (must leave the shaft envelope), length ≤
   `maximumStationAccessLength`, |grade| ≤ `ramp.max_gradient`, 2 m
   centerline samples through the decline-context evaluator (orebody
   buffer, cover, restricted zones, world) plus the horseshoe boundary
   envelope (`boundary_points`); any violation →
   SHAFT_STATION_CONNECTION_INFEASIBLE with the report retained.
8. **Multi-shaft separation** — plan distance between axes ≥ r₁ + r₂ +
   pillar (`minimumShaftSeparation`, default 2 × tunnel width) else the
   later shaft is SHAFT_GEOMETRY_INVALID.

Field costs: the axis cost integral `I(depth)` (trapezoid over the axis
samples) gives each segment `I(s_b) − I(s_a)`; station drives integrate the
cost field like Phase 08 developments. Measured (best of N, one core,
under load): small TABULAR — shaft planning 5.8 ms, network +9 ms with the
shaft, capability graph 44 ms (56 nodes); WARPED-301 (explicit collar,
14 stations, 420 nodes / 432 edges) — shaft planning 37 ms, network 4.1 s
(the pre-existing per-node max-flow surface advisory dominates),
capability graph 4.3 s (460 required-path checks + the per-node max-flow
egress advisory). Runtime is an observation, never a gate.

### Capability graph (`capability/builder.py`)

* Edge assignment: SHAFT / SHAFT_STATION_ACCESS → the owning shaft's
  declared set (`ShaftSpec.capabilities`, role default PRODUCTION = all
  five, SERVICE = personnel / ventilation / utility / egress, VENTILATION =
  ventilation only); other types → `scenario.capability.edgeTypeCapabilities`
  override (EDGE_TYPE_DECLARED) or the module default (every development
  drive carries every capability in v0.1). RAISE has no rule → typed
  failure. Node `supports` = union of incident edge capabilities.
* Validation: duplicate ids, missing endpoints, network status, empty
  network revision → FAILED with the reason.
* Required paths: PORTAL → every LEVEL_ENTRY (PERSONNEL_ACCESS); collar →
  every station for a shaft declaring PERSONNEL_ACCESS / MATERIAL_HAULAGE;
  one EMERGENCY_EGRESS route to any surface node for every underground node
  whose `supports` include PERSONNEL_ACCESS (an unoccupied ventilation
  shaft station needs none). An unsatisfied required path is an explicit
  FAILED graph.
* Egress advisory: edge-disjoint routes (max-flow to a super-surface over
  PORTAL ∪ SHAFT_COLLAR) on the EMERGENCY_EGRESS subgraph; criterion 2,
  advisory only. Single-decline mines report 1; a production shaft lifts
  the level entries to ≥ 2.
* `can_reach`: deterministic BFS (fewest edges, neighbours in edge-id
  order) on the undirected projection; the physical answer ignores
  capabilities, the capability answer filters edges; both are returned.


## Phase 20C.4 — level-access reference consistency: the construction ServiceReference (`layout/reference.py`, rule 186)

Gate A (`docs/verification/phase20c4_reference_audit.md`) proved the cause
of the 20C.3A LEVEL_ACCESS_PROBLEM population: the ramp corridor (rule 170)
was placed from the GLOBAL linear `FootwallTrack` edge while the level
anchors (rules 158 / 178) sit on the CERTIFIED clearance level set of each
level plane, so on irregular bodies the intended six-width separation
collapsed to ≈ 7 m (nearest approach p50 6.8 m on 122 failed levels, every
control level ≥ 23.7 m) and the level-access planner failed typed
(GRADE_LIMIT is the plurality label of all lattice rejections; the binding
gates were plan separation / rock pillar / connector). Gate B
(`phase20c4_gate_b_contract.md`) fixed the contract; Gate C step 0
(`phase20c4_c0_f1.md`) resolved open finding F1.

### Contract

One construction reference per search (`build_service_reference`,
`LayoutV2Search.run`): for every serviceable level the INTERIOR of the
rule 178 offset development trace at the WORLD anchor stand-off — the very
cached trace (token `"WORLD"`) stage 4 builds for coarse anchors, so no
second clearance field exists. A family asks `corridor_profile(ctx, n,
along, centres, half)` for a `DeltaProfile` of ITS corridor:

    support(L)  = max { p·n : p ∈ reference(L), |p·along − centre(L)| ≤ half }
    delta(L)    = max(0, support(L) + RAMP_CORRIDOR_MARGIN_WIDTHS·width − (footwall_edge(z_L)·n + standoff))
    lateral(z)  = footwall_edge(z)·n + standoff + delta(z)     delta piecewise-linear in z, constant beyond the levels

`delta ≥ 0` (the corridor only moves outward), an empty footprint is 0
(never a whole-trace fallback — the 322 L08 / L09 artefact of Gate B), and
the footprint is the ramp's OWN along-extent: SPIRAL the rim `R` about the
axis (`build_spiral`: `axis(z) = edge(z) + d̂·(standoff + R + delta(z))`,
`drifting_helix` reads it per sample); SWITCHBACK `leg/2 + R_min` about the
shared leg centre (`build_switchback`: the corridor anchor at the join
elevation and the per-pair drift `edge(z_pair) − edge(z_a)` gain
`delta(z_pair) − delta(z_a)`). The lateral projection over the along
window can only over-shoot the perpendicular need on an oblique backbone
(305 L05: 25.7 m against a 15.1 m shortfall at 27.8°), never under-shoot it.

**Pair-window rule (SWITCHBACK) — derived, not chosen.** `build_switchback`
applies `delta` EXACTLY at every near-leg start: the corridor anchor carries
the first near leg's value (the join for a near-first stack, one cycle drop
below it for a far-first stack) and at every near-leg cycle the step to the
next near leg (starting at `z_pair = z_a − 2·drop`) widens the away hairpin
when outward and is carried into the next toward hairpin when inward — never
below `R_min`, the pair leg length pays `π·|step|/4` exactly as it pays the
edge drift. A near leg starting at `z` therefore sits at
`legacy_near(z) + delta(z)` whatever the pair phase, and `delta ≡ 0` is
bit-identical. The legacy stack follows the linear track edge through the
interleaved pair drift (outward drift through the hairpin after a near leg,
inward through the hairpin after a far leg): near-first → every near leg at
`edge(z)·n + standoff` (START-anchored); far-first → the first near leg is
placed by the whole first pair's drift and every near leg lags one cycle
drop of edge (`edge(z ∓ drop)`, the ore-ward neighbour). With every leg
elevation attributed to its nearest level plane (uniform spacing, `± dz/2`),
a placement at `z` must honour the ABSOLUTE requirement `Q_L = support_L +
margin` of every level in `[z − drop − dz/2, z + dz/2]` and nothing outside
it: `WindowRequirementProfile` — `delta(z) = max(0, W(z) − base(z))`,
`base = standoff + edge(z)·n` (near first) or `standoff + min edge(z')·n`
over `z' ∈ {z − drop, z, z + drop}` (far first); the window's upper edge
carries the derived chord-descent closure (`switchback_pair_descent_closure`,
≈ 6 mm at 2 m sampling: one pair descends at most that much less than its
nominal `2·drop`, so the near leg starts at most that far above the nominal
`z_pair` its delta is read at). The station changes the leg
spacing, not the cycle drop (window station-independent); the last pair's
clamp places the deepest near leg with `delta(z_last)`, whose window holds
the deepest level. The pre-follow-up implementation applied a ± 2·drop
band-minimum of the edge AND a ± 2·drop running maximum of `delta` on top
(up to ± 4·drop, neither width derived) and folded `delta` into the
interleaved edge drift, which lost a step seen by one pair phase only
(1.5 m inward of the legacy build on 301 k2-p-20); the pair-window test
(`test_switchback_window_is_the_pair_span_derived_from_the_leg_geometry`)
was recorded RED on it (`docs/verification/phase20c4_gate_c.md` §11) and is
green on the derived window. Stage 4 stays the service authority on the
delivered polyline. The spiral axis follows the edge continuously and needs
no window.

**Construction vs candidate field.** The reference is built at stage 1
under the WORLD (coarse) policy; stage 4 may refine the bound and move an
entry ore-ward, never outward (`RefinedConservativeClearance =
max(coarse, refined)`), so the candidate backbone never lies outward of the
construction backbone inside the same footprint — asserted on the 301
winner against the section grid resolution
(`test_stage_4_backbone_never_lies_outward_of_the_construction_backbone`).

**Inactive (bit-identical).** TABULAR (rule 43 line and track edge are one
analytic plane), an explicit `layout.footwallStandoff` (the user's number IS
the corridor), and every candidate whose profile is zero: `offset + 0.0` /
`x + (0.0 − 0.0)` are exact, proven by `np.array_equal` against the
reference-less build (TABULAR: every family; WARPED-301: every zero-profile
candidate). LONGITUDINAL is deferred unchanged. Per-level trace failures
are reported (`performance.serviceReference.traceFailures`), never hidden.

**What does not change.** Enumeration, stage-2 screen semantics and
authority, stage-3 ordering, stage-4 authority, the candidate-specific
clearance policy, anchor trace-chainage semantics, every level-access hard
gate, score coefficients, Effective Ramp ownership, shafts, MineNetwork and
the capability graph. Ramp ↔ level-drift proximity is measured by no gate
(C0: the current 305 L05 / L07 and 301 L03–L10 winners sit in the
15–30 m ENCROACH band); a separation DIAGNOSTIC — never a gate — is a
follow-up candidate.

### Gate C step 0 — F1

322 L08 / L09: no backbone point inside the footprint (whole-trace
fallback in the shadow), ramp ≥ 102 m from the level backbone —
WINDOW_ARTEFACT. 305 L12: a window centred on the terminal hairpin plus
the along margin over a 33° oblique backbone, support point 125.6 m from
the ramp — WINDOW_ARTEFACT. 305 L05 / L07: the leg-end hairpin 14.9 /
19.6 m (plan), 18.1 / 22.1 m (3-D, 10 m below the RL) from the WORLD
backbone and 21.2 / 26.3 m from the CANDIDATE backbone the drift is
developed on — GENUINE ENCROACHMENT, no crossing near a level plane, no
excavation conflict (≥ 15 m): the mechanism the contract corrects.
SWITCHBACK entered Gate C under the two footprint refinements.

### Causal regressions (tests)

`tests/test_service_reference.py` (profile semantics, TABULAR inactive +
bit-identical, explicit stand-off legacy, WARPED-301 active / deterministic
/ outward-only / empty-footprint-zero, same cached WORLD traces, stage-4
dominance, window-profile semantics, the derived SWITCHBACK pair window
(red on the double band, green on the derived window), 307 spiral delta > 0) and
`tests/test_corridor_reference_integration.py` (301 spiral RL crossings ≥
support + 6 widths and moved by exactly the profile; zero-profile
candidates bit-identical; 301 switchback near legs clear every level plane
within half an interval of their z-span and move outward cycle by cycle
— the legacy near legs sat 0.2 m from the backbone, the corrected ones
33–48 m outward; 307 SPIRAL-n1-CW-e+0-g0.100 and
SWITCHBACK-k1-p+0-CW-s50-g0.120 hold six widths at every RL crossing they
run alongside — a SEPARATION regression, never a success-count assertion).

## Phase 20D.1 — typed junction union of the excavation meshes (`design/junctions.py`)

Before 20D.1 every tube of `tunnel_mesh.glb` and `development_mesh.glb` was
swept independently: at each junction the PARENT's wall ran straight through
the CHILD's mouth and the child's OPEN end sat inside the parent as a visible
inner shell (the Phase 20B limitation recorded under rule 166). 20D.1 removes
those blocking surfaces with a typed, local union — no general boolean, BSP,
CSG, voxel remesh or global SDF:

* **Junction authority is the declared topology, never proximity.** The
  three junction kinds are read from the artifacts the builders already
  consume: `RAMP_ACCESS` (ramp → level access at the `RAMP_JUNCTION`, a
  shared boundary ring of the ramp chain), `ACCESS_DRIFT` (level access →
  drift at the `LEVEL_ENTRY`, a drift-piece breakpoint) and
  `DRIFT_CROSSCUT` (drift → crosscut at the station breakpoint). Each
  junction carries the MineNetwork node id the network builder mints for the
  same weld (`ramp_junction_id`, `level_entry_id`,
  `drift_station_junction_id`), so mesh and network name one physical point.
* **Local containment cut on the RENDER mesh.** Inside a window of
  `JUNCTION_WINDOW_WIDTHS` (2) tunnel widths along each centerline from the
  junction point, rings are refined to `JUNCTION_RING_SPACING_FRACTION`
  (0.1) × width (every refinement ring still lies on the validated polyline)
  and quads (ring interval × profile edge) are decided by three typed rules:
  - **PARENT** (hardening PR-5, rule 227 — replacing the Phase 20D.1.1
    whole-quad vote `PARENT_QUAD_OVERLAP_MIN` = 6 of 3 × 3 surface samples,
    which kept every quad the child covered less than two thirds and left
    wedges up to 0.37 m in the mouth): every NON-FLOOR quad is judged EXACTLY
    against the child's JUDGING ENVELOPE — the child with its floor lowered
    by `PARENT_JUDGE_FLOOR_DROP_TOLERANCES` (2) × tol — at the `−tol` level
    (`_judge_parent_interval`): inside omitted, outside kept, straddling
    CLIPPED by the same bilinear chord clip the child floor receives (its
    remainder reaches the render as `wall_clips`; two turnouts sharing a
    quad re-clip it, `merge_parent_cut`). A parent point counts as blocked
    only when it is inside the child by MORE than one tolerance, so a
    surface coincident with the child's (the tangential start of a turnout,
    the crown of a T-junction) stays with the parent and the parent keeps a
    one-tolerance lip into the child void at every doorway (the jamb); the
    lowered judging floor opens the wall down to the parent's own FLOOR
    edge (identified from the profile geometry by `profile.floor_edge_index`,
    never a hard-coded index), which is never a parent-side cut: it is the
    doorway's supporting floor. Hardening PR-4 (rule 226a): the parent quads
    are judged PAST the window too — interval by interval in both directions
    while an interval still loses a quad (`_extend_parent_pass`, bounded by
    `PARENT_EXTENSION_MAX_WIDTHS` = 6, the same judgement) — because the
    2-width window was sized for the child's inner wall and the doorway
    probe (`tests/test_junction_passability.py`) found a ramp wall slab
    standing across the outer half of every shallow-angle TABULAR access
    from 10 m to ≈ 13.7 m; each opening reports `parentCutChainage`,
    `parentExtensionIntervals` and (PR-5) `parentClippedWallQuads` /
    `parentUnclippedWallQuads` / `parentReplacementTriangles`.
  - **CHILD non-floor** (hardening PR-5): every wall / roof quad is judged
    at the parent's EXACT surface — `CHILD_JUDGE_LEVEL` = 1e-7 m, a
    numerical tie-break toward inside (one tenth of the vertex merge
    distance) so a coincident child surface is omitted deterministically and
    a crossing next to an on-surface vertex merges into it — against the
    parent with its floor lowered by `CHILD_JUDGE_FLOOR_DROP_WIDTHS` (1)
    widths: INSIDE omitted, OUTSIDE kept, straddling clipped (PR-2 clipped
    only quads with an inside corner; a quad whose four corners were outside
    was kept whole even when the boundary crossed its interior). Before PR-5
    the child was cut at `+tol`: its remainder began tol OUTSIDE the parent
    wall while the parent's rim ended tol INSIDE the child wall, a tol-wide
    slit along every seam.
  - **CHILD floor** (Phase 20D.1.2, typed local child-floor boundary
    clipping): a floor quad fully inside-or-on the parent is omitted; fully
    outside it is emitted unchanged; STRADDLING the parent boundary it is
    clipped — the inside-or-on portion is removed and only the outside
    remainder is emitted. The child profile floor is ONE edge across the
    tunnel width, so at a shallow `RAMP_ACCESS` turnout a floor quad reaches
    from inside the parent to outside it: the whole-quad rule kept every
    such quad and left a false floating floor slab across the ramp
    (measured on the emitted GLBs: TABULAR L01 0.71 m, L02 1.63 m and
    WARPED-301 L03 / L04 1.00 m above the descending ramp floor at the
    slab's far edge, blocking the ramp uphill and hiding it downhill), while
    deleting the whole quad would open a hole in the legitimate child floor
    outside the parent. The boundary is the SAME surface the vertex rule
    uses (since hardening PR-5 the parent's exact surface at
    `CHILD_JUDGE_LEVEL` on the floor-lowered parent — a child floor under
    the parent floor between its walls is hidden under a floor that is never
    cut, so the chord lies ON the parent's wall or terminal plane whatever
    the rule-188 floor mismatch; before PR-5 the `+tol` surface), located by
    `CLIP_BISECTION_ITERATIONS`
    (40) deterministic bisection steps on the quad's own edges — no player
    radius, step height, doorway size or mesh-proximity heuristic; the
    remainder (a convex polygon: a quad cut by one chord, or two corner
    triangles in the diagonal case decided by the quad centre) is
    fan-triangulated in the quad's own orientation into NEW render vertices
    at the quad's place in the interval order (`FloorClip`,
    `build_render_mesh(floor_clips=…)`, absent by default so every earlier
    caller is bit-identical). Reveal metadata stays exact:
    `ringIntervalIndexOffsets` are the authority, `indexStride` is raised to
    the segment's actual maximum interval count where a clipped interval
    exceeds the nominal 6 × K (the additive `nominalIndexStride` keeps the
    uncut count), `omittedTriangles` keeps its meaning (original sweep
    triangles not emitted as-is, whole omissions and clipped originals) and
    the additive `clippedQuads` / `replacementTriangles` (ranges and SEGMENT
    extras), `childClippedFloorQuads` / `childClippedFloorTriangles` /
    `childReplacementTriangles` (junction openings) and
    `renderClippedFloorQuads` / `renderReplacementTriangles` (developments)
    account for the remainder geometry. Two junctions clipping the same
    quad is an explicit `JUNCTION_CLIP_CONFLICT` failure, never an
    approximation. This is not a general CSG: the child interior shell no
    longer occludes the parent travel surface, but the excavation union is
    still a typed local cut of two swept tubes.
  The original
  "all four VERTICES strictly inside" parent rule could never remove a
  vertical wall quad — its bottom edge lies on the parent floor and the
  child floor is welded at (T-junction) or above (turnout) that height — so
  every declared mouth was an arch window over an intact 2.5 m wall; the
  traversal contract is now pinned by tests that require the parent's wall
  edges to open and its floor edge to stay at EVERY declared junction
  (TABULAR and WARPED-301), on either side of the parent, with the report
  fields `parentWallTriangles` / `parentFloorTriangles` per opening.
  Containment is the signed distance to the convex profile polygon at the
  nearest ring interval in the SAME gravity-aligned frame the sweep uses,
  with one geometry-scaled tolerance
  (`JUNCTION_SURFACE_TOLERANCE_FRACTION` = 0.02 × width, ≈ 0.1 m) for the
  coincident-surface decision. The tunnel builder cuts the ramp side of
  `RAMP_ACCESS` (`level_accesses.json` was already a fingerprint input of the
  tunnel mesh); the development builder cuts the access side of
  `RAMP_ACCESS` against the ramp envelope and both sides of `ACCESS_DRIFT` /
  `DRIFT_CROSSCUT`.
* **Engineering semantics unchanged; tessellation locally refined.** The
  centerlines, the profile, the artifact set and the lifecycle are
  unchanged, and the logical mesh keeps its topology semantics and its
  manifold / watertight / signed-volume QA (`watertight`, `manifold`,
  `developments[].topology`) — but it IS rebuilt on the junction-refined
  ring chain, so ring and triangle counts change near junctions (the
  measured 653 → 1,788 development rings are this refinement). The
  refinement is junction-local: only the coarse sub-intervals within the
  window are split finer, so fine rings reach at most one `ringMaxSpacing`
  interval beyond the window. Public closedness contract (review
  correction): `geometricallyClosed` describes the EMITTED render mesh and
  is therefore `false` once any aperture exists; the additive
  `baseSweepGeometricallyClosed` is the weld QA of the sweep before the
  cut. The tunnel builder succeeds only when the base sweep is closed AND
  the emitted closedness agrees with the apertures actually cut
  (`junctions.removedTriangles`); the development report declares
  `topologyContract = LOGICAL_MESH_BEFORE_JUNCTION_APERTURES` and counts
  `renderOmittedTriangles` per development. The UI shows a tube that is
  open only at its typed apertures as "junction-connected", never as
  "watertight". The omission is a visualization / traversal cut reported
  per junction (`report.junctions`: count, byType, openedEndpointCount,
  removedTriangles, per-opening parent / child triangles) and never
  persisted as geometry.
* **Exact reveal offsets (rule 173).** A cut interval no longer holds
  `indexStride` indices, so every SEGMENT primitive and every batched piece
  range additionally stamps `ringIntervalIndexOffsets` (the `count + 1`
  prefix sums) and `omittedTriangles`; the 4D reveal cuts at the offsets when
  present and keeps the uniform stride arithmetic for pre-20D.1 GLBs (an
  inconsistent table — wrong length, non-integer, decreasing, more than one
  stride per interval, or a last offset that does not equal the primitive's
  / range's actual index count — is rejected whole, fail closed).

Measured on the TABULAR verification fixture (4 accesses, 4 levels, 20
crosscuts; base commit vs 20D.1): tunnel mesh 28,614 → 32,538 render
triangles (864 omitted, 753 → 879 rings, 860 KB → 998 KB, 1.26 s → 1.55 s);
development mesh 14,058 → 36,478 triangles (2,550 omitted, 653 → 1,788
rings, 467 KB → 1.23 MB, 0.61 s → 3.38 s; re-measured after the junction-local
refinement correction: see the review-correction figures in the PR) — the
growth is the junction-window ring refinement, bounded by junctions × (window
+ one coarse interval) per touched tube. Recorded limitations (as of 20D.1; hardening PR-5 cuts both sides exactly —
see "Hardening PR-5 — exact junction seam" below): the
aperture rim is jagged at the refined ring spacing (0.5 m); no transition
patch; the tunnel builder
sweeps the access ENVELOPE at the secondary tessellation for its containment
query only. An all-development watertight union, exact junction CSG and the
branch walkthrough remain Phase 20D follow-ups.

## Hardening PR-5 — exact junction seam

Round 2 (default-scenario regression, rule 227 f): the judging envelope's
REAL ends that are surfaces of its solid are declared capped
(`TubeEnvelope.with_end_planes`) and judged as continuous planes (0 on the
plane) — the parent's two ends on the child side, the child's far end on the
parent side, never the child's open junction end — and a chord-fidelity
sample failing on a remaining +inf jump is re-judged 1e-6 m toward the loop
interior. A crosscut whose floor centre line lies in the drift's end plane
(an extremity station) had read that plane at floating-point whim and
failed the default scenario's development mesh.

Park's Walk screenshot of a level entry (seen from inside the access) showed
wedge-shaped fragments of the drift wall standing into the access and black
slivers along the rim. Two instruments were written before the fix
(`tests/test_junction_seam.py`, TABULAR verification fixture):

* **WEDGE** — a parent render triangle whose centroid lies inside the child's
  swept envelope deeper than the construction bound (3 × tol: the `−tol`
  lip plus the ≤ 2 × tol chord band of `_edges_stay`);
* **HOLE** — a ray from an eye point inside the union (1 m apart along the
  child to 1.5 widths and along the parent, at 1.0 / 1.6 m above the floor
  centerline, 64 Fibonacci directions, 15 m cap) that reaches ROCK — a
  sample every 0.25 m more than tol outside EVERY nearby excavation envelope
  — before its first front-face hit. A back-face hit alone is not a hole
  (the parent's −tol lip is struck from behind legitimately) and is recorded
  as a diagnostic. Eyes within half a step of an L-junction corner are
  dropped (an eye standing on two caps at once is a probe artefact).

| | before PR-5 | after PR-5 |
| --- | --- | --- |
| rays / escapes to rock | 67,840 / 149 | 67,840 / 0 |
| back-face hits (diagnostic) | 171 | 26 (all the parent's −tol lip, role DRIFT) |
| parent triangles beyond 1 × tol / beyond 3 × tol | 94 / ≥ 5 (3 junctions) | 44 / 0 |
| deepest parent intrusion into the child | 1.923 m | 0.167 m |
| doorway probe hits (rule 226 a, ramp caps included) | 0 (caps excluded) | 0 |

The fix is rule 227: the parent judged exactly at `−tol` on the
floor-lowered child (replacing the whole-quad vote), the child at the
parent's exact surface on the floor-lowered parent (replacing `+tol`), caps
on both sides by the same rules (the ramp's own caps included), sills as
sampled risers from the parent floor boundary (side edges and the floor's
end edges), render-scale cleaning of every remainder. Residual: the parent's
one-tolerance lip at every jamb (0.1 m for the 5 m tunnel) and the chord sag
inside the clip band; a banked junction floor and a watertight
all-development union stay Phase 20D scope. The finding record is
`docs/findings/pr5-junction-seam.md`.

## Phase 20D.2 — static branch walkthrough runtime and the typed cap cut

Phase 20D.2 is a CONSUMPTION phase: the emitted ramp and development GLBs
become the Rapier collision world of the STATIC_FINAL walkthrough (rule
187). The frontend adds no geometry — the two authoritative changes of the
phase are the runtime contracts below and ONE backend correction found by
the §10 endpoint-cap audit.

### Development runtime geometry (`walkthrough/developmentRuntimeGeometry.ts`)

`extractDevelopmentRuntimeGeometry(scene)` maps the GLTFLoader scene of
`development_mesh.glb` primitive by primitive (extras on
`geometry.userData`): `role = DEVELOPMENT` tubes (one per emitted kind:
LEVEL_ACCESS / DRIFT / CROSSCUT) and `role = <KIND>_CAP` caps (only where a
CAP endpoint exists). Every primitive passes `readTrianglePrimitive`
(position + index present, Float32 positions, Uint16 / Uint32 indices
widened to Uint32 with identical values, triangle-shaped lengths, every
index inside the vertex range) plus a finite-vertex scan of each distinct
shared buffer; every tube's `ranges` table passes `readDevelopmentRanges`
(string `developmentId` / `pieceId` / `levelId`, integer triangle-aligned
`indexOffset` / `indexCount`, entries contiguous in buffer order — no
overlap, no gap — covering the primitive exactly, unique piece ids, reveal
metadata accepted by the shared `readRevealMeta` for the entry's count).
`buildDevelopmentColliderUnits` yields one `ColliderUnit` per emitted
primitive (`WALK:COLLIDER:DEVELOPMENT:<kind>`,
`WALK:COLLIDER:DEVELOPMENT_CAP:<kind>`) with the source index arrays as-is
and the shared vertex buffer transformed exactly once by `toThreePositions`
((x, y, z) → (x, z, −y), a +1-determinant rotation). Anything else is a
`DevelopmentGeometryError`, and the caller fails the walkthrough closed.

### Composition, visibility, aperture containment

* `resolveDevelopmentPhysics(context, developmentMesh)` — STATIC_FINAL and
  a SUCCESS development mesh with a meshUrl → mount; TIMELINE_SNAPSHOT never.
* `resolveWalkthroughComposition(context, developmentMesh, runtimeState)` —
  Case A (no artifact) ramp-only; Case B (advertised + VALID) both collider
  sets; Case C (advertised + MALFORMED / never mounted) `failClosed`.
  `StaticDevelopmentRuntime` owns the development URL, suspends on the
  drei-cached GLB, validates once per loaded scene and only then mounts the
  core runtime — the physics world never exists without the promised
  development colliders and the hook order of the core never depends on
  the artifact's presence.
* `walkthroughAuthorityLayers(context, developmentPhysicsMounted)` — the
  walkthrough shows exactly the excavation it collides with (ramp always,
  development iff mounted); `deriveVisibleLayers` returns that set in
  WALKTHROUGH mode regardless of the stored toggles (bypassed, never
  mutated). `MineScene` and `MineCanvas` evaluate the SAME predicate.
* `resolveApertureContainment(tunnelJunctions, levelAccesses, smoothed,
  activeSegmentIds, ramp)` (TIMELINE_SNAPSHOT) — `expected =
  junctions.byType.RAMP_ACCESS`; 0 → NONE. Otherwise every OK access with a
  `rampJunction` and a centerline must exist (count equality), each
  junction must be welded onto the concatenated effective ramp polyline
  (≤ 1e-3 m), the branch side is the sign of the access's first station
  that has left the junction by a quarter width against the gravity-aligned
  lateral `up × forward`, and every centerline interval on an ACTIVE
  segment inside `[s_J − 3w, s_J + 3w]` (2-width cut window + 1-width
  margin) yields one wall-line cuboid: endpoints `p + side·(w/2)·lateral`,
  centre lifted by `up·h/2`, half extents `[len/2 + 1.25, h/2 + 0.25,
  0.125]`, basis `(forward, up, forward × up)`. Any failure → INVALID and
  the temporal session is unavailable (rule 117 analogue). The pieces
  are the swept wall's own chords between rings (rule 65), so a curved
  ramp is covered without a straight-line approximation.

### Typed cap cut at a declared junction (`design/junctions.py::cut_cap`)

The §10 audit (`accept20d2/capaudit.py`, geometry-only ray casts along the
drift ↔ crosscut path, 0.25 m samples, rays at 0.4 / 0.9 / 1.4 m and 0.6 m
long) reproduced the pre-20D.2 walk failures: every crosscut whose station
sits on a drift END (TABULAR-REFERENCE 8 of 20 crosscuts, WARPED-301 both
ends of all 14 drifts) hit `DRIFT_CAP`, every interior station hit
nothing. Cause: the crosscut axis lies IN the DRIFT_CAP plane, so the cap's
crosscut-side half stands inside the crosscut mouth — a cap is a separate
fan primitive that the quad rules of 20D.1 / 20D.1.1 / 20D.1.2 never
examine. Correction (render only, logical mesh untouched):

    for each parent CAP end whose ring centre lies within the junction
    window (2 widths) of a declared junction point:
        corners = cap_fan_corners(ring, apex, start)   # emitted winding
        window  = child.ring_window(junction.point, 3 widths)
        for each fan triangle t:
            sd = child.signed_distance(corners[t], window); inside = sd <= tol
            all inside & edges stay inside  → OMIT
            none inside & edges stay outside → KEEP
            else → CLIP: _clip_triangle — crossings by bisection on the
                   triangle's own edges (the SAME tolerance surface as the
                   floor clip), remainder polygon (triangle or quad) kept
                   when its edges stay outside, else bisect the longest
                   edge (≤ CLIP_MAX_SUBDIVISION_DEPTH, typed
                   JunctionClipTopologyError on exhaustion)

`build_render_mesh(cap_cuts=…)` emits the kept fans, the remainder fans as
NEW cap vertices (UV interpolated barycentrically from the fan corners,
normals from the full uncut fan for the original vertices), and stamps the
cut cap primitive with additive `omittedTriangles` / `clippedTriangles` /
`replacementTriangles`; the development report adds `renderCap*` per
development and `parentCap*` per junction opening, and `removedTriangles`
counts tube and cap originals alike. Because the crosscut envelope is
+inf beyond its open start ring, the crossings converge onto that plane:
the remainder is exactly the rock-side half of the end wall and its chord
meets the crosscut's open start plane (measured on the TABULAR fixture:
per drift cap 5 fans omitted, 6 clipped, 6–7 replacement fans; DRIFT_CAP
88 → 49 triangles; caps no junction reaches and every crosscut face are
bit-identical). Two junctions clipping one fan triangle are an explicit
`JunctionClipConflictError`. This is not a general CSG: a cap at a
declared junction is judged against ONE child envelope with the existing
containment query. Hardening PR-5: a parent cap is judged like the parent's
quads (the floor-lowered child at `−tol`, `cut_cap(side="PARENT")`), a
child mouth cap like the child's (`CHILD_JUDGE_LEVEL` on the floor-lowered
parent, `side="CHILD"`); the query window grows with the cap's distance so
every cap within `PARENT_EXTENSION_MAX_WIDTHS` of a junction is judged —
the ramp's PORTAL / TERMINAL caps included (`TunnelMeshBuilder`, the
shared `merge_cap_cut`): the TABULAR fixture's ramp ends 1.9 m after its
L04 turnout and stood its whole terminal cap across the access. The
pre-PR-5 cap at `+tol` left a tol-wide ring notch around a crosscut
piercing a drift end cap.

### Post-fix audit and the L-junction residual (§10 closeout)

Re-running the audit on the regenerated meshes: TABULAR-REFERENCE 20 / 20
crosscuts (8 on a drift extremity) register no blocking hit on the
drift ↔ crosscut traffic line; WARPED-301 187 crosscuts (28 on a drift
extremity), every interior station clean, 15 of the 28 extremity
stations still register a `DRIFT_CAP` hit — every one of them on the kept
half-cap's boundary edge at the station itself (hit distance ≤ 0.5 m from
the station, all three ray heights, kept fan
`(0, 0, 0)–(−w/2, 0, 0)–(0, 0, 2.25)` in the crosscut frame). That edge
IS the traffic corner: with the station on the drift END, the crosscut
axis passes through the corner of the excavated union (drift end wall
meets crosscut wall), so a ray exactly on the centerline grazes the kept
wall. TABULAR registers none because its cap plane contains the ray
exactly (Möller–Trumbore determinant 0); a curved WARPED drift tilts the
cap by ≈ 0.4° (end tangent `a = −0.007` in the crosscut frame) and the
graze becomes a hit. It is a true convex corner, not surface inside the
mouth: the PERSON capsule (r = 0.3 m) rounds it, and the browser walks on
both fixtures pass the corner in both directions.

The same audit exposed a SECOND, unrelated defect class at every
extremity station (`accept20d2/holecheck.py`): the drift ends AT the
station (`dEnd = 0.00` — the station lattice ends exactly at the backbone
end), so half of the crosscut's OPEN start ring (`l ∈ (0, w/2]` beyond the
drift end) faces unexcavated rock with no surface at all — 6 / 6 rays cast
from inside the mouth back through the start plane travel > 4 m without
hitting anything, on TABULAR 8 / 8 and WARPED-301 28 / 28 extremity
stations (interior stations 0 / 0). The Phase 20D.1 endpoint policy (rule
166) assumes an OPEN child start lies inside its parent — a T-junction; a
station on the drift end is an L-junction, and the drift-side half of the
mouth is the only part that opens into the drift.

### Child mouth cap (20D.2.1, `design/junctions.py::cut_mouth_cap`)

The PR #42 review made the hole a blocker; the correction is the mirror
of `cut_cap` on the CHILD side, typed DRIFT_CROSSCUT only:

    for the crosscut's OPEN start ring at a declared DRIFT_CROSSCUT junction:
        corners = cap_fan_corners(start ring, start apex, start=True)  # emitted winding
        cut     = cut_cap(corners, DRIFT envelope, junction, "start", width)
                  # inside-or-on the drift → omit (the mouth stays OPEN into the drift)
                  # outside the drift      → keep (rock-facing: needs a surface)
                  # straddling             → _clip_triangle at the drift boundary
        every fan omitted → None (an interior T-junction: nothing emitted, render bit-identical)
        else → the child's MOUTH CAP: emitted by build_render_mesh(mouth_caps=…) on the
               OPEN end as a cap primitive of the same role (batched into CROSSCUT_CAP) with
               junctionMouthCap / keptTriangles / clippedTriangles / replacementTriangles

The crossings converge onto the drift's end plane exactly as the parent
cap's did onto the crosscut's open start plane (the drift envelope is +inf
beyond its last ring), so the remainder is the half of the mouth beyond
the drift end and its chord lies on the drift end plane. The logical mesh,
the OPEN topology QA (boundary edges on the OPEN ring), `caps`, both
closedness QA values and every crosscut FACE are unchanged; the report
adds `renderMouthCap*` per development and `childMouthCapTriangles` per
opening (additive — mouth triangles are added, never "removed"). The
apex of the start-ring fan is the station itself, deep inside the drift
profile, so no fan is wholly outside: every rock-side fan straddles the
drift end plane and is re-emitted as its remainder (one triangle each),
the drift-side fans are omitted. Measured on TABULAR-REFERENCE: 8
extremity crosscuts × 6 mouth triangles (5 fans omitted, 6 clipped, K =
11), interior crosscuts 0, `CROSSCUT_CAP` = 20 × K + 48; on WARPED-301:
28 extremity crosscuts, 169 mouth triangles (6–7 each), the 159 interior
crosscuts 0. Remainder polygons are cleaned at render scale
(`MOUTH_CAP_VERTEX_MERGE_M` = 1 mm, `MOUTH_CAP_MIN_AREA_M2` = 1e-6 m²:
float32 positions at a few hundred metres resolve ≈ 1.5e-5 m, and a
crossing within that of a fan corner is a zero-area sliver, never a
surface — measured once on WARPED-301 before the cleaning). The
rock-facing rays of the audit now hit `CROSSCUT_CAP` on the start plane
(9 / 9 per station, both fixtures) while the drift-side half stays open,
and the browser rock-side push at an extremity station stops at the mouth
cap on both fixtures. No general Boolean: ONE child end, ONE parent
envelope, the declared junction only; the frontend adds no collider.

## Phase 20D.3 — design assessment read model (`assessment/`, rule 189)

Not an algorithm: a projection. `build_design_assessment(catalogue,
selected, capability, sources)` is a pure function of already-validated
documents and contains no search, no geometry, no graph traversal and no
score arithmetic beyond `candidate − winner`:

    ranking   = catalogue.ranking                       # verbatim; every entry must be FEASIBLE with a rank, else ValueError
    rows      = [c for c in ranking if c in top(max_rows) ∪ {winnerId} ∪ {selectedId}]   # ranking order kept
    deltas    = scores(row) − scores(winner)             # per group, plain subtraction
    checks    = fixed list, each reading ONE recorded field set:
                LAYOUT_SELECTED            selection.candidateId              (DERIVED_VALIDATION)
                ACTIVE_RAMP_SOURCE         ramp_source.activeSource          (INFORMATIONAL)
                SELECTED_IS_RANKING_WINNER catalogue.winnerId                (INFORMATIONAL)
                CANDIDATE_FEASIBLE         candidates[].status                (HARD_DESIGN_RULE)
                ALL_REQUIRED_LEVELS_ACCESSIBLE accessibleLevels == requiredLevels, unserved = keys(access.failures)
                CLEARANCE_VALIDATED        candidates[].clearance.satisfied   (HARD_DESIGN_RULE)
                GEOMETRY_VALIDATED         validation.invalidSampleCount == 0 (DERIVED_VALIDATION)
                CAPABILITY_GRAPH_VALID     capability.status / validation.valid
                REQUIRED_CAPABILITY_PATHS  requiredPaths[].satisfied; physicalOnly = physical ∧ ¬capability
                DUAL_EGRESS_ADVISORY       egressAdvisory.perNode: meeting / failing counts + ids, min routes (ADVISORY)
    absent field or artifact → NOT_EVALUATED (never inferred, never a pass)
    shape     = validate_catalogue_shape(catalogue, selected) FIRST: every consumed field typed
                and path-named; ranking ⊆ known FEASIBLE ranked scored ids; unique ids
                → CatalogueShapeError → ArtifactMalformedError(layout_v2.json) (409, never 500)
    scope     = ACTIVE_DESIGN under LAYOUT_V2; layout-v2 checks under LEGACY are INACTIVE_LAYOUT_V2
                (NOT_APPLICABLE with no catalogue); capability / egress checks always ACTIVE_DESIGN

The service half (`DesignService.design_assessment`) is one
`ArtifactReader.snapshot` + `require_world` + per-artifact `read`: the
active ramp source is resolved first; the catalogue is required only under
LAYOUT_V2 (under LEGACY an absent catalogue is `layoutScope = NONE`, a
present one `INACTIVE_LAYOUT_V2` with every layout-v2 check scoped and
prefixed "inactive layout-v2 selection: "), the selection / accesses /
network / capability graph are optional when ABSENT and refused with their
own typed code when STALE or MALFORMED. Nothing is written. Tests: `tests/test_design_assessment.py`
(T1 winner projection on a catalogue whose totals are deliberately not
monotone in rank, T2 ranking order and the row bound, T3 FEASIBLE /
INFEASIBLE / NOT_VALIDATED, T4 score identity and subtraction deltas, T5
egress projection, T6 advisory authority and the forbidden-wording scan,
T7 absent graph / selection → NOT_EVALUATED, T8 stale graph / stale
selection / malformed catalogue → 409 through the real API, T9 required
paths keep both reachabilities; plus the real chain search → activate →
levels → network → capability graph → assessment in the e2e tier).


## Phase 22A/B — mine analysis projection and planning cashflow (`analysis/`, rules 197–202)

Not a design algorithm: a deterministic projection of persisted quantities
plus one bucketed cashflow ledger.

    development[type]   = (count, Σ length3d, Σ length3d × analyticArea)     per EdgeType, enum order
    plannedMinedTonnes  = Σ unit.tonnes            units = stopes | cuts | extractionUnits (never pillars / backfills)
    gradeProxy          = Σ tonnes × proxy / Σ tonnes  over units with a proxy   (informational)
    metresPerKt         = totalDevelopmentLengthM / (plannedMinedTonnes / 1000)  (null when tonnes = 0)
    firstProductionDay  = min startDay over STOPING tasks                      (== metrics.firstStopingDay, verified)

Costs (geometry = quantity authority, timeline = timing authority):

    devCost(edge)       = length3d × rate(edge.type)            over its DEVELOP task [start, end]
    miningCost(unit)    = tonnes × rate(active method)          over STOPING
    processing(unit)    = tonnes × processingCostPerTonne       over MUCKING
    revenue(unit)       = tonnes × grossRevenuePerMinedTonne    over MUCKING   (the ONE revenue model)
    backfill(cut)       = backfillVolume × backfillCostPerM3    over BACKFILL  (Cut & Fill only, else 0)
    fixedOpex           = (endDay − startDay) × fixedOperatingCostPerDay   linear over [startDay, endDay]
    capital             = initialCapitalCost                    bucket 0

Bucket ledger (`cashflow.py`): buckets `[k·b, (k+1)·b)` for `k <
ceil(endDay / b)` (at least one; the last one closed at `endDay`); an amount
attached to `[s, e]` is spread by overlap fraction `|[s,e] ∩ bucket| / (e −
s)` (a zero-length interval lands whole in the bucket containing its day);
`net = revenue − Σ costs`, `cumulative` running, `discounted = net / (1 +
annualRate)^(midDay / 365.25)`, `NPV = Σ discounted`. Reconciliation:
every bucket column sums to its summary figure and `totalCost` equals the
six components; `annualRate = 0` gives `NPV = undiscounted net` exactly.
Hand-calculated reference: the `tests/analysis_support.py` mine (230 m,
4 400 m³ gross, 4 000 t, 120 d, 30-day buckets) gives nets
`[−2540, −2590, −2300, 11700]`, undiscounted 4 270 and NPV `Σ net_k /
1.1^(mid_k / 365.25)` with `mid = [15, 45, 75, 105]`.

# MineGen-AI v0.1

Web-based AI generative underground mine design and virtual mine research
platform. Research prototype / proof of concept.

> Read `CLAUDE.md` (binding development rules) and `docs/architecture.md`
> before contributing. The canonical coordinate system is **X East, Y North,
> Z Up, meters**; see `docs/coordinate-system.md`.

## Status

| Phase | Scope                                                        | State |
| ----- | ------------------------------------------------------------ | ----- |
| 01    | Repository scaffold, health API, schemas, coordinate utils   | done  |
| 01.1  | Hygiene: finite floats, depth semantics, geology schema, fault half-widths | done  |
| 02.1  | Derived-state invalidation, in-situ ore semantics, rock-only stats, grade continuity | done  |
| 02    | Synthetic world: terrain, orebody, spatial fields (rock quality, grade), faults | done  |
| 03    | Design cost evaluator & level-aware footwall access targets  | done  |
| 04    | Chained Hybrid-A* decline generator (raw centerline)         | done  |
| 04.5  | Async job infrastructure, WebSocket progress, GitHub CI      | done  |
| 05    | Ramp smoothing + revalidation                                | done  |
| 06    | Tunnel mesh                                                  | done  |
| 07    | MineNetwork                                                  | done  |
| 08    | Level development                                            | done  |
| 09    | Stopes / mining method                                       | done  |
| 10    | 4D MineTimeline                                              | done  |
| 11    | Communication OSP                                            | done  |
| 12    | Generic Sensor OSP                                           | done  |
| 13    | First-person walkthrough                                     | done  |
| 14    | Walkthrough interaction/inspection                           | done  |
| 15    | 4D walkthrough (timeline snapshot)                           | done  |
| 16    | Navigation modes / minimap / visual polish                   | done  |
| 17    | Deterministic scenario realization (presets, seeds, faults)  | done  |
| 17.1  | Scenario isolation / viewer stabilisation                    | done  |
| 18    | Spatial Field Core (no block/SMU semantics, golden harness)  | done  |
| 19    | Implicit Geological Orebody (WARPED_VEIN implicit solid)     | done  |
| 20–21 | Layout v2, level access, shafts, capability, assessment, MineExchange, mining methods | done  |
| 22A/B | Mine Analysis Core + Planning Economics (read-only analysis, economics.json) | done  |
| 22C   | Design Rulebook + Layout Development Economics (read-only, no second evaluator) | done  |
| 23A/B | MineExchange 1.3 + external adapters (Ventsim, AnyLogic, Unity, Unreal packages) | done  |
| 23C   | External simulation results (Ventsim / AnyLogic MineResult import, snapshot-bound overlay) | done  |


## Layout

    backend/    Python 3.12 · FastAPI · Pydantic · NumPy        (src/minegen)
    frontend/   React 19 · TypeScript (strict) · Vite · R3F · Zustand · Tailwind
    docs/       architecture, coordinate system, API, algorithms
    data/       on-disk scenario storage (git-ignored)

## Run locally

### Codespaces / devcontainer

`.devcontainer/devcontainer.json` puts `scripts/bin` on `PATH`, so inside a
Codespace or a VS Code devcontainer two commands are enough:

    backend     # uvicorn on :8000 (OpenAPI at /docs)
    frontend    # vite on :5173

Both are idempotent: they create `backend/.venv` / `frontend/node_modules` on
first use and re-install when `pyproject.toml`, the pinned verification set
(`backend/constraints/verify-py312.txt`) or `package-lock.json` changes.
In a Codespace they also wire the forwarded origins (`MINEGEN_CORS_ORIGINS`,
`VITE_API_BASE_URL`) — set port 8000 to **Public** in the Ports panel so the
browser may call it. `scripts/bin/dev-setup` prepares both without starting a
server (the devcontainer's `postCreateCommand`). They are convenience wrappers
around the manual steps below, which stay authoritative.

Backend (http://localhost:8000, OpenAPI at `/docs`):

    cd backend
    python -m venv .venv && source .venv/bin/activate
    python -m pip install -e ".[dev]" -c constraints/verify-py312.txt
    python -m pip check
    uvicorn minegen.main:app --reload --app-dir src

`constraints/verify-py312.txt` pins every package of the verification
environment (CPython 3.12) — the same file CI installs with, so a new release
of a tool cannot change a gate without a commit. `pyproject.toml` stays the
statement of what the project supports. How the file is generated, refreshed
and compared, and what to do on another Python or platform:
`docs/verification.md`, "Pinned verification environment".

Frontend (http://localhost:5173):

    cd frontend
    npm ci
    npm run dev

`npm ci` installs exactly `package-lock.json` (what CI and `scripts/bin/frontend`
do); `npm install` is for changing a dependency on purpose.

Set `VITE_API_BASE_URL` if the backend is not on `localhost:8000`.

Or both with Docker: `docker compose up`. The backend image installs the
runtime dependencies only (no dev tools), pinned by the same constraints file;
the frontend service keeps `npm install` because `./frontend` is a host mount
and `npm ci` would delete the host's `node_modules` first. A compose session is
a development convenience, not a verification environment.

## Continuous integration

`.github/workflows/verify-full.yml` is the one CI release authority: a
backend component job (ruff check, ruff format --check, mypy strict,
unfiltered pytest with the collection proof) and a frontend component job
(typecheck, eslint, prettier --check, vitest, build) each publish their
`verification-summary.json`, and the `Release Authority` job aggregates them
with `scripts/verify.py authority` into one fail-closed verdict, on every push
to `main` and every pull request. `verify-fast.yml` is the fast feedback tier
and never certifies a release. See `docs/verification.md`.

## Quality gates

Every phase must pass all of these before it is considered complete:

    cd backend  && pytest && ruff check . && ruff format --check . && mypy src
    cd frontend && npm run typecheck && npm run lint && npm test && npm run build

## Phase 06 smoke test

1. With a smoothed decline persisted, click **Generate tunnel mesh
   (Phase 06)**. A MESH job runs the gravity-aligned sweep of the effective
   centerline (rules 65–67).
2. The **Tunnel mesh** layer shows the excavated tube (arched horseshoe
   profile, plumb walls, welded segment junctions, removable portal/terminal
   caps).
3. The design panel reports nominal excavation volume, mesh/nominal volume
   difference (QA gate ≤ 1 %), wall surface area, ring/triangle counts and
   the watertight/manifold/closed verdicts — all backend-computed.
4. Regenerating the smoothed decline (or anything upstream) deletes
   `tunnel_mesh.json`/`tunnel_mesh.glb`; the mesh URL is revision-busted with
   `?v=<sha16>` of the GLB SHA-256.
5. The full 13-level DEFAULT scenario meshes end-to-end: the former
   L11–L12 orebody-buffer conflict was resolved upstream by the
   direction-aware Phase 04 envelope feasibility contract with
   launchability and bounded chain backtracking (see docs/algorithms.md,
   Phase 04/06). Expect `chainBacktracks: 3` in the decline payload and
   0 envelope violations in the tunnel report.

## Phase 05 smoke test

1. With a decline generated, click **Smooth decline (Phase 05)**. A SMOOTH
   job runs (progress per segment); on success the mint **Smoothed /
   effective decline** layer appears: one solid centerline per segment
   (red + label = RAW_FALLBACK, never hidden).
2. The Design panel shows `N segments · N smoothed · 0 fallback`, the
   effective length, total field-cost delta and minimum plan radius, plus a
   per-segment list (repairs, Δcost %, min R).
3. The raw search path stays available as its own layer for comparison.
4. Regenerating the decline, targets or world deletes the smoothed artifact
   (rule 64); the panel and layer clear accordingly.

## Phase 04 smoke test

1. With access targets generated, click **Generate decline (Hybrid-A*)**.
   A job is submitted; the panel shows a progress bar with level / candidate
   counters and expanded states (polled every 0.5 s from `GET /jobs/{id}`;
   `/ws/jobs/{id}` streams the same records). Clicking again while it runs is
   refused with `JOB_ALREADY_RUNNING`.
2. An amber/chalk polyline (alternating per level) runs from the portal cone
   through every level's selected candidate; faint red lines are the other
   successful candidates. Labels show `Lnn Cxx <length> m`.
3. The Design panel lists per level the selected candidate and a ●/○/×
   summary (selected / other success / failed) plus totals.
4. Regenerating access targets or the world discards the decline.

## Phase 03 smoke test

1. With a generated world, click **Generate access targets** (Design panel).
2. Amber spheres (valid) / smaller red spheres (rejected) appear on the
   footwall side, one row per level joined by a line and labelled
   `Lnn  <elevation> m`; a chalk cone marks the portal.
3. Click a sphere: the Inspector shows its level, along-strike coordinate,
   footwall offset, rock quality, fault penalty, cost/m and next-level
   heuristic, plus rejection reasons if any.
4. Regenerate the world: targets disappear (derived state invalidated).

## Phase 19 manual acceptance (WARPED_VEIN)

1. Preset **Baseline**, **Randomized · tabular orebody** and **Randomized ·
   ellipsoid (geometric reference shape)** behave exactly as before; the
   ellipsoid renders as the simple analytic reference.
2. Preset **Randomized · irregular warped vein** → Randomize → New synthetic
   mine → Generate world: a non-planar, asymmetric, variable-thickness body
   with smooth pinch-and-swell and tapered terminations (no wireframe, no
   voxel steps, no spikes). The preview and Parameters panel say
   "nominal thickness" and show warp / thickness variability / pinch floor.
3. Different seeds give clearly different morphology; the same seed
   reproduces the same body. Advanced → "Irregular morphology" edits reach
   the created scenario; the Type select never offers WARPED_VEIN for a
   plain draft (it must be realized).
4. Field slice (default OFF) → grade follows the irregular mineralized
   domain; rock-quality / fault slices still work.
5. Access-target generation stays disabled with the Phase 20 notice;
   `POST …/design/targets` and `…/design/cost/evaluate` answer
   `422 UNSUPPORTED_OREBODY_FOR_LEGACY_LAYOUT`.
6. A TABULAR scenario still runs decline → tunnel → levels → stopes →
   network → 4D unchanged; the warped-vein mesh (≈ 10–25 k vertices) orbits
   smoothly in the browser.

## Demo mines (hardening PR-2 H4)

Three synthetic demo mines — TABULAR Longhole, TABULAR Cut & Fill and a
WARPED_VEIN world + layout-v2 + curved levels — are baked end to end through
the application's own routes into `data/demos/<id>/` (git-ignored) together
with `data/demos/index.json`. They materialize themselves: `scripts/bin/
dev-setup` bakes the ones that are not baked yet (≈ 6 min on the first run,
nothing afterwards), and a backend started without that step bakes the
missing ones in the background at startup (`MINEGEN_DEMOS_AUTOBAKE`, default
on — File › Demos shows "Baking…" with the recipe and stage until each one
appears). A fresh clone therefore lists all three without running a script.
The baker is also available directly:

    cd backend && PYTHONPATH=src:. .venv/bin/python ../scripts/bake_demos.py --if-missing
    cd backend && PYTHONPATH=src:. .venv/bin/python ../scripts/bake_demos.py
    cd backend && PYTHONPATH=src:. .venv/bin/python ../scripts/bake_demos.py --only demo-warped-vein

A baked demo is bound by file stat identity (size + mtime_ns), which is why it
is baked on the serving host rather than shipped: move the `data/demos/` tree
only with timestamps preserved (`cp -a`, `rsync -a`, tar); a copy without
timestamps is listed as unavailable ("world publication stale"), never served,
and is re-baked by the next startup.

`GET /api/v1/demos` lists them; **File › Demos** opens one read-only in place
(viewer-only demo mode: Auto tour over the camera presets, 4D Loop on, no
generation controls — every write to a demo answers 409 `DEMO_READ_ONLY`) and
**Clone to edit** turns the demo document into an ordinary saved scenario.
Every demo is labelled DEMO / SYNTHETIC.

## Hardening PR-2 browser acceptance

The PR-2 items of the final checklist (`docs/hardening-plan.md` §11) are
checked on the baked demos:

1. **File › Demos › Open** a demo → the DEMO · SYNTHETIC badge, the demo
   panel in the controls column (no generation controls, no "Reset from
   here", ONE primary "Clone to edit"), Auto tour cycling Iso → Top → Fit.
2. **4D** → Loop is on; Restart / Play / 1× 5× 20× move the day cursor; the
   right column shows the backend time series (development / production /
   backfill / cashflow charts, cumulative readouts as of the day).
3. **Analysis** → the canvas disappears, KPI tiles (Planning NPV, Planning
   IRR with its typed reason when not defined, mine life, first production),
   Economics charts, the Sensitivity tornado + what-if form labelled
   WHAT-IF OVERRIDE — NOT SCENARIO VALUE, the Schedule tab series and its
   "Production capacity" comparison (the baseline schedule against the same
   schedule under declared limits on simultaneous preparation, stoping,
   mucking and backfill — read-only, rule 234); "Show 3D context" splits the
   view.
4. **Shafts** (Longhole demo) → the shaft barrel, collar / sump caps and
   station drives render as a mesh; after "Clone to edit" the declaration is
   edited in **Setup › Access** (Ramp only / Ramp + Shaft, "Suggest collar"
   while a level development exists) and **Design › Shafts** only plans the
   declared shafts and sweeps their mesh (the stage is done with both).
5. **Cut & Fill demo in 4D** → the shallowest block starts first, at most two
   panels are in production at once, the first lift of every block above an
   unmined block is a cemented sill mat, and first production precedes ramp
   completion (`docs/findings/h2cf-cut-fill-characterization.md`).
6. Every write to a demo answers `409 DEMO_READ_ONLY`; the demo directory
   stays byte- and stat-identical (also asserted by the browser e2e).
7. **Fresh data directory** → File › Demos shows "Baking demos… <recipe> ·
   <stage>" while the backend materializes them, then the three demos
   (PR #54 review B1); `GET /api/v1/demos` carries `materialization`.
8. **A PR #53 Cut & Fill mine** (File › Open) → the Migration notice in the
   results column, world and layout kept, Levels next; Levels → Cut & Fill →
   Network → Schedule regenerate (review B2).
9. **Setup › Access** → Ramp + Shaft before the layout (confirmation lists
   what the scenario rewrite clears); Design › Shafts plans the shaft and
   sweeps its mesh, and reads done only with both (review B3).

## Verification tiers (VA-01)

```
python scripts/verify.py fast      # inner loop (static + unmarked tests + cached canaries)
python scripts/verify.py feature   # + clean canaries
python scripts/verify.py full      # authoritative (old CI gates, pytest unfiltered, coverage proof)
python scripts/verify.py benchmark # runtime observation only
```

Read `backend/.verification/verification-summary.json`, not the raw logs.
See `docs/verification.md`.

## Phase 20C.2A manual acceptance (curved WARPED level development)

1. Randomized · irregular warped vein (seed 301) → Generate world →
   Generate candidates → Activate the winner.
2. **Generate level development** → the panel reads `SUCCESS`,
   `entry source LEVEL_ACCESS`; every level is valid. The drift
   centerlines visibly FOLLOW the warped footwall in plan (different
   local headings along one level — not a single straight axis), and
   crosscuts leave the drift toward the ore with per-station headings.
3. **Generate development mesh** → SUCCESS with LEVEL_ACCESS, DRIFT and
   CROSSCUT primitives; no ring-turn failures; drift tubes are smooth
   (no visible kinks at the ring scale).
4. Network → the drifts split at stations, CROSSCUT terminals are
   STOPE_ACCESS anchors; **stopes stay the typed Phase 09 TABULAR
   boundary** (that failure IS the correct result).
5. TABULAR baseline unchanged: repeat step 2 on the Baseline scenario —
   levels report `TABULAR_RULE_43` and the geometry matches pre-20C.2A.

## Phase 20B closeout v3 manual acceptance (preferred access, meshes, UX)

Scenario A — TABULAR + LONGHOLE

1. Baseline scenario → Generate world. The left panel reads **Layout v2 —
   whole-mine layout** (Current design: none yet) → **Mine development**
   → the collapsed **Legacy decline (Hybrid-A*) — Advanced** section. No
   access-target step is required.
2. **Generate candidates** → the winner detail shows "preferred access
   30 m (6 × width) · mean |ΔP| … m" and per level "junction @… m ·
   access … m (ΔP ± … m)". Accesses are NOT systematically at the 15 m
   floor; deviations are explained by geometry (typed, inspectable).
3. **Activate** → Current design reads "Layout v2 · <candidate> (active)";
   the legacy section stays collapsed; Access-target / raw-search layers
   are off.
4. Mine development: Generate level development → **Generate development
   mesh** → Generate ramp tunnel mesh → network → stopes → timeline. The
   3D view shows tunnel-shaped excavations for the ramp, every access
   branch (open at the turnout and at the drift), every footwall drift and
   every crosscut (open at the drift, capped at the ore face); the
   centerline layers (Level drifts / Crosscuts / Ramp junctions & level
   accesses) toggle independently of the meshes. No inverted faces,
   accidental caps or severe z-fighting; exact boolean junctions are NOT
   expected (Phase 20D).
5. Zoom into 2–3 ramp turnouts and inspect the OPEN access junctions
   closely. Without CSG the neighbouring tube's inner shell is visible
   through the opening — that is the recorded Phase 20D limitation
   ("Unified Development Mesh"), NOT a Phase 20B defect. The walkthrough
   also still traverses the Phase 06 ramp tunnel only; it does not enter
   the level-access / drift / crosscut meshes (Phase 20D).
6. Report the numerical table per level (junction chainage, access
   length, preferred, ΔP, gradient, min radius) from
   `GET …/design/level-accesses`, and the mesh table (triangles, draw
   calls, GLB size, generation time, initial load, FPS) from the two mesh
   reports and the browser.

Scenario B — WARPED_VEIN

1. Randomized · irregular warped vein → Generate world → Generate
   candidates → at least one irregular scenario is SUCCESS; the winner's
   levels are served by explicit level accesses even where the same-RL
   direct reach is exceeded (the reach screen is a heuristic). A
   NO_FEASIBLE_CANDIDATE result names the failure stage
   (RAMP_GEOMETRY / STAGE2 / SHORTLIST / ACCESS_PLANNER / CLEARANCE).
2. Activate → Generate level development now SUCCEEDS on the curved
   section-trace backbone (Phase 20C.2A; the panel reports `SUCCESS`,
   `developmentGeometry SECTION_FOOTWALL_OFFSET_TRACE` — the old typed
   `LEVEL_DEVELOPMENT_UNSUPPORTED_FOR_IMPLICIT_OREBODY` boundary is gone
   from this path); **Generate development mesh** sweeps the access
   branches AND the curved drifts / crosscuts.
3. Inspect 2–3 of the long level accesses, especially the ~70 m-class
   branches: each must read as a reasonable access drive from the turnout to
   the level entry, not as wandering or a loop. Record the junction
   chainage, length and ΔP of the ones you inspect.

Scenario C — CUT_AND_FILL

1. Baseline with mining method CUT_AND_FILL → Generate candidates →
   Activate → level development: generic backbone drifts only, no
   crosscut lattice, productionDevelopment UNSUPPORTED_METHOD; the
   development mesh shows access branches + drifts, no crosscuts.

Legacy UX

1. A scenario with legacy work (access targets / decline / smoothed
   decline) under the LEGACY source opens the Advanced section
   automatically; a fresh scenario keeps it collapsed; the source switch
   (LEGACY ⇄ LAYOUT_V2) lives inside it and still works.

## Phase 20B manual acceptance (ramp junctions & level accesses)

Scenario 1 — TABULAR / LONGHOLE

1. Baseline scenario → Generate world → Layout v2 → **Generate candidates**.
   The winning candidate row reads "N/N accessible · ramp … m · access … m";
   its detail lists every level as "junction @… m · access … m".
2. **Select** the winner: the layer "Ramp junctions & level accesses" shows
   amber branches leaving the ramp at amber spheres (turnouts) and ending
   at mint cubes labelled "Lxx entry". The main ramp does NOT touch the
   drift line; each level has a visible branch.
3. **Activate** → Design panel: Generate tunnel mesh → levels → network →
   stopes → timeline. Levels report "entry source LEVEL_ACCESS"; the
   network shows RAMP_JUNCTION nodes on the ramp, LEVEL_ACCESS chords to
   LEVEL_ENTRY nodes, and drifts start at the entries. Visually trace
   ramp → turnout → branch → entry → drift → crosscut.
4. 4D playback: a level's drift starts only after its access branch, which
   starts only after the ramp reaches its turnout.

Scenario 2 — WARPED_VEIN

1. Randomized · irregular warped vein → Generate world → Generate
   candidates → Select: branches follow the per-level numerical sections
   (different headings per level), the clearance label stays
   "CONSERVATIVE (−… m)". Since Phase 20C.2A, levels SUCCEED along the
   curved section-trace backbone (drifts follow the local footwall;
   crosscuts run to contains()-bisection ore contacts); stopes stay the
   typed Phase 09 TABULAR boundary.

Scenario 3 — CUT_AND_FILL

1. Baseline scenario with mining method CUT_AND_FILL → Generate candidates
   → Activate → Generate levels: drifts only (generic backbone), no
   crosscut lattice, levels report productionDevelopment
   UNSUPPORTED_METHOD with the CUT_AND_FILL reason; stopes stay the typed
   UNSUPPORTED_METHOD failure.

## Phase 20A manual acceptance (layout-v2 & Effective Ramp)

1. Baseline TABULAR scenario → Generate world. In **Layout v2 — parametric
   families** click **Generate candidates**: the job progresses through
   68 candidates; the list shows ranked feasible candidates (family, served
   levels, length, Development / Geology / Geometry totals) with the winner
   starred; "show infeasible" reveals every typed failure reason.
2. Pick a SPIRAL candidate → **Select**: an amber preview polyline with
   `L01…` labels at the level connections appears (layer "Layout v2 selected
   candidate"); the active source stays **Legacy** and any legacy chain is
   untouched.
3. **Activate as ramp source**: the source radio switches to **Layout v2**,
   the effective ramp layer renders the parametric spiral (amber), tunnel /
   levels / network / stopes / timeline readouts clear (rule 151).
4. Design panel: Generate tunnel mesh → levels → network → stopes →
   timeline over the parametric ramp; 4D playback and **Walk** traverse the
   spiral decline (level connections are the LEVEL_ENTRY nodes).
5. Switch the radio back to **Legacy**: the ramp layer shows the legacy
   smoothed decline again (or nothing if none exists); downstream is
   cleared; switching back restores the selection instantly.
6. Randomized · irregular warped vein → Generate world → Generate
   candidates: clearance reads CONSERVATIVE (−10.8 m bound); feasible
   candidates list level service on the authoritative solid; Select /
   Activate render the ramp. Levels / tunnel still answer the typed legacy
   rejection (Phase 20B).
7. Regenerating the world or editing the scenario removes catalogue,
   selection and source switch (back to Legacy).

## Phase 02 smoke test

1. Start backend and frontend, click **New synthetic mine** (leave "one fault" on).
2. Click **Generate world** (≈ 0.5 s). Terrain, the teal orebody slab and a
   red fault polygon appear; the orbit target jumps to the orebody. (Phase 18
   removed the grade-block visualization: the lattice is numerical sampling
   support, not a block model.)
3. Enable the **Field slice** layer (default OFF) and switch field (rock
   quality / grade / fault influence / fault zone), axis and index. The legend
   shows the slice range; the grade slice is masked to the analytic orebody.
4. Create a second scenario with seed 43 and generate: terrain and the
   rock-quality pattern change, the orebody and fault do not.
5. Inspector → World shows the geometric orebody volume, the numerical field
   lattice (shape / spacing), the below-terrain cell fraction, rock-quality
   field statistics, fault count and field memory — no block or tonnage
   inventory.

## Phase 01 smoke test

1. Start backend and frontend.
2. The top bar shows `backend 0.1.0 · ENU_Z_UP` with an amber dot.
3. Click **New synthetic mine**. A scenario is written to
   `data/scenarios/<id>/scenario.json` and its parameters appear in the left
   panel and the inspector.
4. Orbit the viewer: the E / N / UP triad at the world corner and the
   readout at the bottom-right show mine coordinates (Z up), not Three.js
   coordinates.

## API

See `docs/api.md` for the authoritative endpoint reference. Phase 22A/B adds
the read-only mine analysis and the planning-economics assumptions
(`docs/analysis-economics.md`); Phase 22C adds the read-only comparable
layout development cost over the persisted layout-v2 catalogue
(`docs/layout-comparison.md`; the Rules tab reuses `GET …/design/assessment`):

    GET      /api/v1/scenarios/{id}/analysis
    GET/PUT  /api/v1/scenarios/{id}/analysis/economics-config
    GET      /api/v1/scenarios/{id}/analysis/layout-comparison

Phase 12 adds the sensor placement baseline alongside Phase 11 communication:

    POST/GET /api/v1/scenarios/{id}/infrastructure/communication
    POST/GET /api/v1/scenarios/{id}/infrastructure/sensors

Phase 01 exposes:

    GET  /api/v1/health
    POST /api/v1/scenarios
    GET  /api/v1/scenarios
    GET  /api/v1/scenarios/{id}
    PUT  /api/v1/scenarios/{id}

# API (v0.1)

Base path: `/api/v1`. All payloads are JSON, all coordinates are ENU Z-up
meters (`docs/coordinate-system.md`). Schemas live in
`backend/src/minegen/core/models.py` and are mirrored in
`frontend/src/types/`.

## Implemented

    GET  /api/v1/health                              liveness + version + coordinate system
    GET  /api/v1/demos                               hardening PR-2 H4: the baked demo catalogue
                                                     (data/demos/index.json, written only by the
                                                     demo baker — scripts/bake_demos.py and the
                                                     automatic materialization at startup /
                                                     dev-setup, PR #54 review B1). status
                                                     AVAILABLE | NOT_BAKED, plus "materialization"
                                                     {status DISABLED | IDLE | BAKING | DONE |
                                                     FAILED, recipeId, stage, pendingRecipes[],
                                                     completedRecipes[], failedRecipes{id: reason}}
                                                     — this process's background bake of the
                                                     demos the catalogue does not list; every
                                                     entry READ ≠ TRUST-checked
                                                     against its directory (available=false +
                                                     reason when missing, shadowed by a saved
                                                     scenario, or disagreeing in seed / orebody /
                                                     method / world); a malformed index is 409
                                                     DEMO_INDEX_MALFORMED. A demo is OPENED through
                                                     the ordinary /scenarios/{id}/… reads (the
                                                     store resolves data/demos/{id}/ IN PLACE —
                                                     no derived copy, every revision binding
                                                     intact); every mutating request on a demo
                                                     id (scenario PUT, world / design / network /
                                                     infrastructure generation, reset, economics
                                                     PUT, result import / delete) is 409
                                                     DEMO_READ_ONLY before the route body runs,
                                                     with the read-only POSTs (export/*,
                                                     analysis/what-if, analysis/capacity,
                                                     design/cost/evaluate,
                                                     design/shafts/suggest-collar) passing. Demos
                                                     are not listed by GET /scenarios; "Clone to
                                                     edit" is an ordinary POST /scenarios of the
                                                     demo document (new id) + world regeneration
                                                     from the same seed (rule 119).
    POST /api/v1/scenarios/realize                   Phase 17: deterministic scenario
                                                     realization; NON-persistent (see below)
    POST /api/v1/scenarios                           create scenario from ScenarioCreate
    GET  /api/v1/scenarios                           list scenario summaries
    GET  /api/v1/scenarios/{id}                      fetch scenario document
    PUT  /api/v1/scenarios/{id}                      replace scenario document; deletes
                                                     arrays.npz and derived/* (rule 40) — ONE
                                                     locked mutation (AC-01F)
    POST /api/v1/scenarios/{id}/world/generate       generate terrain / orebody / spatial fields
                                                     (rock quality, grade, fault measurements);
                                                     persists arrays.npz (field_artifact_version);
                                                     returns neutral field stats
                                                     (409 JOB_INPUTS_CHANGED if scenario.json
                                                     moved during generation — nothing persisted)
    GET  /api/v1/scenarios/{id}/world                stats (409 WORLD_NOT_GENERATED if missing;
                                                     409 WORLD_ARTIFACT_INCOMPATIBLE when arrays.npz
                                                     predates the Phase-18 field artifact)
    GET  /api/v1/scenarios/{id}/world/slice          ?field=rockQuality|grade|faultInfluence|
                                                     faultZone&axis=x|y|z&index=n → values plus a
                                                     display mask (BELOW_TERRAIN, or for grade
                                                     OREBODY_INTERSECTION_BELOW_TERRAIN — cells
                                                     intersecting the analytic solid, never a
                                                     point-membership claim)
    GET  /api/v1/scenarios/{id}/scene                web scene manifest (terrain heightmap,
                                                     orebody mesh, fault polygons, fieldGrid
                                                     lattice description, default rock-quality
                                                     slice, stats, and — Phase 21A — the read-only
                                                     "miningMethod" block {method, displayName,
                                                     implementationStatus IMPLEMENTED |
                                                     UNSUPPORTED_METHOD, sublevelInterval,
                                                     stopeLength, minimumPillar} resolved by the
                                                     backend mining-method registry, rule 192)
    POST /api/v1/scenarios/{id}/export/mine-exchange MineExchange bundle (docs/mine-exchange.md);
                                                     X-MineExchange-Version 1.3.1 (1.3.0 since Phase 23B,
                                                     1.3.1 since hardening PR-2 H2-CF: additive Cut & Fill
                                                     block / panel fields; 1.3: operations/timeline.json + tasks.csv, the
                                                     MineTimeline projection with external target
                                                     references, TIMELINE omission ARTIFACT_ABSENT /
                                                     SOURCE_NOT_SUCCESS; 1.1: semantics/mining_method.json, production
                                                     stopes, STOPE entities; 1.2: typed method
                                                     parameters, production/cut_fill + room_pillar
                                                     with CUT / BACKFILL / ROOM / BENCH / PILLAR
                                                     entities, one production omission group per
                                                     bundle; 409 MINE_EXCHANGE_EXPORT_FAILED on a
                                                     method-authority or payload-shape mismatch)
    POST /api/v1/scenarios/{id}/export/ventsim       Phase 23B (rules 207–212, docs/external-adapters.md
    POST /api/v1/scenarios/{id}/export/anylogic      §23): application/zip adapter packages built
    POST /api/v1/scenarios/{id}/export/unity         from the scenario's live MineExchange 1.3 bundle
    POST /api/v1/scenarios/{id}/export/unreal        BYTES (AdapterService → ExchangeService only);
                                                     headers X-Adapter-Name / X-Adapter-Version
                                                     (0.2.0 VENTSIM / ANYLOGIC since Phase 23C —
                                                     round-trip result kit under roundtrip/;
                                                     0.1.0 UNITY / UNREAL) / X-MineExchange-Version
                                                     (1.3.1), filename minegen_<id>_<target>.zip;
                                                     read-only, nothing generated or persisted,
                                                     deterministic.
    POST   /api/v1/scenarios/{id}/results/import/ventsim    Phase 23C (rules 213–218,
    POST   /api/v1/scenarios/{id}/results/import/anylogic   docs/simulation-results.md): import a
                                                     MineResult 1.0 ZIP (application/zip body — the
                                                     filled roundtrip/ kit) bound to the CURRENT
                                                     MineExchange sourceSnapshot; 201 {created,
                                                     result} when stored, 200 when the identical
                                                     result exists (deterministic resultId);
                                                     422 RESULT_PACKAGE_INVALID / RESULT_VERSION_
                                                     UNSUPPORTED / RESULT_UNIT_UNSUPPORTED /
                                                     RESULT_DATA_INVALID, 409 RESULT_SOURCE_
                                                     SCENARIO_MISMATCH / RESULT_SOURCE_SNAPSHOT_
                                                     MISMATCH / RESULT_IDENTITY_UNRESOLVED /
                                                     RESULT_IDENTITY_AMBIGUOUS / READ_SNAPSHOT_
                                                     CHANGED, 413 RESULT_LIMIT_EXCEEDED
    GET    /api/v1/scenarios/{id}/results            {scenarioId, results[]} — every stored
                                                     result with compatibility COMPATIBLE | STALE
                                                     against the current snapshot
    GET    /api/v1/scenarios/{id}/results/{rid}      ResultDetail (metadata, provenance,
                                                     availability; no samples); 404 RESULT_NOT_FOUND
    DELETE /api/v1/scenarios/{id}/results/{rid}      204 — the only operation that removes a result
    GET    /api/v1/scenarios/{id}/results/{rid}/export        canonical MineResult 1.0 ZIP
                                                     (deterministic bytes, re-importable; allowed
                                                     for STALE results)
    GET    /api/v1/scenarios/{id}/results/{rid}/geometry      source-snapshot edge centerlines
                                                     (LOCAL_ENU_Z_UP); 409 RESULT_STALE
    GET    /api/v1/scenarios/{id}/results/{rid}/ventilation?metric=&time=
                                                     VentilationFrame — hold-last slice, missing
                                                     edges listed; 409 RESULT_STALE
    GET    /api/v1/scenarios/{id}/results/{rid}/operations/frame?time=
                                                     OperationsFrame — vehicles (same-edge
                                                     interpolation only) + hold-last edge metrics;
                                                     409 RESULT_STALE. Results live under
                                                     results/<rid>/ beside derived/, are never
                                                     generated / mutated by these routes and never
                                                     deleted by mine regeneration.
                                                     VENTSIM: geometry / network SEED (verbatim
                                                     centerline DXF, nodes.csv, airways.csv with
                                                     manifest DXF handles, entity_map.csv) —
                                                     requires centerlines + network; ANYLOGIC:
                                                     operational data package (data/*.csv incl.
                                                     timeline tasks / progress / states, blank
                                                     templates/simulation_inputs.csv) — requires
                                                     network + timeline; UNITY / UNREAL: engine
                                                     import package (every GLB normalized to glTF
                                                     Y-up, scene/entities.json identity authority,
                                                     network / capability / timeline verbatim,
                                                     import_settings.json) — partial on a
                                                     world-only scenario. 409
                                                     ADAPTER_REQUIRED_SOURCE_ABSENT /
                                                     ADAPTER_SOURCE_NOT_SUCCESS /
                                                     ADAPTER_MINEEXCHANGE_VERSION_UNSUPPORTED /
                                                     ADAPTER_MINEEXCHANGE_BUNDLE_INVALID /
                                                     ADAPTER_CONVERSION_FAILED, 422
                                                     ADAPTER_TARGET_UNSUPPORTED (detail names
                                                     adapter, group, subject, reason); every
                                                     MineExchange refusal passes through unchanged
    GET  /api/v1/scenarios/{id}/analysis             Phase 22A/B (rules 197–202): synchronous
                                                     READ-ONLY mine analysis — development
                                                     lengths / GROSS excavation volumes per edge
                                                     type (MineNetwork authority), production
                                                     summary + method detail (planned mined tonnes
                                                     from geometry; pillars / backfill separate),
                                                     schedule KPIs, planning ratios and planning
                                                     economics (cost / gross-revenue summary,
                                                     Planning Cashflow buckets, Baseline Planning
                                                     NPV and — hardening PR-2 H3 §8.2 — the typed
                                                     `planningIrr`: DEFINED {annualRate} |
                                                     NOT_DEFINED {NO_SIGN_CHANGE |
                                                     MULTIPLE_SIGN_CHANGES} | NOT_CONFIGURED,
                                                     mid-bucket timing, bisection on [-0.99, 10],
                                                     never NaN / Infinity). Each section carries AVAILABLE /
                                                     NOT_AVAILABLE / NOT_CONFIGURED + reason; an
                                                     absent or FAILED source is a partial 200; a
                                                     present inconsistent source is 409
                                                     ANALYSIS_SOURCE_INCONSISTENT, malformed 409
                                                     ARTIFACT_MALFORMED, a moving source 409
                                                     READ_SNAPSHOT_CHANGED. Nothing is generated
                                                     or persisted; no job.
    GET  /api/v1/scenarios/{id}/analysis/timeseries?bucketDays=<n>
                                                     hardening PR-2 H3 §6: READ-ONLY bucketed time
                                                     series from ONE bound snapshot — per bucket
                                                     and cumulative: developmentLengthM,
                                                     developmentExcavationM3 ("Excavated
                                                     development rock", never "waste"),
                                                     developmentTonnes (ONLY with
                                                     scenario.geology.hostRockDensity; absent →
                                                     NOT_CONFIGURED / null, never a default
                                                     density), productionTonnes (STOPING window),
                                                     backfillM3 / cementedBackfillM3 (BACKFILL
                                                     window), retained pillar totals, cost /
                                                     revenue / netCashflow / cumulativeCashflow
                                                     (the Planning Cashflow ledger at the
                                                     requested width; NOT_CONFIGURED without
                                                     economics.json). Linear allocation over the
                                                     task window. bucketDays default = configured
                                                     cashflowBucketDays, else 30; 422 when ≤ 0.
                                                     Nothing persisted; 409 READ_SNAPSHOT_CHANGED
                                                     on a moving source
    GET  /api/v1/scenarios/{id}/analysis/sensitivity?perturbationPct=<p>&perturbationPct=…
                                                     hardening PR-2 H3 §8.3: READ-ONLY what-if
                                                     grid over NINE declared parameters — economic
                                                     (grossRevenuePerMinedTonne, developmentCost,
                                                     miningCost, processingCost, backfillCost,
                                                     initialCapital, discountRate) and schedule
                                                     (developmentRate, miningRate) — at
                                                     ±10 / 20 / 30 % by default (repeatable
                                                     perturbationPct, non-zero, within [-99, 900],
                                                     422 otherwise). Economic cases rescale the
                                                     Planning Cashflow ledger; schedule cases rerun
                                                     MineTimelineBuilder IN MEMORY on the same
                                                     artifacts (`scheduleRebuilt = true`);
                                                     timeline.json is never read back modified
                                                     and nothing is written. Every outcome
                                                     (Planning NPV, Planning IRR, mine duration,
                                                     first production day + deltas) is labelled
                                                     "WHAT-IF OVERRIDE — NOT SCENARIO VALUE"; the
                                                     revenue authority stays gross revenue per
                                                     mined tonne (no price / grade / recovery /
                                                     royalty / tax). NOT_CONFIGURED without
                                                     economics.json (base + empty cases);
                                                     NOT_AVAILABLE with the reason when a source is
                                                     missing; 409 READ_SNAPSHOT_CHANGED on a moving
                                                     source. No optimizer, no selection authority.
    POST /api/v1/scenarios/{id}/analysis/what-if     body WhatIfFactors — one multiplicative
                                                     factor per parameter above (default 1.0,
                                                     0 < f ≤ 10, 422 otherwise); ONE explicit
                                                     what-if outcome under the same contract as
                                                     the grid. A projection: nothing persisted,
                                                     no job, no artifact touched.
    GET  /api/v1/scenarios/{id}/analysis/capacity    E2 (rule 234): what a capacity limit would be
                                                     applied to — method, fill-cycle mode, the
                                                     existing rates, how many preparation /
                                                     stoping / mucking / backfill tasks the
                                                     verified baseline runs at once, and the range
                                                     a limit may take. READ-ONLY (see below)
    POST /api/v1/scenarios/{id}/analysis/capacity    body {policy: "FIFO_NONPREEMPTIVE_V1",
                                                     limits: {preparation, stoping, mucking,
                                                     backfill}} — every field required, strict
                                                     integers 1 … 1,000,000 (422 otherwise). The
                                                     baseline schedule compared with the SAME
                                                     schedule under those limits. A projection:
                                                     nothing persisted, never a timeline (see below)
    GET  /api/v1/scenarios/{id}/analysis/economics-config
                                                     the user-authored planning-economics
                                                     assumptions (`economics.json` beside
                                                     scenario.json — never a derived artifact);
                                                     absent → {configured:false, revision:null,
                                                     config:null}
    PUT  /api/v1/scenarios/{id}/analysis/economics-config
                                                     validate (422) → atomic write → content
                                                     revision sha256(canonical JSON); invalidates
                                                     NOTHING (every derived file byte- and
                                                     stat-identical)
    GET  /api/v1/scenarios/{id}/analysis/layout-comparison
                                                     Phase 22C (rules 204–206): synchronous
                                                     READ-ONLY Comparable Layout Development Cost
                                                     per ranked layout-v2 candidate — persisted
                                                     diagnostics.length3d × rampPerM + persisted
                                                     access.totalAccessLength × levelAccessPerM
                                                     (RAMP + LEVEL_ACCESS only; every other kind
                                                     explicitly excluded), rows in the persisted
                                                     ranking order with Δ vs winner / selected and
                                                     the 20D.3 scores. No catalogue →
                                                     NOT_AVAILABLE (200); no economics.json →
                                                     NOT_CONFIGURED with geometry rows and null
                                                     costs (200); LEGACY active + catalogue →
                                                     scope INACTIVE_LAYOUT_V2; malformed catalogue
                                                     409 ARTIFACT_MALFORMED, stale selection 409
                                                     LAYOUT_V2_SELECTION_STALE, moving source 409
                                                     READ_SNAPSHOT_CHANGED. Never changes ranking,
                                                     winner, scores or selection; no job, no
                                                     persistence. The Rules tab reuses
                                                     GET …/design/assessment (rule 203).

    Scenario documents are schemaVersion 2 (Phase 18): `fieldSampling
    {spacingX, spacingY, spacingZ}` replaces the v1 `blockModel {dx, dy, dz}`.
    A v1 document is migrated on first read (numbers carried over, derived
    artifacts discarded); a POST body may still carry `blockModel` and is
    migrated at the boundary. A document newer than the backend is a typed
    422 SCENARIO_SCHEMA_UNSUPPORTED.

    POST /api/v1/scenarios/{id}/design/targets       levels + footwall candidates; persists
                                                     derived/targets.json; 409 if no world
    GET  /api/v1/scenarios/{id}/design/targets       409 TARGETS_NOT_GENERATED if missing
    POST /api/v1/scenarios/{id}/design/cost/evaluate {"points": [[x,y,z], …]} (≤ 200k) →
                                                     per-point cost components + reasons
    POST /api/v1/scenarios/{id}/design/decline       submits a chained Hybrid-A* decline job →
                                                     202 {jobId, status: QUEUED, scenarioId, kind};
                                                     ?maxLevels=n; ?sync=true runs inline (200,
                                                     tests/CLI). 409 JOB_ALREADY_RUNNING (detail
                                                     carries jobId) while a job for the scenario
                                                     is QUEUED/RUNNING. Result persists to
                                                     derived/decline.json.
    GET  /api/v1/scenarios/{id}/design/decline       409 DECLINE_NOT_GENERATED if missing
    POST …/design/decline/smooth                     submits a smoothing + revalidation job
                                                     (kind SMOOTH) → 202 {jobId, …}; ?sync=true
                                                     runs inline. 409 DECLINE_NOT_GENERATED
                                                     without a persisted decline. Result persists
                                                     to derived/decline_smoothed.json; regenerating
                                                     the decline or targets deletes it (rule 64).
    GET  …/design/decline/smooth                     409 SMOOTHED_NOT_GENERATED if missing

    POST …/design/tunnel                             submits a tunnel-mesh job (Phase 06)
                                                     202 {jobId, kind: MESH} · ?sync=true runs inline
                                                     409 SMOOTHED_NOT_GENERATED without a smoothed decline
    GET  …/design/tunnel                             persisted mesh report (rule 67)
                                                     409 TUNNEL_NOT_GENERATED if missing
    GET  …/design/tunnel/mesh.glb                    binary glTF, model/gltf-binary,
                                                     immutable cache headers; use the report's
                                                     cache-busted meshUrl (?v=<sha16>). Every
                                                     SEGMENT primitive's extras carry
                                                     indexStride / ringIntervalCount /
                                                     ringChainageFractions (Phase 20B.2-F
                                                     progressive-reveal metadata, rule 173)
    POST …/design/development-mesh                   Phase 20B closeout: LEVEL_ACCESS / DRIFT /
                                                     CROSSCUT excavation meshes swept on their
                                                     owning centerlines (kind DEVELOPMENT_MESH)
                                                     → 202 {jobId, …}; ?sync=true runs inline.
                                                     409 LEVELS_NOT_GENERATED without levels.
                                                     Report: byKind counts / rings / triangles /
                                                     length / nominal volume, per-development
                                                     endpoint policy (CAP | OPEN) and topology
                                                     QA, profile tessellation, primitives
                                                     (draw calls), glbBytes, generationSeconds
    GET  …/design/development-mesh                   409 DEVELOPMENT_MESH_NOT_GENERATED if missing
    GET  …/design/development-mesh/mesh.glb          binary glTF (one tube + one cap primitive per
                                                     kind, `ranges` extras → development / piece
                                                     ids, each range with its own indexStride /
                                                     ringIntervalCount / ringChainageFractions,
                                                     rule 173); deleted with levels.json / the
                                                     ramp chain
    POST …/design/shaft-mesh                         hardening PR-2 H2-SH: shaft excavation sweep
                                                     of the persisted shafts.json — circular
                                                     barrel (constant vertical frame, K = 2 ×
                                                     archSegments) + collar / sump caps + one
                                                     station drive per level (secondary horseshoe,
                                                     OPEN–OPEN), judged under DesignContext.shaft
                                                     / the level-development context and the
                                                     ACTIVE clearance policy. Synchronous → 200
                                                     report {shaftsRevision, shaftCount,
                                                     stationAccessCount, byKind, shafts[].barrel
                                                     (CAP-CAP closed-solid QA, envelope with the
                                                     collar zone) / stationAccesses[], primitives,
                                                     meshUrl}. 404 SHAFTS_NOT_GENERATED / 409
                                                     SHAFTS_STALE without a valid shaft artifact;
                                                     a FAILED shaft plan, no OK shaft or any
                                                     envelope / topology defect is a FAILED report
                                                     with no GLB. A leaf: invalidates nothing;
                                                     deleted with shafts.json.
    GET  …/design/shaft-mesh                         409 SHAFT_MESH_NOT_GENERATED if missing,
                                                     409 SHAFT_MESH_STALE when shafts.json moved
    GET  …/design/shaft-mesh/mesh.glb                binary glTF: SHAFT + SHAFT_STATION_ACCESS tube
                                                     primitives (`ranges` → shafts.json centerline
                                                     ids with the rule-173 reveal metadata) and
                                                     the SHAFT_COLLAR_CAP / SHAFT_SUMP_CAP
                                                     primitives
    POST …/design/shafts/suggest-collar              hardening PR-2 H2-SH: body = one ShaftSpec;
                                                     answers the planner's DEFAULT collar
                                                     (rule 182 derivation, terrain elevation) for
                                                     that spec against the current levels.json —
                                                     read-only, nothing persisted; typed FAILED
                                                     with the ShaftFailureCode when undefined.
                                                     409 LEVELS_NOT_GENERATED without levels.
    POST …/design/layout-v2                          Phase 20A parametric family search
                                                     (kind LAYOUT_V2) → 202 {jobId, …}; ?sync=true
                                                     runs inline. Every orebody type (EXACT or
                                                     COARSE/REFINED_CONSERVATIVE clearance). Persists
                                                     derived/layout_v2.json; deletes a stale
                                                     selection and, if LAYOUT_V2 is active, the
                                                     ramp-derived chain (rule 151). Phase 20C.1-S:
                                                     `scenario.layout.switchback.stationLengthsM`
                                                     (null → [0, 2 × minimumTurnoutStraightBuffer])
                                                     adds arc–straight–arc hairpin-station
                                                     candidates (`-s<m>` in the id, stationLengthM
                                                     in params, derived.stationLength / legSpacing)
    GET  …/design/layout-v2                          catalogue · 409 LAYOUT_V2_NOT_GENERATED.
                                                     Phase 20C.1-Q: every cheap-feasible candidate
                                                     carries `accessScreen` {blockedLevelIds,
                                                     blockedCount, authority, levels{blocked,
                                                     reason, rejectionCounts}} — the
                                                     evaluator-free stage-4 access gates
                                                     (rule 176), the stage-3 ordering prefix,
                                                     never a rejection. `authority` (closeout B)
                                                     is NECESSARY_CONDITION under an EXACT
                                                     clearance policy and HEURISTIC under a
                                                     conservative one, where stage-4 refinement
                                                     may still serve a blocked level (measured:
                                                     56 such false blocks). Either way the count
                                                     orders the shortlist and never removes a
                                                     candidate; feasibility is stage 4's
    POST …/design/layout-v2/select {candidateId}     materialize a FEASIBLE candidate as
                                                     derived/layout_v2_selected.json (source unchanged)
                                                     404 LAYOUT_V2_CANDIDATE_NOT_FOUND ·
                                                     422 LAYOUT_V2_CANDIDATE_INFEASIBLE
    GET  …/design/layout-v2/selected                 409 LAYOUT_V2_NOT_SELECTED if missing
    POST …/design/layout-v2/activate {candidateId}   select + set active source LAYOUT_V2
                                                     → {rampSource, selected}
    GET  …/design/level-accesses                     Phase 20B: ramp junctions + level-access
                                                     branches + development anchors of the selected
                                                     candidate (derived/level_accesses.json, written
                                                     with the selection; rule 157). Each access
                                                     carries effectivePreferredAccessLength,
                                                     lengthDeviationFromPreferred and selectionCost;
                                                     Phase 20B.2-A one-turn CS connector: connector
                                                     ∈ S | LS | RS, terminalHeadingDeg is the actual
                                                     final-straight heading (position-only weld at
                                                     the entry), terminalHeadingMismatchDeg (vs the
                                                     drift axis, 0–90, reported never gated),
                                                     turnoutArcLength, straightLength,
                                                     pathToChordRatio; summary adds
                                                     maxTerminalHeadingMismatchDeg,
                                                     maxTurnoutArcLength, maxPathToChordRatio and
                                                     connectorWords {S, LS, RS} counts;
                                                     the summary carries the preferred length, its
                                                     source (DEFAULT_6X_TUNNEL_WIDTH | EXPLICIT) and
                                                     the mean / max |ΔP| (rule 163). Phase 20B.1 O
                                                     separation observability per access:
                                                     junctionToEntryPlanSep, junctionToEntryDist3d,
                                                     rampCenterlineDistance, excavationSeparation
                                                     (direction-aware rock pillar: centerline
                                                     distance minus each gravity-aligned profile's
                                                     support along the closest-pair direction —
                                                     width/2 + width/2 for parallel drives,
                                                     height + 0 for stacked ones; a sampled
                                                     cross-section gap, not an exact swept-surface
                                                     distance; branch samples within the taper arc
                                                     of the junction excluded) and turnoutHeadingChangeDeg
                                                     (cumulative |Δheading| of the delivered main
                                                     ramp over junction ± 25 m chainage); summary
                                                     aggregates minJunctionToEntryPlanSep,
                                                     minExcavationSeparation,
                                                     maxTurnoutHeadingChangeDeg. Phase 20B.1 B
                                                     hard gates (typed, never clamped):
                                                     INSUFFICIENT_RAMP_TO_ENTRY_SEPARATION
                                                     (plan sep < min, None → 6 × width),
                                                     INSUFFICIENT_RAMP_PILLAR (excavation
                                                     separation < min, None → 2 × width, judged
                                                     beyond the geometry-derived turnout taper,
                                                     terminal always included) and
                                                     TURNOUT_NOT_STRAIGHT (cumulative |Δheading|
                                                     over junction ± minimumTurnoutStraightBuffer
                                                     above maximumTurnoutHeadingChangeDeg).
                                                     Summary carries the resolved gate values +
                                                     gateTaperArc; a level failed with spacing
                                                     conflicts carries assignmentDiagnostic
                                                     (B-5 starvation vs geometry)
                                                     409 LEVEL_ACCESSES_NOT_GENERATED if missing
    GET  …/design/ramp-source                        {activeSource, owningArtifact, available, …}
    PUT  …/design/ramp-source {activeSource}         LEGACY | LAYOUT_V2 (409 LAYOUT_V2_NOT_SELECTED
                                                     without a selection, LAYOUT_V2_SELECTION_STALE /
                                                     LAYOUT_V2_CLEARANCE_MISMATCH / ARTIFACT_MALFORMED
                                                     when the selection is present but not VALID —
                                                     AC-01F: the guards run BEFORE the write, so a
                                                     refused switch changes no byte);
                                                     a change deletes every ramp-derived artifact,
                                                     never geology
    GET  …/design/ramp                               the ACTIVE Effective Ramp (rule 149):
                                                     sourceKind LEGACY_SMOOTHED |
                                                     LEGACY_RAW_FALLBACK | PARAMETRIC_V2,
                                                     owningArtifact, sourceRevision, segments[]
                                                     409 SMOOTHED_NOT_GENERATED (LEGACY) /
                                                     LAYOUT_V2_NOT_SELECTED (LAYOUT_V2)
    (tunnel, levels, network, timeline, communication and sensors all consume
     the ACTIVE Effective Ramp; the scene's smoothedDecline is that ramp and
     legacySmoothedDecline / rampSource / layoutV2 / layoutV2Selected are added.
     With LAYOUT_V2 active, tunnel / levels / development-mesh are judged under
     the selected candidate's own stage-4 clearance certification, rebuilt from
     candidateId + layoutRevision (Phase 20B.1-v2 1.1): 409
     LAYOUT_V2_SELECTION_STALE when the selection belongs to another catalogue
     revision, 409 LAYOUT_V2_CLEARANCE_MISMATCH when the rebuilt policy
     disagrees with the recorded one. level_accesses.json carries the
     candidate's actual clearanceBasis / clearanceErrorBound /
     clearanceRefinement; the catalogue's clearanceBasis stays whole-body.)
    GET  /api/v1/jobs?scenario_id=                    job records (newest first, no result)
    (jobs fail with error.code JOB_INPUTS_CHANGED — nothing persisted — when
     scenario/world/targets were mutated while the job ran; rule 60)
    GET  /api/v1/jobs/{jobId}?includeResult=true     status QUEUED|RUNNING|SUCCEEDED|FAILED,
                                                     progress {stage, phase, level, total_levels,
                                                     candidate, total_candidates, progress,
                                                     expanded_states, …}, result, error
    WS   /ws/jobs/{jobId}                            {"type":"progress", …record…} on every
                                                     change (≤ 10 Hz), then {"type":"done"};
                                                     {"type":"error","code":"JOB_NOT_FOUND"}
    GET  …/scene                                     includes "accessTargets", "decline",
                                                     "smoothedDecline", "tunnelMesh" and
                                                     "developmentMesh" (or null), and
                                                     "migrations": [] — PR #54 review B2
                                                     (rule 223): the legacy derived artifacts
                                                     THIS read migrated, each
                                                     {code: CUT_FILL_LEGACY_ARTIFACTS_DISCARDED,
                                                     artifacts[], derivedArtifacts[], reason,
                                                     resetFrom: LEVELS, deleted[]}; empty on
                                                     every ordinary read
    GET  /api/v1/scenarios/{id}/design/reset-plan?from=<stage>
                                                     hardening H1 §4.4 "Reset from here": the
                                                     read-only preview — the stage's own artifacts
                                                     plus their registry invalidation closure under
                                                     the active ramp source, as present on disk now
                                                     ({from, activeSource, stageArtifacts, present,
                                                     willDelete[], closure[]}). Stages: WORLD
                                                     (preview only) · TARGETS · DECLINE · SMOOTH ·
                                                     LAYOUT · LEVELS · EXCAVATION · SHAFTS · NETWORK
                                                     · CAPABILITY · PRODUCTION · SCHEDULE ·
                                                     COMMUNICATION · SENSORS (422 otherwise); 409
                                                     RESET_JOB_RUNNING ({jobId}) while the scenario
                                                     has a QUEUED / RUNNING job (PR #53 review B2)
    DELETE /api/v1/scenarios/{id}/design/stages/{stage}
                                                     deletes exactly what the plan listed, under the
                                                     scenario lock; STALE / MALFORMED artifacts are
                                                     deletable (recovery), ramp_source.json is never
                                                     a stage target (rule 162); 404
                                                     RESET_TARGET_NOT_GENERATED when the stage has
                                                     nothing of its own, 409 RESET_STAGE_NOT_DELETABLE
                                                     for WORLD, 409 RESET_JOB_RUNNING ({jobId}) under
                                                     a non-terminal job of the scenario; optional
                                                     body {expectedWillDelete: [...]} = the previewed
                                                     list the caller confirmed — the delete happens
                                                     only if the plan under the lock still lists
                                                     exactly it, else 409 RESET_PLAN_CHANGED
                                                     ({plan: the fresh plan}, nothing deleted)
                                                     → {from, activeSource, deleted[]}
    POST /api/v1/scenarios/{id}/design/levels        Phase 08: synchronous level developments
                                                     (typed LevelsPayload; 409 SMOOTHED_NOT_GENERATED
                                                     without a Phase 05 artifact)
    GET  /api/v1/scenarios/{id}/design/levels        Phase 08: persisted typed LevelsPayload
                                                     (409 LEVELS_NOT_GENERATED after invalidation)
                                                     hardening H0 §3.1: excludedLevels[] {levelId,
                                                     index, elevation, reason, overshootM,
                                                     minimumTopMiningMarginM} and
                                                     unservedIntervals[] {upperLevelId, lowerLevelId,
                                                     upperElevation, lowerElevation, reason} list
                                                     every REQUIRED level without a development
                                                     (NO_FOOTWALL_CONTACT_AT_LEVEL |
                                                     NO_OREBODY_SECTION_AT_LEVEL | NO_LEVEL_ENTRY);
                                                     levels.json is the ONLY carrier of the
                                                     reason — the layout-v2 catalogue's
                                                     requiredLevels[] wire shape is unchanged
                                                     (levelId / index / elevation /
                                                     hasOrebodySection; the guard moves only
                                                     serviceableLevelCount)
                                                     Phase 20C.2A: the payload declares
                                                     developmentGeometry (TABULAR_RULE_43 |
                                                     SECTION_FOOTWALL_OFFSET_TRACE); an implicit
                                                     orebody SUCCEEDS along the curved section-trace
                                                     backbone (crosscut reports carry
                                                     terminalContactGap <= 1e-6 m; from_u / to_u /
                                                     station_u are trace CHAINAGE there); level-access
                                                     anchors carry traceChainage / traceLength /
                                                     localTangent / localNormal / oreContact /
                                                     selectedComponentId / section spacings; typed
                                                     failures: SECTION_FOOTWALL_AMBIGUOUS,
                                                     SECTION_TRACE_OFFSET_INVALID,
                                                     SECTION_TRACE_ANCHORS_REQUIRED,
                                                     SECTION_TRACE_MISMATCH,
                                                     SECTION_RESOLUTION_BUDGET_EXCEEDED,
                                                     SECTION_STANDOFF_NONPOSITIVE
    POST /api/v1/scenarios/{id}/design/production    Phase 21B/C: the method-generic production
                                                     route — the ACTIVE method's typed payload
                                                     (StopesPayload | CutFillPayload |
                                                     RoomPillarPayload, discriminated by `method`;
                                                     409 LEVELS_NOT_GENERATED without levels;
                                                     unsupported methods yield explicit FAILED
                                                     payloads; TABULAR-only methods fail typed
                                                     METHOD_GEOMETRY_NOT_IMPLEMENTED on other bodies)
    GET  /api/v1/scenarios/{id}/design/production    Phase 21B/C: the persisted production payload
                                                     (409 STOPES_NOT_GENERATED after invalidation;
                                                     409 PRODUCTION_METHOD_MISMATCH when the
                                                     persisted method disagrees with the scenario)
    POST /api/v1/scenarios/{id}/design/stopes        Phase 09: synchronous planned stopes — the
                                                     Longhole-ONLY route (typed StopesPayload; 409
                                                     LEVELS_NOT_GENERATED without the Phase 08
                                                     artifact; reserved methods yield explicit FAILED
                                                     payloads; 409 PRODUCTION_METHOD_MISMATCH under
                                                     CUT_AND_FILL / ROOM_AND_PILLAR, rule 194)
    GET  /api/v1/scenarios/{id}/design/stopes        Phase 09: persisted typed StopesPayload
                                                     (409 STOPES_NOT_GENERATED after invalidation;
                                                     409 PRODUCTION_METHOD_MISMATCH for other methods)
    POST /api/v1/scenarios/{id}/design/timeline      Phase 10: synchronous deterministic
                                                     precedence-only MineTimeline baseline
                                                     (typed TimelinePayload; 409 NETWORK_NOT_GENERATED /
                                                     STOPES_NOT_GENERATED without prerequisites;
                                                     FAILED prerequisites yield typed FAILED payloads;
                                                     regeneration touches nothing upstream, rule 86)
    GET  /api/v1/scenarios/{id}/design/timeline      Phase 10: persisted typed TimelinePayload
                                                     (409 TIMELINE_NOT_GENERATED after invalidation)
                                                     20C.1-V (rule 174): every development also
                                                     carries excavationStartNode +
                                                     progressDirection (+1 / −1) beside its
                                                     geometry-ordered pointChainageFractions
    POST /api/v1/scenarios/{id}/network/generate     Phase 07/08: synchronous MineNetwork rebuild
                                                     (typed NetworkPayload; 409 SMOOTHED_NOT_GENERATED /
                                                     LEVELS_NOT_GENERATED without prerequisites)
    GET  /api/v1/scenarios/{id}/network              Phase 07: persisted typed NetworkPayload
                                                     (404 NETWORK_NOT_GENERATED after upstream
                                                     invalidation)
    POST /api/v1/scenarios/{id}/infrastructure/communication
                                                     Phase 11: synchronous deterministic connected
                                                     communication placement baseline (typed
                                                     CommunicationPayload; MESH_ROUTER only;
                                                     network-geodesic proxy, not RF prediction;
                                                     409 NETWORK_NOT_GENERATED / SMOOTHED_NOT_GENERATED /
                                                     LEVELS_NOT_GENERATED without prerequisites;
                                                     regeneration touches nothing upstream, rule 92)
    GET  /api/v1/scenarios/{id}/infrastructure/communication
                                                     Phase 11: persisted typed CommunicationPayload
                                                     (409 COMMUNICATION_NOT_GENERATED after
                                                     network/upstream invalidation)
    POST /api/v1/scenarios/{id}/infrastructure/sensors
                                                     Phase 12: synchronous deterministic monitoring
                                                     placement baseline (typed SensorPayload;
                                                     GAS_SENSOR only; network-geodesic layout proxy,
                                                     not gas dispersion or detection modelling;
                                                     communication.json is NOT required — siblings;
                                                     409 NETWORK_NOT_GENERATED / SMOOTHED_NOT_GENERATED /
                                                     LEVELS_NOT_GENERATED without prerequisites;
                                                     regeneration touches nothing else, rule 98)
    GET  /api/v1/scenarios/{id}/infrastructure/sensors
                                                     Phase 12: persisted typed SensorPayload
                                                     (409 SENSORS_NOT_GENERATED after
                                                     network/upstream invalidation)

### POST /api/v1/scenarios/realize (Phase 17)

Deterministic scenario realization: turns a preset + seed into a fully
resolved `ScenarioCreate`. **Non-persistent** — nothing is written, no
scenario id is assigned; the client inspects (and may explicitly edit)
the returned document and then submits it to `POST /api/v1/scenarios`
like any other create payload.

Request body:

    preset      BASELINE | RANDOM_TABULAR | RANDOM_ELLIPSOID
                | RANDOM_WARPED_VEIN                           (default BASELINE)
    seed        integer                                        (default 42)
    faultCount  integer 0-6 or null                            (RANDOM_* only;
                                                                BASELINE has exactly
                                                                one fixed fault)

Response `200`: a fully resolved `ScenarioCreate` (same schema as the
create payload). BASELINE performs zero random draws and reproduces the
reference mine; RANDOM_* presets draw the orebody and faults from their
own independent seed sub-streams, so the same preset + seed + faultCount
always yields byte-identical parameters, and changing the fault count
never moves the orebody (rule 121).

Errors:

    422 SCENARIO_REALIZATION_INVALID   invalid options (e.g. faultCount on
                                       BASELINE, count outside 0-6) or bounded
                                       deterministic retries exhausted without a
                                       candidate whose ACTUAL geometry fits inside
                                       the model volume (rules 122, 125)

Note that a realized non-TABULAR orebody is fully supported for world
generation and visualization, but the legacy Phase 03+ layout rejects it
with `422 UNSUPPORTED_OREBODY_FOR_LEGACY_LAYOUT` until the Phase 20
generalized layout (rule 123). For WARPED_VEIN this covers
`POST …/design/targets` AND `POST …/design/cost/evaluate` (rule 135).

#### WARPED_VEIN documents (Phase 19)

`orebody.orebodyType = "WARPED_VEIN"` requires the resolved morphology
block `orebody.warpedVein` (and the block is forbidden on any other
type):

    shapeModelVersion     1 (mandatory; unsupported versions → 422)
    warpAmplitude         m, 0–200      centerlineDeviation   m, 0–300
    outlineIrregularity   0–0.6         thicknessVariability  0–0.9
    pinchFloorRatio       (0, 1]        edgeTaper             0.1–1
    geometryResolution    m, 2–25       (DERIVED geometry lattice only)
    warpModes / deviationModes / outlineModes / thicknessModes
                          1–8 × {ku, kv (0–3), phaseU, phaseV, weight ∈ [−1, 1]}

`thicknessVariability <= 1 − pinchFloorRatio` is validated (the floor
holds by construction). `length` / `height` / `thickness` are NOMINAL.
The client never generates the mode lists: obtain them from
`POST /scenarios/realize` with `RANDOM_WARPED_VEIN`.

`POST …/world/generate` answers `422 OREBODY_GEOMETRY_BUDGET_EXCEEDED`
when an edited body's derived geometry lattice would exceed the supported
budget (the shape is never silently coarsened).

Scene / world payload additions (`orebody`):

    distanceContract      EXACT_METRIC_SDF | DERIVED_APPROXIMATE_CLEARANCE
    volumeMethod          "analytic" | {method, spacingM, relativeTolerance, semantics}
    meshVertices, meshTriangles
    nominalHalfExtents, shapeModelVersion, morphology {controls + 2-D
    diagnostics}, clearance {latticeSpacing, maxAbsErrorEstimateM, exact:false},
    geometryLattice {spacing, shape, cellCount}, bboxSemantics   (WARPED_VEIN)
    halfExtents (TABULAR) / semiAxes (ELLIPSOID)

The mesh is a backend-authored DERIVATIVE of the implicit solid for
rendering; membership is `contains` (φ ≤ 0) only. The grade slice mask
keeps `OREBODY_INTERSECTION_BELOW_TERRAIN` semantics for every type.

### Cut & Fill fill cycles (E1, rule 232)

No new route. A Cut & Fill scenario may carry

    mining.methodParameters.fillCycle
        mode                      "PANEL_LIFT_V2"
        preparationDaysPerCycle   > 0, finite — the preparation of ONE cycle (days)
        maxCycleStrikeM           > 0, finite — the declared strike-length limit of a cycle (m)

ABSENT means the per-cut cycle `PER_CUT_V1` (the default; every response of
such a scenario is unchanged and carries no fill-cycle key). `POST` / `PUT
/api/v1/scenarios…` answer **422** — nothing stored, nothing invalidated — for
an unknown mode, the object `{"mode": "PER_CUT_V1"}` (the default is selected
by omitting the block), a missing, zero, negative or non-finite number, an
extra key, or the block under another mining method. Changing the block is a
scenario `PUT`: every derived file is invalidated (rule 40).

| where | what a `PANEL_LIFT_V2` scenario adds |
|---|---|
| `POST / GET …/design/production` | `fillCyclePlan {mode, preparationDaysPerCycle, maxCycleStrikeM, cycleCount, cementedCycleCount, maxCutsPerCycle, maxCycleStrikeLength, maxCycleVolumeM3, cycles[]}`. A cycle longer than the declared limit is a 200 with `status: "FAILED"`, no cuts, and `failureReason` `FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: …` naming the panel, the lift, the actual and the declared length — never a split or a per-cut result. Other plan defects: `FILL_CYCLE_PLAN_INVALID: …` |
| `POST / GET …/design/timeline` | `production.fillCycleMode`, `production.fillCycles[] {cycleId, blockId, panelId, liftIndexInBlock, cemented, cutIds, prepTaskId, cureTaskId, releaseDay}`, `metrics.fillCycleCount`; `3·cuts + 2·cycles` production tasks. A scenario and a production artifact that disagree about the cycle: 200 `status: "FAILED"` with `FILL_CYCLE_CONFIG_MISMATCH: …` / `FILL_CYCLE_RESULT_MISSING: …` |
| `GET …/analysis` | `production.detail.fillCycleMode / fillCycleCount / cementedFillCycleCount` |
| `POST …/export/mine-exchange`, `…/export/anylogic` | `manifest.extensions.cutFillFillCycles` and the fields it lists (`docs/mine-exchange.md`); `data/fill_cycles.csv` (`docs/external-adapters.md`) |

What a READ refuses (rule 233; nothing is repaired — the message says what to
regenerate). The scenario document, `stopes.json` and `timeline.json` are
judged as ONE observation, taken under one lock hold:

| stored state | `GET …/design/production` | `GET …/design/timeline` · analysis · time series · what-if · both exports | `GET …/scene` |
|---|---|---|---|
| the production was generated under another declared fill cycle (mode, preparation days or strike limit differ from the scenario's): `FILL_CYCLE_CONFIG_MISMATCH` | **409 `ARTIFACT_MALFORMED`** (`stopes.json`) | **409 `ARTIFACT_MALFORMED`** | **409 `SCENE_ARTIFACT_INVALID`**: `stopes.json`, `timeline.json` |
| the scenario declares `PANEL_LIFT_V2` and the production carries no plan — even when the timeline names no fill cycle either: `FILL_CYCLE_RESULT_MISSING` | 409 | 409 | 409: both |
| the scenario declares none (`PER_CUT_V1`) and the production carries a plan: `FILL_CYCLE_CONFIG_MISMATCH` | 409 | 409 | 409: both |
| the timeline does not hold the fill-cycle contract against the production beside it (a task dropped, re-anchored, re-linked or re-timed; cycles on one side only; `metrics.fillCycleCount` missing, not an integer or not the plan's count; `releaseDay` ≠ the CURE end) | 200 | 409 | 409: `timeline.json` |
| **every method** — the timeline's summary is not the summary of its own tasks: `startDay` ≠ 0, `endDay` or `metrics.endDay` ≠ the latest task end, a task count or `firstStopingDay` its tasks do not carry | 200 | 409, before any figure is computed from it | 409: `timeline.json` |

`POST …/design/timeline` never builds a schedule — a FAILED one or a per-cut
one — on a production of the first three rows (409, the same message);
regenerating the production, then the schedule, is the recovery. The what-if
answers 409 for a source that cannot be read; its 200 with `status: "FAILED"`
is reserved for a reschedule that was computed and failed.
A `status: "FAILED"` production (for example
`FILL_CYCLE_STRIKE_LIMIT_EXCEEDED`) is still served with its reason, and a
mine before generation still answers `STOPES_NOT_GENERATED` /
`TIMELINE_NOT_GENERATED`.

### Production capacity comparison (E2, rule 234)

`GET` and `POST /api/v1/scenarios/{id}/analysis/capacity` read the SAME bound
snapshot as `GET …/analysis` (scenario, network, production, timeline,
economics — one revision; `409 READ_SNAPSHOT_CHANGED` if a file moves while
it is computed) and write nothing. They are read-only projections for the
demo guard.

The request has no default and no "unlimited" value:

```json
{
  "policy": "FIFO_NONPREEMPTIVE_V1",
  "limits": { "preparation": 2, "stoping": 2, "mucking": 2, "backfill": 1 }
}
```

| input | answer |
| --- | --- |
| a limit that is not an integer from 1 to 1,000,000 — a boolean, a string, a fraction (`1.0` included), zero, a negative number, `null` | 422 |
| a missing limit, an extra key anywhere, a missing or another `policy` | 422 |
| unknown scenario | 404 `SCENARIO_NOT_FOUND` |
| the world, the network, the production or the timeline is not generated or is FAILED | 200, `status: "NOT_AVAILABLE"`, `reason: "SOURCE_NOT_AVAILABLE: requires …"` — no figure |
| a stored source that fails the analysis' verification (rules 197, 233), is not the earliest start of its own dependencies, or whose state transitions do not follow its task boundaries | 409 `ANALYSIS_SOURCE_INCONSISTENT` / `ARTIFACT_MALFORMED` |
| a result that fails its own independent check | 200, `status: "NOT_AVAILABLE"`, `reason: "CAPACITY_RESULT_INVALID: …"`, with `verification.problems` |

One unit of a group is an independent crew or equipment set that performs one
task at the task's existing rate. Preparation, stoping, mucking and backfill
tasks each hold one unit of their own group for their duration; the cure and
every development task hold nothing. The backfills of one `PANEL_LIFT_V2` fill
cycle hold one backfill unit from the first to the last, without another cycle
in between. Tasks are served in `(readyDay, taskId)` order, where `readyDay`
is the latest CONSTRAINED end of the task's predecessors.

`CapacityPayload` (camelCase), `status: "AVAILABLE"`:

| field | meaning |
| --- | --- |
| `label` | always `CAPACITY COMPARISON — NOT THE BASELINE SCHEDULE` |
| `policy`, `limits`, `sources` | the request as applied; the revisions it was computed from |
| `method`, `fillCycleMode`, `unitKind`, `rates` | the mine it was applied to (`fillCycleMode` is `PER_CUT_V1` / `PANEL_LIFT_V2` for Cut & Fill, else `null`) |
| `quantities` | stoped / mucked tonnes and backfill m³ — the same under both schedules |
| `baseline`, `constrained` | `milestones` (`firstStopingStart`, `firstMuckingEnd`, `lastMuckingEnd`, `lastBackfillEnd`, `lastCureEnd`, `endDay`, `daysAfterLastMucking`), `backlog`, `muckedTonnesPerYear` (total × 365 ÷ the whole schedule's days) and `economics` (the analysis' `EconomicsSummary`, `null` without configured economics) |
| `delta` | constrained − baseline for every figure above |
| `groups[]` | per group: `limit`, `applicable`, `taskCount`, `unitRate` + `rateUnit`, `baselineMaxConcurrent`, `constrainedMaxConcurrent`, `constrainedMaxRate`, `busySlotDays`, `slotsUsed`, `waitedTaskCount`, `directWaitDaysTotal`, `directWaitDaysMax`, `longestWaitTaskId`, `occupancy` (busy unit-days ÷ (limit × `occupancyPeriodDays`)) |
| `backlog` | `maxUnfilledObjects` (objects on `[MUCKING end, BACKFILL end)`), `maxUnfilledVolumeM3` (added at the MUCKING end, drawn down over the BACKFILL), `maxWaitBeforeFillDays`, `residualVolumeM3` (0), `maxUnfilledCycles` (PANEL_LIFT_V2 only) — `null` for a method without backfill |
| `bindingPath` | the chain that ends the constrained schedule: `targetTaskId`, `taskCount`, `daysByCategory` (sums to `endDay`), `unitLinks` (steps that followed the task holding their unit) |
| `yearly[]` | stoped / mucked tonnes and backfilled m³ per 365-day year, both schedules, the last partial year flagged |
| `economics` | `availability`, the configured discount rate and bucket, `quantityCostsIdentical`, `expectedFixedCostDelta` (added days × the fixed cost per day) |
| `verification` | `holds`, the checks made, the problems found |
| `notApplicable` | why a figure is `null` (e.g. Room & Pillar schedules no BACKFILL) |
| `notModelled` | what the comparison leaves out, shown with every result |

The response carries no task list, no state transition and no release day; it
is not a schedule artifact and no other endpoint returns it. `GET
…/design/timeline`, the scene, the analysis, the time series, the what-if and
both exports are the baseline's, before and after. Limits at or above
`baselineMaxConcurrent` return the baseline unchanged.

### Experiments (Phase 24 PR 1, rule 237)

Several what-if cases on ONE captured input set, kept on disk, run
asynchronously and opened again later. Only the first route names a scenario;
the others answer from the experiment store (`<data>/experiments/`) whether
the scenario still exists or not. No route here writes a scenario.

| request | answer |
| --- | --- |
| `POST /api/v1/scenarios/{id}/experiments` | check the definition, capture the scenario ONCE at `expectedScenarioRevision`, keep what was captured → 201 `ExperimentView`. Nothing is evaluated yet |
| `GET /api/v1/experiments?scenarioId=&limit=&cursor=` | the kept experiments, newest first, `limit` 1 – 100 (default 20) → `{items[], nextCursor}` |
| `GET /api/v1/experiments/{experimentId}` | definition, the record of the capture, run history, `integrity` (do the records still belong together), `inputs.state`, `source.relation` — how the scenario compares NOW — and `newRuns` (would a run be registered) |
| `POST /api/v1/experiments/{experimentId}/runs` | register a run of every case on the kept inputs → 202 `RunView` (poll the next route). Body optional: `{"retryOf": "<runId>"}` runs an ENDED run again in full as a new run |
| `GET /api/v1/experiments/{experimentId}/runs/{runId}` | state, counts and every case with what is stored for it — from the run's own records. Evaluates nothing |
| `POST /api/v1/experiments/{experimentId}/runs/{runId}/cancel` | cooperative cancel → 200 `RunView`. Safe to repeat; a run that has ended is returned as it ended |

`Idempotency-Key` (optional header, 1 – 200 characters) on the two `POST`s
that make something: the same key with the same request answers the resource
the first request made — **200** instead of 201 / 202, nothing captured or run
again, also after a restart and after the first run has ended; the same key
with another request is 409 `EXPERIMENT_REQUEST_KEY_CONFLICT`. The key is
scoped to the scenario (create) or to the experiment (run).

**Definition.** Either an explicit list or axes — never both. Replace
`<revision>` with `sources.scenarioRevision` of `GET …/analysis`.

```json
{
  "kind": "WHAT_IF",
  "expectedScenarioRevision": "<revision>",
  "cases": [
    {"label": "BASE", "factors": {}},
    {"label": "D120", "factors": {"developmentRate": 1.2}}
  ]
}
```

```json
{
  "kind": "WHAT_IF",
  "expectedScenarioRevision": "<revision>",
  "axes": [
    {"key": "developmentRate", "values": [0.8, 1.0, 1.2]},
    {"key": "miningRate", "values": [0.8, 1.0, 1.2]}
  ]
}
```

- `factors` / `key`: only the nine keys of `WhatIfFactors` —
  `grossRevenuePerMinedTonne`, `developmentCost`, `miningCost`,
  `processingCost`, `backfillCost`, `initialCapital`, `discountRate`,
  `developmentRate`, `miningRate`. A factor is a JSON number in (0, 10]; one
  left out is 1. They mean what they mean in `POST …/analysis/what-if`
  (a discount rate of 8 % × 1.2 is 9.6 %; `miningRate` scales stoping and
  mucking together). A capacity limit or a design variable is not a factor.
- Axes: the product of the values, the RIGHT-most axis fastest — the second
  example is `(0.8, 0.8), (0.8, 1.0), (0.8, 1.2), (1.0, 0.8), …`: the baseline
  is case 5 and D120 is case 8. `unit` may be given and must be `"FACTOR"`.
- Exactly one case with all nine factors 1 (the baseline) must be in the
  request. It is not added for you.
- Optional: `name` (1 – 120 characters); `label` per case (never an
  identity); `expectedSources` — any of `networkRevision`,
  `productionRevision`, `timelineRevision`, `economicsRevision` that is given
  is held against the capture (`null` says "there is none").
- `caseId` (`case_` + 16 hex digits) is the kind and the nine numbers and
  nothing else: the same case has the same id in every experiment, retry and
  restart. `ordinal` (from 1) is the order of every result list.

| refused | answer |
| --- | --- |
| both / neither of `cases` and `axes`, an empty list, no baseline, a duplicate axis, value or case (a factor left out is 1), an unknown key, a factor outside (0, 10] | 422 `EXPERIMENT_DEFINITION_INVALID` — decided before the scenario is read; nothing is kept |
| a factor that is not a JSON number (`true`, `"1.2"`, `null`), a missing `expectedScenarioRevision`, another `kind` or `unit`, an extra key | 422 `VALIDATION_ERROR` |
| more cases than the limit (100; from the SIZES of the axes — the product is not generated and no value is looked at first), more axes than there are factors | 422 `EXPERIMENT_LIMIT_EXCEEDED` with `requested`, `limit` / `EXPERIMENT_DEFINITION_INVALID` |
| another `scenario.json` revision than the expected one, a file that moved during the capture, an `expectedSources` entry that is not what was captured | 409 `READ_SNAPSHOT_CHANGED` — nothing is kept |
| a scenario document of an earlier schema version | 409 `SCENARIO_UPGRADE_REQUIRED` with `foundVersion`, `currentVersion` (this route never migrates; open the scenario once in the application) |
| a demo | 409 `DEMO_READ_ONLY` |
| unknown scenario | 404 `SCENARIO_NOT_FOUND` |
| a present source that cannot be used (a malformed timeline, a broken assumption file) | the existing typed error of that source (409 `ARTIFACT_MALFORMED` …) |
| less free space than the kept inputs need plus the reserve (64 MiB) | 507 `EXPERIMENT_STORAGE_INSUFFICIENT` with `freeBytes`, `neededBytes`, `reserveBytes` |
| a retry of a run that has not ended | 409 `EXPERIMENT_RUN_NOT_FINISHED` |
| a new run when the kept inputs are missing or changed | 409 `EXPERIMENT_INPUTS_DAMAGED` (stored results stay readable) |
| a new run or a retry when the experiment, its definition and the capture it names do not belong together any more (the capture of another scenario, of this scenario at another revision, a second capture; a definition that is not the one that was recorded) — or a retry of a run that is not a run of the experiment as it is recorded now | 409 `EXPERIMENT_RECORD_DAMAGED` with `problems[]` — before a run record or an evaluation exists; stored runs stay readable |
| a new run or a retry of an experiment recorded under an evaluation contract (or store format) this build does not evaluate; a retry of a RUN recorded under one | 409 `EXPERIMENT_CONTRACT_UNSUPPORTED` with `evaluationContract`, `storeFormat` — read-only: `GET` still answers. Another engine commit under the same contract is NOT refused |
| more than 8 runs waiting or running | 429 `EXPERIMENT_QUEUE_FULL` with `pending`, `limit` |
| an experiment or run that does not exist — including a run of ANOTHER experiment and an identifier that is not one | 404 `EXPERIMENT_NOT_FOUND` / `EXPERIMENT_RUN_NOT_FOUND` |
| a record that does not parse, validate or name its own identifier; a record of an unknown store format; a run record whose copy of the definition changed; a run record that does not say what the records it names say — the request it was registered by (its experiment and the run it retries, as the digest it carries), its inputs (another scenario, content or capture than its experiment and the capture that names; when the experiment's own record does not hold, than the capture the run was registered on), its parent (itself, a run that experiment does not have, a run on other kept inputs or of another definition, one of its own retries) — refused for `GET` of the run, both exports and a retry of it; a final record of other cases than its run has, or one that does not say what the published cases of its run say (how a case ended, a difference from the baseline, the counts, the work, how the run ended — each derived again from the case results and held against the record) | 409 `EXPERIMENT_RECORD_DAMAGED` (never repaired from a scenario) |
| create / run / cancel on a server process that does not own the store, or that is stopping | 503 `EXPERIMENT_STORE_UNAVAILABLE` (reads still answer; the process asks for the store again at its next such request and takes over when the owner is gone) |
| the store cannot be taken or written at all (a lock file that cannot be opened, no advisory locks, no space for a record) | 500 `EXPERIMENT_STORAGE_FAILED` — for this request; the next one tries again, and no other route of the application is affected |

A scenario without assumptions or without a schedule is captured as it is:
the cases then answer `planningNpv: null` or `status: "NOT_AVAILABLE"` exactly
as the single what-if does, and the run ends by its results.

**`ExperimentView`** (camelCase):

| field | meaning |
| --- | --- |
| `experimentId`, `scenarioId`, `createdAt` | 16 hex digits; UTC, ISO 8601, milliseconds |
| `definition` | `definitionVersion` (`experiment-definition-v1`), `kind`, `name`, `axes` (as given, `null` for a list), `cases[]` (`caseId`, `ordinal`, `label`, all nine `factors`, `baseline`), `baselineCaseId` |
| `units` | `time: "d"`, `currency` (the assumptions' ISO code, `null` without assumptions), `irr: "FRACTION_PER_YEAR"`, `factor: "MULTIPLIER"` |
| `limits` | `maxCases`, `caseCount`, `inputBytes` (what was kept for this capture), `estimatedRunBytes` (the bound a run is checked against) |
| `contracts` | `storeFormat` (`experiment-store-v1`), `evaluationContract` (`evaluation-v1`), `engineSha` (`null`: not known) |
| `snapshot` | the record of the capture: `snapshotId`, `capturedAt`, `contentId` (WHAT was evaluated — equal for two captures of an unchanged scenario), `inputsDigest`, `totalBytes`, `provenance` (the scenario / arrays / world-record revisions, every observed derived file `{name, present, revision}`, the assumption FILE and CONTENT revisions, `activeRampSource`), `sources` (the five revisions a response shows), `scenario` (`name`, `seed`, `schemaVersion`, `miningMethod`, `fillCycleMode`), `currencyCode`, `files[]` (`name`, `kind` SCENARIO / WORLD_RECORD / DERIVED / ECONOMICS, `present`, `revision`, `size`, `sha256`) |
| `integrity` | `state` OK / DAMAGED, `problems[]`: whether the definition is the one that was recorded and the capture the experiment names is the capture it was defined on. DAMAGED: the record is shown AS IT IS STORED, nothing is derived from it and no run is registered. `GET /experiments` carries the same `integrity` (OK / DAMAGED) per item |
| `source` | computed when asked, never stored: `relation` SAME / CHANGED / DELETED / UNKNOWN, `differences[]` (`file`, `recorded`, `current`), `reason`, `observedAt`. UNKNOWN means the scenario could not be observed — or was not compared, because the capture is not established as this experiment's — not that it changed |
| `inputs` | `state` OK / DAMAGED / UNKNOWN (not checked: the capture is not established as this experiment's), `checked: "PRESENCE_AND_SIZE"`, `problems[]` (the SHA-256 is checked when a run restores) |
| `newRuns` | what `POST …/runs` would answer NOW, as far as the records decide it: `allowed`, `code` (`EXPERIMENT_RECORD_DAMAGED` / `EXPERIMENT_CONTRACT_UNSUPPORTED` / `EXPERIMENT_INPUTS_DAMAGED`, `null` when allowed), `reasons[]`, and `budget` — what a run registered now may compute |
| `runs[]` | `runId`, `status`, `reasonCode`, `createdAt`, `startedAt`, `finishedAt`, `parentRunId`, `counts` |

**`RunView`**:

| field | meaning |
| --- | --- |
| `status` | QUEUED → RUNNING → SUCCEEDED (every case AVAILABLE) / PARTIAL (some) / FAILED / CANCELLED |
| `reasonCode`, `reason` | `CANCELLED_BY_REQUEST`, `NO_VALID_RESULT`, `INPUTS_DAMAGED`, `PROCESS_INTERRUPTED` (the server process ended before the run did), `SERVER_STOPPED`, `STORAGE_FAILED` (a record of the run — a case result, a progress record or the FINAL record — could not be published), `INTERNAL_ERROR` (the run stopped on an error of the runner itself); `null` for SUCCEEDED / PARTIAL |
| `counts` | `total = available + notAvailable + evaluationFailed + executionErrors + notRun`. While a run has not ended, `notRun` counts the cases still ahead |
| `evaluations` | how often the evaluation was called by this run (`null`: the process that ran it ended before it could say) |
| `scenarioId`, `snapshotId`, `contentId` | what THIS RUN was registered on — from the record of the run, whatever the record of the experiment says today |
| `budget`, `workUnits` | `budget: {unit: "CASHFLOW_BUCKETS", perCase, perRun}` as it was when the run was registered; `workUnits`: the cashflow buckets the published cases built together |
| `cancelRequested`, `cancelRequestedAt`, `parentRunId`, `createdAt`, `startedAt`, `finishedAt`, `baselineCaseId`, `contracts` | as named |
| `cases[]` | in the order of the definition THE RUN was registered with (its own copy): `caseId`, `ordinal`, `label`, `factors`, `baseline`, `execution`, `outcome`, `error`, `difference`, `workUnits`, `startedAt`, `finishedAt`, `problem` |
| `cases[].execution` | COMPLETED (there is an `outcome`), ERROR (the RUN could not evaluate it: `error.code`, `error.stage` — no outcome is made up), NOT_RUN (the run ended first), PENDING (the run has not come to it), DAMAGED (the stored result is not what was published, or is not the result of its case — other factors, another position, an outcome computed with other factors: `problem` says why and no number is shown) |
| `cases[].error` | `code`, `stage` (`EVALUATION` / `BUDGET`). For a case that needs more than the run may compute: `code: "EVALUATION_BUDGET_EXCEEDED"`, `stage: "BUDGET"`, `needed`, `limit` (cashflow buckets) and `scope` (`CASE`: more than `perCase`; `RUN`: more than is left of `perRun`); `null` otherwise |
| `cases[].outcome` | the `WhatIfOutcome` of `POST …/analysis/what-if` for these factors on the kept inputs, whole. Its `status` (AVAILABLE / NOT_AVAILABLE / FAILED) is the EVALUATION's and its `npvDelta` … are the single evaluation's own (`null` here) |
| `cases[].difference` | this case minus the baseline OF THE SAME RUN (`basis: "CASE_MINUS_BASELINE"`): `planningNpv`, `undiscountedNetCashflow`, `mineDurationDays`, `firstProductionDay`, `endDay`, `planningIrrAnnualRate` — `null` where a side has no number, with `reason` when no difference can be taken at all |
| `warnings[]` | what a reader has to know first: the kept inputs are damaged (the results are what was stored and cannot be computed again); the records of the experiment do not belong together any more, or its record cannot be read (the results are the run's own and cannot be computed again here); the run is not a run of the experiment as it is recorded now; the experiment or the run was recorded under a contract this build does not evaluate; a retry whose parent was computed by another engine commit; a retry whose parent's record cannot be read, or is not the record that run was registered with (the retry is shown from its own records); the final record of the run is not on disk yet (it is offered again before the next change); the run is not, or no longer, held by this server process |

The run of the first example on the reference Longhole mine (abridged):

```json
{
  "status": "SUCCEEDED",
  "counts": {"total": 2, "available": 2, "notAvailable": 0, "evaluationFailed": 0, "executionErrors": 0, "notRun": 0},
  "evaluations": 2,
  "baselineCaseId": "case_0c6608cf40a01c99",
  "contracts": {"storeFormat": "experiment-store-v1", "evaluationContract": "evaluation-v1", "engineSha": "<commit>"},
  "cases": [
    {"caseId": "case_0c6608cf40a01c99", "ordinal": 1, "label": "BASE", "baseline": true, "execution": "COMPLETED",
     "outcome": {"status": "AVAILABLE", "scheduleRebuilt": false, "planningNpv": 170961788.1424735,
                 "planningIrr": {"status": "NOT_DEFINED", "annualRate": null, "reason": "MULTIPLE_SIGN_CHANGES"},
                 "endDay": 1095.037728049466, "npvDelta": null},
     "difference": {"baselineCaseId": "case_0c6608cf40a01c99", "basis": "CASE_MINUS_BASELINE", "planningNpv": 0.0, "endDay": 0.0}},
    {"caseId": "case_9a6e53fb46de150e", "ordinal": 2, "label": "D120", "baseline": false, "execution": "COMPLETED",
     "outcome": {"status": "AVAILABLE", "scheduleRebuilt": true, "planningNpv": 179155585.0914563,
                 "endDay": 925.1732177659813, "npvDelta": null},
     "difference": {"baselineCaseId": "case_0c6608cf40a01c99", "basis": "CASE_MINUS_BASELINE",
                    "planningNpv": 8193796.948982805, "endDay": -169.86451028348472, "planningIrrAnnualRate": null}}
  ],
  "warnings": []
}
```

**What a run does, and what survives.** A run is registered on disk before
it is accepted. Cases are evaluated one after another on one worker of the
server process; each result is published before it is counted and the final
record is published last. A cancellation ends a waiting run at once (zero
evaluations) and a running one before its next case; published results stay.
A case that is being evaluated is finished first — a cancellation is not
honoured inside one evaluation.

**The budget of a run.** A schedule-rate factor far below 1 stretches the
life of the mine and, with it, the cashflow ledger one evaluation builds (the
reference Longhole mine: 37 buckets at factor 1, 184 at `miningRate` 0.01,
14,934 at 0.0001 — about two seconds). The factor range (0, 10] is the
what-if's contract and is unchanged: such a case is accepted in a definition,
and `POST …/analysis/what-if` answers it as it always did. An experiment RUN
computes within the budget it was registered with — `perCase` cashflow
buckets for one case (20,000), `perRun` for its cases together (500,000). The
size of a ledger is known before it is built, so a case that needs more is
not evaluated: `execution: "ERROR"`, `error.code:
"EVALUATION_BUDGET_EXCEEDED"` with `needed`, `limit` and `scope`, no outcome
— and the run goes on with the next case and ends by its results (PARTIAL
when other cases are AVAILABLE). Nothing is timed: the same case is refused
or evaluated on every machine.

**Records that belong together.** An experiment names the capture it was
defined on, a run the definition it was registered with, a result its case.
Each of these is held against what it names when it is read: the experiment
carries the digest of the capture record and of its definition, a stored
definition is verified again (every `caseId` recomputed from its nine
factors), and a run keeps its own copy of the definition. When they do not
belong together, `GET` says so (`integrity`), a run is refused before it is
registered, and the runs that are stored stay readable from their own
records — the factors beside a number are always the factors it was computed
with.
A final record that cannot be published makes the run FAILED /
`STORAGE_FAILED` with its published cases; the record is offered to the
store again before the next change.
When the server process ends while a run has no final record, the next
process that takes the store ends that run as FAILED / `PROCESS_INTERRUPTED`
with its published cases — nothing is resumed and nothing runs by itself; a
retry is an explicit request. Changing, regenerating or deleting the scenario
changes no stored result and no later run: a run evaluates the kept inputs,
and a new capture is a new experiment.

```bash
python scripts/phase24_restart_demo.py --store "$E2_RUN/store" --row L --log demo.log
```

runs all of the above against real server processes (`uvicorn
minegen.main:app`), one of them killed with `SIGKILL` in the middle of a run.

Settings (`MINEGEN_…`): `EXPERIMENTS_MAX_CASES` (100; at most 9999),
`EXPERIMENTS_MAX_PENDING_RUNS` (8), `EXPERIMENTS_MIN_FREE_BYTES` (64 MiB),
`EXPERIMENTS_CASE_BUDGET` (20,000 cashflow buckets a case),
`EXPERIMENTS_RUN_BUDGET` (500,000 a run), `ENGINE_SHA` (unset: the commit of
a checkout that tracks the package and in which it is unmodified, else
`null`). The store is `<MINEGEN_DATA_DIR>/experiments`.

### Design experiments and run export (Phase 24 PR 2, rule 238)

A second kind of experiment on the same routes and the same store. A
`LAYOUT_CANDIDATE` experiment designs two candidates of ONE layout catalogue
again, each in a private root, and compares the two mines that result. The
`WHAT_IF` kind is unchanged: its request, its status codes, its stored
records and every answer above are what they were (a WHAT_IF run view still
carries no `kind`).

| request | answer |
| --- | --- |
| `GET /api/v1/scenarios/{id}/experiments/design-candidates` | what a design experiment could be defined on, NOW: `scenarioRevision` and `layoutRevision` (the two revisions a request names), `supported` and `reasons[]`, the catalogue's `candidates[]` — `candidateId`, `status`, `rank`, `family`, `targetGradient`, `eligible`, `reasons[]`, `selectedInSource` — and `inputBytes`, `workBytesPerCandidate`, `budget`. Reads the mine, writes nothing |
| `POST /api/v1/scenarios/{id}/experiments` with `"kind": "LAYOUT_CANDIDATE"` | `expectedScenarioRevision`, `expectedLayoutRevision`, `candidateIds` (exactly two, different), `baselineCandidateId` (one of the two), optional `name` → 201 `ExperimentView` whose `definition.kind` is `LAYOUT_CANDIDATE`. The five design inputs are captured once; no candidate is designed yet |
| `POST /api/v1/experiments/{experimentId}/runs` | as for a what-if; a design run answers a `DesignRunView` (`kind`, `design`, `current`) |
| `GET /api/v1/experiments/{experimentId}/runs/{runId}/export?format=csv\|json` | every case of ONE run that has ended, in its defined order, as a file (`Content-Disposition: attachment`), from the stored records alone. Both kinds |

A design definition holds `procedure` (`design-regeneration-v1`),
`designInputsId`, `catalogue` (`layoutRevision`, `sha256`, `size`,
`candidateCount`, `feasibleCount`, `winnerId`) and two cases — `caseId`,
`ordinal`, `candidateId`, `rank`, `family`, `targetGradient`, `baseline`. A
`caseId` is made of the kind, the design inputs id, the catalogue's SHA-256
and the candidate id: the same two candidates in another order, or with the
other baseline, are the same two case ids.

The capture of a design experiment (`snapshot.kind = LAYOUT_CANDIDATE`,
`inputsFormat = design-inputs-v1`) records five files with `present`,
`revision`, `mtimeNs`, `size` and `sha256`: `scenario.json`, `arrays.npz`,
`derived/world.json`, `derived/layout_v2.json`, `economics.json`.

A case of a design run (`CandidateCaseView`) is the candidate (`candidateId`,
`rank`, `family`, `targetGradient`), the same `execution` / `outcome` /
`difference` / `error` a what-if case has, and

| field | meaning |
| --- | --- |
| `stages[]` | `stage` (RESTORE, ACTIVATE, LEVELS, NETWORK, CAPABILITY, PRODUCTION, TIMELINE, CAPTURE, EVALUATE), `status` COMPLETED / FAILED, `seconds` — in the order they ran |
| `provenance` | `designInputsId`, `catalogueSha256`, `procedure`, `evaluationContentId`, `timelineBuiltInDesign`, `artifacts[]` (`name`, `size`, `sha256`), `workBytes`, `workRootRemoved`. `evaluationContentId` is NOT the same for two designs of one candidate (the regenerated artifacts carry revisions of the files they were made from); the outcome is |
| `error` | when a stage failed: its `code` and `stage`. The other candidate is designed as if alone |

While a design run is going, `current` says which case is being designed and
at which stage (`ordinal`, `caseId`, `candidateId`, `stage`); it is `null`
before and after. Nothing here is an estimate of time.

| refusal | answer |
| --- | --- |
| not two candidates, twice the same one, a baseline that is not one of the two | 422 `EXPERIMENT_DEFINITION_INVALID`, before any mine is read |
| a candidate that is not in the catalogue, not FEASIBLE, not ranked or not certified | 422 `EXPERIMENT_DEFINITION_INVALID` naming the candidate — the winner is never used instead |
| the mine declares a shaft; the catalogue is no success | 422 `EXPERIMENT_DESIGN_UNSUPPORTED` with `reasons[]` (the candidates view says the same, and also when fewer than two candidates are eligible) |
| another `scenario.json` or `layout_v2.json` revision than the request names; a file that moved during the capture | 409 `READ_SNAPSHOT_CHANGED`; nothing is kept |
| not enough room for the private root of one candidate | 507 `EXPERIMENT_STORAGE_INSUFFICIENT` |
| the work directory of design runs cannot be used (a file is in its place, it cannot be written) | 500 `EXPERIMENT_STORAGE_FAILED`; nothing is registered |
| a capture record whose scenario id is not one directory name (a stored record rewritten into a path) | `integrity: DAMAGED`; a new run and a retry are 409 `EXPERIMENT_RECORD_DAMAGED`, nothing is designed and nothing is written |
| design experiments switched off (`MINEGEN_EXPERIMENTS_DESIGN_ENABLED=0`) | 403 `EXPERIMENT_DESIGN_DISABLED` for a new definition, a new run and a retry. `newRuns.code` and the first entry of the candidates view's `reasons[]` say so before a request is made. What is stored is read and exported as it was; WHAT_IF is untouched |
| an export of a run that has not ended | 409 `EXPERIMENT_RUN_NOT_FINISHED` |
| an export of a run whose record is not the record it was registered as (another scenario, content, capture or parent than the records it names bear out — see the refusals of a run above) | 409 `EXPERIMENT_RECORD_DAMAGED` with `problems[]`, for `csv` and `json` alike: a file never states a scenario, a content or a parent the records do not bear out |
| `format` other than `csv` or `json` | 422 |

**Export.** `exportFormat` is `experiment-run-export-v1`. The JSON document
holds the definition as it was recorded, the run (ids, parent, status, reason,
budget, work units, contracts and engine), the kept inputs' identities, the
units and every case with its stored outcome and difference. The CSV is UTF-8,
one case per row, with fixed columns in this order: `exportFormat`,
`experimentId`, `runId`, `parentRunId`, `scenarioId`, `snapshotId`,
`contentId`, `kind`, `runStatus`, `runReasonCode`, `caseId`, `ordinal`,
`baseline`, `baselineCaseId`, `label`, `candidateId`, `candidateRank`,
`candidateFamily`, `candidateTargetGradient`, the nine `factor.<key>`,
`execution`, `status`, `reason`, `errorCode`, `errorStage`, `problem`,
`planningNpv`, `undiscountedNetCashflow`, `currencyCode`, `planningIrrStatus`,
`annualRate`, `irrReason`, `mineDurationDays`, `firstProductionDay`, `endDay`,
`scheduleRebuilt`, the `difference.*` columns, `workUnits`, `budgetUnit`,
`timeUnit`, `irrUnit`, `factorUnit`, `storeFormat`, `evaluationContract`,
`engineSha`, `designProcedure`, `evaluationContentId`. Numbers are written
with their full precision (`annualRate` is a fraction per year, not a
percentage), a missing number is an empty cell — never 0 — with its reason in
the row (a row that has numbers and no difference says why in
`difference.reason`), and a text cell that begins with `=`, `+`, `-`, `@`, a tab or a
carriage return is prefixed with `'` so that a spreadsheet does not run it. No
path, no request key and no array of the mine is written. The current
filter or sort of a screen does not exist here: a file is the whole run.

Settings (`MINEGEN_…`): `EXPERIMENTS_DESIGN_ENABLED` (on). The private roots
are `<MINEGEN_DATA_DIR>/experiments-work/<runId>/…`, removed after each
candidate and swept when the store is taken over.

### Objectives of an ended run (Phase 24E, rule 239)

One more reading of what a run stored: two objectives over the cases of ONE
run that has ended — which cases can be compared, which are outside a
condition the reader set, and which are not dominated. The routes above and
their records are what they were; nothing is evaluated, no mine is read
and nothing is written because the question is asked.

| request | answer |
| --- | --- |
| `GET /api/v1/experiments/{experimentId}/runs/{runId}/objectives?x=…&y=…[&minPlanningNpv=…][&maxFirstProductionDay=…]` | 200 `ObjectivesView` (`format: experiment-objectives-v1`), both kinds of run |

`x` and `y` are two DIFFERENT keys of the dictionary below. The two
conditions are optional: a parameter that is left out is no condition, `0` is
a condition, and a bound is included (`minPlanningNpv`: a planning NPV of at
least this amount, in the currency of the capture — a negative amount is a
bound; `maxFirstProductionDay`: first production on day at most this, in
days, never negative). They are applied whichever objectives are chosen; set
together, both must hold. A bound is one finite number written as a JSON
number: no blank, no `+`, no thousands separator, no `inf` / `nan`. It is
applied as the double nearest to what was written, and the answer states the
value that was applied (`constraints`); a bound that is not 0 as written and
is 0 as a double (`1e-400`, `-2e-324`) is refused — it would be applied as
another bound than was written, and a negative number of days would pass as
day 0. The workspace judges what is typed by the same rule BEFORE it gives a
number its one spelling (`400.0` and `4e2` are asked as `400`, `-0` as `0`):
such a text is a problem beside the field, nothing is asked for it, and it is
never the applied bound `0`.

**An amount has a unit, or it is not answered.** The unit of `planningNpv`,
`undiscountedNetCashflow` and the `minPlanningNpv` bound is the currency of
the capture the run was registered on (`source.currencyCode`). A capture of
a mine WITHOUT economic assumptions names none (`null`) and its runs store no
amount (`outcome.planningNpv: null`, `planningIrr.status: NOT_CONFIGURED`,
`outcome.reason: "Planning economics is not configured."`). Of such a run a
question that names no amount — two schedule objectives, a bound in days, a
rate of return (answered row by row, `NOT_CONFIGURED` as it was stored) — is
answered with `source.currencyCode: null`; a question that names one is
refused with `ECONOMICS_NOT_CONFIGURED` (below), never answered as cases that
lack a value under a bound without a unit.

**The dictionary** (`metrics[]`, the same in every answer):

| key | read from | better | unit |
| --- | --- | --- | --- |
| `firstProductionDay` | `outcome.firstProductionDay` | `MIN` | `d` |
| `planningNpv` | `outcome.planningNpv` | `MAX` | the currency of the capture |
| `undiscountedNetCashflow` | `outcome.undiscountedNetCashflow` | `MAX` | the currency of the capture |
| `planningIrr` | `outcome.planningIrr.annualRate`, only while `planningIrr.status` is `DEFINED` | `MAX` | `FRACTION_PER_YEAR` (0.12 is 12 % per year) |
| `mineDurationDays` | `outcome.mineDurationDays` | `MIN` | `d` |

`minedTonnes`, `grade`, `recovery`, `dilution`, `unitProductionCost`,
`ventilation`, `energy`, `carbon`, `safety`, `groundStability` and
`equipmentUtilisation` are listed with `supported: false` and
`reasonCode: NO_COMPARABLE_RESULT_IN_RUN`: a run stores no comparable value of
them and none is estimated from another number. As `x` or `y` they are 422.

**A row** (`rows[]`, every case of the run in its defined order) is decided in
this order, and the first that applies is what it is:

| `eligibility` | when | `reasons[]` |
| --- | --- | --- |
| `UNAVAILABLE` | the case did not complete (`EXECUTION_NOT_COMPLETED`, with the stored `status`, error `reason` and `stage`); its outcome is not `AVAILABLE` (`OUTCOME_NOT_AVAILABLE`); or a number this question needs — an objective, or the quantity of a condition that is set — is not stored as a real finite number (`METRIC_UNAVAILABLE` per metric; an IRR that is `NOT_DEFINED` carries its stored reason, `NO_SIGN_CHANGE` / `MULTIPLE_SIGN_CHANGES`) | every cause, as stored |
| `OUTSIDE` | it can be compared and fails a condition (`BELOW_MIN_PLANNING_NPV`, `ABOVE_MAX_FIRST_PRODUCTION_DAY`) | every condition it fails, with `limit` and `actual` |
| `ELIGIBLE` | otherwise | none |

`coverage` counts them apart — `total = unavailable + outside + eligible` —
and says `partialRun` (the run did not end `SUCCEEDED`) and `complete`.
With fewer than two eligible rows `state` is `INSUFFICIENT`: `dominance` is
`null` on every row, `frontCaseIds` is empty and the two counts are `null` —
one row alone is not called the better one. With two or more `state` is
`READY`: among the ELIGIBLE rows A dominates B when A is at least as good in
both objectives and strictly better in one, on the stored numbers AS THEY ARE
(no rounding, no tolerance, no normalisation, no weight). Two rows with the
same two values do not dominate each other. A `DOMINATED` row names every row
that dominates it in `dominatedByCaseIds`, in the order of the run;
`frontCaseIds` are the `NON_DOMINATED` rows in the order of the run.

A row also carries `caseId`, `ordinal`, `label`, `baseline`, `candidate`
(a design case: `candidateId`, `rank`, `family`, `targetGradient`) or
`factors` (a what-if case: the nine multipliers), `execution`,
`outcomeStatus`, `values` (the stored number of each of the five objectives,
or `null`), `endDay` and `negativePlanningNpv`. Beside the rows: `source`
(experiment, run, parent run, scenario, capture, content, kind, baseline case,
run status and reason, contracts, `currencyCode`, a design run's `design`),
`x` / `y` (`key`, `outcomeField`, `direction`, `unitKind`, `unit`, and
`constant` — every eligible row has the same value of it), `constraints` (what
was applied, with bound and unit), `planningNpv` (`eligible`, `known`,
`negative`, `allNegative` — whichever objectives are chosen),
`varyingFactors` (a what-if run: the inputs that are not the same in every
case) and `warnings[]` (what the run view says first, unchanged).

There is no rank, score, weight, recommendation or "best" case in the answer,
and no parameter asks for one. A non-dominated row says that in THIS run, for
THESE two objectives and THESE conditions, no other compared row is as good in
one and better in the other — nothing about safety, and nothing about a
design that is not in the run.

| refusal | answer |
| --- | --- |
| `x` or `y` missing, not a supported key, or the same key twice; a parameter this question does not have (a list of cases, a weight, a target, a sort); a parameter given twice; a bound that is empty, not written as one JSON number, not finite, too small to be told from 0 as a number, or a negative number of days | 422 (`detail[]` names the parameter) — before any record is read |
| an experiment or a run that is not there; a run of another experiment | 404 `EXPERIMENT_NOT_FOUND` / `EXPERIMENT_RUN_NOT_FOUND` |
| a run that has not ended (`QUEUED`, `RUNNING`, a stop that was accepted and has not yet ended it) | 409 `EXPERIMENT_RUN_NOT_FINISHED` — what it would say could still change |
| a run record that is not the record it was registered as (the refusals of a run above) | 409 `EXPERIMENT_RECORD_DAMAGED` with `problems[]`, as for every reading of it |
| a run whose record names (`contracts.storeFormat`, `contracts.evaluationContract`) a store format or an evaluation contract this build does not read | 409 `EXPERIMENT_OBJECTIVES_UNAVAILABLE`, `reasonCode: CONTRACT_UNSUPPORTED`. (A record whose OWN `formatVersion` is another is not read at all: 409 `EXPERIMENT_RECORD_DAMAGED`, as for every reading of it) |
| the record of the capture the run names cannot be read as that capture (it is gone, or it is not the capture the run was registered on) — the currency of its amounts is not established. The same when the capture reads, names no currency, and results of the run hold amounts all the same (not a state the product makes) | 409 `EXPERIMENT_OBJECTIVES_UNAVAILABLE`, `reasonCode: CURRENCY_NOT_ESTABLISHED`, for EVERY question — also one about days alone: each answer states the planning NPV and the cashflow of every case and says which are negative |
| the capture reads and holds no economic assumptions (no currency, no amount stored), and THIS question names an amount: `x` or `y` is `planningNpv` or `undiscountedNetCashflow`, or `minPlanningNpv` is set (`0` included) | 409 `EXPERIMENT_OBJECTIVES_UNAVAILABLE`, `reasonCode: ECONOMICS_NOT_CONFIGURED`, with `snapshotId` and `amounts[]` — the names in the question that are amounts, objectives first (`["planningNpv", "minPlanningNpv"]`). The same run answers a question that names none |
| a case whose stored result does not read as published — its bytes are not the bytes the final record names, or a value is not written as what it is (a text or a boolean where a number is stored: `"697172.98"`, `true`) | 200; the row is `execution: DAMAGED`, `UNAVAILABLE`, without a number — the other rows are compared. Nothing is converted: the run view and both exports say the same of that case |
| a link in the place of a record or of a directory of the store | 500 `EXPERIMENT_STORAGE_FAILED`, as for every reading of that run: the store follows no link |

`EXPERIMENT_OBJECTIVES_UNAVAILABLE` refuses the comparison ONLY: the run, its
history and its export answer as before. Recovery is the same everywhere:
nothing is repaired or guessed here — open the run, read its export, or run
the experiment again as a new run. After `ECONOMICS_NOT_CONFIGURED` the same
run is asked without an amount (schedule objectives, no `minPlanningNpv`); to
compare amounts, configure the planning economics of the mine and define a
NEW experiment on it — a capture is never given assumptions afterwards, and
no currency or amount is assumed for one that has none.

**The saved analysis.** "Save the analysis as JSON" in the workspace writes the bytes
of the answer that is on the screen — this response, unchanged; no second
document is built in the browser. A change of the stored state between two
requests is a new answer, never a mix of two.

### Acceptance A · B · C (rule 240)

What the manual acceptance of Phase 24 added to the API. Every route below is
a READ of the stored mine (the demo guard lets the one POST through): nothing
is generated into the store, rescheduled or persisted because it is asked.
Measurements and the before/after of each are in
`docs/findings/acceptance-abc.md`.

| request | answer |
| --- | --- |
| `GET /api/v1/mining/production-support` | 200 — one verdict per orebody type × mining method, and the orebody type of every preset |
| `POST /api/v1/scenarios/{id}/design/production` | as before, and **422 `PRODUCTION_UNSUPPORTED_FOR_OREBODY`** when the method generates no production for the mine's orebody type |
| `GET /api/v1/scenarios/{id}/analysis/schedule-facts` | 200 `ScheduleFactsPayload` |
| `POST /api/v1/scenarios/{id}/analysis/fill-cycle-comparison` | 200 `FillCycleComparisonPayload`, or 422 `FILL_CYCLE_COMPARISON_INVALID` |
| `GET /api/v1/scenarios/{id}/analysis/playback` | 200 `PlaybackPayload` |
| `GET /api/v1/jobs/{jobId}` | as before, with `progressAt`, `serverTime` and the step fields of a mesh job |

The three analysis routes read ONE bound snapshot of the mine, like
`GET …/analysis`: `availability` and `reason` say when the mine has no
schedule to read (200), and a source file that moves while it is read is
409 `READ_SNAPSHOT_CHANGED`.

**Production support.** A row is `{orebodyType, method, methodName, supported,
code, supportedOrebodyTypes, blockedStages, message}`; `code` is `SUPPORTED`,
`PRODUCTION_UNSUPPORTED_FOR_OREBODY` or `UNSUPPORTED_METHOD` (a reserved
method). The scene's mining-method block carries the row of the stored mine
and of every method. The 422 of the production route carries the same row
under `detail.support`, with `detail.stage = "PRODUCTION"`; it is answered
before any prerequisite is looked at and writes nothing. Compatibility: a
WARPED_VEIN mine used to answer 422 `UNSUPPORTED_OREBODY_FOR_LEGACY_LAYOUT`
here, and an ELLIPSOID mine used to answer 200 and store a FAILED production;
both answer this 422 now and store nothing. The legacy layout routes keep
their own refusal (rule 123).

**Mesh job progress.** `progress.step` is `SWEEP`, `JUNCTIONS`, `RENDER`,
`GLB` or `PUBLISH`; `step_index` / `step_count` place it among the steps;
`step_done` / `step_total` count the step's OWN units (`step_total` 0: the
step has no count) and `level_id` names the unit in work, which is not counted
done. There is no whole-job fraction. `progressAt` is when the work last
reported and `serverTime` the server's clock when the record was read — ages
are differences of the server's own two clocks.

**Schedule facts.** `facts.milestones`: `startDay`, `firstProductionDay` (the
first STOPING start), `lastDevelopmentDay`, `lastStopingDay`,
`lastMuckingDay`, `lastBackfillDay`, `lastCureDay`, `endDay`, `durationDays`
— a task type the schedule does not have is `null`, never 0.
`facts.criticalPath`: the chain walked back from the task that ends last
through the dependency that ends last (`targetTaskId`, `taskCount`,
`daysByTaskType`, `taskDays`, `gapDays`, `tiedChoices`, and `reconciles` —
whether the parts add up to the duration). `facts.fillCycles` (Cut & Fill
only, else `null`): `mode`, block / panel / lift / cut / fill-cycle counts,
the preparation and cure durations the tasks carry, and `concurrency` — the
declared panel limit beside the peak of panels occupied and of panels being
stoped, over half-open intervals. `facts.taskCounts` counts every task by
type.

**Fill-cycle comparison.** The body is the OTHER fill cycle:
`{"mode": "PER_CUT_V1"}` or `{"mode": "PANEL_LIFT_V2",
"preparationDaysPerCycle": …, "maxCycleStrikeM": …}` — both numbers are
required for `PANEL_LIFT_V2` and nothing is defaulted. Each is a finite
positive JSON NUMBER, whole or fractional (`5` and `5.0` are the same
request); nothing is converted into one — `true`, `false`, `"5"`, `null`, a
missing field, `0` and a negative number are 422 `VALIDATION_ERROR`, answered
where the request is read, before anything is generated. `PER_CUT_V1` has no
number and is refused with one. 422 `FILL_CYCLE_COMPARISON_INVALID`: the mine
is not Cut & Fill, or the body is the fill cycle the mine is stored with.

The SAME question asked again while it is being answered — the same mine, the
same observed files (the planning economics included) and the same
alternative — is not computed again: the request waits and is handed that
answer, or that failure (two tabs, or a request sent again after its first
was given up, used to start the engines twice). Nothing is kept once it is
answered: the next request computes on what it reads then, and a failure is
retried by asking again. Another alternative, or the same one after a file of
the mine changed, is computed for itself.

It is computed for itself IN ITS TURN. The comparison is a limited path:
**one comparison of a mine at a time, two in the process** (the size of the
design job pool — it runs the same production and timeline engines, in
memory). A request for a different alternative waits for its turn, in the
order of arrival; the request simply takes longer, and what was read when it
arrived is checked again when it is computed (409 `READ_SNAPSHOT_CHANGED` if
a file moved while it waited). Three alternatives of one mine asked together
used to be three computations in the engines at the same moment.

* **429 `FILL_CYCLE_COMPARISON_BUSY`** — eight comparisons are already
  waiting for their turn. Nothing was queued for this request; `running` and
  `waiting` say how many there are. Ask again when one has ended.
* **A request whose client goes away is taken off.** The server notices a
  closed connection within a quarter of a second. A comparison that has not
  started gives its turn up and never reaches the engines; one that is being
  computed stops before its next stage (the world is loaded, then two
  production plans and two timelines are generated — it is asked between
  them). If another request still waits for the same comparison it goes on
  and that request is answered. A proxy that keeps the connection to the
  server open hides the client's going; the comparison then runs to its end
  and frees its place as every other. The request that went away is answered
  499 `FILL_CYCLE_COMPARISON_GIVEN_UP`, which nobody reads.

The answer:

* `baselineReproduced` — the stored fill cycle, generated through the same
  path, reproduces the stored production and timeline. When it does not,
  nothing is compared (`availability` says so).
* `baseline` and `alternative` — `{origin: STORED | IN_MEMORY, fillCycle,
  status, failureReason, facts, productionTonnes, backfillM3,
  cementedBackfillM3, economics}`. An alternative that cannot be generated (a
  declared strike limit the panels exceed) is `status: FAILED` with the
  generator's reason; the stored side is reported regardless.
* `sameMine` — `{equivalent, cutIds, cutGeometry, cutTonnes, backfillVolumes,
  backfillCemented, panelsAndLifts, developmentTasks, differences}`, decided
  BEFORE a number of the other side is priced. When the two sides are not the
  same mine, `alternative` and `differences` are `null`.
* `differences` — alternative − stored: `endDay`, `firstProductionDay`,
  `lastDevelopmentDay`, `fillCycleCount`, `criticalPathDays` by task type,
  `preparationDays`, `cureDays`, and with economics `planningNpv`,
  `undiscountedNetCashflow`, `fixedOperatingCost`, and the two parts the NPV
  difference is the sum of: `planningNpvFromFixedCost` (the discounted fixed
  operating cost of a schedule of another length) and `planningNpvFromTiming`
  (the same revenue and other costs on other days).
* `persisted` is always `false`.

To make the alternative the mine's fill cycle, write it into the scenario
(the method card's "Apply method") and regenerate; the comparison never does.

**Playback.** Each quantity of `series` — `developmentLengthM`,
`developmentExcavationM3`, `developmentTonnes`, `productionTonnes`,
`backfillM3`, `cementedBackfillM3`, `cost`, `revenue`, `netCashflow` — is
`{days, cumulative, ratePerDay}` or `null`: `cumulative[i]` is the value AT
`days[i]`, the events of that day included, and `ratePerDay[i]` the change
per day until `days[i + 1]`. The value at a day is
`cumulative[i] + ratePerDay[i] × (day − days[i])` for the last `days[i] ≤ day`
(clamped to the first and the last day). `totals` is every series at `endDay`.
`null` is an absent value with its reason beside it
(`developmentTonnes.status`, `economics.availability` / `reason`) and is never
0. `identity` is one value over every source revision — the schedule and the
planning economics — and `timelineSourceRevision` is the `sourceRevision` the
timeline document carries, which a reader holds for the timeline it draws.
`semantics`, `allocation` (`LINEAR_OVER_TASK_WINDOW`) and `schedule`
(`STORED_BASELINE`) are constants. The amounts are the ones
`GET …/analysis/timeseries` buckets; that route and its answers are unchanged.

## Reading a persisted artifact (AC-01F)

Every persisted derived artifact is read through ONE validated read authority
(`backend/src/minegen/services/artifact_reader.py`). A read observes the files
of one scenario under the per-scenario store lock — the same lock every writer
holds across its write AND its cascade — and then classifies each artifact:

| state | meaning | direct route | `GET …/scene` |
|---|---|---|---|
| ABSENT | the artifact file does not exist | its own `*_NOT_GENERATED` code (see the drift note below) | `null` |
| VALID | exists, parses to a JSON object, satisfies its payload model / first-level shape, and passes every provenance check of the same observation | 200, unchanged bytes | the payload |
| STALE | well-shaped, but a persisted provenance field disagrees with the live revision of the upstream file it names, or a co-published pair disagrees | 409 | the whole scene is refused |
| MALFORMED | present but not a usable document: unreadable bytes, not a JSON object, a failed model / shape precondition, or an incomplete two-file unit (see the GLB note below) | 409 | the whole scene is refused |
| LEGACY | **PR #54 review B2 (rule 223).** a present artifact that VALIDATES against a frozen earlier model — today the PR #53 Cut & Fill `stopes.json` (the frozen `minegen/legacy/pr53_cut_fill.py::CutFillPayload`, no `cutFillModelVersion`) and `levels.json` (the frozen `minegen/legacy/pr53_levels.py::LevelsPayload`, `productionDevelopment` CUT_AND_FILL without `modelVersion`) — decided on the raw document BEFORE the parser, plus every registry descendant of such a level development (LEGACY by derivation, observed in the same snapshot). A CUT_AND_FILL document of any other shape — the PR #53 keys over corrupt values, a Longhole-shaped payload, a version this code never wrote — falls through to the parser and stays MALFORMED | 409 `CUT_FILL_LEGACY_ARTIFACT` | MIGRATED only when the legacy artifacts are the snapshot's ONLY failures: the LEVELS closure is discarded under the scenario lock and reported in `migrations[]`, then the scene is served; beside any STALE / MALFORMED artifact the whole scene is refused and nothing is deleted |

**The missing-vs-stale contract.** ABSENT is expected and quiet. STALE and
MALFORMED are always loud, on every surface (route, builder POST, async job,
GLB route, scene): a present artifact is either projected as-is or refused
with a code that names it. There is no third outcome — no partial projection,
no fallback to raw, no repair. Repair is always an explicit user write
(regenerate the artifact, `PUT …/design/ramp-source`, regenerate the world),
never a read.

New error codes (all HTTP 409):

| code | detail | raised when |
|---|---|---|
| `ARTIFACT_MALFORMED` | `code`, `message` (names the FILE, never a path) | a present artifact is not a usable document |
| `CUT_FILL_LEGACY_ARTIFACT` | `code`, `message` (names the FILE and, for a derived artifact, the legacy SOURCE it derives from) | **PR #54 review B2 (rule 223).** a present artifact is a recognized EARLIER Cut & Fill model (the PR #53 shape) or derives from one; it is never served and never reinterpreted — `GET …/scene` migrates it (discarding the Levels closure, 409 `RESET_JOB_RUNNING` while the scenario has a QUEUED / RUNNING job, the typed code itself on a read-only demo), every other read answers this code until Levels are regenerated |
| `ARTIFACT_STALE` | `code`, `message` | a provenance check failed and no rule-named stale code exists. Producers: `development_mesh.sources.rampSource` vs the active source, and (AC-01F.2 correction) a mesh pair whose INTERNAL publication sidecar does not name the report and GLB on disk — on `GET …/design/tunnel`, `GET …/design/development-mesh`, both `mesh.glb` routes and in the scene |
| `WORLD_PUBLICATION_STALE` | `code`, `message` | **AC-01F.2 correction (B1).** `arrays.npz` exists, but `derived/world.json` — the world COMMIT RECORD — does not commit THIS `scenario.json` and THIS `arrays.npz`. It is a *_STALE code in the exact sense of `SHAFTS_STALE` / `CAPABILITY_GRAPH_STALE`: a published product whose own recorded inputs no longer match the live ones. Reachable states: a writer died between the document publication and the derived invalidation (a fresh process previously served that as **200** — NEW document beside an OLD world), a generation died after publishing `arrays.npz` and before its record, an input was replaced afterwards (a content-preserving `touch` counts — rule 60 is a stat identity), or a CROSS-PROCESS reader caught a live writer between the two publications. That last case is the reason the message does NOT claim a retry never succeeds; it is deliberately NOT folded into the bounded `READ_SNAPSHOT_CHANGED` retry, which exists for inputs that moved under ONE reader. The remedy named to the client is `POST …/world/generate`. `WORLD_NOT_GENERATED` (no `arrays.npz`) and `WORLD_ARTIFACT_INCOMPATIBLE` (a Phase-17 NPZ) both keep precedence over it |
| `SCENE_ARTIFACT_INVALID` | `code`, `message`, `artifacts: [{artifact, state, code, message}]` | `GET …/scene` found at least one present-but-invalid artifact; EVERY failure of that snapshot is listed, each with its own specific code (`SHAFTS_STALE`, `LAYOUT_V2_CLEARANCE_MISMATCH`, `ARTIFACT_MALFORMED`, …). No filesystem path, traceback or exception repr is exposed |
| `ANALYSIS_SOURCE_INCONSISTENT` | `code`, `message` | **Phase 22A (rule 197).** Two authoritative analysis sources — or one source and its own declared metrics — disagree: duplicate ids, dangling endpoints / targets / dependencies, non-positive lengths or areas, declared `NetworkMetrics` off the edge sums, a timeline whose method, task set or basis quantities do not match the scenario / production artifact, or a SUCCESS timeline without its network / production owner. The analysis refuses rather than guess; nothing is written |
| `READ_SNAPSHOT_CHANGED` | `code`, `message` | **live from AC-01F commit 3.** It means "a coherent read snapshot could not be acquired because the scenario / artifact set kept changing; retry the read", and it is deliberately distinct from `JOB_INPUTS_CHANGED`, which is a GENERATION whose inputs moved (nothing is built or discarded by a read). Two producers: `WorldService._bound_scenario`, bounded internally at `SNAPSHOT_ATTEMPTS` (3), when `scenario.json` moves on every attempt; and `WorldService.load_bound`, which raises on FIRST detection when EITHER of its two inputs moved across the cold load — `arrays.npz` REPLACED between its stat and its `np.load`, or `scenario.json` replaced between the bound document read and the publish re-check (Stage D B1 made the two halves symmetric: the scenario re-check used to gate the CACHE PUBLISH only, while the `return` was unconditional, so the two world routes still served a body mixing the OLD document's orebody with the NEW world's terrain and fields) — only `GET …/scene` retries that producer (bounded at 3); `GET …/world` and `GET …/world/slice` answer the code on the first mismatch (a DELETED `arrays.npz` is `WORLD_NOT_GENERATED`, not this code). The surfaces this commit adds are **`GET …/scene`** (which additionally retries the whole bound load + lock-held artifact observation and only then answers this code), **`GET …/world`**, **`GET …/world/slice`** and **`POST …/world/generate`**'s pre-read binding — the generation's own post-build re-check stays `JOB_INPUTS_CHANGED`. Every other route that loads the world goes through the same `load_bound` (the eight `DesignService` builders and `POST …/design/layout-v2`'s world guard), so it can answer this code too; all four routers map it identically through the one `guard` table. The remaining `_bound_scenario` branch — `scenario.json` appearing between the stat and the read — is unreachable through the API: only `ScenarioStore.create` writes a fresh id and no client can name one before it exists |

An existing domain-specific code always wins over a generic one: a stale shaft
artifact stays `SHAFTS_STALE`, a stale capability graph
`CAPABILITY_GRAPH_STALE`, a selection bound to another catalogue revision
`LAYOUT_V2_SELECTION_STALE`, and any defect of the selection's persisted
clearance certification `LAYOUT_V2_CLEARANCE_MISMATCH` (rule 172). Async jobs
report the same codes as the synchronous routes: `JobService` transports the
exception's `code` unchanged.

**`sourceRevision` is not a freshness token.** Every derived payload carries
`sourceRevision = sha256(fingerprint.entries)` over the registry's ordered
input list. It is provenance for humans, not an authority: the Effective Ramp
fingerprint group expands to the INACTIVE owner's files, so a
persisted-vs-recomputed mismatch is a normal state of a correct artifact. The
read authority therefore never compares it to a recomputed fingerprint.
Freshness uses only the relations that exist on disk:
`layout_v2_selected.layoutRevision` ↔ `layout_v2.json`,
`shafts.levelsRevision` ↔ `levels.json`,
`capabilityGraph.networkRevision` (plus its recorded `networkSourceRevision`)
↔ `network.json`, the selection ↔ level-access agreement (rule 157),
`development_mesh.sources.rampSource` ↔ the active source, the two-file
GLB content hash, and — added by the AC-01F.2 correction — two INTERNAL
publication records: `derived/world.json` ↔ the live `scenario.json` /
`arrays.npz`, and `derived/<mesh>.commit.json` ↔ the mesh report and GLB
beside it. Both are publication provenance — one publication's OWN recorded
identities, never a recomputed fingerprint — and neither appears in a served
payload. Where persisted evidence cannot prove freshness, the reader
claims nothing; the cascade and the rule-60 writer protocol remain the
guarantee.

**Two-file (GLB) units: what is checked where.** `tunnel_mesh.json` +
`tunnel_mesh.glb` and `development_mesh.json` + `development_mesh.glb` are one
artifact each (rule 67). The report route and `GET …/scene` check the unit's
PRESENCE: a `status: "SUCCESS"` report whose `.glb` is missing is 409
`ARTIFACT_MALFORMED` on both, instead of the old split where the report
answered 200 and its own GLB route answered 409. The GLB BYTES are hashed
against the report's own `artifactRevision` only on the binary routes
(`GET …/design/tunnel/mesh.glb`, `GET …/design/development-mesh/mesh.glb`),
where the bytes are being served anyway and a torn file used to be answered
`200 model/gltf-binary` with `Cache-Control: …immutable`. The scene and the
report GET never read tens of megabytes to answer; the bytes served on the
binary route are the bytes that were hashed (one observation, not two reads).

**`GET …/design/ramp-source`.** Expected absence stays `available: false`, for
BOTH owners:

* `activeSource = LEGACY` with no `decline_smoothed.json` — the normal
  pre-generation state;
* `activeSource = LAYOUT_V2` with no `layout_v2_selected.json` — reachable
  through the normal API, because `ramp_source.json` is in no cascade:
  regenerating the catalogue under an active LAYOUT_V2 deletes the selection
  and the level accesses while `activeSource` stays LAYOUT_V2 until the user
  re-selects and re-activates. `GET …/design/ramp` answers 409
  `LAYOUT_V2_NOT_SELECTED` there, and the scene's `rampSource` slot reports
  exactly what this endpoint reports.

A present-but-INVALID active owner is a different thing and answers its own
typed 409 — this status endpoint must never report `available: true` for a
ramp every builder refuses. Since the C5 pair read, "invalid" includes a
selection whose co-published `level_accesses.json` is missing or unusable:
that is 409 `LAYOUT_V2_SELECTION_STALE` here, not `available: false`. Only the
ABSENT selection above is the expected absence. The pair is classified in both
directions REGARDLESS of the active ramp source (A14: the scene collects every
invalid artifact of its snapshot, and a half-published pair is crash residue
whatever the source): under an active LEGACY source a deleted or unusable
`level_accesses.json` beside a selection flips `GET …/scene` from 200 to 409
`SCENE_ARTIFACT_INVALID` (measured), while `GET …/design/ramp` and the LEGACY
ramp itself are unaffected.

A corrupt `ramp_source.json` is 409
`ARTIFACT_MALFORMED`, never a silent `LEGACY`; `PUT …/design/ramp-source` is
the explicit repair, and it evaluates its guards (world, VALID selection)
BEFORE it writes, so a refused switch leaves the file byte-identical. Since
C5 that VALID-selection guard reads the pair too: `PUT …/design/ramp-source`
`{activeSource: LAYOUT_V2}` over a selection whose `level_accesses.json` is
missing or unusable answers 409 `LAYOUT_V2_SELECTION_STALE` and writes nothing
(before C5 it answered 200 and activated the half pair). A writer
that has already persisted its artifact and meets an unusable
`ramp_source.json` at its cascade deletes the UNION of both sources' closures
— strictly more, never less, and never a guessed source.

**The selection ↔ level-access pair is ONE read unit, in BOTH directions.**
`layout_v2_selected.json` and `level_accesses.json` are co-published under one
capture (rule 157) — `select_layout_candidate` writes the selection first and
the accesses second inside one lock hold, and catalogue regeneration deletes
both — so a missing or disagreeing half is crash residue of that two-write
window and never a legitimate state. EACH half's read spec observes the other
and classifies the pair; the disagreement is typed by DEFECT CLASS:

| what is wrong | code | why |
|---|---|---|
| `candidateId` | `LAYOUT_V2_CLEARANCE_MISMATCH` | a candidate-identity defect — the same class, and the same pinned AC-01D code, that a defective `clearance` block answers (rule 172) |
| the recorded certification: `clearanceBasis` / refinement provenance (together the `provenance_key`), `clearanceErrorBound`, `requiredClearance` | `LAYOUT_V2_CLEARANCE_MISMATCH` | a clearance-RECIPE defect. All FOUR keys `CandidateCertification` parses are compared, in both directions; `requiredClearance` used to be omitted, so a selection whose `requiredClearance` had been moved (measured: 10.590169943749475 → 999.0) was 200 on its own GET, 200 in the scene and 200 on `POST …/network/generate` while `POST …/design/levels` refused it 409 |
| `sourceRevision` or `layoutRevision` | `LAYOUT_V2_SELECTION_STALE` | the two halves belong to different captures: a freshness fact, not a certification defect |
| the OTHER half is absent, unreadable, or not a JSON object | `LAYOUT_V2_SELECTION_STALE` | the pair is incomplete — an orphan, in whichever direction it is read |

**Read-state labels.** A defect of an artifact's OWN certification block is
read state **MALFORMED** (a failed shape precondition of that document). A
disagreement between two parseable halves, or a co-published half that is
missing / not usable / certification-defective, is read state **STALE**. The
wire code is the one in the table either way. An aggregate row never carries
the OTHER artifact's message: the `level_accesses.json` row of a scene refused
because the SELECTION's `clearance` block is null says "its co-published
`layout_v2_selected.json` carries a defective clearance certification", not the
selection's own text.

The earlier C1 asymmetry is **gone**. A selection that is shape-valid and
revision-valid but VALUE-tampered used to answer 200 on its own
`GET …/design/layout-v2/selected` while `GET …/design/level-accesses`, the
scene and every accesses-reading builder answered 409. The selection now
carries the symmetric pair check, so the same tampering answers **409** on its
own GET, on `GET …/design/ramp`, on `GET …/design/ramp-source` under an active
LAYOUT_V2, in the scene and on the builders. Judging a selection's values
against the WORLD (the rebuilt stage-4 policy) is still a search-level check
and still lives in the four policy POSTs; what the pair read adds is the
persisted-evidence half, which needs no world.

Measured before the change, with the selection intact and its co-published
`level_accesses.json` DELETED: `GET …/design/ramp-source` **200
`available:true`**, `GET …/design/ramp` **200**, `GET …/scene` **200** with
`levelAccesses: null` — while `POST …/design/levels` and
`POST …/network/generate` both answered 409 `LEVEL_ACCESSES_NOT_GENERATED`.
That is exactly the state the status endpoint promises never to report.

**Repair is still an explicit user write, and it now writes.**
`POST …/design/layout-v2/select` treats the already-selected candidate at the
same catalogue revision as a no-op only when BOTH halves are VALID; otherwise
it falls through and rewrites both. Measured before the change: with
`level_accesses.json` deleted or replaced by `{`, `select` and `activate` both
answered 200 and restored nothing.

The pair read also moves where four builders get their answer.
`POST …/network/generate`, `POST …/design/timeline`,
`POST …/infrastructure/communication` and `POST …/infrastructure/sensors` read
`level_accesses.json` but restore no clearance policy; their
`LAYOUT_V2_CLEARANCE_MISMATCH` for a value-tampered selection now comes from
the pair read, not from a policy restore. The four builders that DO need the
selected candidate's certification (`POST …/design/levels`,
`…/design/shafts`, `…/design/tunnel`, `…/design/development-mesh`) keep their
own restore unchanged. `POST …/design/stopes` stays **200** on a stale or
tampered selection, and that is not an oversight: the registry declares its
inputs as `scenario + arrays + levels` (rule 79), so it reads no ramp at all —
giving it a ramp dependency would be an engineering change, not a read-trust
change.

**`select` / `activate` answer 404 for an unknown scenario.**
`POST …/design/layout-v2/select` and `…/activate` now call `ScenarioStore.get`
as their FIRST statement, so an unknown scenario id is **404
`SCENARIO_NOT_FOUND`** where commit 3 answered **409
`LAYOUT_V2_NOT_GENERATED`** (base `12d7725` answered the same 409). The reason
is not cosmetic: both routes used to enter `ArtifactReader.snapshot` →
`ScenarioStore.lock` before any existence check, and `ScenarioStore._locks` is
never pruned — measured, 500 distinct unknown ids on `select` left
`len(_locks) == 502` (base `12d7725`: 0). Every other scenario-scoped route
already checked first and grew nothing.

**A MALFORMED catalogue can no longer be selected.**
`POST …/design/layout-v2/select` and `…/activate` require a VALID
`layout_v2.json`. Their precondition used to be a presence probe, and the
deterministic re-run behind it rebuilds the search result from scenario +
world without ever parsing the catalogue — so a corrupt catalogue was never
noticed. Measured at HEAD `12d7725`: with `layout_v2.json` = `{`, `select`
answered **200** and wrote `layout_v2_selected.json` + `level_accesses.json`
carrying the corrupt file's own `layoutRevision`, and `activate` answered
**200** — a fully activated LAYOUT_V2 ramp bound to a document nobody can
parse. Both answer 409 `ARTIFACT_MALFORMED` now, and write nothing.

**`targets.json` has no first-level shape precondition.** No consumer
subscripts it: `_targets_object` requires a VALID document and then rebuilds
the `AccessTargetSet` deterministically. So a valid-JSON document of the wrong
shape is VALID by spec — `GET …/design/targets` answers 200 and
`POST …/design/decline` still answers 200 — while UNPARSEABLE bytes, or a document that is not a JSON object, are 409
`ARTIFACT_MALFORMED` on both. The read authority claims nothing about a shape
no consumer reads; that is the honesty limit, stated rather than papered over.

**One artifact never reports another's defect.** The capability graph records
`networkSourceRevision` and AC-01F cross-checks it against the network
payload's own `sourceRevision`. That cross-check DEFERS when `network.json`
cannot be parsed — the network's own read is the `ARTIFACT_MALFORMED` report.
The deferral is directly OBSERVABLE, and the earlier claim that the
`networkRevision` relation always catches it first is false: `file_revision` is
`sha256(name:size:mtime_ns)`, so a same-size rewrite with `st_mtime_ns`
restored leaves it identical. Measured at commit 3 (`file_revision` unchanged:
True): `GET …/network` 409 `ARTIFACT_MALFORMED`, `GET …/design/capability-graph`
**200** over a `network.json` nobody can parse, `GET …/scene` 409
`SCENE_ARTIFACT_INVALID`. The deferral itself is the contract (A12: one
artifact never reports another's defect, and the scene collects both rows); it
is the PROTECTION that was overstated, not the rule.

The same applies to the OTHER two-artifact deferral — and it does NOT: when
the ACTIVE RAMP SOURCE cannot be resolved at all (`ramp_source.json` present
but unreadable or unparseable), `development_mesh.json` does not defer. Its
provenance check cannot run without an active source, so the read is refused
with 409 `ARTIFACT_MALFORMED` NAMING `ramp_source.json`. Two answers changed
with Stage D S1. The UNREADABLE half (its stat succeeds, its bytes do not)
silently skipped the check, so `GET …/design/development-mesh` and its GLB
route answered **200** for a mesh whose own writer refused the same state with
409. The UNPARSEABLE half was refused, but with the wrong code and the wrong
file: 409 `ARTIFACT_STALE` naming `development_mesh.json`. Both are now 409
`ARTIFACT_MALFORMED` naming `ramp_source.json` — one artifact never reports
another's defect. A `rampSource` MISMATCH, which needs a RESOLVED source to be
a mismatch at all, remains the mesh's OWN `ARTIFACT_STALE`.

**Q-WORLD-GUARD: the world guard is DISK-authoritative on every derived read.**
A derived artifact is never trusted without a world (the snapshot's own
`arrays.npz` stat, not the in-memory world cache and not a per-reader probe).
Two observable consequences:

* with the world cached in memory and `arrays.npz` deleted, `GET …/scene` used
  to answer **200** with a full manifest (Stage A probe 2 §4.9) and now answers
  409 `WORLD_NOT_GENERATED`;
* on a scenario CREATED but not yet world-generated, every derived read route
  answers 409 `WORLD_NOT_GENERATED` instead of its own absence code. Measured
  over the 21 derived read routes (HEAD `12d7725` → AC-01F commit 2): 11
  answers change, of which 4 change STATUS.

| route | HEAD `12d7725` | AC-01F commit 2 |
|---|---|---|
| `GET …/design/targets` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/decline` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/decline/smooth` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/layout-v2` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/ramp` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/tunnel` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/tunnel/mesh.glb` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/development-mesh` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/development-mesh/mesh.glb` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/scene` | 409 `WORLD_NOT_GENERATED` | unchanged |
| `GET …/design/layout-v2/selected` | 409 `LAYOUT_V2_NOT_SELECTED` | 409 `WORLD_NOT_GENERATED` |
| `GET …/design/level-accesses` | 409 `LEVEL_ACCESSES_NOT_GENERATED` | 409 `WORLD_NOT_GENERATED` |
| `GET …/design/levels` | 409 `LEVELS_NOT_GENERATED` | 409 `WORLD_NOT_GENERATED` |
| `GET …/design/stopes` | 409 `STOPES_NOT_GENERATED` | 409 `WORLD_NOT_GENERATED` |
| `GET …/design/timeline` | 409 `TIMELINE_NOT_GENERATED` | 409 `WORLD_NOT_GENERATED` |
| `GET …/infrastructure/communication` | 409 `COMMUNICATION_NOT_GENERATED` | 409 `WORLD_NOT_GENERATED` |
| `GET …/infrastructure/sensors` | 409 `SENSORS_NOT_GENERATED` | 409 `WORLD_NOT_GENERATED` |
| `GET …/design/ramp-source` | **200** (summary) | **409** `WORLD_NOT_GENERATED` |
| `GET …/design/shafts` | **404** `SHAFTS_NOT_GENERATED` | **409** `WORLD_NOT_GENERATED` |
| `GET …/network` | **404** `NETWORK_NOT_GENERATED` | **409** `WORLD_NOT_GENERATED` |
| `GET …/design/capability-graph` | **404** `CAPABILITY_GRAPH_NOT_GENERATED` | **409** `WORLD_NOT_GENERATED` |

The recorded 404/409 absence drift below is unchanged for a scenario that HAS
a world; these four rows are the no-world state only, where the world guard
answers first. The frontend already generates the world before it reads any
derived route.

**`scene.levelAccesses` is not gated by the active source**: it is the
level-access artifact OF THE SELECTION, rendered as a preview before
activation. It is validated like every other slot.

**Migration-on-read** (`ScenarioStore.get`, Phase 18) stays the ONE documented
exception to "a read must not write": reading a scenario document of an older
schema version migrates it, persists it and clears every derived artifact
(rules 40/46). The read authority adds no migration and no repair of its own.
From AC-01F commit 3 the document read that wraps it is BOUND
(`WorldService._bound_scenario`, C4), so the rewrite is absorbed by a re-read
rather than reported as a race; what the repeated read then finds decides the
answer — where the migration's `clear_derived` removed a world, 409
`WORLD_NOT_GENERATED` (regenerate is the explicit repair); where there was
none to remove, the read simply succeeds.

**`JOB_INPUTS_CHANGED` on the three generation guards.** `StaleInputsError`
now answers its own canonical code — the one the `?sync=true` branches and the
async job path already answered — on `api/design.py`, `api/network.py` and
`api/infrastructure.py`. It replaces three untested literals that reported
`code: "STALE_INPUTS"` with the messages `"inputs changed during generation;
retry"` (design), `"network inputs changed during generation; retry"`
(network) and `"inputs changed while generating; retry"` (infrastructure); the
status (409) is unchanged and the message is now the exception's own.
`POST …/design/targets` gained this path: it is the last derived writer to
adopt the rule-60 capture/re-check protocol.

**`POST …/world/generate` gained the same guard (AC-01F commit 3).** The world
writer binds the scenario document through `WorldService._bound_scenario`,
runs `generate_world` OUTSIDE the store lock, and publishes (`arrays.npz` +
`derived/world.json` + the in-memory cache) under the lock only if the document
has not moved since that binding; otherwise 409 `JOB_INPUTS_CHANGED` and
nothing is written. At HEAD `12d7725` a scenario PUT landing inside
`generate_world` left `arrays.npz` and the cache holding a world built for the
REPLACED document while `GET …/world` answered **200** (Stage A §7.5 case A).

**A world is trusted only while it is a COMMITTED generation (AC-01F.2
correction, B1).** `derived/world.json` — until this commit an unread
statistics snapshot — is the world COMMIT RECORD: `{"publication": {scenarioId,
scenarioRevision, arraysRevision}, "stats": …}`, published LAST by
`WorldService._save`, after `arrays.npz`, so that publication is the COMMIT
POINT of a generation. Both revisions are the existing rule-60 stat identity
(no content hash is introduced) and both are the values the PUBLISHER owns: the
scenario revision `POST …/world/generate` verified under the store lock, and
the arrays revision `publish_npz` installed, taken from its own file descriptor
rather than from a stat of the path afterwards — across processes such a stat
can name a file another generation installed. A world whose record does not
name the two live files is refused with 409 `WORLD_PUBLICATION_STALE` at five
enforcement points that share ONE definition
(`ArtifactReader.require_world`): every direct derived read
(`ArtifactReader._read_bound`), `WorldService.load_bound` (`GET …/world`,
`GET …/world/slice`, `GET …/scene` and every builder that loads the world),
`GET …/design/ramp` + `GET …/design/ramp-source`
(`DesignService._ramp_snapshot`), `PUT …/design/ramp-source` and the
`POST …/design/layout-v2/select` idempotency probe. In `load_bound` the record
is checked AFTER the arrays load, so a Phase-17 NPZ keeps its strictly more
specific `WORLD_ARTIFACT_INCOMPATIBLE`. Consequence for an existing store: a
world generated before this commit has no record and answers the 409 until it
is regenerated once.

**A mesh pair commits itself with an INTERNAL sidecar (AC-01F.2 correction,
B3).** `artifactRevision` is a content hash and can only be checked where the
bytes are in hand — the binary routes. A republication that died between the
GLB and its report (GLB G2 beside report G1) was therefore 200 on
`GET …/design/tunnel`, `GET …/design/development-mesh` and in the scene. Worse,
a mesh rebuild is DETERMINISTIC, so that crash installs IDENTICAL bytes and the
content hash AGREES: it cannot see the mixture on any route at all.

The discriminator is the publication IDENTITY, recorded in
`derived/<mesh>.commit.json` — `{reportRevision, glbRevision}`, the rule-60
identities the publication itself installed — published LAST, so its
publication is the COMMIT POINT of a mesh generation. **The served report and
the scene are unchanged**: their success payload carries no new field, because
publication provenance is internal evidence, not a public projection. The
reader compares the sidecar against the report and GLB stats it already takes
in the same snapshot; nothing is hashed on the report route or in the scene.

A FAILED report has no GLB contract — the binary routes refuse a non-SUCCESS
report outright — so a leftover GLB beside one is ignored, and the FAILED path
publishes its sidecar BEFORE unlinking that GLB (the generation is committed by
the report + sidecar; the unlink is housekeeping no reader depends on). The
sidecar is UNREGISTERED: in no fingerprint and in no cascade, exactly like
`derived/world.json`, so one left beside a cascade-deleted report is inert. A
mesh published before this commit has no sidecar and is refused until
regenerated.

**Every persisted file is published atomically (AC-01F.2).** `scenario.json`,
`arrays.npz` and every file under `derived/` are written to a temp sibling,
fsynced and installed with `os.replace`
(`backend/src/minegen/core/publication.py`), so a torn file can no longer be
produced by this process — a reader, in this process or another, observes the
whole previous file or the whole new one. A torn **`scenario.json` or
`arrays.npz`** left by an EXTERNAL writer is still an unmapped **500**
(`json.JSONDecodeError` / `zipfile.BadZipFile` escapes the read), unchanged; a
torn REGISTERED artifact under `derived/` left by an external writer is the
typed 409 `ARTIFACT_MALFORMED` the read authority already answers (AC-01F). A
PAIR is two atomic publications, not one atomic pair: the write ORDER is fixed
(on SUCCESS the GLB before its report, `level_accesses.json` before
`layout_v2_selected.json`, `arrays.npz` before `derived/world.json`) so a crash
between them leaves the half the read authority classifies most conservatively
— an ABSENT artifact or the typed forward orphan, never a `SUCCESS` report
whose GLB is missing or a selection whose level accesses are gone. The FAILED
mesh path is the deliberate exception: the FAILED report is published FIRST and
the stale GLB unlinked after it, so a failure there leaves the previous SUCCESS
pair whole (200 on the report, the GLB and the scene) instead of a SUCCESS
report with no GLB.

**The document read is itself bound (C4), so the migration is not a race.**
`_bound_scenario` reads `scenario.json` as stat → `ScenarioStore.get` →
re-stat and REPEATS while the revision moves (at most `SNAPSHOT_ATTEMPTS` = 3
attempts; exhaustion is a READ that could not be bound → 409
`READ_SNAPSHOT_CHANGED`, never `JOB_INPUTS_CHANGED`). Capturing only *before*
`ScenarioStore.get` would make the Phase 18 migration-on-read (above — the ONE
documented read that writes) look like a concurrent mutation; capturing only
*after* would leave the read itself outside the guarded window, so a PUT
between `get` and the stat would bind an OLD document to the NEW revision.
Re-reading absorbs the migration: the second attempt parses the already
migrated document and its revision holds. **`POST …/world/generate` on a
schemaVersion-1 document therefore answers 200** and publishes a world bound
to the migrated revision, exactly as at HEAD `12d7725`; an intermediate
commit-3 draft answered 409 `JOB_INPUTS_CHANGED` on that first call, and that
consequence no longer exists. The post-build re-check stays
`StaleInputsError` / `JOB_INPUTS_CHANGED` and is now only ever *true*: a
document that moved after the binding really was replaced by someone else.

**`GET …/world` and `GET …/world/slice` are DISK-authoritative too (AC-01F
commit 3).** The in-memory world cache entry carries the `scenario.json` and
`arrays.npz` revisions the world was built at and is served only while BOTH
still match, so:

* deleting `arrays.npz` with the world warm in memory makes both routes answer
  409 `WORLD_NOT_GENERATED`; at HEAD both answered **200** (probe 2 §4.9) —
  "is the world there?" depended on process state;
* a scenario PUT can no longer be observed half-applied. `PUT /scenarios/{id}`
  is ONE locked section (document write + derived invalidation + cache drop);
  an in-flight `GET …/scene` either completes as a consistent OLD snapshot or
  sees the post-PUT state. At HEAD an in-flight scene answered **200**
  describing a world the PUT had already deleted (R3b), and a PUT plus a world
  regeneration produced ONE response whose `world.depth` /
  `referenceElevation` / `bottomElevation` came from the OLD document and
  whose `terrain.zMax` came from the NEW world (R3d);
* the cold-load window — `arrays.npz` stat → lock (cache probe) → `np.load` —
  has two TYPED outcomes instead of an exception escaping the service. The
  file **deleted** in that window (a scenario PUT, a world regeneration in
  flight) → 409 `WORLD_NOT_GENERATED`; **replaced** in it → 409
  `READ_SNAPSHOT_CHANGED`, because the world in hand cannot be attested to the
  revision the read captured. `GET …/scene` repeats the whole bound load in
  the replaced case and normally answers a consistent 200. Measured on the
  intermediate commit-3 draft with the load paused: the deleted case answered
  **500 Internal Server Error**, the replaced case answered **200** for a
  world loaded from a file the reader had never stat'ed;
* the SCENARIO half of that window has the SAME outcome (Stage D B1). A
  `PUT /scenarios/{id}` **plus** a world regeneration landing between the
  bound document read and the publish re-check moves `scenario.json` too, and
  `load_bound` refuses the triple instead of returning it: 409
  `READ_SNAPSHOT_CHANGED` on `GET …/world` and `GET …/world/slice`, a retry on
  `GET …/scene`. Commit 3 re-stat'ed the document but let the result through
  and gated only the cache entry, so the R3d body it claims to have made
  impossible was still served on those two routes — measured with the read
  paused inside `load_bound`: ONE **200** carrying `orebody.center
  [40.0, 20.0, -50.0]` from the OLD document beside `terrain.zMax
  116.367159085105` and `rockQuality.mean 64.97196970309594` from the NEW
  world, a body equal to neither the before nor the after state.

No wire shape changes: `PUT /scenarios/{id}` keeps its request and response
exactly as before.

**`WORLD_ARTIFACT_INCOMPATIBLE` is now uniform across the four routers
(intended unification).** `WorldArtifactIncompatibleError` is a subclass of
`WorldNotGeneratedError`, and at HEAD `12d7725` each router's own ladder gave
it a different answer: design 409 `WORLD_ARTIFACT_INCOMPATIBLE`
(`api/design.py:88-94`), world 409 `WORLD_ARTIFACT_INCOMPATIBLE`
(`api/world.py:38-44`), network 409 `WORLD_NOT_GENERATED` (no specific row —
the base-class row at `api/network.py:44-49` won) and infrastructure 500
`INTERNAL_ERROR` (no row at all — the `api/infrastructure.py:74` catch-all).
The single `api/errors.guard` table answers 409 `WORLD_ARTIFACT_INCOMPATIBLE`
on all four. The two changed rows need a Phase-17 `arrays.npz` beside a
current document (upgrade / crash residue), no route on those two routers is
exercised with it today and no test pinned either answer; the new answer is
strictly more specific than both, and a 500 for a recognisable, recoverable
state was the defect AC-01F set out to remove. The four HEAD rows are frozen
in `backend/tests/test_api_errors.py::HEAD_WORLD_ARTIFACT_INCOMPATIBLE` with
their `file:line` provenance.

That record and this paragraph BACK-FILL a **commit-2** behaviour change: the
unified `guard` table shipped in commit 2, so the two changed answers
(network 409 `WORLD_NOT_GENERATED` → 409 `WORLD_ARTIFACT_INCOMPATIBLE`,
infrastructure 500 `INTERNAL_ERROR` → 409 `WORLD_ARTIFACT_INCOMPATIBLE`) have
been live since that commit and were simply not written down until commit 3.
Nothing about them changes in commit 3.

**Recorded 404/409 drift (AC-01I owns it).** Absence answers 409 for fourteen
routes and 404 for three: `GET …/design/shafts` (`SHAFTS_NOT_GENERATED`),
`GET …/design/capability-graph` (`CAPABILITY_GRAPH_NOT_GENERATED`) and
`GET …/network` (`NETWORK_NOT_GENERATED` — the same exception answers 409 from
the design and infrastructure routers). AC-01F preserves this drift
deliberately; normalizing it is AC-01I's, together with the frontend.

## Planned
    GET  /api/v1/scenarios/{id}/design                  Phase 04+

## Conventions

- Request/response field names are camelCase on the wire; Pydantic models use
  `alias_generator=to_camel` with `populate_by_name=True`.
- Errors: `{"detail": {"code": "...", "message": "...", ...}}`.
  Schema violations return HTTP 422 with `code = "VALIDATION_ERROR"` and an
  `errors[]` list (`loc`, `msg`, `type`). The offending input is not echoed.
- All floats must be finite. `NaN`, `Infinity`, `-Infinity` are rejected with
  422 at the boundary (rule 34).
  Infeasible engineering results (e.g. no feasible decline) are structured
  failures with HTTP 422, never silently relaxed constraints.
- Long-running operations return `{"jobId": "..."}` and stream progress over
  WebSocket.

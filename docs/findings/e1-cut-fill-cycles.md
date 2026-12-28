# Finding E1 — the mined cut and the fill cycle were one thing; they are two

Status: **ADDRESSED in E1** (branch `engineering/e1-cut-fill-cycles`, merged
as PR #65); the three data-integrity findings of its independent review are
addressed in `fix/e1-cycle-integrity-and-verification` (rule 233, § Independent
review below). Rule 232 records the contract; rule 196 is now scoped to the
per-cut cycle. The per-cut
schedule (`PER_CUT_V1`) stays the default and its outputs are unchanged; a
second, explicitly chosen fill cycle (`PANEL_LIFT_V2`) is added. Longhole, Room
& Pillar, every stored mine and the baked demos are untouched.

Everything below is a synthetic PLANNING comparison of declared scheduling
scenarios on a synthetic orebody. It is not a production forecast, a mine life,
an equipment or fill-plant capacity statement, a stability assessment or a
ranking of the two cycles.

## The question

> If one physical fill operation is split into more cuts for display and
> quantity take-off, do the preparation and waiting days grow?

Before E1 they did, always. A Cut & Fill `cut` is a strike partition of a panel
× lift, and the schedule gave every cut its own preparation, fill and cure:

    PREP(c) → STOPING(c) → MUCKING(c) → BACKFILL(c) → CURE(c) → PREP(next cut)

so halving `cutLengthM` doubled the number of preparations and cures. That is a
legitimate scenario — every cut filled and cured on its own — but it was the
only one a user could express.

Under the added cycle the answer is **no**: the cuts of one panel × one lift
form ONE fill cycle with one preparation and one cure,

    PREP(cycle) → STOPING(c₀) → MUCKING(c₀) → STOPING(c₁) → MUCKING(c₁) → …
                → BACKFILL(c₀) [after EVERY mucking] → BACKFILL(c₁) → …
                → CURE(cycle)                 releaseDay = CURE.endDay

with `3·N + 2·G` production tasks (N cuts, G cycles) instead of `5·N`. Measured
on the reference mine (§ One factor at a time): with the same panels and lifts,
7.5 m, 15 m and 30 m cuts give 840 cycles and the same schedule end,
14,248.14 days, while the per-cut cycle gives 57,613 / 32,833 / 20,443 days.

## What was built

| part | where |
| --- | --- |
| input | `mining.methodParameters.fillCycle {mode: "PANEL_LIFT_V2", preparationDaysPerCycle, maxCycleStrikeM}` — optional, Cut & Fill only, both numbers required, finite and positive, no default. ABSENT = `PER_CUT_V1`; the object `{mode: "PER_CUT_V1"}` is refused so the default has one representation |
| cycle plan | `mining/methods/fill_cycles.py::build_fill_cycle_plan` — a pure function of the validated production artifact and the declared cycle. Groups by `blockId + panelId + liftIndexInBlock`; checks one access, one fill class, contiguous strike order, the panel's own mined span, one backfill per cut; persisted as `stopes.json.fillCyclePlan` (V2 only) |
| strike limit | `max(uMax) − min(uMin)` of every cycle against the DECLARED `maxCycleStrikeM` (tolerance 1e-6 m). An excess FAILS production with the panel, the lift, the actual and the declared value — no split, no raised limit, no fallback to the per-cut cycle |
| schedule | `mining/methods/cut_fill.py::_panel_lift_schedule` — `3·N + 2·G` tasks; PREP anchored on the cycle's first cut, CURE on its last; the panel-serial, panel-slot and block-order gates are expressed on cycle CUREs |
| one contract | `mining/methods/fill_cycle_contract.py` derives the expected task set (types, targets, bases, dependencies) from the plan and checks a solved schedule against it. The builder, the artifact reader (stored pair), the analysis and MineExchange all apply it; the builder's aggregate count is `tasks_per_unit × units + tasks_per_cycle × cycles` |
| timeline | `production.fillCycleMode`, `production.fillCycles[] {cycleId, …, prepTaskId, cureTaskId, releaseDay}`, `metrics.fillCycleCount` — V2 only. A cut is `BACKFILLED` at its own BACKFILL end; the cycle is released at its CURE end |
| exchange | MineExchange stays 1.3.1; a V2 bundle declares `manifest.extensions.cutFillFillCycles` 1.0.0 (additive fields only). AnyLogic package: `data/fill_cycles.csv` for such a bundle |
| UI | Mining-method card: "Fill per cut (existing)" / "Fill per panel and lift (research)" (‘구간별 충전(기존)’ / ‘패널·리프트별 충전(연구용)’); the two V2 numbers start empty and Apply stays disabled until both are valid; production / schedule / Analysis rows and a 4D readout (released · filled, curing · open · not started) |

`cutFillModelVersion` stays 2: a `PER_CUT_V1` artifact has no new key, so every
stored Cut & Fill mine reads exactly as before.

## Baseline first

The rows were generated with `scripts/e1_compare_cut_fill_cycles.py` through
the application's own HTTP routes (`DemoBaker`), on the pinned verification
environment (CPython 3.12.3, `backend/constraints/verify-py312.txt`).

| row | recipe |
| --- | --- |
| D-longhole | built-in Longhole demo recipe: BASELINE preset, seed 1, one fault, `shaft=True` (1 shaft spec, generated) |
| D-cut-fill | built-in Cut & Fill demo recipe: same preset / seed / fault, no shaft |
| L | the same orebody, Longhole, no shaft |
| C1 | the same orebody, Cut & Fill, `PER_CUT_V1` (= the D-cut-fill recipe under another id) |
| C2 | C1 + `fillCycle {PANEL_LIFT_V2, preparationDaysPerCycle 5, maxCycleStrikeM 60}` — 60 m is the recipe's explicit `panelLengthM`, recorded as the test value; the largest actual cycle is 60.00 m |

**Common inputs.** L, C1 and C2 share seed, terrain, geology (one fault:
origin (−100, −200, 0), strike 120°, dip 65°), the TABULAR orebody (centre
(200, 100, 0), 600 × 350 × 12 m, strike 35°, dip 70°, density 2.8, mean grade
proxy 4.2), levels (interval 25 m), design, ramp, tunnel profile, schedule
rates and economics; only `mining` and the name differ. Not judged by the seed
alone: the normalized hashes are equal — world arrays `4048929ef49149a0`,
orebody `5c26d92eca933c94`, schedule `e843c5976ab64ea6`, economics
`e1aa349d0c480c10` — and the per-section comparison is in `report.json`
(`comparisons.L_vs_C1_commonInputs`, `C1_vs_C2_commonInputs`).

**C1 ≡ C2 geometry.** Cut ids and order, cuts, backfills, blocks, panels, lifts,
rib pillars, sequencing, metrics, fill class, access ids, levels, network, and
every development task and its progress are identical (`productionGeometry`
hash `b74572975828ca38` in both). Excluded from that comparison, by name:
`sourceRevision` and `fillCyclePlan` (only C2 carries a plan).

**Preservation.** The two demos were first baked with the code before this
change (commit `f358068`, whose tree is the tree of main `399d074`, in a
separate frozen environment) and that store was then only read
(`--stored-demos`). Regenerated on the E1 tree, all 17 content hashes of both
demos (world, geology, layout, levels, network, production, timeline,
economics, …) equal the pre-change bake, and the store's file hashes are the
same before and after the run. A Cut & Fill demo baked a day earlier
(2026-12-26), read with the script's own `load_row`, compares equal as well. The numbers of PR #54 are reproduced: Longhole 1,095.04 days
(204 stopes), Cut & Fill 32,833.14 days (3,360 cuts, 120 panels, 12 blocks,
440 cemented backfills).

**Shaft.** D-longhole (with the shaft) and L (without) both end on day
1,095.037728049466 and no shaft task is on the critical path. The shaft adds 27
development tasks and 2,189.54 m (463.05 m of shaft, 1,726.49 m of station
accesses) and lowers the demo Planning NPV from 170.96 M to 151.54 M USD.

## Quantities — Longhole and Cut & Fill are different designs

| quantity | L (Longhole) | C1 = C2 (Cut & Fill) |
| --- | ---: | ---: |
| analytic orebody (common) | 2,520,000 m³ · 7,056,000 t | same |
| production objects | 204 stopes | 3,360 cuts (120 panels, 12 blocks) |
| design production volume | 1,953,830.39 m³ | 2,298,623.99 m³ |
| — as a fraction of the analytic orebody | 77.53 % | 91.22 % |
| design production tonnes | 5,470,725.09 t | 6,436,147.17 t |
| analytic volume not in any production solid | 566,169.61 m³ | 221,376.01 m³ |
| retained rib pillars | — (strike pillars between stopes) | 0 (`ribPillarWidthM` 0) |
| scheduled stoped = mucked tonnes | 5,470,725.09 t | 6,436,147.17 t |
| scheduled backfill | 1,953,830.39 m³ | 2,298,623.99 m³ (301,010.28 m³ cemented) |
| weighted mean grade proxy | 4.2382 | 4.2361 |
| development, total | 16,261.26 m | 14,714.46 m |
| — ramp / level accesses | 3,801.03 m / 476.56 m | same |
| — drifts | 7,280.00 m | 7,670.00 m |
| — production crosscuts | 221 · 4,703.67 m | 130 · 2,766.86 m |

The only fraction with a common denominator is the geometric one (production
solids ÷ analytic orebody volume). It is not a mining recovery (no dilution or
loss model) and not a mill recovery. In situ, design, stoped, mucked and
backfilled quantities are separate columns of `rows.csv`; stoped = mucked =
design in every row because the schedule models neither loss nor stockpile.

## Milestones

| day | L | C1 | C2 |
| --- | ---: | ---: | ---: |
| ramp complete | 950.26 | 950.26 | 950.26 |
| first STOPING start | 390.06 | 394.83 | 394.83 |
| first MUCKING end | 434.76 | 398.02 | 398.02 |
| last MUCKING end | 1,068.88 | 32,824.77 | 14,235.67 |
| last BACKFILL end | 1,088.04 | 32,826.14 | 14,241.14 |
| last CURE end = schedule end | 1,095.04 | 32,833.14 | 14,248.14 |
| tasks (development + production) | 469 + 1,020 | 313 + 16,800 | 313 + 11,760 |
| fill cycles (cemented) | — | 3,360 (440) | 840 (110) |
| sum of production task-days (not elapsed) | 15,473.54 | 64,884.16 | 27,714.16 |
| mean mucked t/day, first STOPING → last MUCKING | 8,059.1 | 198.5 | 465.0 |
| mean mucked t/day, day 0 → schedule end | 4,995.9 | 196.0 | 451.7 |

11,760 = 3 × 3,360 + 2 × 840. The independent recheck (below) reproduces every
start and end day of all three schedules with a maximum difference of 0.0 days.

## Where the days are — critical path to the schedule end

Walked back from the last-ending task through the latest-ending predecessor,
from the stored task list alone. The category sums equal the end day in every
row (unexplained gap 0.0 days); a predecessor's duration is counted once and no
"waiting" is added on top of it.

| critical-path days | L | C1 | C2 | C1 − C2 |
| --- | ---: | ---: | ---: | ---: |
| development | 1,019.19 | 391.06 | 391.06 | 0 |
| preparation | 5.00 | 8,400.00 | 2,100.00 | 6,300.00 |
| stoping | 26.82 | 3,218.07 | 3,218.07 | 0 |
| mucking | 17.88 | 2,145.38 | 2,145.38 | 0 |
| backfill | 19.16 | 2,298.62 | 2,298.62 | 0 |
| cure, plain fill | 7.00 | 10,220.00 | 2,555.00 | 7,665.00 |
| cure, cemented sill mat | 0 | 6,160.00 | 1,540.00 | 4,620.00 |
| **sum = schedule end** | **1,095.04** | **32,833.14** | **14,248.14** | **18,585.00** |
| tasks on the path | 29 | 8,405 | 5,885 | |
| gates on the path: access / same panel / panel slot / block order | 1 / 0 / 0 / 0 | 1 / 1,620 / 59 / 0 | 1 / 360 / 59 / 0 | |

- **C1 → C2 is fixed time only.** With `maxConcurrentPanels` 2 the path runs
  through one of the two panel lanes: 60 panels, 1,680 cuts, 420 cycles. C1
  pays 1,680 preparations (× 5 d), 1,460 plain cures (× 7 d) and 220 cemented
  cures (× 28 d); C2 pays 420, 365 and 55 — one quarter, because every cycle
  holds four cuts. Development and the stoping, mucking and backfill days are
  the same to the last digit. The 18,585.00-day difference is exactly
  6,300 + 7,665 + 4,620.
- **Fixed time on the C1 path is 24,780 of 32,833.14 days (75.5 %); on the C2
  path 6,195 of 14,248.14 (43.5 %).** These are measured critical-path shares.
  The directive's 20,160 days (3,360 × (5 + 7) ÷ 2) is a lower bound that takes
  every cure as 7 days; the path actually holds 220 cemented cures, and
  20,160 + 220 × 21 = 24,780. The earlier "61.4 %" is that bound over the end
  day and is not a critical-path share.
- **The block-order gate is never the binding one here**; the panel-slot gate
  binds 59 times in both.
- **Longhole ↔ Cut & Fill is a difference of model structure, not of a rate.**
  The Longhole path is 93 % development and one stope's 75.85-day chain; its
  baseline has no production concurrency rule, and the schedule reaches 11
  stopes stoping (11,000 t/day), 8 mucking (12,000 t/day) and 9 backfilling
  (4,500 m³/day) at once. Cut & Fill is held to two panels. Neither figure is a
  capacity, and nothing here was tuned to bring the two end days together.

The path to the LAST MUCKING (ore out, last cure excluded) is in
`critical_path_*_criticalPathToLastMucking.json`: 1,068.88 / 32,824.77 /
14,235.67 days.

## Concurrency actually reached

| at once | L | C1 | C2 |
| --- | ---: | ---: | ---: |
| panels open (half-open [first PREP, last CURE)) | — | 2 | 2 |
| STOPING tasks · summed rate | 11 · 11,000 t/day | 2 · 2,000 t/day | 2 · 2,000 t/day |
| MUCKING tasks · summed rate | 8 · 12,000 t/day | 2 · 3,000 t/day | 2 · 3,000 t/day |
| BACKFILL tasks · summed rate | 9 · 4,500 m³/day | 2 · 1,000 m³/day | 2 · 1,000 m³/day |

Two panels filling at once use the fill rate twice — the schedule assumes that
supply. No shared fill plant, loader fleet or crew is modelled, so none of
these is a feasible production rate.

## Tonnes per year

365-day years from day 0; a task's tonnes are spread linearly over its own
window (the rule of the analysis time series); the last year is partial.

| mucked | L | C1 | C2 |
| --- | ---: | ---: | ---: |
| years (full + partial) | 3 + 1 | 89 + 1 | 39 + 1 |
| year 1 | 0 | 0 | 0 |
| producing full years: min / mean / max | 2.604 / 2.735 / 2.867 Mt | 58.7 / 72.2 / 85.3 kt | 153.2 / 169.3 / 186.7 kt |
| partial last year | 0 t in 0.04 d | 80.5 kt in 348.1 d | 1.0 kt in 13.1 d |

`yearly_<row>.csv` holds every year.

## Planning economics (demo assumptions, USD, 8 %/year, 30-day buckets)

| | C1 | C2 |
| --- | ---: | ---: |
| revenue | 772,337,660 | 772,337,660 |
| production mining cost | 386,168,830 | 386,168,830 |
| processing cost | 160,903,679 | 160,903,679 |
| backfill cost | 91,944,960 | 91,944,960 |
| development cost | 72,154,895 | 72,154,895 |
| initial capital | 20,000,000 | 20,000,000 |
| fixed operating cost | 656,662,791 | 284,962,791 |
| undiscounted net cashflow | −615,497,494 | −243,797,494 |
| Planning NPV | −160,741,259 | −134,186,791 |

Quantities and every quantity-driven cost are identical. The fixed operating
cost differs by 371,700,000 = 18,585 days × 20,000 USD/day — the days the
shorter schedule does not run — and that is the whole undiscounted difference;
the NPV also reflects when revenue and cost fall. Nothing is double counted:
mining cost follows STOPING, revenue and processing follow MUCKING, backfill
cost follows BACKFILL in both cycles. Both figures are negative under the demo
unit costs, which were not recalibrated (out of scope). L: +170,961,788.

## One factor at a time

C1 and C2, each on an in-memory clone; the store's file hashes are the same
before and after. 34 cases, 32 checks, all hold. The independent recheck agrees
in every case. Multipliers are experimental values, not proposals.

| variable | level | C1 end day | C2 end day |
| --- | --- | ---: | ---: |
| base | | 32,833.14 | 14,248.14 |
| `maxConcurrentPanels` | 1 | 65,273.99 | 28,103.99 |
| | 4 | 16,654.10 | 7,330.10 |
| preparation days (V1 per cut · V2 per cycle) | × 0.5 | 28,633.14 | 13,198.14 |
| | × 2 | 41,233.14 | 16,348.14 |
| `schedule.backfillCureDays` | × 0.5 | 27,723.14 | 12,970.64 |
| | × 2 | 43,053.14 | 16,803.14 |
| `sillMatCureDays` | × 0.5 | 29,753.14 | 13,478.14 |
| | × 2 | 38,993.14 | 15,788.14 |
| `stopingTonnesPerDay` | × 0.5 | 36,051.21 | 17,466.21 |
| | × 2 | 31,224.10 | 12,639.10 |
| `muckingTonnesPerDay` | × 0.5 | 34,978.52 | 16,393.52 |
| | × 2 | 31,760.45 | 13,175.45 |
| `backfillM3PerDay` | × 0.5 | 35,131.76 | 16,546.76 |
| | × 2 | 31,683.83 | 13,098.83 |
| `cutLengthM` (7.5 m · 30 m) | × 0.5 | 57,613.14 | 14,248.14 |
| | × 2 | 20,443.14 | 14,248.14 |

- **Panels.** The number of open panels never exceeds the limit (1, 2, 4); no
  task-day total changes; the end day scales almost inversely (C2: 28,104 /
  14,248 / 7,330). The block-order gate is on no critical path in any case.
- **Preparation.** Only the preparation task-days change, by the factor: C1
  16,800 → 8,400 / 33,600 (3,360 × 5 d); C2 4,200 → 2,100 / 8,400 (840 × 5 d).
  The difference in total preparation is count × days.
- **Cures.** `backfillCureDays` moves only the plain cures and
  `sillMatCureDays` only the cemented ones, in both cycles.
- **Rates.** Each rate moves only its own task type, inversely. The critical
  path keeps the same structure in every rate case (same gate counts).
- **Cut length — the acceptance question on real geometry.** Regenerating the
  production with 7.5 m and 30 m cuts gives 6,720 and 1,680 cuts in the SAME
  840 panel × lift cycles. Under `PANEL_LIFT_V2` the cycle count, the
  preparation and cure task-days and the schedule end do not move (end day
  equal within 6 × 10⁻¹¹ days); only the first ore comes out at a different
  time (first MUCKING end 396.42 / 398.02 / 401.21) and the Planning NPV moves
  by its timing (−134.16 / −134.19 / −134.25 M). Under `PER_CUT_V1` the cycle
  count follows the cut count and the end day goes to 57,613.14 / 20,443.14.
  Total tonnes, volume and the grade proxy are unchanged by the re-partition
  (differences 0.0): the cuts tile the same panels, and these cut lengths are
  multiples of the 2.5 m grade-proxy sample spacing, so the same points are
  sampled. A length that is not such a multiple moves the samples and would
  change the proxy.

`sensitivity.csv` / `sensitivity.json` hold every case with its input hash,
cycle count, milestones, task-day and critical-path decomposition, yearly
stoped tonnes and Planning NPV.

## Independent recheck

`recheck_schedule` and `critical_path` in the script read only the task list of
a `timeline.json` — ids, durations, dependencies, stored days. They never call
the scheduler. They refuse missing or duplicate ids, cycles, non-finite or
negative values; recompute every earliest start and end in topological order;
and compare with the stored days. `backend/tests/test_e1_compare_script.py`
shows the recheck refusing a missing task, a duplicate id, a dependency cycle,
a non-finite or negative duration and a repeated dependency, and reporting a
stored day shifted by half a day. Running the production scheduler twice is
not the recheck.

## Acceptance tests

| id | what | where |
| --- | --- | --- |
| T1 | two cuts by hand — V1 plain 10 tasks, days 5 / 7 / 21.5 / 22 / 29; V2 plain 8 tasks, 5 / 7 / 9 / 10 / 17; cemented 71 and 38; at day 9.75 the first cut is `BACKFILLED`, the second `VOID`, the cycle not released | `tests/test_fill_cycles.py` |
| T2 | seed-42 fixture — V1 keeps its recorded 336 cycles, 1,680 tasks, end 3,293.685054956718; V2 gives 84 cycles (8 cemented), 1,176 = 3 × 336 + 2 × 84 production tasks, 1,225 tasks, first STOPING 298.17839147118497, end 1,529.685054956719, rechecked independently | `tests/test_fill_cycle_timeline.py` |
| T3 | one cut per cycle with equal preparation ≡ V1: the same task windows and bases (synthetic, both block orders) and, on the seed-42 geometry with 50 m cuts, the same planning economics to the last digit; 1 · 2 · 4 · 8 cuts per cycle keep preparation + cure, the cycle end and the totals | `tests/test_fill_cycles.py`, `tests/test_fill_cycle_timeline.py` |
| T4 | both block orders: no missing vertical precedence, no overlap inside a panel, a real overlap of two independent panels, open panels ≤ P on half-open windows | `tests/test_fill_cycles.py`, `tests/test_fill_cycle_timeline.py` |
| T5 | corrupted plans and stored files — removed access dependency, early fill, early cure, missing cemented class, wrong anchor, another cycle's task, one task dropped and another duplicated so the count still matches — refused at generation, reload, analysis, what-if and export | `tests/test_fill_cycles.py`, `tests/test_fill_cycle_timeline.py`, `tests/test_fill_cycle_e2e.py` |
| T6 | limit equal to the span accepted; excess beyond tolerance, missing input, infinity, negative, zero, non-contiguous, across a pillar, mixed class, unsupported direction refused; non-integer partitions of the real panel length | `tests/test_fill_cycles.py` |
| T7 | same quantities and quantity-driven costs in both cycles; the fixed-cost reconciliation; no double counting | `tests/test_fill_cycle_timeline.py` |
| T8 | new mine → choose V2 → generate → 4D mid-cure → Analysis → save / reopen → export; switch back to V1; correct a refused limit; stale results invalidated; Korean and English; the demo beside it unchanged | `tests/test_fill_cycle_e2e.py` (API), `tests/test_shell_e2e.py::test_cut_fill_fill_cycle_is_chosen_generated_shown_and_reverted` (browser) |
| T9 | Longhole byte baseline, Cut & Fill V1 characterization and the legacy migration path unchanged; repeated runs identical | existing suites, unmodified, plus `tests/test_fill_cycle_timeline.py` |

No existing test was deleted, no tolerance widened and no snapshot regenerated.

## What the model does not say

- `PANEL_LIFT_V2` is a research scenario. The references describe breast
  stoping and fill sequences in general; they do not support MineGen's 60 m
  full-width panel opened as one working place, the 5-day preparation, the 7-
  and 28-day cures or any production rate. It is never selected automatically.
- `maxCycleStrikeM` is a declared assumption checked against geometry. It is
  not an unsupported span and not a stability criterion; the model reports the
  cycle's strike length, width, height and largest open volume and judges none
  of them.
- Preparation is a time proxy for setting up and re-entering one working
  place. The panel access crosscut is already in the development DAG and is not
  counted again. Repeated drilling, blasting, ventilation re-entry and ground
  support have no task of their own: they are inside the effective stoping
  rate.
- A cure's end is the day the filled floor is released to the NEXT operation
  of the model. Whether the fill has the strength that operation needs is not
  judged. The plain cure is not removed by the new cycle.
- Travel routes inside a full-width panel, egress while filling, and the snake
  order as an actual equipment path are not modelled.
- No shared resources: fill plant, loaders, crews, ventilation. The panel-slot
  rule keeps its existing behaviour (a slot is held through the cure).
- Underhand mining, drift-and-fill, equipment dispatch, unit-cost
  recalibration and method ranking are out of scope.

## Open decisions

1. `PER_CUT_V1` has ONE representation, the absence of `fillCycle`; the
   explicit object is refused with a message saying so. Accepting it would
   create two stored forms of the same scenario.
2. MineExchange uses a declared extension at version 1.3.1 rather than 1.4.0,
   so no existing bundle changes. A reviewer who prefers a version split for V2
   bundles can have it without touching V1.
3. The required browser gate grows by one test.
4. Field calibration is a separate decision. Before `PANEL_LIFT_V2` could
   become a default, the next data to obtain are: actual working-place
   boundaries, re-entry logs per lift, stoping and mucking actuals, fill logs
   and re-entry criteria, and the simultaneous availability of crews, equipment
   and the fill plant.

## Independent review of PR #65 — three integrity findings, addressed (rule 233)

The independent review accepted the process model (per-cut default, explicit
`PANEL_LIFT_V2`, the 1.3.1 extension, cycle-owned PREP / CURE) and withheld
acceptance of the DATA INTEGRITY around it. Nothing below was observed on a
file the application wrote; each was reproduced on a copy that was edited by
hand, first on main (`92fe0c8`) and then against the fix.

| finding | reproduced before the fix | now |
| --- | --- | --- |
| **B1** — a stored result was not checked against the scenario it belongs to | scenario 50 m, stored plan 51 m: production, timeline, scene, analysis and time series answered 200, the what-if 200 with a FAILED body (only the exports refused). A PANEL_LIFT_V2 scenario whose production AND timeline had lost every fill-cycle key was served as if it were a per-cut mine — with the 1,176-task schedule of the fill cycle | the scenario document is observed under the same lock hold as the artifacts (`ArtifactSnapshot.scenario_data`) and the declared mode / preparation days / strike limit are compared with the persisted plan wherever a production is read: 409 `ARTIFACT_MALFORMED` on every read including the production itself, `SCENE_ARTIFACT_INVALID` on the scene; the reverse (per-cut scenario, stored plan) too |
| **B2** — the summary of a timeline was trusted | `timeline.json.endDay` + 10 days, tasks untouched: analysis 200 with end day 1,539.685055 instead of 1,529.685055, fixed operating cost 30,793,701.10 instead of 30,593,701.10 (20,000 per day), Planning NPV −25,033,707.84 instead of −24,900,033.74. Deleting `metrics.fillCycleCount` alone: 200 everywhere | `scheduling/integrity.py` re-derives `startDay`, `endDay`, `metrics.endDay`, the task counts and `firstStopingDay` from the tasks — every method — and the timeline and everything built on it answer 409 before a figure is computed; `fillCycleCount` is a required integer under PANEL_LIFT_V2. The production alone is still served |
| **B3** — the comparison script could exit 0 having verified nothing | `--rows C2 --fill-prep-days -1`: "NOT_APPLICABLE", exit 0. An exception in every row: zero schedules, "no recheck failure", exit 0 | inputs are judged before anything is generated (exit 2); only the persisted, typed `FILL_CYCLE_STRIKE_LIMIT_EXCEEDED` is "not applicable" (exit 3 — never a pass); any other failure, a missing row or experiment, or zero verified schedules is exit 1 |

The reviewer's own check (seven stored states × eight routes, 56 expectations;
`MINEGEN_DEMOS_AUTOBAKE=0 python check_pr65.py` from `backend/`): **26
mismatches and exit 1 on main, 0 mismatches and exit 0 with the fix** — the
clean, restored and early-release controls agree in both.

What did not change: the task graph, every duration and rate, the defaults,
the unit costs, the documents the application writes (a per-cut, Longhole or
Room & Pillar document gains no key) and the reference numbers above. One
existing test pinned the MESSAGE of a later check for a production that had
lost its plan; that defect is now stopped at the earlier scenario boundary
(`FILL_CYCLE_RESULT_MISSING`, the production read itself included), the later
pair check is still asserted on the same two documents, and the recovery path
(regenerate the production, then the schedule) is tested. No test was
disabled and no 200 was admitted.

## Reproduce

    cd backend && python -m pip install -e ".[dev]" -c constraints/verify-py312.txt && cd ..
    OUT=$(mktemp -d)
    python scripts/e1_compare_cut_fill_cycles.py --output-dir "$OUT" --sensitivity
    echo "$?"
    #   optional: --stored-demos <dir of baked demos>   (read only; hashes compared)
    #   optional: --fill-prep-days 5 --fill-strike-limit-m 60 --rows L,C1,C2

About 11 to 13 minutes on 4 cores. Exit code (also in `run.json` as `verdict`
/ `exitCode`, with every reason):

| code | verdict | meaning |
| ---: | --- | --- |
| 0 | PASS | every requested row generated and independently rechecked, every requested experiment run and holding, no store or stored-demo file changed |
| 1 | FAILED | a row could not be generated, a requested row or experiment is missing, no schedule was verified, a recheck / reconciliation / check does not hold, or a file changed |
| 2 | usage | an input is not valid — refused before anything is generated (a non-positive or non-finite fill-cycle input, an unknown row, `--sensitivity` without C1 / C2, a non-empty output directory) |
| 3 | NOT_APPLICABLE | nothing failed, but the production reported the typed `FILL_CYCLE_STRIKE_LIMIT_EXCEEDED` for a requested row or experiment: the comparison was not made |

Output: `run.json` (commit, settings, verdict), `report.json` (every row and
comparison), `rows.csv`, `critical_path_<row>_*.json`, `yearly_<row>.csv`,
`sensitivity.json` / `.csv`, store hash files. The output directory must be
new or empty; it is not committed.

## References

As listed in the E1 directive; no source text or figure is reproduced here and
no source file is in the repository.

- H1 — H. L. Hartman (ed.), *SME Mining Engineering Handbook*, 2nd ed., 1992:
  F. W. Brackebusch §19.1.1.1; W. A. Paroni §19.2.1.1.
- H2 — H. N. Dougherty, A. P. Schissler (eds.), *SME Mining Reference
  Handbook*, 2nd ed., 2020: ch. 10 pp. 271–272; ch. 21 pp. 521–522.
- H3 — J. de la Vergne, *Hard Rock Miner's Handbook*, 3rd ed., 2003: p. 38;
  §21.1 p. 201.
- R1 — Las Chispas Operation Technical Report, 2023-09-05, §16.4.1.2.
- R2 — C. Carlier, R. L. Veenstra, "The new cemented paste backfill recipes
  selection method at Newmont Éléonore mine", Paste 2021,
  DOI 10.36487/ACG_rep/2115_35.
- R3 — M. Kaplan, D. Chazin, *Potential Applications of Drill-Split
  Fragmentation Systems in Underground Mining*, U.S. Bureau of Mines contract
  report, 1979, §§5.4–5.4.1.2.

# Finding E2 — a precedence-only schedule knows no crew; with a limit on crews the methods move very differently

Status: **IMPLEMENTED in E2** (branch `engineering/e2-production-capacity`,
base main `bf2513e`, which contains the E1 review fixes of PR #66). Rule 234
records the contract. The baseline schedule, its solver (rule 82), the task
contracts (rule 232), every stored file, the 4D view and both exports are
unchanged: the comparison is a read-only answer of the Analysis workspace.

Everything below is a synthetic PLANNING comparison on a synthetic orebody
under ONE declared queue policy. It is not a production forecast, an
equipment or fill-plant plan, an optimum, a ranking of methods or a statement
about the safety of open ground. The limits used are the test values of the
E2 directive; none of them is a default of the product.

## The question

> With the same orebody and the same rates, if only so many preparation,
> stoping, mucking and backfill tasks may run at once, how do the last
> mucking day and the schedule end move for each method — and when production
> is pulled forward, where does unfinished work pile up?

The baseline timeline is precedence-only (rule 82): a task starts the moment
its predecessors end. Longhole then runs every stope whose two accesses are
ready — up to 11 stopes are stoped at once on the reference mine — while Cut &
Fill is held to two panels by its own rule and Room & Pillar is one serial
chain. Nothing in that schedule is a crew, a loader or a fill line, so the
three methods are compared at very different, undeclared levels of supply.

## What was built

| part | where |
| --- | --- |
| request | `POST /api/v1/scenarios/{id}/analysis/capacity` — `{policy: "FIFO_NONPREEMPTIVE_V1", limits: {preparation, stoping, mucking, backfill}}`, every field required, strict integers 1 … 1,000,000, no default, no "unlimited" value. `GET` on the same path describes what a limit would be applied to |
| queue | `backend/src/minegen/analysis/capacity/queue.py` — the policy below over the verified task list; never reads a baseline start to decide anything |
| independent check | `…/capacity/verify.py` — every result is recomputed from the dependencies plus the recorded unit predecessor and swept against every limit before it is returned; a failing result is `NOT_AVAILABLE`, never shown |
| projection, figures | `…/capacity/projection.py`, `statistics.py`, `detail.py` — the verified sources restated; milestones, use of each limit, unfilled backlog, binding path, quantities per year; per-task rows and re-derived state boundaries |
| economics | the existing ledger (`analysis/builder.economics_ledger`) priced at two sets of days through one `windows` argument; without it the result is what it always was |
| service, router | `AnalysisService.capacity_baseline` / `capacity` (the bound snapshot of `GET …/analysis`, `READ_SNAPSHOT_CHANGED` if a file moves); `api/analysis.py`; the POST is a read-only projection for the demo guard, like the what-if |
| UI | Analysis → Schedule → "Production capacity" / ‘생산능력 비교’ (`CapacityPanel.tsx`, state machine `capacityRun.ts`, in-memory store `capacityStore.ts`) |
| reproduction | `scripts/e2_compare_capacity.py` — the rows below, with its own recheck |

No dependency was added.

## The policy — `FIFO_NONPREEMPTIVE_V1`

| task | holds | for |
| --- | --- | --- |
| `STOPE_PREPARATION` | one preparation unit | its own duration |
| `STOPING` | one stoping unit | tonnes ÷ the existing stoping rate |
| `MUCKING` | one mucking unit | tonnes ÷ the existing mucking rate |
| `BACKFILL` | one backfill unit | its own duration; under `PANEL_LIFT_V2` the backfills of one fill cycle hold ONE unit from the first to the last |
| `CURE_BACKFILL` | nothing | the original wait; the panel slot stays held by the original dependencies |
| development | nothing | its stored window, never moved |

1. `readyDay = max(the CONSTRAINED end of every predecessor, default 0)`; a
   task is queued only when all its predecessors are solved.
2. The queue is `(readyDay, taskId)` ascending; ids are compared as raw strings.
3. The unit is the smallest `(availableDay, unitIndex)` of the task's group;
   every unit is available on day 0 and is created only when used.
4. `startDay = max(readyDay, availableDay)`, `endDay = startDay + durationDays`;
   windows are half-open and an end is processed before a start. Nothing is
   interrupted, split, pre-empted or rounded.
5. A fill cycle queues under its first backfill, waits for the predecessors
   of all its backfills, fills back to back in the plan's cut order and
   returns the unit when the last fill ends — not when the cure ends.

One unit is an independent crew or equipment set that performs one task at the
task's existing rate. It is not a machine count: "one plant that places
500 m³/day in total" is ONE backfill unit, and two units assume 1,000 m³/day.

Hand calculations of the directive, pinned in `backend/tests/test_capacity_queue.py`
(and again, with the script's own simulation, in `test_e2_compare_script.py`):

| case | result |
| --- | --- |
| E2-01: A 3 d, B 2 d, C 1 d, one group | limit 1: A [0,3) B [3,5) C [5,6); limit 2: A [0,3) B [0,2) C [2,3) — the same for the reversed input |
| E2-02: two stopes, stoping 2 d then mucking 3 d; stoping 2, mucking 1 | mucking A 2–5, B 5–8, B waits 3 d; with mucking 2 both end on day 5 |
| E2-03: cycle A = fills of 1 d + 2 d, cycle B = 1 d, one backfill unit | A 0–3 without a gap, B 3–4 while A cures; release A day 10, B day 11 |

## How to reproduce

```bash
# pinned verification environment (rule 231), repository root
OUT=$(mktemp -d)                       # outside the repository: ≈ 220 MB
python scripts/e2_compare_capacity.py --output-dir "$OUT"
```

Source: main `bf2513e` + this change. The rows are generated through the
application's own routes with the recipes of the E1 script
(`e1_compare_cut_fill_cycles.py`: BASELINE preset, seed 1, one fault, no
shaft; C2 = C1 + `fillCycle {PANEL_LIFT_V2, 5 days, 60 m}`); R is the same
recipe with Room & Pillar. `run.json` holds the verdict, the exit code (0
PASS · 1 FAILED · 2 usage) and every reason; `rows.csv` / `groups.csv`
one line per case; `tasks_<row>_<case>.csv` one line per task for the four
main cases; `report.json` every response and every check.

## The reference mine

| row | method | tasks (production) | planned tonnes | backfill m³ | baseline at once (prep / stoping / mucking / fill) | first stoping | last mucking | end | mucked t/yr |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| L | LONGHOLE_OPEN_STOPING | 1,489 (1,020) | 5,470,725 | 1,953,830 | 4 / 11 / 8 / 9 | 390.06 | 1,068.882528 | 1,095.037728 | 1,823,512 |
| C1 | CUT_AND_FILL PER_CUT_V1 | 17,113 (16,800) | 6,436,147 | 2,298,624 | 2 / 2 / 2 / 2 | 394.83 | 32,824.771299 | 32,833.139528 | 71,549 |
| C2 | CUT_AND_FILL PANEL_LIFT_V2 | 12,073 (11,760) | 6,436,147 | 2,298,624 | 2 / 2 / 2 / 2 | 394.83 | 14,235.666614 | 14,248.139528 | 164,877 |
| R | ROOM_AND_PILLAR | 19,021 (18,942) | 5,458,522 | — | 1 / 1 / 1 / 0 | 652.85 | 41,316.272964 | 41,316.272964 | 48,222 |

Development length: L 16,261.3 m, C1 = C2 14,714.5 m, R 12,224.3 m. The
methods do NOT mine the same thing — Longhole plans 5.47 Mt in 204 stopes, Cut
& Fill 6.44 Mt in 3,360 cuts, Room & Pillar 5.46 Mt in 6,314 extraction units
— so no single figure ranks them. Rates are the scenario defaults for every
row: preparation 5 days, stoping 1,000 t/day, mucking 1,500 t/day, backfill
500 m³/day, cure 7 days (cemented sill mat 28 days); Cut & Fill keeps its own
`maxConcurrentPanels = 2`.

## The table of the directive

Limits are preparation / stoping / mucking / backfill; in brackets the
difference to the baseline in days.

| limits | L end | C1 end | C2 end | R end |
| --- | ---: | ---: | ---: | ---: |
| baseline (no limit) | 1,095.037728 | 32,833.139528 | 14,248.139528 | 41,316.272964 |
| 1 / 1 / 1 / 1 | 5,904.818045 (+4,809.78) | 32,836.906205 (+3.77) | 14,941.601455 (+693.46) | 41,316.272964 (+0.00) |
| 2 / 2 / 2 / 1 | 4,349.415813 (+3,254.38) | 32,833.274434 (+0.13) | 14,252.379120 (+4.24) | 41,316.272964 (+0.00) |
| 2 / 2 / 2 / 2 | 3,175.222176 (+2,080.18) | 32,833.139528 (+0.00) | 14,248.139528 (+0.00) | 41,316.272964 (+0.00) |
| 4 / 4 / 4 / 4 | 1,814.540903 (+719.50) | 32,833.139528 (+0.00) | 14,248.139528 (+0.00) | 41,316.272964 (+0.00) |

All twelve L / C1 / C2 values agree with the directive's independent
pre-calculation to its printed 1e-6 days (largest difference 4.4e-7), as do
the baseline concurrency (L 4 / 11 / 8 / 9, C1 and C2 2 / 2 / 2 / 2), L's last
mucking day and L's unfilled stopes. The script fails if they do not.

## The comparison that matters most: one fill line or two (Longhole)

| L | 2 / 2 / 2 / 1 | 2 / 2 / 2 / 2 |
| --- | ---: | ---: |
| last mucking ends | 3,149.066976 | 3,149.066976 |
| schedule ends | 4,349.415813 | 3,175.222176 |
| from the last mucking to the end | 1,200.35 d | 26.16 d |
| most unfilled stopes at once | 63 | 2 |
| most unfilled volume at once | 596,674 m³ | 16,272 m³ |
| backfill: tasks that waited / occupancy of the limit | 203 of 204 / 0.986 | 0 of 204 / 0.700 |
| what ends the schedule | 203 steps behind the one backfill unit | 101 steps behind a stoping unit |

Mucking finishes on the same day in both. With ONE backfill unit the fill
cannot keep up: at the worst moment 63 of 204 stopes are mucked and not yet
filled, and the schedule ends 1,174.19 days later than with two units, which
remove the queue. **Whether 63 open stopes is something
a mine could have is not checked** — no limit on open places, no interference
and no stability rule is applied (see "Not modelled").

## Where work piles up when production is pulled forward (Longhole)

Starting from 2 / 2 / 2 / 2, one limit at a time:

| change | end | most unfilled stopes / m³ | what binds |
| --- | ---: | ---: | --- |
| 2 / 2 / 2 / 2 | 3,175.22 | 2 / 16,272 | stoping (202 of 204 stopings waited) |
| stoping 4 | 2,401.35 | 16 / 145,250 | backfill — 202 muckings and 202 backfills now wait; mucking occupancy 0.904, backfill 0.969 |
| mucking 4 or backfill 4 or preparation 4 | 3,175.22 | 2 / 16,272 | stoping, unchanged: the added units stay idle |
| stoping 1 | 5,904.82 | 1 / 9,578 | stoping |
| mucking 1 | 4,090.18 | 2 / 10,216 | mucking |
| backfill 1 | 4,349.42 | 63 / 596,674 | backfill |

Doubling the stoping units alone shortens the schedule by 774 days and moves
the queue downstream: the fill backlog grows ninefold. Adding mucking or
backfill units without stoping units changes nothing. 4 / 4 / 4 / 4 still ends
719.50 days after the baseline, whose 11 simultaneous stopings no limit of
four can reproduce.

## Why Cut & Fill barely moves, and how the two fill cycles differ

Cut & Fill already works two panels at once by its own rule, so its baseline
concurrency is 2 / 2 / 2 / 2: a limit of two IS the baseline, for both cycles.
With one unit of everything:

| | C1 `PER_CUT_V1` | C2 `PANEL_LIFT_V2` |
| --- | ---: | ---: |
| 1 / 1 / 1 / 1 | +3.77 d (1 preparation waited once) | +693.46 d (1,681 stopings and 420 fill cycles waited) |
| 2 / 2 / 2 / 1 | +0.13 d | +4.24 d |
| only stoping 1 (2 / 1 / 2 / 2) | +0.68 d | +805.20 d |

In C1 every cut runs preparation → stoping → mucking → backfill → cure before
the next cut of its panel, so the two panels need the same crew at the same
moment only by coincidence; after one wait they fall out of step for good. In
C2 a cycle stopes and mucks its cuts back to back, so two panels do compete
for a stoping unit for most of a cycle. C2 still ends 17,895 days before C1
under 1 / 1 / 1 / 1 (14,941.60 against 32,836.91).

### Partition invariance, with and without contention

E1's result — re-partitioning one `PANEL_LIFT_V2` cycle into 1 / 2 / 4 / 8
cuts changes no end day — holds here without contention (one panel, one unit
of everything: 17 days in all four partitions; the per-cut cycle gives 17 /
29 / 53 / 101) and when two panels share ONE backfill unit (18 days in all
four: the second cycle waits for the whole first fill). It does NOT hold when
two panels share one stoping unit: stoping and mucking alternate cut by cut,
so smaller cuts let the second panel in sooner — 19 / 18 / 17.5 / 17.25 days
(`test_e2_04_contention_for_a_stoping_unit_depends_on_the_partition`). The
invariance is a property of the uncontended schedule and of the continuous
fill, not of a stoping or mucking limit.

## Room & Pillar

One serial chain by the method's own contract (a unit is prepared after the
unit before it is mucked) and no backfill: the baseline runs one preparation,
one stoping and one mucking at a time, every limit ≥ 1 returns the baseline
(41,316.27 days in all 13 cases), no BACKFILL or CURE task is invented, and
the backfill limit — still a required input — is reported as applying to
nothing. The serial order is not relaxed by this comparison.

## More units can end a schedule later

A non-preemptive FIFO queue is not monotone in its limits. On the reference
mine C2 ends on day 14,941.60 with 1 / 1 / 1 / 1 and on day 15,053.34 with
2 / 1 / 2 / 2 — 111.74 days LATER with more preparation, mucking and backfill
units and the same single stoping unit. A five-task example is pinned in
`test_e2_10_more_units_can_end_the_schedule_later` (a second preparation unit
ends it four days later). No result here is an optimum, and the UI never
presents one as a recommendation.

## Every case

Occupancy = busy unit-days ÷ (limit × days from the first production
preparation to the end with limits) — the share of the declared limit in use,
never a machine utilization. "Waited" counts tasks that waited for a unit.
NPV is the existing Planning NPV (8 %, 30-day buckets) of the same quantities
at the constrained days.

### L

| case (prep / stoping / mucking / fill) | last mucking | end | Δ end | days after last mucking | most unfilled objects | most unfilled m³ | waited tasks (p / s / m / f) | occupancy (p / s / m / f) | path: steps behind a unit | mucked t/yr | NPV | Δ NPV |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | ---: | ---: | ---: |
| 1-1-1-1 (1 / 1 / 1 / 1) | 5,878.66 | 5,904.82 | +4,809.78 | 26.16 | 1 | 9,578 | 202 / 203 / 0 / 0 | 0.185 / 0.991 / 0.661 / 0.708 | stoping 203 | 338,167 | 21,021,049 | -149,940,739 |
| 2-2-2-1 (2 / 2 / 2 / 1) | 3,149.07 | 4,349.42 | +3,254.38 | 1,200.35 | 63 | 596,674 | 50 / 202 / 0 / 203 | 0.129 / 0.690 / 0.460 / 0.986 | backfill 203 | 459,100 | 81,447,446 | -89,514,342 |
| 2-2-2-2 (2 / 2 / 2 / 2) | 3,149.07 | 3,175.22 | +2,080.18 | 26.16 | 2 | 16,272 | 50 / 202 / 0 / 0 | 0.183 / 0.980 / 0.654 / 0.700 | stoping 101 | 628,874 | 92,103,436 | -78,858,352 |
| 4-4-4-4 (4 / 4 / 4 / 4) | 1,788.39 | 1,814.54 | +719.50 | 26.16 | 4 | 25,544 | 0 / 200 / 0 / 0 | 0.178 / 0.957 / 0.638 / 0.683 | stoping 50 | 1,100,452 | 140,657,486 | -30,304,302 |
| baseline-concurrency (4 / 11 / 8 / 9) | 1,068.88 | 1,095.04 | +0.00 | 26.16 | 9 | 48,362 | 0 / 0 / 0 / 0 | 0.359 / 0.700 / 0.642 / 0.612 | none | 1,823,512 | 170,961,788 | +0 |
| only-backfill-1 (2 / 2 / 2 / 1) | 3,149.07 | 4,349.42 | +3,254.38 | 1,200.35 | 63 | 596,674 | 50 / 202 / 0 / 203 | 0.129 / 0.690 / 0.460 / 0.986 | backfill 203 | 459,100 | 81,447,446 | -89,514,342 |
| only-backfill-4 (2 / 2 / 2 / 4) | 3,149.07 | 3,175.22 | +2,080.18 | 26.16 | 2 | 16,272 | 50 / 202 / 0 / 0 | 0.183 / 0.980 / 0.654 / 0.350 | stoping 101 | 628,874 | 92,103,436 | -78,858,352 |
| only-mucking-1 (2 / 2 / 1 / 2) | 4,064.03 | 4,090.18 | +2,995.14 | 26.16 | 2 | 10,216 | 50 / 202 / 203 / 0 | 0.138 / 0.738 / 0.984 / 0.527 | mucking 203 | 488,197 | 53,849,462 | -117,112,327 |
| only-mucking-4 (2 / 2 / 4 / 2) | 3,149.07 | 3,175.22 | +2,080.18 | 26.16 | 2 | 16,272 | 50 / 202 / 0 / 0 | 0.183 / 0.980 / 0.327 / 0.700 | stoping 101 | 628,874 | 92,103,436 | -78,858,352 |
| only-preparation-1 (1 / 2 / 2 / 2) | 3,149.07 | 3,175.22 | +2,080.18 | 26.16 | 2 | 16,272 | 202 / 202 / 0 / 0 | 0.366 / 0.980 / 0.654 / 0.700 | stoping 101 | 628,874 | 92,103,436 | -78,858,352 |
| only-preparation-4 (4 / 2 / 2 / 2) | 3,149.07 | 3,175.22 | +2,080.18 | 26.16 | 2 | 16,272 | 0 / 202 / 0 / 0 | 0.091 / 0.980 / 0.654 / 0.700 | stoping 101 | 628,874 | 92,103,436 | -78,858,352 |
| only-stoping-1 (2 / 1 / 2 / 2) | 5,878.66 | 5,904.82 | +4,809.78 | 26.16 | 1 | 9,578 | 50 / 203 / 0 / 0 | 0.092 / 0.991 / 0.330 / 0.354 | stoping 203 | 338,167 | 21,021,049 | -149,940,739 |
| only-stoping-4 (2 / 4 / 2 / 2) | 2,246.22 | 2,401.35 | +1,306.31 | 155.13 | 16 | 145,250 | 50 / 200 / 202 / 202 | 0.253 / 0.678 / 0.904 / 0.969 | backfill 101 | 831,538 | 114,731,518 | -56,230,270 |

### C1

| case (prep / stoping / mucking / fill) | last mucking | end | Δ end | days after last mucking | most unfilled objects | most unfilled m³ | waited tasks (p / s / m / f) | occupancy (p / s / m / f) | path: steps behind a unit | mucked t/yr | NPV | Δ NPV |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | ---: | ---: | ---: |
| 1-1-1-1 (1 / 1 / 1 / 1) | 32,828.54 | 32,836.91 | +3.77 | 8.37 | 1 | 684 | 1 / 0 / 0 / 0 | 0.518 / 0.198 / 0.132 / 0.142 | preparation 1 | 71,541 | -160,746,529 | -5,270 |
| 2-2-2-1 (2 / 2 / 2 / 1) | 32,824.91 | 32,833.27 | +0.13 | 8.37 | 2 | 752 | 0 / 0 / 0 / 1 | 0.259 / 0.099 / 0.066 / 0.142 | backfill 1 | 71,549 | -160,741,251 | +8 |
| 2-2-2-2 (2 / 2 / 2 / 2) | 32,824.77 | 32,833.14 | +0.00 | 8.37 | 2 | 752 | 0 / 0 / 0 / 0 | 0.259 / 0.099 / 0.066 / 0.071 | none | 71,549 | -160,741,259 | +0 |
| 4-4-4-4 (4 / 4 / 4 / 4) | 32,824.77 | 32,833.14 | +0.00 | 8.37 | 2 | 752 | 0 / 0 / 0 / 0 | 0.129 / 0.050 / 0.033 / 0.035 | none | 71,549 | -160,741,259 | +0 |
| baseline-concurrency (2 / 2 / 2 / 2) | 32,824.77 | 32,833.14 | +0.00 | 8.37 | 2 | 752 | 0 / 0 / 0 / 0 | 0.259 / 0.099 / 0.066 / 0.071 | none | 71,549 | -160,741,259 | +0 |
| only-backfill-1 (2 / 2 / 2 / 1) | 32,824.91 | 32,833.27 | +0.13 | 8.37 | 2 | 752 | 0 / 0 / 0 / 1 | 0.259 / 0.099 / 0.066 / 0.142 | backfill 1 | 71,549 | -160,741,251 | +8 |
| only-backfill-4 (2 / 2 / 2 / 4) | 32,824.77 | 32,833.14 | +0.00 | 8.37 | 2 | 752 | 0 / 0 / 0 / 0 | 0.259 / 0.099 / 0.066 / 0.035 | none | 71,549 | -160,741,259 | +0 |
| only-mucking-1 (2 / 2 / 1 / 2) | 32,824.81 | 32,833.18 | +0.04 | 8.37 | 2 | 730 | 0 / 0 / 1 / 0 | 0.259 / 0.099 / 0.132 / 0.071 | mucking 1 | 71,549 | -160,741,257 | +2 |
| only-mucking-4 (2 / 2 / 4 / 2) | 32,824.77 | 32,833.14 | +0.00 | 8.37 | 2 | 752 | 0 / 0 / 0 / 0 | 0.259 / 0.099 / 0.033 / 0.071 | none | 71,549 | -160,741,259 | +0 |
| only-preparation-1 (1 / 2 / 2 / 2) | 32,828.54 | 32,836.91 | +3.77 | 8.37 | 1 | 684 | 1 / 0 / 0 / 0 | 0.518 / 0.099 / 0.066 / 0.071 | preparation 1 | 71,541 | -160,746,529 | -5,270 |
| only-preparation-4 (4 / 2 / 2 / 2) | 32,824.77 | 32,833.14 | +0.00 | 8.37 | 2 | 752 | 0 / 0 / 0 / 0 | 0.129 / 0.099 / 0.066 / 0.071 | none | 71,549 | -160,741,259 | +0 |
| only-stoping-1 (2 / 1 / 2 / 2) | 32,825.45 | 32,833.82 | +0.68 | 8.37 | 1 | 684 | 0 / 1 / 0 / 0 | 0.259 / 0.198 / 0.066 / 0.071 | stoping 1 | 71,548 | -160,741,135 | +123 |
| only-stoping-4 (2 / 4 / 2 / 2) | 32,824.77 | 32,833.14 | +0.00 | 8.37 | 2 | 752 | 0 / 0 / 0 / 0 | 0.259 / 0.050 / 0.066 / 0.071 | none | 71,549 | -160,741,259 | +0 |

### C2

| case (prep / stoping / mucking / fill) | last mucking | end | Δ end | days after last mucking | most unfilled objects | most unfilled m³ | waited tasks (p / s / m / f) | occupancy (p / s / m / f) | path: steps behind a unit | mucked t/yr | NPV | Δ NPV |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | ---: | ---: | ---: |
| 1-1-1-1 (1 / 1 / 1 / 1) | 14,928.76 | 14,941.60 | +693.46 | 12.84 | 6 | 4,105 | 1 / 1681 / 0 / 420 | 0.289 / 0.442 / 0.295 / 0.316 | backfill 420, stoping 1261 | 157,225 | -136,402,743 | -2,215,952 |
| 2-2-2-1 (2 / 2 / 2 / 1) | 14,239.91 | 14,252.38 | +4.24 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 1 | 0.151 / 0.232 / 0.155 / 0.332 | backfill 1 | 164,828 | -134,209,791 | -23,000 |
| 2-2-2-2 (2 / 2 / 2 / 2) | 14,235.67 | 14,248.14 | +0.00 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 0 | 0.152 / 0.232 / 0.155 / 0.166 | none | 164,877 | -134,186,791 | +0 |
| 4-4-4-4 (4 / 4 / 4 / 4) | 14,235.67 | 14,248.14 | +0.00 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 0 | 0.076 / 0.116 / 0.077 / 0.083 | none | 164,877 | -134,186,791 | +0 |
| baseline-concurrency (2 / 2 / 2 / 2) | 14,235.67 | 14,248.14 | +0.00 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 0 | 0.152 / 0.232 / 0.155 / 0.166 | none | 164,877 | -134,186,791 | +0 |
| only-backfill-1 (2 / 2 / 2 / 1) | 14,239.91 | 14,252.38 | +4.24 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 1 | 0.151 / 0.232 / 0.155 / 0.332 | backfill 1 | 164,828 | -134,209,791 | -23,000 |
| only-backfill-4 (2 / 2 / 2 / 4) | 14,235.67 | 14,248.14 | +0.00 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 0 | 0.152 / 0.232 / 0.155 / 0.083 | none | 164,877 | -134,186,791 | +0 |
| only-mucking-1 (2 / 2 / 1 / 2) | 14,235.71 | 14,248.18 | +0.04 | 12.47 | 8 | 4,834 | 0 / 0 / 1 / 0 | 0.152 / 0.232 / 0.310 / 0.166 | mucking 1 | 164,877 | -134,187,038 | -247 |
| only-mucking-4 (2 / 2 / 4 / 2) | 14,235.67 | 14,248.14 | +0.00 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 0 | 0.152 / 0.232 / 0.077 / 0.166 | none | 164,877 | -134,186,791 | +0 |
| only-preparation-1 (1 / 2 / 2 / 2) | 14,239.43 | 14,251.91 | +3.77 | 12.47 | 6 | 4,105 | 1 / 0 / 0 / 0 | 0.303 / 0.232 / 0.155 / 0.166 | preparation 1 | 164,834 | -134,205,660 | -18,868 |
| only-preparation-4 (4 / 2 / 2 / 2) | 14,235.67 | 14,248.14 | +0.00 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 0 | 0.076 / 0.232 / 0.155 / 0.166 | none | 164,877 | -134,186,791 | +0 |
| only-stoping-1 (2 / 1 / 2 / 2) | 15,040.87 | 15,053.34 | +805.20 | 12.47 | 7 | 4,789 | 0 / 2521 / 0 / 0 | 0.143 / 0.439 / 0.146 / 0.157 | stoping 2521 | 156,058 | -136,740,735 | -2,553,944 |
| only-stoping-4 (2 / 4 / 2 / 2) | 14,235.67 | 14,248.14 | +0.00 | 12.47 | 8 | 4,856 | 0 / 0 / 0 / 0 | 0.152 / 0.116 / 0.155 / 0.166 | none | 164,877 | -134,186,791 | +0 |

### R

| case (prep / stoping / mucking / fill) | last mucking | end | Δ end | days after last mucking | most unfilled objects | most unfilled m³ | waited tasks (p / s / m / f) | occupancy (p / s / m / f) | path: steps behind a unit | mucked t/yr | NPV | Δ NPV |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | ---: | ---: | ---: |
| 1-1-1-1 (1 / 1 / 1 / 1) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.776 / 0.134 / 0.089 / — | none | 48,222 | -131,626,215 | +0 |
| 2-2-2-1 (2 / 2 / 2 / 1) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.388 / 0.067 / 0.045 / — | none | 48,222 | -131,626,215 | +0 |
| 2-2-2-2 (2 / 2 / 2 / 2) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.388 / 0.067 / 0.045 / — | none | 48,222 | -131,626,215 | +0 |
| 4-4-4-4 (4 / 4 / 4 / 4) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.194 / 0.034 / 0.022 / — | none | 48,222 | -131,626,215 | +0 |
| baseline-concurrency (1 / 1 / 1 / 1) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.776 / 0.134 / 0.089 / — | none | 48,222 | -131,626,215 | +0 |
| only-backfill-1 (2 / 2 / 2 / 1) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.388 / 0.067 / 0.045 / — | none | 48,222 | -131,626,215 | +0 |
| only-backfill-4 (2 / 2 / 2 / 4) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.388 / 0.067 / 0.045 / — | none | 48,222 | -131,626,215 | +0 |
| only-mucking-1 (2 / 2 / 1 / 2) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.388 / 0.067 / 0.089 / — | none | 48,222 | -131,626,215 | +0 |
| only-mucking-4 (2 / 2 / 4 / 2) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.388 / 0.067 / 0.022 / — | none | 48,222 | -131,626,215 | +0 |
| only-preparation-1 (1 / 2 / 2 / 2) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.776 / 0.067 / 0.045 / — | none | 48,222 | -131,626,215 | +0 |
| only-preparation-4 (4 / 2 / 2 / 2) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.194 / 0.067 / 0.045 / — | none | 48,222 | -131,626,215 | +0 |
| only-stoping-1 (2 / 1 / 2 / 2) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.388 / 0.134 / 0.045 / — | none | 48,222 | -131,626,215 | +0 |
| only-stoping-4 (2 / 4 / 2 / 2) | 41,316.27 | 41,316.27 | +0.00 | 0.00 | — | — | 0 / 0 / 0 / 0 | 0.388 / 0.034 / 0.045 / — | none | 48,222 | -131,626,215 | +0 |

## Economics

The quantity-driven costs, development, capital and revenue are identical on
both sides of every case; the fixed operating cost differs by the added days ×
20,000 per day, the undiscounted net by its negative, and the NPV is rebuilt
from the cashflow buckets of the constrained days. L: 2 / 2 / 2 / 1 lowers the
Planning NPV by 89.5 M (170.96 M → 81.45 M) and 2 / 2 / 2 / 2 by 78.9 M.

A difference can be positive: C1 under 2 / 2 / 2 / 1 is +8, because a mine
whose remaining cashflow is negative is "improved" by postponing it. That is
arithmetic, not advice — the cost of added crews, rented or new equipment is
not in the model, and an NPV difference is the effect of the changed days only.

## Independent verification

`scripts/e2_compare_capacity.py` holds every case against the stored
`timeline.json` / `stopes.json` and the per-task rows with its own code — it
does not call the application's queue or its verifier:

- every task once with its stored duration; nothing before a predecessor ends
  or earlier than in the baseline; no development task moved;
- an event sweep of every group against its limit; no two tasks on one unit;
  a fill cycle's backfills back to back on one unit;
- every window recomputed in topological order from the stored dependencies
  plus the recorded unit predecessor;
- a second, time-event implementation of the policy (`simulate`) reproducing
  every start, end and unit;
- milestones, backlog (objects and m³) and totals recomputed; yearly sums
  equal to the totals; the money reconciled; the baseline side equal to the
  stored schedule and to the Analysis workspace's own figures;
- limits at the baseline's concurrency change no task window;
- the same request twice is the same response; no stored file changed.

Result of the run above: 4 rows × 13 cases = 52 cases, 1,058 checks, every
one holds, verdict PASS, exit 0.

| acceptance test | where |
| --- | --- |
| E2-01 … E2-03 hand calculations | `test_capacity_queue.py`, `test_e2_compare_script.py` |
| E2-04 E1's two-cut values under one unit of everything (plain 17 / cemented 38 days for V2, 29 / 71 for V1); V2 partition invariance for 1 / 2 / 4 / 8 cuts without contention; the recorded difference with contention | `test_capacity_queue.py::test_e2_04_*` |
| E2-05 limits at the baseline concurrency: every window, state boundary, release day and amount unchanged, four methods | `test_capacity_api.py`, `test_capacity_builder.py` |
| E2-06 gates, panel bound, both accesses, serial order; 0 moved development tasks, 0 earlier tasks, 0 overlaps | `test_capacity_api.py::test_e2_06_*` |
| E2-07 the reference table, 63 / 2 unfilled stopes, totals, residual 0, ledger | `scripts/e2_compare_capacity.py`; `test_capacity_api.py::test_e2_07_*`; hand-calculated NPV in `test_capacity_builder.py` |
| E2-08 malformed requests (422), missing sources, scenario / plan mismatch, missing V2 keys, end-day mismatch, missing cycle count, early release, a file moved while computing | `test_capacity_builder.py`, `test_capacity_api.py::test_e2_08_*` |
| E2-09 file hashes, other reads, restart, what-if and sensitivity unchanged | `test_capacity_api.py::test_e2_09_*`; browser test |
| E2-10 determinism, shuffled input, ties, long task, empty group, large limit, one limit at a time, no monotonicity claim | `test_capacity_queue.py`, `test_capacity_api.py::test_e2_10_*` |
| UI path, ko / en, read-only demo, late answer | `test_shell_e2e.py::test_production_capacity_is_compared_in_the_browser_and_changes_nothing`, `CapacityPanel.test.tsx`, `capacityRun.test.ts` |
| A comparison never outlives the baseline it was computed from (PR #67 review B1): the mine regenerated on the server under the same id — completed answer, request in flight, kept answer arriving late, every frame probed | `test_shell_e2e.py::test_a_capacity_comparison_never_outlives_the_baseline_it_was_computed_from`, `capacityRun.test.ts` ("the baseline a comparison was computed from"), `CapacityPanel.test.tsx` |

## Time and size

| row | tasks | generation s | POST 2/2/2/1 median of 3 (s) | response bytes | peak Python allocations (MB) | cases | checks per case |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| L | 1,489 | 78.9 | 0.110 | 9,629 | 18.4 | 13 | 20–22 |
| C1 | 17,113 | 66.6 | 1.147 | 34,724 | 140.0 | 13 | 20–21 |
| C2 | 12,073 | 68.1 | 1.899 | 19,211 | 134.6 | 13 | 20–21 |
| R | 19,021 | 43.5 | 1.645 | 37,807 | 182.9 | 13 | 20–21 |

One run on commit `bb2de55` (clean tree, 4 CPUs): 516 s in all. Generation is
the existing mine generation, once per row. The seconds and megabytes differ
from run to run (the run before it took 503 s); the task counts, response
sizes and check counts do not. No performance target has been approved, so
none is a pass criterion. The queue itself is `O(n log n)` in the number of
tasks; a limit above the task count allocates nothing (units are created when
used).

## Not modelled

- Equipment routes, travel, shifts, breakdowns and availability.
- Equipment shared or switched between operations: the four limits are
  independent.
- A fill plant's flow split between places, or several units sharing one rate.
- A threshold that stops mining when unfilled volume grows; the number of open
  places, spatial interference and stability. The 63 unfilled stopes of L
  under 2 / 2 / 2 / 1 show this limit of the model.
- The cost of added crews, rented or new equipment.
- Priorities other than first ready, first served: no optimum is searched.
- A 4D replay or an export of a constrained schedule.

## Open decisions

1. If the unfilled backlog matters, the next input is site data: how many
   places may be open at once and for how long.
2. Shared equipment between operations, the split of one plant's flow, shifts
   and travel need measured data before they are modelled.
3. Whether a constrained schedule should be replayable in 4D or exchangeable
   (AnyLogic) is a separate contract.
4. The read-only capacity POST was added to the demo guard's list of read-only
   projections (beside the what-if) so that the baked demos can be compared.

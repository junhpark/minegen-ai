# Acceptance A · B · C — what the manual acceptance found, what was measured, what changed

Status: **IMPLEMENTED** on branch `fix/phase24-acceptance-integrated` (base main
`63bc76c`). Rule 240 records the contracts. This page is the evidence: what was
reproduced before a change, what was measured after it, and what could not be
verified.

Everything here is a synthetic planning model on synthetic orebodies. No figure
is a production forecast, a reserve, a cost estimate or a statement about
ground stability.

The reference mines are the four mines `scripts/e2_compare_capacity.py` builds
(BASELINE preset, seed 1, one fault, no shaft): **L** Longhole, **R** Room &
Pillar, **C1** Cut & Fill with the per-cut fill cycle, **C2** Cut & Fill with
`PANEL_LIFT_V2` (5 days per cycle, 60 m strike limit). Browser measurements
were taken with headless Chromium and software GL on a 4-core machine with
nothing else running; they compare two builds on the same machine and are not
the numbers of a user's computer.

## A1 — the level development mesh: where the time went, and what a job says

### Reproduced

`scripts/measure_development_mesh.py` builds the development mesh of one stored
mine in a scratch copy and attributes the time to the stages of the build. On
L (247 developments, 247 junctions) before any change (HEAD `63bc76c`):

| run | wall s | junction cuts s | sweep s | junction render s | longest silence s | peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 57.97 | 50.09 | 4.44 | 3.08 | 53.27 | 255 |
| 2 | 59.10 | 51.33 | 4.47 | 2.95 | 54.37 | 255 |
| 3 | 56.78 | 48.87 | 4.52 | 3.03 | 52.00 | 254 |

The last progress report before the end came 4.7 s into the build and read
"247 / 247, 100 %"; the remaining 53 s — the junction cuts — reported nothing.
That is the "stuck at the end" of the manual acceptance. CPU time equals wall
time: one core, computing.

The junction cuts made 581,025 signed-distance calls, 391,847 of them with
two points. The time was the cost of CALLING numpy, not of computing.

### Changed

The judgements of a cut (`_edges_stay`, `_floor_quad_kind`, `_clip_floor_quad`,
`_chord_loops`) are generators that yield the points they ask about;
`junctions._resolve` runs the judgements of one cut side by side and answers
each round with one query. The decisions, their order and every operation on a
point are unchanged.

| run | wall s | junction cuts s | sweep s | junction render s | longest silence s | peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 26.03 | 18.05 | 4.52 | 3.08 | 0.24 | 253 |
| 2 | 25.62 | 17.67 | 4.55 | 3.04 | 0.25 | 256 |
| 3 | 25.83 | 17.85 | 4.54 | 3.07 | 0.24 | 255 |

Median 57.97 s → 25.83 s. Signed-distance calls 581,025 → 62,355.

**The output is the same bytes.** The ramp and development GLBs and reports of
L, C1, C2 and R are byte-identical before and after (the reports but
`generationSeconds`). numpy evaluates a row with the same kernels whatever
stands beside it — except a call with ONE row, so a single question is still
asked alone. Measured on every query of a real build (3,091,312 rows) with
the AVX-512, Haswell and Zen kernel sets: 0 rows differ between the old call
shapes, one large batch and a permuted batch; about one row in eleven differs
between a single-row call and a larger one. `tests/test_mesh_exactness.py`
holds both halves in bits.

### What a job says

A mesh job reports the step it is in (`SWEEP`, `JUNCTIONS`, `RENDER`, `GLB`,
`PUBLISH`), that step's own count and the unit in work. A unit in work is not
counted done, a step without a count has no fraction, and no whole-job
percentage is invented. The record carries `progressAt` and `serverTime`, so a
reader can tell a status check that answers from work that advances.

The panel names the job by its kind, never reads 100 % while it runs, adopts a
job that is already running instead of submitting a second one, finds a running
job after a reload, and tells a job the server forgot (restart) from a status
check that does not answer. The scene reports what it did with a generated
file: loading, shown after a drawn frame, or failed with the cause.

Two gaps were found by the integration walk (I02) and closed:

* Between the answer to the submission and the first answer of the status
  check the panel held a job id and no record, and treated that as "nothing
  running": the button was free again. With a status check that did not answer
  it stayed free, and said nothing. A submitted job whose status was never read
  is now followed and busy (`jobFollowState`), and the card says that the job
  was submitted and, when it is so, that the status check is not answering.
* While a new submission was on its way the card showed the record it still
  held — "The server finished the job" of the generation BEFORE. That record
  is not shown over a new request; the card says the job is being submitted.

## A2 — Walk: ready before it shows a place or moves

### Reproduced (before)

* On entering, the readout showed `E +0 m N +0 m RL 0 m CH 2491 m`: the
  telemetry's initial zero vector read as a place.
* In a static walk of a mine with a ramp mesh and no development mesh, a body
  strafing at a level turnout left through the opening and fell: RL 158 → 63
  in 8 s.
* A Walk entered from 4D at day D returned to a 4D view of day 0.

### After

One entry has one state — preparing (which stage), ready, or failed (at which
stage, why) — decided by what happened: valid geometry mounted, the body
spawned, the physics world stepped with it. Never a waiting time.

Measured on L (seconds from the click to a ready entry; the readout shows
"No position yet" until then):

| entry | ready after s | first place shown |
| --- | ---: | --- |
| 3D, first entry (runtime chunk not loaded) | 1.25 | E −113 N +288 RL 303 CH 10 |
| 3D, entries 2 – 5 | 1.60 – 2.05 | the same |
| 4D, first walkable day (317.5) | 0.70 | the same |
| 4D, a middle day, entered while playing | 1.25 | the same |
| 4D, the last day (1095) | 1.95 | the same |

A new press of W for 2.5 s moved the body CH 10 → 21 and it stood still
1.2 s after the release (CH 23, unchanged later). A key held from before the
entry was ready moved nothing (the HUD asks for it to be released). At the
turnout of a ramp-only mine the same 8 s of strafing now end at RL 156 – 159
(the openings are closed and the HUD says only the ramp is walked). Returning
from Walk shows the day that was left: 317.5, 549.1 (the day playback had
reached when Walk was entered) and 1095.0.

A refused ramp mesh and a mesh that is not a ramp end the entry where it
stopped, with the reason, back in the view it was entered from with its
canvas; the first recovers on the next entry once the file loads, the second
says the mesh must be regenerated.

## A3 — production support is told before production is asked for

| orebody type | Longhole | Cut & Fill | Room & Pillar | design stages |
| --- | --- | --- | --- | --- |
| TABULAR (BASELINE, RANDOM_TABULAR) | supported | supported | supported | all |
| ELLIPSOID (RANDOM_ELLIPSOID) | closed | closed | closed | world; the legacy layout is TABULAR-only (rule 123) |
| WARPED_VEIN (RANDOM_WARPED_VEIN) | closed | closed | closed | world, layout, levels, network, capability graph, excavation |

"Closed" is one verdict per orebody type × method
(`GET /api/v1/mining/production-support`, and the scene's mining-method block
for the stored mine). `POST …/design/production` asks it first and answers
**422 `PRODUCTION_UNSUPPORTED_FOR_OREBODY`** with the production stage's own
detail, writing nothing.

**Compatibility.** Before: a WARPED_VEIN mine answered 422
`UNSUPPORTED_OREBODY_FOR_LEGACY_LAYOUT` (the refusal of a search production
never runs); an ELLIPSOID mine got as far as the plan and **stored a FAILED
production** (HTTP 200). Both now answer the 422 above and store nothing. A
client that read the stored FAILED payload of an ELLIPSOID mine reads the
typed refusal instead. The legacy layout routes keep their own refusal; a
reserved method keeps its typed FAILED payload.

## B1 — what the end day of a fill schedule is made of

`GET …/analysis/schedule-facts` reads the verified timeline back (nothing is
generated or rescheduled): first production, the last development day, the
last stoping / mucking / backfill / cure day, the chain of tasks whose days
add up to the duration, the fill cycles, and panel concurrency.

The precedence rules of `cut_fill.py` were held against the schedule they
produce. C1's orebody (120 panels), the product's own generator at each
declared limit:

| fill cycle | panels at a time | end day | preparation on the chain | cure on the chain | first preparations bound by the limit / by access | peak panels occupied / being stoped |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| per cut | 1 | 65,273.99 | 16,800 | 32,760 | 119 / 1 | 1 / 1 |
| per cut | 2 (stored, C1) | 32,833.14 | 8,400 | 16,380 | 118 / 2 | 2 / 2 |
| per cut | 3 | 22,047.11 | 5,600 | 10,948 | 117 / 3 | 3 / 2 |
| per cut | 4 | 16,654.10 | 4,200 | 8,232 | 116 / 4 | 4 / 3 |
| per panel and lift | 1 | 28,103.99 | 4,200 | 8,190 | 119 / 1 | 1 / 1 |
| per panel and lift | 2 (stored, C2) | 14,248.14 | 2,100 | 4,095 | 118 / 2 | 2 / 2 |
| per panel and lift | 3 | 9,636.11 | 1,400 | 2,737 | 117 / 3 | 3 / 3 |
| per panel and lift | 4 | 7,330.10 | 1,050 | 2,058 | 116 / 4 | 4 / 4 |

First production is day 394.83 and the last development day 1,017.19 in every
row: development overlaps production for 622 days and ends long before the
schedule does. The chain has no tie and no waiting (`gapDays` 0) and its parts
add up to the duration in every row.

One observation that is not a defect: on the small test mine production
STARTS later with one panel at a time (day 315.18) than with two (305.18) —
the first-ranked panel's access is completed later than the second-ranked
one's, and with one panel at a time the second must wait for the first. The
test therefore asserts that fewer panels never END sooner and never START
sooner, not that the first production day is the same.

**The 2,156-cut mine of the manual acceptance could not be examined.** It is a
private mine on Park's machine; nothing of it is in the repository or the
package. The mechanism it showed — a per-cut cycle whose preparation and cure
days, not its mining days, make up the end day — is the one measured above on
C1 (3,360 cuts). Status: **not verified on that mine**.

## B2 — two fill cycles on the same mine

`POST …/analysis/fill-cycle-comparison` generates the other fill cycle's
production plan and timeline in memory from the fixed inputs of the stored
mine, checks that the stored cycle through the same path reproduces the stored
files, checks that the two sides are the same mine item by item, and keeps
nothing.

| | C1 stored (per cut) | alternative (per panel and lift, 5 d, 60 m) | difference |
| --- | ---: | ---: | ---: |
| fill cycles | 3,360 | 840 | −2,520 |
| schedule end day | 32,833.14 | 14,248.14 | −18,585.00 |
| preparation days on the chain | 8,400 | 2,100 | −6,300 |
| cure days on the chain | 16,380 | 4,095 | −12,285 |
| planned mined tonnes | 6,436,147 | 6,436,147 | same cuts |
| backfill placed m³ | 2,298,624 | 2,298,624 | same cuts |
| Planning NPV (USD) | −160,741,259 | −134,186,791 | +26,554,467 |
| undiscounted net cashflow (USD) | | | +371,700,000 |
| fixed operating cost (USD) | | | −371,700,000 |

The NPV difference is reported in two parts that add up to it: +4,621,401 from
the discounted fixed operating cost of a shorter schedule and +21,933,066 from
the same revenue and other costs falling on other days. The undiscounted
difference is exactly the fixed cost of 18,585 days.

The alternative is the stored C2 (end 14,248.14, 840 cycles), and the reverse
comparison from C2 gives C1. A strike limit the panels exceed (10 m) is a
FAILED alternative with `FILL_CYCLE_STRIKE_LIMIT_EXCEEDED`; the stored side is
reported regardless. Comparing took 9.5 s (API) / 12.7 s (browser) on C1. The
84 files of the reference store had the same sizes, hashes and modification
times before and after.

## C — the ledger read at a day

### Reproduced (before)

The 4D results card showed the running total at the end of the last COMPLETE
30-day bucket. On the last day of a schedule that does not end on a bucket
boundary it never reached the mine totals:

| mine | card on the last day (USD) | ledger total (USD) | short by |
| --- | ---: | ---: | ---: |
| C1 | −615,314,060.43 | −615,497,493.73 | 183,433.30 |
| C2 | −243,552,132.20 | −243,797,493.73 | 245,361.53 |

The initial capital showed one bucket late. And the four charts had **no axes,
no grid, no tooltip and no current-day line at all**: they were handed to the
chart library inside a fragment, which the library's `react-is` (18) does not
recognise under React 19 (a fragment counts 0 axes, the same elements as
direct children count 1).

### After

`GET …/analysis/playback` stores each cumulative quantity as a piecewise-linear
function at its change points, from the same ledger entries the buckets are
made of (the bucketed answers of the four reference mines are byte-identical
to before). The card reads it AT the current day with a bisection
(`timeline/playbackSeries.ts`, the mirror of the backend's `value_at`).

* Day 0 of C1 and C2: cost USD 20,000,000, net −20,000,000. The last day: the
  mine totals above.
* "Up to day D" is kept apart from the whole schedule, which does not move.
* A value the backend did not send — no economics, no host-rock density — is
  said with its reason, never shown as 0.
* The charts share one numeric day axis; the current day is a line at its own
  position and the days after it are dimmed.

Measured on C1 (32,833 days, 1,095 buckets), the build before C2 against this
one:

| | before | after |
| --- | ---: | ---: |
| synchronous update of a day change (median of 60) | 107.6 ms | 1.5 ms |
| playback frame rate | 5.7 fps | 14.2 fps |
| requests for the mine while playing | 0 | 0 |

The playback answer of C1 is 2,631,546 bytes, read once per schedule and set
of assumptions; the bucketed time series is 748,030 bytes. (The top bar asks
the server whether it is alive every 15 s, whatever is on the screen; that is
the only request a playing schedule is accompanied by.)

One more defect was found by the integration walk (I08) and closed: the card's
reads were keyed by the schedule only. After the planning economics were saved
again the card showed the amounts of the assumptions BEFORE until the new
answer arrived, and an answer of the old assumptions that arrived late was
taken for the current one. The revision of the saved assumptions is now part
of the identity of both reads, and a playback that names another revision than
the one on screen shows no figure.

## The external check (directive §9)

`scripts/acceptance_abc_collect.py --store <reference store> --work <empty
dir> --output <file>` reads C1 and C2 from the store (read only; the store's
sizes, hashes and modification times are recorded before and after), generates
the two seed-42 mines in `--work`, and for the twelve days of C1 and C2 runs
the FRONTEND's lookup — an esbuild bundle of `playbackSeries.ts` as it is,
under Node — on the playback answer. It renders the 4D card for three
representative days and compares the text with the collected figures. It
computes no figure of its own and contains no expected value
(`tests/test_acceptance_abc_collect_script.py` holds that).

The package's `MineGen_AI_Acceptance_ABC_Check.py`, run from outside the
repository on the collected file: **"Values match for 4 schedules and 24 time
samples."** (reference file sha256 `2bbbf9d5…cc1100a526`, unmodified).

## Integration (directive §8)

| id | verdict | where it is held |
| --- | --- | --- |
| I01 | pass | `test_i01_i02_…` (mesh generated while 4D plays, 3D, last day, Walk, back) and `test_a2_walk_from_4d_…` |
| I02 | pass, after the two A1 gaps above | `test_i01_i02_…` (slow submission, unanswered status check, another mine, refused submission, retry) |
| I03 | pass | `test_a2_a_walk_entry_prepares_…`, `test_a2_a_walk_entry_whose_mesh_cannot_be_used_…` |
| I04 | pass | `test_a3_a_warped_vein_mine_…`; the three TABULAR methods by the existing demo, E1 and E2 browser tests |
| I05 | pass | `test_i05_i06_…` (compare, failed alternative, cancel, hand-over, Apply, regeneration) |
| I06 | pass | `test_i05_i06_…` (capacity comparison and experiments beside it; stored files and 4D unchanged) |
| I07 | pass | `test_i07_…`, `test_collector_…`, and the external check above |
| I08 | pass, after the economics identity above | `test_i08_…` |
| I09 | pass for Korean / English, 1280 and 1100 px wide, local production bundle, no other host | `test_i09_…`. **Codespaces forwarded address: not run here — waits for Park's acceptance** |
| I10 | pass | the FULL gates on the final commit (backend, frontend, browser) |

The tests are in `backend/tests/test_shell_e2e.py`, the one file the required
browser gate runs; they build their own small mines and need no attachment.

## The independent review of PR #73 (R1 – R4)

The review of the first head of the PR (`815c92c`) held it on four findings.
Each was reproduced by a test on that code before anything was changed; the
figures in the "before" column are what those tests observed.

| finding | before | after |
| --- | --- | --- |
| **R1** the 4D day field | The field shows one decimal. A visit WITHOUT typing wrote the shown text back as the day: day 450.26 became 450.3, and the review's case — the last day 1095.0377… of mine L — became day 1095.0, a day before the end, with the cumulative net cashflow USD 754.56 off the ledger total. Escape confirmed the day it was meant to drop (450 → 650). | A day is written only when one was typed and confirmed — by Enter, or by leaving the field — and once. A visit without typing and Escape write nothing; the last day stays the schedule's own end and the card equals the ledger total. |
| **R2** a comparison left behind | Leaving the Schedule tab while a comparison was on its way aborted the request and told the store nothing: back on the tab it still read "Comparing…", the button closed, for good (until Cancel). | Cancel, leaving the tab, leaving the mine and the request's own aborted promise are ONE clean-up, by the request's number and mine. Back on the tab nothing is pending, the typed numbers are there, and it is asked again at once; a clean-up that arrives late clears nothing of a newer request. |
| **R3** the same comparison computed twice | Every request ran the engines: three identical requests asked together reached the engine three times. (The review measured about 32 s for one C1 comparison in its environment.) | Requests for the same question — mine, every observed file revision with the economics, normalized alternative — share ONE computation while it runs; nothing is kept when it ends. A failure fails everyone who waited and is retried by asking again; another alternative and other files are computed for themselves. |
| **R4** a boolean as a number of days | `{"preparationDaysPerCycle": true}` was taken for 1.0 (and `"5"` for 5.0), generated and answered 200. | A `PANEL_LIFT_V2` number is a finite positive JSON number, whole or fractional; `true`, `false`, `null`, a missing field, `0`, a negative number and a text are 422 before the engine. `5` / `60` are accepted as before; `PER_CUT_V1` is unchanged. |

No engineering calculation changed: the schedule solver, the fill-cycle
contracts, the ledger and the comparison's two guards are what they were, and
the external check gives the same answer on the new head (4 schedules, 24
time samples).

One observation outside the four findings, NOT changed here: the scenario
document's own `fillCycle` (E1, `core/models.py::CutFillFillCycle`) has the
leniency R4 found in the comparison request — a scenario written with
`"preparationDaysPerCycle": true` is stored as 1.0. It is a contract of
stored documents on main and was left for a decision of its own.

## The manual acceptance of `8ce132e` — held, and what was fixed (A2, R3)

The manual acceptance did not pass: on the user's screen Walk stopped at
"Placing the body at the start point". The independent reproduction named the
cause, and the review's R3 had a second half. Both were reproduced here by a
test on the code as it was before anything was changed.

### A2 — Walk on the development server

| | development server (`npm run dev`, React StrictMode) | production bundle |
| --- | --- | --- |
| before (`3edd53b`, E1 L, 3D → Walk) | not ready after 30 s, stage `SPAWN`, **1,624 page errors**, the first: `Cannot read properties of undefined (reading 'computeColliderMovement')` | ready, moves (this is what every Walk test ran on) |
| before, the new browser test | `Walk was not ready after 120 s on the dev bundle; stage = SPAWN; 7155 page error(s)` | — |
| after (E1 L, 3D → Walk, two runs / one run) | ready after 4.6 s and 4.8 s, **0 page errors**, W for 2.5 s: CH 10 → 43 m and 10 → 42 m | ready after 3.9 s, 0 page errors, CH 10 → 40 m |

The cause is the one the follow-up report names. `WalkthroughPlayer` made the
Rapier character controller while it rendered (`useMemo`) and gave it back in
the cleanup of a separate effect. StrictMode sets up, cleans up and sets up
again the effects of a component that mounts: the cleanup gave the controller
back, the second setup made none, and every physics step called a controller
that was gone. The step counter behind "ready" is advanced at the end of a
step, so it never advanced. The production bundle has no second pass — and
every Walk test ran on the production bundle, which is why the gate was green.

What changed (`frontend/src/walkthrough/characterController.ts`,
`WalkthroughPlayer.tsx`):

* **One owner.** One function makes the controller and returns what gives
  THAT controller back; it is the whole body of one effect. Nothing of the
  physics engine is made while a component renders. StrictMode is kept.
* **Ready by what exists and happened.** The controller of this mount, the
  body, its collider and the key listeners exist; that controller computed
  two real steps; the position is finite; and the frame put the camera
  within the view's reach of the body's eye. Never a waiting time.
* **A step that throws stops the body, once.** The physics step and the
  frame run under one guard: the first exception is written to the console
  with its stack and reported to the entry (`PHYSICS_FAILED`, with the stage
  and the browser's own words), nothing is stepped after it, and Walk is left
  for the view it came from with "Try Walk again" and "Dismiss". Checked by
  making the step throw on the development server (a temporary edit, not
  committed): the notice read "Walk could not be started … It stopped at this
  step: Placing the body at the start point … physics step: injected …", with
  0 page errors instead of an error per step.
* **Counted.** The number of live controllers is shown on the view switcher
  (`data-walk-controllers`): 1 while a body is in Walk — through every mode
  change and re-entry — and 0 outside it.

The browser test runs on BOTH the development server and the production
bundle (92 s and 84 s on the development machine). It was run on the
development server against the code before the fix first, and failed as
quoted above.

### R3 — different comparisons entered the engines together

The first fix made IDENTICAL requests share one computation. Requests for
different alternatives — preparation days 4, 5 and 6 of one mine — still all
entered the engines at the same moment; the reproduction test failed on that
code at "N different comparisons of one mine were in the engine at once".

Now the comparison is a limited path (`services/shared_computation.py`): one
comparison of a mine at a time and two in the process (the size of the design
job pool), in the order of arrival; eight may wait, a ninth is refused at
once (429 `FILL_CYCLE_COMPARISON_BUSY`). A request whose client went away is
taken off: a comparison that has not started gives its turn up, one that is
running stops before its next stage, and one that another request still
waits for is computed to its end. The engines were given a checkpoint to call
between their stages and nothing else: the numbers of a comparison that is
not given up are what they were (the external check is unchanged).

Measured over HTTP on the reference mine C1 (this environment; one comparison
alone took 12.2 s):

| asked | answered |
| --- | --- |
| preparation days 4, 5 and 6, within 0.6 s of each other | after 13.5 s, 24.1 s and 34.9 s — one after the other, each with its own answer (end day −19,005 / −18,585 / −18,165 days) |
| one alternative whose client gave up after 2.0 s, then another alternative | the second after 12.6 s: it did not wait for the abandoned one to run to its end |

Why not the design job service: a comparison writes nothing and has no
record, and a mine's job slot is what a regeneration of that mine needs — a
read-only comparison does not take it. The limit is the same size, and the
path is its own.

### Not part of this change

The fill sequence (extraction order, fill order, curing and what may be
opened meanwhile) and the 4D display of a cut's states are the subject of the
follow-up report's sections 3 and 4. They are a later, independent PR;
nothing of them is implemented here. The stored schedules are unchanged.

## Not verified

* The development server on a Codespaces forwarded port (5173): the
  development-server results above are of a local Vite server in this
  environment, with headless Chromium and software GL.
* The 2,156-cut mine of the manual acceptance (private; see B1).
* A Codespaces browser session on the forwarded address (I09, and the final
  acceptance walk of the directive).
* Frame rates and entry times on hardware GL.

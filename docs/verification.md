# Verification (VA-01 — Verification Acceleration)

`FAST LOOP, FULL CONFIDENCE.` Verification is tiered so that the developer
inner loop and the Claude-visible output shrink while the authoritative
release evidence keeps its full scope. VA-01 changed **verification
infrastructure only**: no production geometry, ranking, threshold, golden
expectation or hard gate moved (`git diff main -- backend/src` is empty).

## Baseline profile (VA0, main 96bc576, 558 tests)

Measured with `pytest --durations=50 --junitxml` plus a counting plugin that
attributed every `realize_scenario` / `generate_world` / `LayoutV2Search.run`
call to the test that triggered it (raw data: `.verification/baseline-*`,
`upstream-counts.json`; not committed).

| quantity | value |
|---|---|
| backend full pytest wall | 1 779 s (29.7 min); sum of test times 1 749.7 s |
| frontend full gate wall | 55 s |
| top 20 slowest tests | 1 205 s = **68.9 %** |
| tests ≥ 8 s | 50 tests = 1 582 s = 90.4 %; the other 508 tests = 167.6 s |
| layout searches | 42 calls = 955 s = **54.6 %** (34 tests) |
| WARPED-301 clean search | **12 runs = 745 s = 42.6 %** across 10 tests in 5 modules |
| small-TABULAR search / TABULAR-REFERENCE / WARPED-307 | 24 runs 104 s / 4 runs 59 s / 2 runs 48 s |
| `generate_world` calls | 206 (small TABULAR 112, "Untitled" TABULAR 57, WARPED-301 11) |

Category share: golden smoke 22.0 %, API E2E 31.0 %, layout-search
units/integration 35.3 %, everything else 11.8 %.

**Bottleneck type: A+B.** A (a few heavy tests) dominates; B (the same
WARPED-301 default-configuration search repeated) is material. Of the 12
WARPED-301 searches, 7 used the identical default configuration; the rest
differ in configuration (IRREGULAR access reach, clearance-consistency buffer
12 m ×3) or intentionally re-run to prove cross-instance determinism.

## Measured tier runtimes (same machine, uncontended, at VA-01 delivery)

| tier | wall | tests |
|---|---|---|
| FAST | 190 s | 491 passed (7 Claude-visible lines on success) |
| FEATURE | 424 s | 496 passed — three clean WARPED-301 canaries (~212 s) dominate; above the 5-min advisory, kept for coverage |
| old FULL (baseline) | 1 779 s pytest + 55 s frontend | 558 passed |
| new FULL | see the VA-01 delivery report (same-HEAD old/new equivalence run) | unfiltered |

## Tiers

| tier | command | what runs | authority |
|---|---|---|---|
| FAST | `python scripts/verify.py fast` | ruff check, ruff format --check, mypy, `pytest -m "not slow and not golden and not survey and not e2e and not legacy_regression and not benchmark"` (491 / 564 tests) incl. the cached canaries | development acceleration |
| FEATURE | `python scripts/verify.py feature` | FAST ∪ `canary` (clean TABULAR-REFERENCE / WARPED-301 pipelines, cached-fixture freshness) | milestone / atomic-commit gate |
| FULL | `python scripts/verify.py full [--backend-only] [--closeout] [--legacy]` | every gate of the old CI: ruff, format, mypy, **pytest UNFILTERED**, frontend typecheck / lint / prettier / vitest / build, plus the mechanical coverage proof; `--closeout` adds the layout-v2 golden regeneration + compare, the 32-seed survey and the screen audit as compact summaries (`golden-summary.json`); `--legacy` the 22-case legacy suite | merge evidence for its exact HEAD |
| BENCHMARK | `python scripts/verify.py benchmark` | `scripts/benchmark_reference_cases.py` stage split for TABULAR-REFERENCE and WARPED-301 → `runtime-summary.json` | observation only — never a correctness gate |

`python scripts/verify.py collect-full` prints and stores the coverage
invariants (`collection-coverage.json`, `collect-all.txt`,
`collect-fast.txt`, `collect-excluded.txt`).

## Markers

Registered in `backend/pyproject.toml` under `--strict-markers` (an unknown
marker is a collection error). Assignment is central, in
`backend/tests/conftest.py::pytest_collection_modifyitems`, from three explicit
tables so the tiering is one auditable place:

* `MODULE_MARKERS` — whole modules (`test_layout_v2_golden_smoke`,
  `test_warped_vein_golden_smoke` → `golden`; `test_layout_v2_api` → `e2e`).
* `TEST_MARKERS` — individual tests by function name (legacy golden smoke →
  `golden` + `legacy_regression`; API lifecycle / invalidation chains and the
  restart E2E → `e2e`; Hybrid-A* chains, exhaustive diagnostics, WARPED-307
  and cross-instance determinism → `slow`).
* `EXPENSIVE_FIXTURES` — any test whose fixture closure requests the shared
  WARPED-301 fixtures is `slow` mechanically, so FAST can never pay for the
  60 s fixture through an unmarked consumer.
* `CANARY_NODEID_SUFFIXES` — the clean representative detectors (`canary`,
  additive).

Marker semantics: `slow` high cost / low inner-loop value; `golden` locked
contract or metric comparison; `survey` multi-seed deterministic survey;
`e2e` clean pipeline integration; `legacy_regression` locked historical
Hybrid-A* suite; `benchmark` runtime observation; `canary` representative
scenario regression detector. Every marked test is in FULL.

## Shared deterministic fixtures (session scope)

`warped_301` / `warped_301_search` in `tests/conftest.py` build the DEFAULT
WARPED-301 world and search once per process and are consumed by
`test_layout_v2`, `test_curved_levels` and `test_level_access` (12 → 10 clean
WARPED-301 searches in FULL). They are READ-ONLY: a content fingerprint
(terrain, rock-quality field, orebody bounds; winner, shortlist, candidate
statuses and scores) is taken at creation and re-asserted at session
teardown — a leaking test fails the run by name. Tests that change the
configuration keep their own clean runs; the cross-instance determinism test
keeps its intentional second search. Small-TABULAR module fixtures were left
alone (sharing gains < 10 s).

## Cached verification fixtures

`backend/tests/fixtures/verification/*.json`, written only by
`scripts/generate_verification_fixtures.py`, never edited by hand. Metadata:
`fixtureVersion`, `schemaVersion`, `scenarioPreset`, `seed`, `faultCount`,
`sourceStage`, `generatedFromGitSha`, `upstreamFingerprint` (content hash of
the upstream contract — candidate id, ramp centerlines, access terminals,
anchor chainages — so a new commit does not invalidate a fixture whose
upstream did not change).

* `tabular_small_selected` — the small TABULAR selected layout (Effective
  Ramp + level accesses). FAST canary: cached selection → level development
  (rule 43) → MineNetwork. For an analytic body the candidate policy IS the
  exact world policy, so the cached chain runs under the service's own
  certification.
* `warped_301_sections` — WARPED-301 section(z) geometry + footwall / offset
  traces under the world policy (no search). FAST canary pins the summary.

Regenerated at hardening PR-2 C5 (the cached small-scenario document gains
the optional `hostRockDensity` key); both `upstreamFingerprint` values are
unchanged (tabular `81b6930a85ad…`, warped `e092723fd7a1…`) and a clean
regeneration from the C4 HEAD is identical apart from the minted scenario id
and the new key.

Freshness (`tests/test_verification_fixtures_fresh.py`, `canary` — and,
being cheap, also collected by FAST): the same artifacts are regenerated
CLEANLY and the fingerprint compared; a mismatch fails with `STALE VERIFICATION FIXTURE … regeneration
required` — the clean result stands, the fixture is never rewritten
automatically. A curved-level FAST canary with the candidate-specific refined
policy is NOT cached: rule 172 reconstructs that policy from the search
context, so it stays a clean FEATURE canary.

## Output policy

Success prints only `PASS name (elapsed)`, counts and the summary line;
failure prints the failed step, the failed test ids, the first actionable
traceback and the log path. The one gate that is said WHILE it runs is the
browser e2e (`pytest-e2e`): a line when a test starts, a line when it ends,
each with the seconds since the gate started — see "The browser e2e job: its
time limit and what it prints". Everything else lives in `backend/.verification/`
(git-ignored): `<mode>-<step>.log`, `<mode>-pytest.xml`,
`verification-summary.json` (`mode`, `gitHead`, `gitDirty`, `elapsedSeconds`,
`fullAuthority`, `authority`, `sourceIdentity`, `ci`, backend / frontend gate
statuses and counts, steps, failed tests), `golden-summary.json`,
`survey-detail.json`, `runtime-summary.json`.

## Module boundaries and the evaluation boundary (A1 · A2, rules 235 – 236)

Nothing here is a separate gate: every test below is collected by the
existing tiers, and no marker, lint rule or authority rule changed.

| what | where | tier |
|---|---|---|
| backend import graph, owners, BE-01 … BE-05, cycles, write authority, EV-01, the real evaluation entry (A2-12); a call resolved through aliases and the `__all__` of the entry (PR #68 review R2, R4) | `backend/tests/test_module_boundaries.py` | FAST |
| what an `EvaluationSnapshot` guarantees, in memory; a provenance that is not the record of the inputs is refused (R1) | `backend/tests/test_evaluation_contract.py` | FAST |
| the baseline comparison's own rules | `backend/tests/test_a2_api_baseline_script.py` | FAST |
| every read-only analysis request against the files of real mines (A1-09) | `backend/tests/test_read_only_requests.py` | FULL (`e2e`) |
| capture, fixed inputs and the live requests on real mines (A2-01 … A2-11); the six mines restored, mixed pairwise and with one thing moved (R1) | `backend/tests/test_evaluation_snapshot.py` | FULL (`e2e`) |
| frontend import graph, FE-00 … FE-03; what a comparison may not do, from the syntax tree (R3) | `frontend/src/moduleBoundaries.test.ts` | FULL frontend (Vitest) — NOT part of FAST |

```bash
# repository root, pinned environments
(cd backend && python -m pytest -q tests/test_module_boundaries.py tests/test_no_raw_artifact_reads.py \
    tests/test_publication.py tests/test_adapters_core.py)
(cd frontend && npx vitest run src/moduleBoundaries.test.ts src/entryChunk.test.ts \
    src/components/panels/analysisIsolation.test.ts)
(cd backend && python -m pytest -q tests/test_evaluation_contract.py tests/test_evaluation_snapshot.py \
    tests/test_read_only_requests.py tests/test_analysis_api.py tests/test_capacity_api.py \
    tests/test_fill_cycle_e2e.py)

# the sorted evidence of a scan, outside the repository
python backend/tests/module_boundary_support.py --report "$OUT/backend.json"
(cd frontend && MODULE_BOUNDARIES_REPORT="$OUT/frontend.json" npx vitest run src/moduleBoundaries.test.ts)

# the existing what-if / sensitivity API before and after a change: the same
# command at both commits, on the reference mines of scripts/e2_compare_capacity.py
python scripts/a2_api_baseline.py collect --store "$E2_RUN/store" --output-dir "$OUT/parent" --measure
python scripts/a2_api_baseline.py collect --store "$E2_RUN/store" --output-dir "$OUT/final" --measure
python scripts/a2_api_baseline.py compare "$OUT/parent" "$OUT/final"      # exit 0 = EQUAL
```

The boundary scans read source text only (no network, no mine, no
application start) and write nothing unless `--report` /
`MODULE_BOUNDARIES_REPORT` names a path. The mines of the two `e2e` modules
are one session fixture (`evaluation_mines`, `tests/evaluation_support.py`):
six small mines built through the API on first use, never changed — a test
that changes a file works on a copy that keeps every modification time — and
compared with their built state when the session ends.

## Experiments (Phase 24 PR 1, rule 237)

No new gate, marker or authority rule: every test below is collected by the
existing tiers. Acceptance IDs (A01 … A05, B01 … B06) are in the test names.

| what | where | tier |
|---|---|---|
| a definition: the nine factors, numbers as written, axes right-most fastest, one baseline that is never added, duplicates, the limit before the product, case identity (pinned), request digest | `backend/tests/test_experiment_definitions.py` | FAST |
| a run: state, order of publication, cancel against the final record in one lock, counts, differences, a case that cannot be evaluated, a store that fails (an in-memory store; no mine) | `backend/tests/test_experiment_runner.py` | FAST |
| the store: every write below the root, identifiers, symbolic and hard links (written and read), once, whole or not at all, READ ≠ TRUST, request keys, one owner process, the engine commit | `backend/tests/test_experiment_store.py` | FAST |
| who may import and write what (A05, static): the real package, nine planted imports, a write outside the table, and what the scan does not follow | `backend/tests/test_module_boundaries.py::test_a05_*` | FAST |
| the 40-evaluation comparison's own rules, on the fixture that needs no attachment | `backend/tests/test_phase24_reference_script.py` | FAST |
| A01 … A05 through the API on real mines: define, run, restart, open, run again; assumptions re-saved / changed / removed; refusals that keep nothing; kept inputs that are not what was kept; the write watch and its leaking control | `backend/tests/test_experiments_api.py` | FULL (`e2e`) |
| B01 … B06 through the API: 3 × 3 and the economics control on four mines against the live single route and the base-commit fixture; refusals, keys, eight concurrent requests; cancel waiting / running / at the last result / after the end; statuses; recovery; no space, a failed publication, shared inputs, the original mine during a run | `backend/tests/test_experiment_runs_api.py` | FULL (`e2e`) |
| real server processes: a second process opens and re-runs what the first kept; the process killed (`SIGKILL`) right after a run is registered, after the third result, before and after the final record; a second process while the first owns the store; 69-01 — two first requests of a process at once on a data directory that never held an experiment (in an interpreter of its own with the interleaving steered, `tests/experiment_cold_child.py`, and through a real server with nothing steered) | `backend/tests/test_experiment_process.py` | FULL (`e2e`) |
| PR #69 review, without a mine: 69-01 one service for eight concurrent first callers and the lock back on close; 69-02 an experiment and the capture it names (another mine, another revision, a second capture of equal content); 69-03 a stored definition verified again (fourteen edits a schema accepts), the run's own copy, a result against its case; 69-04 the contract and the engine commit; the budget in the evaluation and in a run (inclusive limit, refused before the ledger exists, the run goes on, the run budget shared, the cancellation point) | `backend/tests/test_experiment_integrity.py` | FAST |
| PR #69 review on real mines through the API — the reviewer's four mutations and more: no SAME / OK on a cross-linked capture, a run and a retry refused with zero evaluations and nothing written, old runs readable as their own; a changed definition; a run record, a result and a final record that are not what was registered; a contract this build does not evaluate, another engine commit; a schedule-rate factor under a run budget beside the live what-if | `backend/tests/test_experiment_records_api.py` | FULL (`e2e`) |

```bash
# repository root, pinned environment
(cd backend && python -m pytest tests/test_experiment_definitions.py tests/test_experiment_runner.py \
    tests/test_experiment_store.py tests/test_experiment_integrity.py tests/test_phase24_reference_script.py \
    tests/test_module_boundaries.py tests/test_publication.py tests/test_no_raw_artifact_reads.py)
(cd backend && python -m pytest tests/test_experiments_api.py tests/test_experiment_runs_api.py \
    tests/test_experiment_records_api.py tests/test_experiment_process.py)   # real mines and real processes, about two and a half minutes

# the 40 reference evaluations (four mines × (3 × 3 + one economics control)) on the
# reference mines of scripts/e2_compare_capacity.py — never written: every request is on a copy
python scripts/phase24_reference.py single      --store "$E2_RUN/store" --output "$OUT/single.json"   # any commit
python scripts/phase24_reference.py experiments --store "$E2_RUN/store" --output "$OUT/exp.json"      # a commit with Phase 24
python scripts/phase24_reference.py compare  "$OUT/single.json" "$OUT/exp.json"    # exit 0 = EQUAL, exactly
python scripts/phase24_reference.py table    "$OUT/exp.json"                       # the three evaluations the directive prints
python scripts/phase24_reference.py selftest "$OUT/single.json"                    # the comparison must fail on what it is for
python scripts/phase24_reference.py reference "$OUT/exp.json" path/to/MineGen_AI_Phase24_Reference.json
```

`single` at the base commit is run with that commit's `backend/src` on
`PYTHONPATH` (the script reads the application; it is not part of it). The
small fixture `backend/tests/fixtures/phase24/session_reference.json` is the
same 40 evaluations on the four SESSION mines, collected through the existing
single route at the base commit `6780472` before any Phase 24 code existed;
`test_b01_*` holds every experiment result against it (numbers within relative
1e-9 or absolute 1e-6, everything else exactly) and against the live single
route of the same process (exactly). It is never regenerated from the output
of the code it checks.

## Design experiments and the experiment workspace (Phase 24 PR 2, rule 238)

The directive's twelve acceptance items, where each is proved, and in which tier.

| item | what is proved | where | tier |
| --- | --- | --- | --- |
| C01 | two candidates alone, in order, reversed and with the baseline exchanged: every field of the two outcomes the same, the case ids the same, the difference's sign turned | `backend/tests/test_experiment_design_api.py` (`test_c01_…`), `backend/tests/test_experiment_design.py` | FULL (`e2e`), FAST |
| C02 | an old revision, another mine, a duplicate, an uncertified, an unsupported or a missing candidate, a file replaced during the capture: refused with the reason, nothing kept, the winner never used instead | `test_c02_…` (three tests) | FULL |
| C03 | the first candidate fails and the second is what it is alone; a cancellation between two stages; a process killed between two stages and the store taken over; no room to work in | `test_c03_…`, `backend/tests/test_experiment_process.py` (`test_c03_a_design_run_killed_between_two_stages_…`) | FULL |
| C04 | the kept inputs design the candidates again after the mine was changed or deleted; a store written by the PR #69 code is read, answered and run again byte for byte | `test_c04_…`, `backend/tests/test_experiment_pr69_records.py` (+ `tests/fixtures/phase24/pr69`) | FULL, FAST |
| C05 | two mines with the same candidate names; a cross reference, a changed definition, another procedure, a retry of another parent: the 69-01 … 69-04 checks hold for the new kind, a run that is wrongly connected evaluates nothing | `test_c05_…`, the PR #69 experiment tests unchanged | FULL |
| C06 | the mine is used while its candidates are designed: paths, sizes, `mtime_ns`, hashes, catalogue ranking, winner, selection and active ramp unchanged; no write outside the experiment root and the work root; the watch catches a write aimed at the mine | `test_c06_…` (two tests) | FULL |
| D01 | both kinds defined in a browser; the history; the experiment read back in a new browser with no mine open — GET requests only, not one stored byte moved | `backend/tests/test_shell_e2e.py` (`test_d01_d03_d04_…`, `test_d01_d02_…`), `test_d01_a_design_experiment_is_opened_again_…` | e2e gate, FULL |
| D02 | the same key is one experiment when two requests arrive together and when an answer is lost; two clicks are one run; stop accepted is not CANCELLED; a late answer for one run is never shown for another; A → B → A; an ended run is not asked for again | `test_d02_the_same_request_key_…`, `test_d01_d03_d04_…`, `test_d01_d02_…` | FULL, e2e gate |
| D03 | sort, filter, selection, grid, scatter, IRR not defined, a baseline without numbers: table, plot and detail agree; a selection never moves the baseline; not defined is not 0 | `frontend/src/experiments/*.test.ts(x)`, `test_d01_d03_d04_…` | frontend, e2e gate |
| D04 | CSV and JSON saved from the browser, parsed by ordinary parsers and held against the API; the four ended states, the reasons, units, raw values and order; refused while running | `test_d04_a_design_run_is_exported_…`, `backend/tests/test_experiment_design.py` (export), `test_d01_d03_d04_…`, `test_d01_d02_…` | FULL, FAST, e2e gate |
| D05 | Korean (the bundle's default) and English; 1440 × 900, 1280 × 720 and narrower; the keyboard alone; a long identifier copied whole; every other origin blocked; the experiment chunk not loaded with the page | `test_d05_d06_…` (production bundle), `frontend/src/experiments/views.test.tsx` | e2e gate, frontend |
| D06 | a hundred rows; leaving the tab and the Analysis step and coming back while a design runs; design experiments switched off; the earlier browser tests unchanged | `test_d05_d06_…`, `test_d06_design_experiments_switched_off_…`, the whole of `test_shell_e2e.py` | e2e gate, FULL |

Frontend (`cd frontend && npm test`): `experiments/model.test.ts`,
`draft.test.ts`, `readouts.test.ts`, `views.test.tsx` and
`components/panels/ExperimentsMount.test.tsx` render the pure bodies from
`experiments/experiments.fixture.json` — answers of the real service on the
small test mine, never edited by hand — and from copies of it put into each
state of the directive's state table. `moduleBoundaries.test.ts` holds the
one mount, the one new dynamic import and the three requests the workspace
may make.

**The reference (40 + 2).** The reference file is given from outside the
program; it is never written by a script of this repository and never
committed. Its 40 what-if rows are checked by the PR 1 commands above. Its two
design cases need a real isolated run:

```bash
python scripts/phase24_reference.py design --store "$E2_RUN/store" --output "$OUT/design.json"
python scripts/phase24_reference.py design-reference "$OUT/design.json" "$REF"   # verdict EQUAL
python scripts/phase24_reference.py design-selftest  "$OUT/design.json" "$REF"   # every planted change noticed
```

`design` runs the two candidates three times (in order, reversed, baseline
exchanged) and records that the source store did not change. Outcomes are
held against the reference with a relative tolerance of 1e-9 or an absolute
one of 1e-6; identifiers, units, order, states, reasons, booleans and nulls
exactly. The difference a run stored is held EXACTLY against that run's own
stored outcomes. `design-selftest` changes the collected run and the reference
in turn (a value, a state, a missing candidate, two candidates exchanged, a
baseline moved) and passes only if every change is noticed.

## Objectives of an ended run (Phase 24E, rule 239)

No new gate, marker or authority rule. The directive's ten acceptance items,
where each is proved, and in which tier:

| item | what is proved | where | tier |
| --- | --- | --- | --- |
| E01 | X days `MIN`, Y NPV `MAX`, A(10,100) B(10,100) C(11,99) D(9,90) E(12,110): A · B · D · E are not dominated, C names BOTH rows that dominate it, two rows at one place are both kept | `backend/tests/test_experiment_objectives.py` (`test_e01_…`) | FAST |
| E02 | minimum NPV 100 and maximum day 10 together: A and B alone are eligible, C says both conditions it is outside of, nothing is "without data"; one condition alone; a condition of 0 | `test_e02_…` | FAST |
| E03 | 100.001 against 100.002 on one day, one value on two days, one objective fixed, all equal, X and Y exchanged, every order of the rows, two candidates with either as the baseline: decided on the stored numbers, the sets of ids the same; and the decision agrees with one written another way | `test_e03_…` (seven tests) | FAST |
| E04 | a negative NPV and an NPV of 0, a rate of 0 / `NOT_DEFINED` / `NOT_CONFIGURED`, a number only a condition needs, 0 · 1 · 2 comparable cases, a text / a boolean / NaN / an infinity / a whole number beyond every double where a number is stored: units, reasons and the order UNAVAILABLE → OUTSIDE → ELIGIBLE; a missing IRR changes nothing while IRR is not asked about. From the DISK as well: a stored result that holds a text or a boolean where a number is stored is a DAMAGED row in the comparison, the run and both exports — and a number written as a whole number is the number | `test_e04_…` (seven tests), `test_experiment_objectives_api.py` `test_e04_a_text_or_a_boolean_…`, `test_e04_a_number_written_as_a_whole_number_…` | FAST |
| E05 | the four ways a run ends, a run that has not ended, a damaged result and a damaged baseline, a run record / a final record that is not what was registered, a run asked for under another experiment, an experiment record that changed, a contract this build does not read, a capture that cannot be read: each is the answer of the table in `docs/api.md`; a wrongly connected run makes no plot and no file | `backend/tests/test_experiment_objectives_api.py` (`test_e05_…`, ten tests) | FAST (an in-memory store, no mine) |
| E06 | the records the PR #69 code wrote; both kinds of run; nine cases and all six questions of the reference; the mine deleted or another in its place; design experiments switched off (a stored design run is answered, a new one stays refused); a retry beside the run it retries — and not one stored byte moves, nothing is evaluated | `test_e06_…` (six tests), `test_asking_…`, `test_the_frontend_fixture_is_what_the_backend_answers` | FAST |
| E07 | a filter that hides the dominators (the detail still names every one), a point / a row / the detail are one case (the points stay in the order of the run whatever is selected), an axis tick labelled with the value it stands at, cases at one place, a hundred cases, two answers arriving in the wrong order, a run switched while an answer is on its way, a refused answer: nothing of another run or another question is shown, selected or saved | `frontend/src/experiments/objectives.test.ts`, `objectivesView.test.tsx`; `backend/tests/test_shell_e2e.py::test_e07_e08_…` | frontend, e2e gate |
| E08 | the analysis JSON saved in a real browser is the server's answer byte for byte, read by an ordinary parser and held against the API (conditions, units, raw values, order, dominance) and against the run's own CSV and JSON export, which are what they were; an INSUFFICIENT answer is saved as such | `test_e07_e08_…` | e2e gate |
| E09 | Korean (the bundle's default) and English, the keyboard alone (the pair opens, takes the focus and gives it back; a view come back to with a pair open takes none; a pair whose opener was filtered away gives it to something still on the page), 1900 / 1440 × 900 / 1280 × 720 without a sideways scroll, every other origin blocked, a hundred cases with 99 dominators listed; then Overview, Layouts, 4D and a walked demo in the same page, and the objectives opened again; a run started with the view open closes it, and when that run ends nothing opens or asks by itself | `backend/tests/test_shell_e2e.py::test_e09_…` (production bundle), `objectivesView.test.tsx` ("Korean") | e2e gate, frontend |
| E10 | the 54 answers of the reference on real mines, and the tool's own test on copies of the answers: fourteen planted changes are each noticed (the X and the Y direction turned round, an answer missing, a comparable case missing, two cases taken for each other, a dominator dropped, READY answered as INSUFFICIENT, one case alone judged, a case outside a condition compared, another reason, a case without data counted as left out by a condition, the baseline moved, the order changed, a stored number changed beyond the tolerance) and a fifteenth — a number changed WITHIN the tolerance — is not | `python scripts/phase24_objectives_reference.py` (below); its rules without a mine: `backend/tests/test_phase24_objectives_reference_script.py` | manual (real mines); FAST |

The two findings of the independent review of PR #71 (hardening plan §27.9),
each proved where it failed before the fix:

| finding | what is proved | where | tier |
| --- | --- | --- | --- |
| 71-01 | a bound is judged as it is TYPED, before it is given one spelling: `1e-400`, `-1e-400`, `-2e-324` (and six more) are a problem for both bounds and never the condition `0`; `0`, `-0`, `-0.0e-400` are; with `0` applied such a text is not "the same question" (the form is dirty, nothing is saved) | `frontend/src/experiments/objectives.test.ts` ("a bound written as a number that is not 0 …"), `objectivesView.test.tsx` ("a bound too small to be told from 0 …") | frontend |
| 71-01 | in a real browser on the production bundle: the review's own steps (a day bound applied, then `-1e-400`, then `1e-400`, also with `0` applied; the same for the NPV bound) — the problem is said beside the field, neither the button nor Enter sends a request, the earlier answer is called the earlier one and is not saved; every request URL the page sent is held, and the saved file of the bound `0` and of `-25.5` is the server's answer byte for byte with that bound and its unit | `backend/tests/test_shell_e2e.py` (`test_review_71_…`) | e2e |
| 71-02 | what in a question is an amount (`ObjectivesQuery.amounts`); without a currency no amount and no bound on one is stated by the pure module, with one every such question is answered (0 and a bound below zero are bounds); amounts whose currency nothing establishes are not stated | `backend/tests/test_experiment_objectives.py` (`test_71_02_…`, three tests) | FAST |
| 71-02 | a run of EITHER kind registered on a capture without assumptions, stored by the real store and runner and evaluated by the real evaluation: it stores no amount and the reason; five questions that name no amount are answered with no currency, held against the decision written in the test; eleven that name one are 409 `ECONOMICS_NOT_CONFIGURED` with `amounts[]`, nothing evaluated or written, the run and both exports as before; the control with a currency answers all sixteen; amounts under a capture that names no currency are `CURRENCY_NOT_ESTABLISHED` for every question | `backend/tests/test_experiment_objectives_api.py` (`test_71_02_…`, 16 tests) | FAST |
| 71-02 | a REAL capture: one mine captured with its assumptions (the control) and again with `economics.json` gone, the two cases of the review run by the service each time — six questions refused without assumptions and answered in USD with them, schedule and rate questions answered, nothing evaluated, the mine and the store unchanged | `backend/tests/test_experiments_api.py` (`test_review_71_02_…`) | e2e (pytest-full) |
| 71-02 | in a real browser on the production bundle, on a mine made without assumptions through the API: the default question is refused with the cause and the way on in Korean and in English (never "no value"); two schedule objectives are chosen and answered, with the note why no amount is offered; an NPV bound is refused and released, a bound in days answered; the saved analysis is the server's bytes without a currency; the results and both exports are as they were; neither mine nor the store changes | `backend/tests/test_shell_e2e.py` (`test_review_71_…`) | e2e |
| both | the reviewer's own script, unchanged (`MineGen_AI_PR71_Probes.py`, not in the repository): 8 findings at `2bcff87`, 0 after the fix | hardening plan §27.9 | by hand |

Frontend (`cd frontend && npm test`): the two test files render the pure
bodies from `experiments/objectives.fixture.json` — answers of the real
service, written by `python -m tests.objectives_fixture` (run in `backend/`)
and never edited by hand; `test_the_frontend_fixture_is_what_the_backend_answers`
fails when the file is not what the service answers. A structural test reads
the three source files and fails on any use of an objective's direction
beyond its label: the browser decides nothing.

**The reference (42 + 54).** The 24E reference file is given from outside the
program (SHA-256 `67e679ab958128b0e9767e2d336efbce5b2125acbc524c23468b6d0b925bd045`);
it is never written by a script of this repository and never committed. Its
42 stored cases are the cases of the PR 1 / PR 2 commands above, which are
unchanged. Its 54 checks — nine runs × six questions — need the real runs:

```bash
python scripts/phase24_objectives_reference.py --store "$E2_RUN/store" --reference "$REF24E" \
    --output "$OUT/objectives.json"                       # exit 0: 54 held, the self-test noticed what it must
python scripts/phase24_objectives_reference.py --check "$OUT/objectives.json" --reference "$REF24E"
```

The first form copies the four reference mines, makes the nine runs (four
3 × 3 grids, four economics controls, one pair of candidates designed again),
asks every question through the API and holds each answer three ways: against
the tool's own decision of the same stored numbers (written separately from
`experiments/objectives.py`), against the reference (ids and sets exactly,
values within relative 1e-9 or absolute 1e-6) and against itself (counts,
order, units). While the 54 questions are asked it counts every evaluation,
timeline build, design, world generation, selection and capture — the count
must be 0 — and holds every file of the mines and of the experiment store
(path, size, `mtime_ns`, SHA-256) before and after. The second form checks a
collected file again without a store.

## Acceptance A · B · C (rule 240)

No new gate, marker or authority rule. What the manual acceptance of Phase 24
asked for, where each part is proved, and in which tier. The measurements are
in `docs/findings/acceptance-abc.md`.

| part | what is proved | where | tier |
| --- | --- | --- | --- |
| A1 mesh | the batched junction cut gives the same bits as the single questions (both halves of the single-row rule); the steps a job reports, in order, each with its own count; progress never changes a result | `backend/tests/test_mesh_exactness.py`, `test_development_mesh.py`, `test_jobs.py`, `test_tunnel_api.py` | FAST / slow |
| A1 panel | the job named by its kind, a running step below 100 %, server ages never two clocks subtracted; a submitted job with no status read yet is followed and busy, the record of the job before is not shown over a new submission; what the scene did with a generated file | `frontend/src/components/panels/jobProgressView.test.ts`, `JobProgress.test.tsx`, `meshSceneState.test.ts`, `scene/meshAssets.test.ts` | frontend |
| A2 Walk | one entry's state from what happened; no input before ready, a held key not acted on later; the failures and the return | `frontend/src/walkthrough/*.test.ts(x)`; `test_shell_e2e.py::test_a2_…` (three tests, real WebGL and physics) | frontend, e2e gate |
| A3 support | one verdict per orebody type × method; production asks it first and writes nothing; the cards say it beforehand | `backend/tests/test_production_support.py`; `test_shell_e2e.py::test_a3_…` | FAST, e2e gate |
| B1 facts | milestones, the chain that ends the schedule (ties, waiting, reconciliation), fill cycles, panel concurrency on half-open intervals; the precedence rules of both fill cycles at 1, 2 and 3 concurrent panels | `backend/tests/test_schedule_facts.py`, `test_schedule_playback_api.py`, `test_fill_cycle_comparison.py::test_b1_…` | FAST, e2e tier |
| B2 comparison | the stored cycle reproduces the stored files or nothing is compared; the same mine item by item or no number of the other side; a failed alternative; nothing written; the NPV parts add up | `backend/tests/test_fill_cycle_comparison.py`, `test_read_only_requests.py`, `test_demos_api.py`; `frontend/src/stores/fillCycleCompare.test.ts`, `components/panels/fillCycle.test.tsx` | e2e tier, FAST, frontend |
| C1 ledger | the series are the bucketed amounts read at their change points; the events of a day included; the last day is the totals | `backend/tests/test_playback.py`, `test_schedule_playback_api.py` | FAST, e2e tier |
| C2 card | the lookup mirrors `value_at`; "up to the day" apart from the whole schedule; an absent value is not 0; figures of another schedule or of other assumptions are not shown; the axes are direct children of their chart; the day axis | `frontend/src/timeline/playbackSeries.test.ts`, `dayAxis.test.ts`, `components/timeline/FourDResults.test.tsx` | frontend |
| I01 · I02 | a mesh generated while 4D plays, then Walk on the last day and back; a slow submission, a status check that does not answer, another mine opened meanwhile, a refused submission, a retry — one job per click, none overlapping | `test_shell_e2e.py::test_i01_i02_…` | e2e gate |
| I05 · I06 | compare, a failed alternative, cancel, the capacity comparison and the experiments beside it — every stored file the same; hand-over as a draft; Apply, regeneration, the schedule the comparison described | `test_shell_e2e.py::test_i05_i06_…` | e2e gate |
| I07 | the card at the twelve days against the backend's reading; the day line on the chart's own axis at two days, after a resize and a zoom; a looped playback asks for nothing of the mine | `test_shell_e2e.py::test_i07_…`, `test_collector_…` | e2e gate |
| I08 | no assumptions, first assumptions, other assumptions; an answer of the assumptions before that arrives late; nothing else written, no mesh loaded again | `test_shell_e2e.py::test_i08_…` | e2e gate |
| I09 | Korean and English at 1280 and 1100 px: the 4D controls and charts in reach, the reasons readable, no other host | `test_shell_e2e.py::test_i09_…` | e2e gate |
| collector | the twelve days from the timeline alone, the card's number format, usage errors, no expected value in the source | `backend/tests/test_acceptance_abc_collect_script.py` | FAST |

The four findings of the independent review of PR #73, each reproduced by
its test on the code before the fix (the numbers in brackets are what that
code gave):

| finding | what is proved | where | tier |
| --- | --- | --- | --- |
| R1 | the 4D day field writes a day only when one was typed and confirmed: a visit without typing leaves day 450.26 what it is [450.3] and the last day the schedule's own end, Escape drops what was typed [650 was written], Enter and a normal blur write once — on the day the card is read at, the day line of all four charts and the amounts | `test_shell_e2e.py::test_review73_r1_…`; `frontend/src/timeline/dayEdit.test.ts` | e2e gate, frontend |
| R2 | a comparison whose tab is left is given up: back on the tab nothing is pending [1 pending, the button closed], the typed numbers are kept and it is asked again at once; Cancel is the same clean-up; another mine opened meanwhile shows nothing of it; a clean-up that arrives late clears nothing of a newer request, and a late answer is not an answer | `test_shell_e2e.py::test_review73_r2_…`; `frontend/src/stores/fillCycleCompare.test.ts` ("PR #73 R2") | e2e gate, frontend |
| R3 | identical comparisons asked together reach the engine once [3 times] and are answered identically; a failure fails everyone who waited [the others were answered] and occupies nothing; another alternative and other files are computed for themselves, and the computation that was running when a file changed answers 409 | `backend/tests/test_fill_cycle_comparison.py::test_review73_r3_…` (three tests); `backend/tests/test_shared_computation.py` | e2e tier; FAST |
| R4 | a `PANEL_LIFT_V2` number that is `true`, `false`, `null`, missing, `0`, negative or a text is 422 and the engine is not called [`true` and `"5"` were generated]; `5` / `60` and fractional numbers are taken as they are; `PER_CUT_V1` is unchanged | `backend/tests/test_fill_cycle_comparison.py::test_review73_r4_…`; `backend/tests/test_fill_cycle_choice.py` | e2e tier; FAST |

**Manual acceptance follow-up** (PR #73, after `8ce132e`): the manual
acceptance was held on a Walk entry that never became ready on the
development server, and the review's R3 had a second half.

| finding | what is proved | where | tier |
| --- | --- | --- | --- |
| A2 (follow-up) | on the DEVELOPMENT SERVER (React StrictMode) and on the production bundle: from 3D the entry becomes ready [never: stage SPAWN after 120 s, 7,155 page errors, the first "Cannot read properties of undefined (reading 'computeColliderMovement')"], a key held since before it moves nothing, a new press moves the body and a release stops it, each navigation mode is entered and moves, three more entries start at the start point and move, and Walk entered from a 4D day returns to that day; one character controller while a body is in Walk and none outside it; an error of the page alone fails the test | `test_shell_e2e.py::test_followup73_walk_…[dev]`, `…[production]` | e2e gate |
| A2 (follow-up) | the controller lifecycle without a browser: a setup, a cleanup and a second setup leave one live controller that can be called [the first one cannot]; a late cleanup never empties a later mount's slot; a step that throws is reported once and nothing runs after it; a body is walkable only with controller, body, collider and input, real steps of that controller and a camera within the view's reach of the body; the failed entry says its stage and the first error and offers the entry again | `frontend/src/walkthrough/characterController.test.ts`, `WalkEntryNotice.test.tsx`, `walkReadiness.test.ts`, `chaseCamera.test.ts` | frontend |
| R3 (follow-up) | preparation days 4, 5 and 6 of one mine asked together enter the engine ONE at a time, in the order asked, each answered with its own alternative [all three were in the engine at once]; two mines are compared beside each other and a third waits; a request that went away gives its turn up without reaching the engine, a running comparison nobody waits for stops at its next stage, and one that another request still waits for is computed to its end; too many waiting is 429 `FILL_CYCLE_COMPARISON_BUSY` with nothing queued or written | `backend/tests/test_fill_cycle_comparison.py::test_followup73_r3_…` (five tests); `backend/tests/test_shared_computation.py` (17) | e2e tier; FAST |

### The external check

The reference values and their comparator are NOT in the repository
(`MineGen_AI_Acceptance_ABC_Reference.json`, `…_Check.py`, handed over with
the directive). With `PKG` the directory they were extracted to:

```bash
set -eu
: "${PKG:?Set PKG to the extracted package directory}"
OUT=$(mktemp -d)
export MINEGEN_DATA_DIR="$OUT/isolated"
export MINEGEN_DEMOS_AUTOBAKE=0
python "$PKG/MineGen_AI_Acceptance_ABC_Check.py" --selftest
python scripts/e2_compare_capacity.py --output-dir "$OUT/e2"
python scripts/acceptance_abc_collect.py \
  --store "$OUT/e2/store" --work "$OUT/work" --output "$OUT/collected.json"
python "$PKG/MineGen_AI_Acceptance_ABC_Check.py" "$OUT/collected.json"
```

`acceptance_abc_collect.py` needs `node` and the frontend's `node_modules`
(it bundles the frontend's lookup and its 4D card with esbuild and runs them
under Node). It reads `--store` and never writes it (exit 1 if a file of it
changed), refuses a `--work` that is not empty, exits 2 on a usage error and 1
when a mine cannot be read, the card disagrees with the lookup, or the store
moved. Its output records the commit, the command, the revisions of every
mine and the store's digest before and after. The comparator judges the
values only; provenance and the rendered card are read in the output.

## Release authority (AC-01A)

`fullAuthority` is a JUDGEMENT over the whole run, not "the mode was full and
nothing failed". `evaluate_authority()` grants it only when ALL of these hold,
and returns a typed reason for each one that does not (`authority.reasons` is
empty if and only if authority is granted):

| condition | withheld with |
|---|---|
| the FULL tier ran | `MODE_NOT_FULL:<mode>` |
| no step recorded a failure | `GATE_FAILURE_RECORDED`, `GATE_FAILED:<gate>` |
| every required gate executed — `ruff-check`, `ruff-format`, `mypy`, `pytest-full`, `fe-typecheck`, `fe-lint`, `fe-prettier`, `fe-vitest`, `fe-build` | `GATE_NOT_RUN:<gate>` |
| the pytest step that ACTUALLY ran carried no `-m` selection | `PYTEST_FULL_FILTERED` |
| the collection-coverage proof (rule 181) was produced and satisfied | `COVERAGE_PROOF_MISSING`, `COVERAGE_PROOF_FAILED` |
| the unfiltered run EXECUTED everything it collected (`executedFull` from the junit report == `collectedFull`) | `EXECUTION_COVERAGE_MISMATCH:<executed>!=<collected>` |
| the working tree was clean at the FIRST gate and at the LAST | `WORKTREE_DIRTY_AT_START`, `WORKTREE_DIRTY_AT_END` |
| the source did not change during the run (`sourceIdentity.digest` over HEAD + porcelain status) | `SOURCE_CHANGED_DURING_RUN` |

A partial run reports what it actually covered:
`authority.components.backendFullSuite` / `frontendFullSuite`. CI's
`verify.py full --backend-only` job is therefore a COMPONENT — true backend
component authority, `release` false with the five frontend gates named.
`python scripts/verify.py authority A.json B.json` combines component
summaries of ONE revision into a single verdict (`gateSource` names which
component proved each gate) and exits non-zero when authority is withheld.
It re-derives every component from the evidence recorded in its own summary
(steps, tier, source identity, coverage) rather than from that summary's
`authority` block, and refuses a component that cannot name its revision
(`COMPONENT_REVISION_UNKNOWN`) or carries no evidence
(`COMPONENT_EVIDENCE_MISSING`).

`certifiedSha` / `certifiedShaKind` say WHICH commit a result certifies: on a
GitHub `pull_request` run the checkout is a synthetic merge commit that exists
in no branch, so the summary records it as `PULL_REQUEST_MERGE_SIMULATION`
alongside `ci.prHeadSha` — and `PULL_REQUEST_SHA_UNVERIFIED` when the event
payload could not be read, never the reassuring `PULL_REQUEST_HEAD`.
`collected(FULL) == collected(unfiltered)` is true by construction and proves
nothing on its own; the executed-vs-collected condition above is the part
that does. A FULL summary is release evidence only for its own
`certifiedSha`, and `fullAuthority` values recorded in phase documents before
AC-01A were produced under the weaker expression.

## Pinned verification environment (M1)

A gate is evidence only for the tools that ran it. Until M1 the backend was
installed from the lower bounds of `pyproject.toml`, so a new release of any
tool could change a gate without a commit — `main` went red on 2026-12-22 on
mypy 2.5.0 with no code change (hardening PR-8, `docs/hardening-plan.md` §18).

**Two files, two jobs.** `backend/pyproject.toml` states what the project
supports (the direct dependencies and their floors; `requires-python >= 3.12`)
and is not narrowed. `backend/constraints/verify-py312.txt` pins the ONE set
the verification gates run against: every runtime, dev and transitive package,
by exact version. A constraints file installs nothing by itself — it only
fixes the version of what an install asks for.

**The install** (CI's three Python jobs, `scripts/bin/backend`, the README):

    cd backend
    python -m pip install -e ".[dev]" -c constraints/verify-py312.txt
    python -m pip check

A missing constraints file fails the install (pip cannot open it), and
`tests/test_verification_workflows.py` fails when a job drops the constraints,
the `pip check` or the cache input. The pip cache of the three jobs is keyed on
`pyproject.toml` AND the constraints file.

**Refreshing the pins** is a deliberate change, made by a developer, never by
an install:

    cd backend
    uv pip compile pyproject.toml --extra dev --python-version 3.12 --universal \
        --exclude-newer <UTC timestamp> -o constraints/verify-py312.txt

Generated with `uv` 0.11.32. `--exclude-newer` makes the resolution a function
of the two inputs and the timestamp (the command is recorded in the file's
header), `--universal` keeps the platform markers (`colorama` on Windows,
`uvloop` off Windows), so the one file is valid on Linux, macOS and Windows.
A refresh is reviewed like code: install it into a fresh environment, run
FULL, commit the file together with whatever the new versions required.

**Comparing two environments.** The installed set is compared as normalized
`name==version` lines, without the project itself (an editable install whose
version is the checkout's) and without the installer (`pip`, and `setuptools` /
`wheel` where the interpreter's `venv` seeds them):

    python -m pip freeze --exclude-editable --all \
      | grep -viE '^(pip|setuptools|wheel)==' | tr 'A-Z_' 'a-z-' | sort

Two fresh CPython 3.12 environments on the same platform installed with the
command above must give the same list.

**What is pinned, and what still varies.**

| | pinned | note |
| --- | --- | --- |
| every installed runtime / dev / transitive package | yes | exact versions, with platform markers |
| the Python minor | CI: 3.12 | the pins were resolved for 3.12; see the policy below |
| `pip` | no | the interpreter's own; the pins, not pip, decide what is installed. `scripts/bin/backend` no longer upgrades pip, so local and CI differ only by the pip the interpreter ships |
| `setuptools` / `wheel` of the isolated build | no | they only build the project's own editable metadata (`setuptools>=69` from `pyproject.toml`); `-c` does not reach the build environment and nothing they produce is a dependency |
| wheel build per platform | no | the same version can be a different binary wheel on another OS / architecture |
| the browser of the e2e | no | provisioned by the environment (`playwright install`), its revision follows the pinned `playwright` package |

**Other Python minors and platforms.** CPython 3.12 on Linux x86-64 is the
verified combination (CI and the local FULL). The file carries markers, so it
can be used unchanged on macOS / Windows and on a newer minor where the pinned
versions publish wheels; a result from such an environment is a local result,
not the verified one. Where a pinned version has no wheel for the interpreter,
install without the constraints (`MINEGEN_UNPINNED=1 scripts/bin/backend`, or
the plain `pip install -e ".[dev]"`) and treat every gate result as unverified
until a constraints file for that minor exists (`verify-py313.txt`, generated
with the same command and `--python-version 3.13`, installed by a CI job of
that minor).

**The escape is one value.** `scripts/bin/backend` lifts the pins for
`MINEGEN_UNPINNED=1` and for nothing else: unset, empty and `0` are pinned,
and any other value (`true`, `yes`, `on`, `2`, …) is not honoured — the script
says so and installs WITH the pins. A constraints file that is missing is a
failure in either mode, and it takes the success stamp of an earlier install
with it: an environment whose inputs can no longer be named is installed again
once the file is back, never trusted as it was. `tests/test_verification_workflows.py`
executes the real script for each of these cases (a stand-in interpreter
records the pip calls; no network).

**Runtime image.** `backend/Dockerfile` installs the project WITHOUT its dev
extra, with the same constraints: the image gets the verified versions of the
runtime dependencies and none of pytest / mypy / ruff / Playwright. The
development environment is a superset of the deployed one by exactly the `dev`
extra and its transitive packages.

**Rollback.** The pins, the lock file and the workflows are one compatible
combination: revert the commit that changed them together. Never restore a
gate by deleting the constraints from one install path.

## CI (AC-01H — one release authority)

Two workflows, three roles:

| workflow | trigger | jobs | role |
|---|---|---|---|
| `verify-fast.yml` | `pull_request` | `FAST` → `python scripts/verify.py fast`; artifact `verification-fast` | inner-loop feedback — development acceleration, never release evidence |
| `verify-full.yml` | `pull_request` + `push: main` | `full-backend` → `verify.py full --backend-only` (ruff · format · mypy · pytest UNFILTERED · collection proof; `fetch-depth: 0` for the AC-01G LAYER B base archive); `full-frontend` → `verify.py full --frontend-only` (typecheck · lint · prettier · vitest · build); `full-e2e` → `verify.py full --e2e-only` (Python + Node + `npm ci` + Playwright Chromium, then the guided-workflow browser e2e `tests/test_shell_e2e.py` under `MINEGEN_E2E_REQUIRED=1` — gate `pytest-e2e`, PR #53 review round 3 B3); `release-authority` → downloads the three component summaries and runs `verify.py authority` | the three component jobs are component EVIDENCE; **`Release Authority` is the ONE CI release verdict** |

Hardening PR-2: the e2e module bakes the Cut & Fill demo into its temporary
data directory through `minegen.demos.bake` before the servers start (≈ 85 s,
the same baker `scripts/bake_demos.py` runs; the server under test runs with
`MINEGEN_DEMOS_AUTOBAKE=0` so it never starts baking the other two, PR #54
review B1) and carries two tests — the
BASELINE Setup → Export flow (now also the 4D control / results card and the
full-window Analysis checks) and the File › Demos → read-only demo → Analysis
→ Export flow (hardening plan §5 header: "BASELINE + CUT_AND_FILL 데모").

The browser e2e is a REQUIRED release gate (`RELEASE_E2E_GATES`). The
unfiltered backend pytest collects and counts it, but on the backend runner —
Python only, no `node_modules`, no Chromium — the test SKIPS, and a skip is
not evidence (the PR #53 round-3 review found the authoritative FULL backend
at `1876 passed / 1 skipped` with the e2e as the skip while `Release
Authority` read green). `verify.py full --e2e-only` runs the test with
`MINEGEN_E2E_REQUIRED=1`, under which every missing prerequisite (Playwright,
`npm` / `node_modules`, the browser) is a FAILURE, and the `pytest-e2e` gate
itself refuses a run that executed nothing or skipped anything
(`E2E_NOT_EXECUTED` / `E2E_SKIPPED:<n>`). The whole local `verify.py full`
runs the gate too (after the frontend gates), so a local FULL and the CI
aggregate judge the same gate list.

### The browser e2e job: its time limit and what it prints

`full-e2e` is the one job with `timeout-minutes`, because it is the one whose
gate can wait on a browser for ever; without a limit such a run holds a runner
for GitHub's default six hours. The limit says nothing about the suite — the
gate is judged on its tests (`pytest-e2e`, above).

The limit was 60 until the run on `main` after PR #71 (`debe0e4`, workflow run
52921881648) was cut off there: `FULL e2e` **cancelled**, and `Release
Authority` withheld (`MISSING pytest-e2e`,
`COMPONENT_SUMMARY_MISSING:components/full-e2e/verification-summary.json`).
Nothing shows a test failing — the gate was cut off before it reported — and
the same tree had passed the gate on the pull request and locally. What the gate took on the runs before it (the step `verify full (e2e
component)`; the job adds about three minutes of setup):

| revision | event | gate | minutes |
|---|---|---|---:|
| `60c47e3` | push `main` | passed | 30.6 |
| `909a628` | pull request | passed | 38.5 |
| `2cd0ca8` | pull request | passed | 51.5 |
| `6780472` | push `main` | passed | 36.0 |
| `23d5d45` | pull request | passed | 38.9 |
| `b7d3157` | pull request | passed | 47.3 |
| `580023c` | push `main` | passed | 51.6 |
| `69939c1` | pull request | passed | 42.5 |
| `04f89ac` | pull request | passed | 39.4 |
| `ffbd9dc` | push `main` (the same tree as `04f89ac`) | passed | 51.5 |
| `2bcff87` | pull request | passed | 40.3 |
| `2430025` | pull request | passed | 42.4 |
| `debe0e4` | push `main` (the same tree as `2430025`) | **cut off** | 57.1 + |
| `9576934` | pull request (limit 90 from here on) | passed | 41.2 |
| `63bc76c` | push `main` (the same tree as `9576934`) | passed | 32.3 |
| `815c92c` | pull request (PR #73, 34 tests) | passed | 71.3 |
| `8ce132e` | pull request (PR #73, 36 tests) | **cut off** | 89.3 + |

One tree differs by a third between two runners (39.4 and 51.5 minutes), and
the suite has grown to 23 tests (20 to 31 minutes on the development machine). A
slow runner now needs more than the 57 minutes a 60-minute job leaves the
gate. The limit became 90: the slowest measured run and half as much again,
to be raised — with a new row in this table — when a run that passes comes
near it, and the suite to be split before the limit would pass two hours.

PR #73 grew the suite from 23 to 36 tests (36 to 39 minutes on the
development machine). Its run at `815c92c` passed 34 of them in 71.3 minutes;
its run at `8ce132e` (workflow run 53222898104) was cut off at the limit of
90: **34 tests had passed after 88.0 minutes, none had failed, and the gate
was in the 35th** — the echo described below says so, test by test. The
runner of that run took 1.24 times as long for the same 34 tests as the one
before it (5,277 s against 4,272 s); two runs of ONE tree (`9576934`,
`63bc76c`) differ by 1.28. `FULL backend` had passed on the same revision, and
`Release Authority` was withheld for the missing component alone.

The limit is 120: a third above the limit that cut the suite off, and the
most `test_the_e2e_job_has_a_time_limit_with_room_for_a_slow_runner`
(`backend/tests/test_verification_workflows.py`) allows — it holds the limit
between 113 and 120. What 120 leaves above the slowest run measured is the
spread between two runners and no more. The next step is therefore to
**split the suite** into two jobs, each with its own component summary for
the release authority; it is not to raise the limit again.

The cut-off run printed NOTHING of its gate: a gate's output goes to its log
file and one line is printed when the gate has ended, so 57 minutes of a
cancelled gate left an empty job log, and "slow on this runner" could not be
told from "stopped at one test". (The evidence the job uploaded was one small
file, 157 bytes zipped; the log of a quiet run holds a dot per finished test
and names none.) So the e2e gate, and only it, is run at `--verbosity=1` and **echoed**
(`scripts/verify.py`, `LogEcho`, `Runner.run(echo=True)`): every two seconds
the runner prints what the gate has written since, flushed at once —

```
    [    2.0 s] collecting ... collected 23 items
    [    2.0 s] tests/test_shell_e2e.py::test_baseline_setup_to_export_single_primary_and_reset  (running)
    [  294.0 s] tests/test_shell_e2e.py::test_baseline_setup_to_export_single_primary_and_reset PASSED [  4%]
    [  294.0 s] tests/test_shell_e2e.py::test_cut_fill_demo_opens_read_only_then_analysis_and_export  (running)
    [  324.1 s] tests/test_shell_e2e.py::test_cut_fill_demo_opens_read_only_then_analysis_and_export PASSED [  8%]
```

(the development machine; the first test also waits for the module's servers
and the demo it bakes) — a completed line once, a begun line once as
`(running)`. A job that is cancelled keeps what was printed: the last
`(running)` line is the test it was in, and the seconds on the lines before it
are what each test took. What the
gate is judged on is unchanged (exit code, the junit record, `E2E_NOT_EXECUTED`
/ `E2E_SKIPPED:<n>`); `--verbosity=1` comes after the `-q` of
`backend/pyproject.toml` and changes what pytest prints, not what it runs. The
excerpt printed of a FAILED gate now starts at pytest's own `FAILURES` /
`ERRORS` heading when the log has one — at verbosity 1 the first line that
says `FAILED` is a progress line.

| pinned by | what |
|---|---|
| `backend/tests/test_verification_echo.py` (FAST, 18 tests) | `LogEcho`: completed lines once with the seconds, a begun line once as `(running)`, a growing line of dots not repeated, colour removed, bytes that are not text, a character cut by a poll, a log that is not there; a line that is said reaches a PIPE while the runner is still alive (flushed — the child runs without `PYTHONUNBUFFERED`, which would hide a missing flush); `Runner.run(echo=True)`: a gate that ends ONLY when it has been said while running (exit code and log as for a quiet gate), an interrupted runner takes the gate with it; the e2e gate is echoed at verbosity 1 and selects nothing, still refuses a run that executed nothing or skipped; no other gate is echoed; verbosity 1 under the project's own `addopts`; the failure excerpt |
| `backend/tests/test_verification_workflows.py` | the e2e job's limit (a whole number of minutes, 90 to 120, the evidence upload `if: always()`); no other job has a limit of its own |

Artifacts (every upload sets `include-hidden-files: true` and
`if-no-files-found: error`, because `.verification/` is a dotted directory and
the pre-AC-01H uploads silently published nothing): `verification-fast`,
`verification-full-backend`, `verification-full-frontend`,
`verification-full-e2e`, `verification-release-authority`
(`release-authority.json` plus every component `verification-summary.json`
under `components/`, so an
independent reviewer downloads the evidence rather than trusting a green
badge).

The authority job `needs` all three components and runs `if: always()`: a failed
or missing component yields a RECORDED withheld verdict — `GATE_FAILED`,
`COMPONENT_SUMMARY_MISSING:<path>`, `COMPONENT_SUMMARY_INVALID:<path>` (a torn,
empty or non-object summary — a job cancelled mid-write still uploads),
`GATE_NOT_PASSED_BY_ANY_COMPONENT:<gate>`, `NO_COMPONENT_SUMMARIES` — and a
red job, never a skipped one. The aggregate
re-derives each component from its recorded evidence (`component_verdict`),
so a component's own `authority.release` is a claim it never trusts, and it
refuses two components that certify different revisions.

On a `pull_request` run both components check out GitHub's synthetic merge
commit, so the certified SHA is `PULL_REQUEST_MERGE_SIMULATION` with
`ci.prHeadSha` recorded alongside — the verdict is for the merge simulation
and is never relabelled as the PR head. Exact-HEAD authority for a branch
commit is the local `python scripts/verify.py full` (`SOURCE_HEAD`).

`verify.py full --backend-only`, `--frontend-only` and `--e2e-only` are
mutually exclusive component modes; each summary records its `component`
(`full-backend`, `full-frontend`, `full-e2e`, or `full` for the whole local
run) so the aggregate names
which component proved each gate (`gateSource`). The original `ci.yml`
(backend `pytest -q` + the frontend job) ran the same gate set a second time
per revision. It is RETIRED (AC-01H commit 2) after same-revision equivalence
was demonstrated on the transition revision `c9f5913a0636`: old `pytest -q`
ran 1241 tests with 0 failures and the new unfiltered `pytest-full` executed
1241 == collected 1241 with the coverage proof satisfied; the five
frontend gates and the vitest counts (40 files / 263 tests) matched command for
command; both trigger sets were `pull_request` + `push: main`. Per PR revision the
unfiltered backend pytest now runs once instead of twice and the frontend full
gate set once instead of twice (42.0 duplicated runner-minutes → 40.5).

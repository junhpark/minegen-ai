# Module boundaries (A1)

Baseline: main `60c47e3835736e030fbe639f924a345bf87ddc23` (the merge of PR #67;
E2 and its review fix B1 are in). The checks below were written against that
tree without changing one product source file; everything recorded as an
existing exception or cycle is what that tree contains.

Three things are checked, in both languages, from the source text alone — the
product is never imported or run to find out what it imports:

1. **who may import whom** — one owner per file, direction rules between
   owners, no import cycle but the recorded lazy ones;
2. **who may reach a write** (backend) / **who may change what a comparison
   compares** (frontend) — the functions from which a publication or a deletion
   of a persisted file is reachable are pinned by name;
3. **what a calculation may touch** (backend, `EV-01`) — the modules that
   calculate from the data they are handed reach no store, no artifact reader,
   no API and no file.

What the source text cannot show — a call through an object whose class is not
declared — is held on the files themselves: the read-only requests are driven
on real mines and every file is compared before and after (A1-09).

A module dependency graph is not the artifact dependency graph. Which derived
file is produced from which, and what is invalidated when one changes, stays in
`core/artifact_registry.py` (rules 40, 46, 64, 74, 79, 86).

## Where it lives

| | backend | frontend |
| --- | --- | --- |
| checker (test-only) | `backend/tests/module_boundary_support.py` | `frontend/src/moduleBoundaries.support.ts` |
| policy and exceptions | `backend/tests/module_boundaries.policy.json` | `frontend/src/moduleBoundaries.policy.json` |
| tests | `backend/tests/test_module_boundaries.py` (FAST tier) | `frontend/src/moduleBoundaries.test.ts` (the FULL frontend Vitest run) |
| the files themselves | `backend/tests/test_read_only_requests.py` (FULL, `e2e` tier; mines of `tests/evaluation_support.py`) | — |
| reads | `ast` + NetworkX (already a dependency) | the TypeScript compiler API (already a dependency) |

No dependency was added. Neither checker is imported by the product, and each
asserts that about itself.

```bash
# the checks (repository root, pinned environments)
(cd backend && python -m pytest -q tests/test_module_boundaries.py)
(cd frontend && npx vitest run src/moduleBoundaries.test.ts)
(cd backend && python -m pytest -q tests/test_read_only_requests.py)   # real mines, about half a minute

# the full sorted evidence — files, owners, every edge, cycles, writers,
# violations — to a directory OUTSIDE the repository
python backend/tests/module_boundary_support.py --report "$OUT/backend.json"
(cd frontend && MODULE_BOUNDARIES_REPORT="$OUT/frontend.json" npx vitest run src/moduleBoundaries.test.ts)

# another root (a copy, a virtual tree): the same checker
python backend/tests/module_boundary_support.py --root "$COPY/src" --policy backend/tests/module_boundaries.policy.json
```

The script exits 0 when the root satisfies the policy, 1 with one line per
problem (rule, file, line, target) and 2 when the root cannot be scanned at
all (missing, empty, a file that does not parse). The evidence holds no
absolute path and no time stamp: two runs, from any directory, are the same
text.

## What the baseline contains

The table is the baseline tree (`60c47e3`). The A1+A2 change adds one product
file (`analysis/evaluation.py`): 218 backend files, 929 internal references
(911 eager), and the same 18 violations on 6 file pairs, 4 recorded cycles and
80 writers — nothing in the three lists changed. The review fixes of PR #68
(R1–R4) made the two checkers read more and left the lists as they were: one
more reference (the entry imports the artifact NAMES of `core/artifacts.py`:
930, 912 eager), the same 18 / 6, 4 and 80, and no exception added on either
side.

Phase 24 PR 1 (rule 237) is the first change that ADDS owners' code on
purpose: ten product files (the `experiments` package — in use now, no longer
reserved — `services/experiment_service.py`, `services/experiment_store.py`,
`api/experiments.py`): 228 backend files, 26 owners in use, 976 internal
references (958 eager), the same 18 violations on 6 file pairs and **no new
exception**, the same 4 recorded cycles (the demo cycle has one more member:
the new router), and 101 writers — the 80 that were there and 21 that are
named one function at a time below ("Experiments"). The evaluation boundary
is as it was (166 functions in 24 files, 0 findings). The frontend is
untouched.

The PR #69 review round adds ONE product file, `experiments/integrity.py`
(pure: records in, what is wrong out — it imports the entry's
`EVALUATION_CONTRACT`, `core` and its own package), and two names to the
public evaluation entry (`EvaluationBudget`, `EvaluationBudgetExceededError`:
12 names): 229 backend files, 982 internal references (964 eager), the same
26 owners, 18 violations on 6 file pairs, 4 cycles and 101 writers, **no new
exception and no new writer**; the evaluation boundary reaches 168 functions
in 24 files, 0 findings.

Phase 24 PR 2 (rule 238) adds three backend product files —
`experiments/design.py` and `experiments/export.py` (pure) and
`services/experiment_design.py` (the one observation of the original mine,
the private root and one candidate designed in it): 232 backend files, 1019
internal references (1001 eager), the same 26 owners, 18 violations on 6 file
pairs and 4 cycles, **no new exception**, and 106 writers — the 101 that were
there and five named one function at a time ("Design experiments" below). The
evaluation boundary is as it was (168 functions in 24 files, 0 findings): a
design evaluates through the same public entry. On the frontend the reserved
owner is in use for the first time: 14 product files (`types/experiments.ts`,
twelve modules of `experiments/`, and the mount
`components/panels/ExperimentsMount.tsx`) — 232 product files, 14 owners in
use, 883 internal references (690 static, 4 only on demand, 189 types only),
0 cycles, the same 8 recorded exceptions and none added. FE-02 now has two
mounts in the policy (`AnalysisPanel.tsx` for the capacity comparison,
`ExperimentsMount.tsx` for the workspace) and three more POSTs a
comparison-only module may make — `postExperiment`, `postExperimentRun`,
`postExperimentRunCancel`, the requests of the experiment store, none of
which writes a mine; a fourth dynamic import
(`ExperimentsMount.tsx → experiments/ExperimentsWorkspace.tsx`) is pinned
with the other three.

Phase 24E (rule 239) adds ONE backend product file, `experiments/objectives.py`
(pure: a run record and its view in, a document out — it imports `core` and
its own package), one method of `services/experiment_service.py` and one
route: 233 backend files, 1025 internal references (1007 eager), the same 26
owners, 18 violations on 6 file pairs, 4 cycles and 106 writers — **no new
exception and no new writer** (a question writes nothing); the evaluation
boundary is as it was (168 functions in 24 files, 0 findings): nothing is
evaluated. On the frontend three product files are added to the
`experiments` owner (`objectives.ts`, `objectivesPlot.tsx`,
`ObjectivesView.tsx`): 235 product files, the same 14 owners, 902 internal
references (703 static, 4 only on demand, 195 types only), 0 cycles, the same
8 recorded exceptions. The policy is UNCHANGED: the one new request is a GET
(`getExperimentRunObjectives`), which FE-02 never needed a line for, and no
mount, dynamic import or POST was added.

| | backend (`backend/src/minegen`) | frontend (`frontend/src`) |
| --- | ---: | ---: |
| product source files | 217 | 218 |
| outside the product graph | — | 110 (tests, fixtures, checker helpers) |
| owners in use | 25 (+ 2 reserved) | 13 (+ 1 reserved) |
| internal file-to-file references | 921 | 821 |
| … loaded with the importer | 903 eager | 648 static |
| … only on demand | 8 lazy (inside a function) | 3 dynamic (`import()`) |
| … types only | 8 | 170 |
| external packages | 7 (+ 746 standard-library imports) | 14 |
| references that could not be placed | 0 | 0 |
| cycles on import | 0 | 0 |
| cycles through an on-demand import | 4 (recorded) | 0 |
| rule violations | 18 imported names on 6 file pairs = 6 exceptions | 8 = 8 exceptions |
| functions that can reach a write | 80 in 21 files (2 of them conditional) | — |
| calculators inside the evaluation boundary | 4 modules reaching 136 functions in 23 files, 0 findings, no exception possible | — |

A file that no owner claims, or that two claim, fails the check; so does an
import that cannot be placed. Nothing passes by default.

## Backend owners and direction

`A → B` means "files of A import files of B".

```mermaid
flowchart TD
    app["app · main.py"] --> api["api · routers"]
    app --> composition["composition · api/deps.py"]
    api --> composition
    api --> services
    composition --> services
    tools["tools · demos, regression"] --> services
    services --> interchange["exchange · adapters · results"]
    services --> domain["domain · world, design, layout, levels, mining, network,
    scheduling, shafts, capability, assessment, infrastructure, analysis, legacy, export"]
    interchange --> domain
    domain --> core["core · core/, geometry/, config.py"]
    interchange --> core
    services --> core
    services --> experiments["experiments (Phase 24)"]
    api --> experiments
    composition --> experiments
    experiments -. public evaluation entry only .-> domain
    experiments --> core
    optimization["optimization (reserved)"] -.-> experiments
```

| rule | what it forbids |
| --- | --- |
| BE-01 | `core` importing anything above it (a domain, a service, the API, FastAPI) |
| BE-02 | a domain package importing a service, the API, the composition root, the application, a tool, FastAPI, an experiment or an optimizer. Domain packages may share models with each other |
| BE-03 | a service importing the API, the composition root or the application; an API router importing the application; a tool importing the API layer; anything but the application importing a tool |
| BE-04 | `exchange`, `adapters` and `results` importing a service or the API layer; an adapter or a result importing a domain package (MineExchange is their input). A service assembling the inputs of an export is unchanged |
| BE-05 | an experiment importing anything but the public evaluation entry (`publicEvaluation` in the policy: `analysis/evaluation.py` since A2). What is public is the entry's literal `__all__` and nothing else — a name that is not listed there is refused with or without an underscore, imported from the entry or reached as a member of the module; an optimizer importing an engine instead of the experiments; an engine importing an experiment |

Rules apply to every import that executes — at import time or inside a
function — and follow a name through the modules that only re-export it, so a
facade or a `from pkg import name` cannot hide where an import lands.
Type-only imports (`if TYPE_CHECKING:`) are reported and are not a runtime
dependency.

A MEMBER of a module of the package used through a module alias is the same
dependency as importing it, and is judged like `from module import name`:
`engine.name` after `from pkg import module as engine`, the dotted
`pkg.module.name` after `import pkg`, a second name for the module
(`again = engine`), `getattr(engine, "name")`, and a module loaded by
`importlib.import_module("…")` or taken from `sys.modules["…"]`. That is what
makes the `__all__` of the public entry one criterion instead of two: the
entry imports the calculator's internals to do its work
(`evaluate_what_if`, `verified_base`), and neither
`from minegen.analysis.evaluation import evaluate_what_if` nor
`engine.evaluate_what_if` reaches them. An entry that declares no literal
`__all__` (none, a computed one, one built up in steps), or lists a name it
does not bind, is a `POLICY` problem and nothing of it is public.

### Existing violations (exceptions), and where they end

Each is one rule, one file pair, one kind (import-time or on-demand) and the
named symbols. Another name from the same file, the same import moved to the
top of the file, or the same import in a neighbouring file is a new violation.

| rule | import | why it exists | ends when |
| --- | --- | --- | --- |
| BE-02 | `analysis/economics.py` → `services/scenario_service.py` (`ScenarioStore`), `services/artifact_errors.py` (`ArtifactMalformedError`) | the file holds the calculation (rates, `CostBreakdown`) AND the storage of `economics.json` (`observe_economics`, `write_economics`) | the storage half moves to the service layer |
| BE-04 | `results/store.py` → `services/scenario_service.py` (`ScenarioStore`) | the result store finds, locks and write-guards a scenario directory through the scenario store | that directory / lock contract is a core protocol |
| BE-03 | `demos/bake.py` → `api/deps.py` (nine providers), → `main.py` (`create_app`, on demand) | the demo baker runs the application's own routes in-process | the baker is handed the application and its providers |
| BE-03 | `services/demo_materializer.py` → `demos/bake.py` (on demand) | the start-up materializer bakes missing demos with the baker | the composition root hands it a baker |

### Recorded cycles (all through an on-demand import; none on import)

| modules | closed by |
| --- | --- |
| `world/orebody.py` ↔ `world/warped_vein.py` | `build_orebody` importing the warped-vein implementation inside the function |
| `design/tunnel_mesh.py` ↔ `design/glb_writer.py` | the mesh writing its GLB inside the function |
| `exchange/builder.py` ↔ `exchange/bundle.py` | the builder packing inside the function |
| 17 modules: `demos/bake.py` → `main.py` → the routers (`api/experiments.py` among them since Phase 24) → `api/deps.py` → `services/demo_materializer.py` → `demos/bake.py` | the three demo exceptions above |

A recorded cycle is pinned member for member and edge for edge: a module that
joins it, a new import inside it, and the on-demand import moved to the top of
the file (an import-time cycle) each fail.

## Who may write (backend)

`core/publication.py` is the one module that puts bytes on disk
(`publish_text`, `publish_bytes`, `publish_npz`; rule 60, proved by
`test_publication.py`). A1 adds the other half: **which functions may reach
it**, or reach a deletion or the replacement of a file. From every function
the scan follows the calls it can resolve — a name, an alias, a module
attribute, `self.method`, a local wrapper, and a method on a receiver whose
class is declared (an annotation, an `Annotated[...]` alias, a constructor
call, a declared return type) — and the 80 functions that reach a write are
listed in the policy by `file::function`. A new one, anywhere, fails; one that
stops writing must leave the list.

**A call is what it resolves to, whatever it is called in the file**
(`file_access` in the checker — the ONE classification this table and `EV-01`
below both read, so a write is always a file access and both name the call by
the same text, e.g. `fs.remove() [os.remove]`):

- import bindings are resolved per scope — the module, the function, the
  functions around it: `import os as fs`, `from os import remove as discard`,
  an import inside the function, `from os import *`;
- then plain name assignments (`gone = os.remove`, `also = fs`),
  `getattr(os, "remove")`, a module loaded by name (`__import__("os")`,
  `import_module("shutil")`, `sys.modules["os"]`), and a function of the
  package under a name it was assigned to. A parameter, an annotated local and
  a name the module defines itself stand for nothing else;
- `os.replace`, `os.rename`, `os.renames`, `shutil.move`, `Path.replace` and
  `Path.rename` are writes: a file put in the place of another. On a method
  call they count on a PATH OBJECT — built from a `pathlib` class, declared as
  one (a parameter, a local, an attribute of the class, the return type of the
  function called), joined with `/` or derived (`.parent`, `.with_suffix()`).
  `str.replace`, `dataclasses.replace`, a method of a class of the package and
  a local function of the same name are not file accesses;
- a writing or opening function that is NAMED without being called — stored,
  returned, handed to `map` or `partial` — is an access where it is named.

Every spelling rule A1 started with is still in force beside the resolution;
nothing that was reported is reported less. On the real tree the wider reading
found the same 80 functions (`ResultStore.delete` is now a writer by the
`os.rename` that makes a result disappear, one line before its `rmtree`).

| target | external entry | service function(s) | final write / delete | lock · revision check | invalidates | held by |
| --- | --- | --- | --- | --- | --- | --- |
| `scenario.json` | `POST /scenarios`, `PUT /scenarios/{id}` | `ScenarioStore.create`, `WorldService.replace_scenario` → `ScenarioStore.replace` | `ScenarioStore._write` → `publish_text` | the store lock around replace + invalidate (one section); demo write-guard | `arrays.npz`, `derived/**`, the world cache (rule 40) | `test_api.py`, `test_demos_api.py` |
| `scenario.json`, **on a read** | any route that reads a scenario of another schema version | `ScenarioStore.get` (**conditional writer**) | `_write` + `clear_derived` | store lock; refused on a demo | `arrays.npz`, `derived/**` | `test_scenario_migration.py` |
| `arrays.npz`, world record | `POST …/world/generate` | `WorldService.generate` → `_save` | `publish_npz`, `publish_text` | store lock; job input fingerprint (rule 60) | `derived/**` first (rule 46) | `test_world_publication.py` |
| artifacts of an earlier model, **on a read** | `GET …/scene` | `WorldService._migrate_legacy_artifacts` (**conditional writer**) | `unlink` | store lock | the recognized earlier artifacts only | `test_cut_fill_legacy_migration.py` |
| `derived/*.json`, meshes (`*.glb` + commit record), layout selection, `ramp_source.json` | the design, network and infrastructure stage routes | `DesignService.generate_*`, `select_layout_candidate`, `activate_layout_candidate`, `set_ramp_source`; `InfrastructureService.generate_*` | `publish_text`, `publish_bytes`, `_commit_mesh`, `write_ramp_source` | store lock + input fingerprint re-verified before persisting (`JOB_INPUTS_CHANGED`) | the artifact's downstream closure (`_invalidate_downstream`, the registry) | `test_artifact_registry.py`, `test_artifact_registry_e2e.py`, `test_jobs.py` |
| downstream derived files | `DELETE …/design/stages/{stage}` | `DesignService.reset_from` | `unlink` | store lock | the closure of the stage | `test_reset_api.py` |
| `economics.json` | `PUT …/analysis/economics-config` | `AnalysisService.put_economics_config` | `analysis/economics.py::write_economics` → `publish_text` | store lock | nothing (not a derived artifact, not a fingerprint input) | `test_analysis_api.py` |
| `results/<id>/` | the MineResult import and delete routes | `ResultService.import_result`, `delete_result` | `ResultStore.publish` (`publish_bytes`), `ResultStore.delete` (`rmtree`) | store lock; compatibility with the current snapshot | its own directory | `test_results_api.py`, `test_results_e2e.py` |
| demos directory and index | application start (missing demos), `scripts/bake_demos.py` | `DemoMaterializer.bake_missing`, `DemoBaker.bake`, `write_index` | `publish_text`, `rmtree` of a failed bake | the materializer's own single run | a demo is read-only afterwards (`demo_guard`) | `test_demo_materializer.py`, `test_demos_api.py` |
| regression stores and reports | `python -m minegen.regression` | `regression/*` | temporary stores; reports under `backend/golden/` | — | — | not on any API path |

**Experiments (Phase 24, rule 237).** The experiment root is a new write
target with its own writers, and nothing else of the application is one of
them:

| target | external entry | service function(s) | final write | lock · check | held by |
| --- | --- | --- | --- | --- | --- |
| `<data>/experiments/**` (kept input bytes, snapshot / experiment / run / case / final records, request keys) | `POST /scenarios/{id}/experiments`, `POST /experiments/{id}/runs`, `POST …/runs/{runId}/cancel`; application start and stop (`create_app.lifespan`) | `ExperimentService.create`, `._keep`, `.start_run`, `.cancel_run`, `.start`, `._owner`, `._recover` | `ExperimentStore._publish` / `._appear` → `publish_bytes` (through `put_blob`, `publish_snapshot`, `claim_key`, `publish_experiment`, `create_run`, `write_progress`, `publish_case`, `publish_final`) | one owner process (`.owner.lock`); identifiers checked before a path exists; no symbolic link on the way; results and final records once | `test_experiment_store.py`, `test_experiments_api.py::test_a05_*`, `test_module_boundaries.py::test_a05_*` |

**Design experiments (Phase 24 PR 2, rule 238).** Two write targets, and the
original mine is not one of them:

| target | external entry | service function(s) | final write | lock · check | held by |
| --- | --- | --- | --- | --- | --- |
| `<data>/experiments/**` (the five kept design inputs, the design capture record, the experiment record) | `POST /scenarios/{id}/experiments` with `kind = LAYOUT_CANDIDATE` | `ExperimentService._create_design` | the store's `publish_*` (`publish_bytes`) | the create lock; both revisions expected, the files observed again before anything is kept | `test_c02_…`, `test_c06_…` |
| `<data>/experiments-work/<runId>/<nnnn>-<token>/**` (one candidate's private root) | the run worker | `DesignWorkshop._restore`, `DesignWorkshop.design` (through the ordinary services built on that root), `DesignWorkspace.remove`, `DesignWorkspace.sweep` | `publish_bytes`, `shutil.rmtree` | one candidate at a time; the root is made for a run and removed after each candidate, swept when the store is taken over | `test_c03_…`, `test_c06_…` (every write recorded at its real path) |

`DesignInputs` (the observation of the mine), `ExperimentService.design_candidates`
and `.export_run`, the candidates route and the export route write nothing.

`ExperimentService.get`, `.list`, `.get_run`, `.restore` and `.wait`, the
three `GET` routes and every function of the `experiments` package are NOT in
the table: looking at an experiment writes nothing, and the package reaches a
store only through the `RunStore` interface it is handed (`RunExecution` holds
it as an attribute typed as a `Protocol`; the scan does not follow that call,
so the run's own `publish_case` / `publish_final` are counted where they land
— in the store — and not in the package).

What this scan does NOT say is stated and pinned
(`test_a05_what_the_static_check_says_about_where_a_writer_writes`): the table
names WHO may reach a write, not WHERE the write lands — a function that is
already a writer of the experiment store and comes to write a scenario's
assumptions inline is not a new writer, and nothing static is left to say; and
a store reached as the attribute of a declared parameter (`service.store.…`)
is not followed. Both are held by the running half instead: a write watch
over a whole life (`WrittenPaths`: every `os` / `open` / `shutil` write of
define → run → refuse → cancel → restart → run again must be below the
experiment root), the files of the mine compared before and after, and a
control in which the store leaks on purpose and both notice
(`test_experiments_api.py::test_a05_*`). The two older static proofs name the
store too, one function each way: `_bytes` is its one raw read
(`test_no_raw_artifact_reads.py`) and `_open_owner_lock` its one `open`
(`test_publication.py`).

What this means for the read-only analyses: **`what_if`, `sensitivity`,
`capacity`, `capacity_baseline`, `analyze`, `timeseries` and
`layout_comparison` — the service methods and their routes — are not among the
80**, and the only writer of the `analysis` package is `write_economics`. A
calculation that calls `write_economics` under an alias, a new function of
`analysis/economics.py` that publishes or deletes, a write through a local
wrapper and a `store.clear_derived(…)` on a parameter annotated
`ScenarioStore` each fail (`test_a1_07_*`). Using `production_rate` from the
same file does not: importing the module that defines a writer is not a write.

A read that migrates is recorded as what it is. `ScenarioStore.get` rewrites a
document of another schema version and clears derived state, so it is a
writer; the policy marks it **conditional**, which keeps it in the table and
keeps its callers out — otherwise every read path of the application would be
a "writer" and the table would say nothing. That one fact is why a read is not
assumed to be write-free by its name: `test_read_only_requests.py` drives it on
a copy and records exactly what it writes (the document once, the world arrays
and every derived file removed, the assumption document left alone).

## What a calculation may touch (backend, EV-01)

`analysis/economics.py` holds two things side by side: the economics models
and rates the calculators use (`EconomicsConfig`, `production_rate`,
`development_rate`, `CostBreakdown`), and the three functions that read and
write `economics.json` through the scenario store (`economics_path`,
`observe_economics`, `write_economics`). BE-02 records that mix as an
exception of the FILE; it must not become a licence for whoever imports the
file. So the policy names the calculators — `analysis/builder.py`,
`analysis/sensitivity.py`, `analysis/timeseries.py`,
`analysis/capacity/builder.py`, since A2 the public evaluation entry
`analysis/evaluation.py`, and since the acceptance round the three
projections `analysis/playback.py`, `analysis/schedule_facts.py` and
`analysis/fill_cycle_comparison.py` — as the **evaluation boundary**, and for each of
them the check holds two things:

- **imports**: no file of `services/`, `api/`, `main.py`, `demos/`,
  `regression/`, `results/`, `adapters/`, `exchange/`, `core/publication.py`
  or `core/revision.py`, and none of the three storage functions of
  `analysis/economics.py` — eager, on demand or type-only;
- **reach**: from every function of a calculator, through every call the scan
  can resolve, none of those files or functions and no file access (`open`,
  `read_text`, `read_bytes`, `stat`, `exists`, `glob`, `json.load`, `np.load`,
  anything on `os` / `shutil` / `socket` … — by what the call resolves to, as
  described under "Who may write": an alias of the module or of the function
  is the function). The failure prints the chain of calls down to the
  offending one.

On the baseline the four calculators reach 136 functions in 23 files (the
evidence lists them; with the A2 entry, five modules reach 158 functions in
24 files) and none of them is on that list, so the rule starts with **no
finding and has no exception mechanism** — `EV-01` is not a rule an exception can name. Using
`production_rate` passes; the same function coming to call `write_economics`
fails with the chain (`test_ev_01_*`). The limit is the one stated below: an
unresolvable receiver is not followed.

### What the static scan does not prove

A call through an object whose class the source does not declare — taken out
of a container, a function OF THE PACKAGE passed as a value (a job body handed
to the job service), a dependency override — is not followed, and nothing is
claimed about it. Nor is a `.replace()` on a receiver nothing declares to be a
path, a reading function of the standard modules handed on as a value (the
writing and the opening ones are), or reflection on an object
(`evaluate_case.__globals__`). Tests pin exactly what is and is not seen:
`test_a1_07_what_the_static_scan_does_not_follow`,
`test_r2_what_the_resolution_still_does_not_follow`,
`test_r4_what_the_member_check_does_not_follow`. Those paths are held by the files themselves
(`test_read_only_requests.py`, A1-09): on real mines — Longhole and Cut & Fill
on a LAYOUT_V2 ramp, Longhole with a shaft on a LEGACY ramp — the analysis,
time series, what-if, sensitivity, capacity and layout-comparison requests are
made, accepted and refused (422, 404, the typed 409s, NOT_AVAILABLE and
NOT_CONFIGURED answers), and afterwards the mine has the same list of files,
each with the same size, SHA-256, modification time and store revision. Calls
that write are counted where the standard library itself ends up (`os.replace`,
`os.unlink`, `os.open` with a write flag, `open` in a write mode …), so a file
written and removed again is seen too: the count is zero. `test_analysis_api.py`
and `test_capacity_api.py` keep their own, earlier checks of the same kind, and
`scripts/a2_api_baseline.py` compares every source file before and after its
requests.

## Frontend owners and direction

| layer (role) | owners | may import |
| --- | --- | --- |
| shared | `types/`, `utils/` + `geometry/`, `i18n/` | shared |
| client | `api/` | shared |
| state | `stores/` | shared, client, state, logic |
| logic | `timeline/`, `infrastructure/`, `results/`, `scenario/` | shared, client, state, logic |
| view | `scene/`, `walkthrough/` | everything below, and each other |
| screen | `components/` (and the reserved `experiments/`) | everything below |
| assembly | `main.tsx`, `App.tsx`, `Root.tsx` | anything |

| rule | what it forbids |
| --- | --- |
| FE-00 | a product module importing a test, a fixture or a checker helper |
| FE-01 | an import against the table above — first of all shared types, pure helpers and the API client importing a screen, a view or a store |
| FE-02 | a comparison-only module (`CapacityPanel.tsx`, `capacityRun.ts`, `capacityStore.ts`; since the acceptance round (rule 240) the fill-cycle comparison — `ScheduleFactsSection.tsx`, `FillCycleComparisonBody.tsx`, `stores/fillCycleCompare.ts`, `stores/fillCycleCompareStore.ts`; anything under `experiments/`, in use since Phase 24 PR 2) imported by anything but its one mount (`ExperimentsMount.tsx` for the workspace; `AnalysisPanel.tsx`) — the baseline 4D, the scene, the timeline evaluation, the exports and the scenario store above all; and such a module taking an API write (any `put`, `delete`, `patch`, any `post` but the read-only capacity POST, the read-only fill-cycle comparison POST and the experiment store's own requests), `setState` or an ACTION of the scenario store or of the timeline store, writing another view's cache, persisting, or reaching the server around the API client (`fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`) |
| FE-03 | the physics engine (`@react-three/rapier`, `@dimforge/rapier3d-compat`) or the charts (`recharts`) reachable from `main.tsx` through static imports, by whatever detour |

An edge is `static` (`import`, `import 'x'`, `export … from`, `export *`),
`dynamic` (`import('x')`, a chunk boundary) or `type` (`import type`,
`export type … from`, and an import whose every binding is used in type
positions only — the compiler erases it). `@/`, relative paths, omitted
extensions and `index` files are resolved like the bundler does, and a name is
followed through the modules that only re-export it. FE-01 and FE-02 apply to
dynamic imports too; type edges are reported and are not part of a runtime
cycle. Reading a store or the client is not a change: the second half of
FE-02 names what changes something.

That half is read from the syntax tree of the comparison module with the
compiler's own symbols (`forbiddenUses`), never from the text of a line — a
forbidden call written another way is the same call, and the words of one in
a string, a template, a comment or JSX text are not a call:

- a name is what it was DECLARED as: an import under another name, a namespace
  import, a local name for the client, the store or its state
  (`const client = api`, `const state = useScenarioStore.getState()`);
- a member taken out by destructuring (renamed, nested), by a literal key, or
  out of a module loaded with `await import()`;
- a member obtained through a selector — `useScenarioStore((s) => s.setScene)`,
  an object or an array of members, a wrapped selector, a destructured
  parameter, a function declared elsewhere in the file — and through
  `subscribe`;
- a forbidden member is reported where it is TAKEN, called or not: a function
  handed to a button or to a mutation (`mutationFn: api.putEconomicsConfig`)
  is never called in the file that hands it on. Which members of a state are
  functions is read from the store module the policy names (its creator object
  and its state type); a policy that names a module the checker cannot read
  fails. Without a module a member is judged by its use and reported where it
  is called;
- the whole client, store or state handed to something else, and a member
  picked by a computed key, cannot be followed and are reported as that.

Not followed, and pinned by a test that says so: a function of ANOTHER module
(not a comparison itself) that changes the baseline when the comparison calls
it. The browser test of the capacity comparison and the read-only request
tests hold that at run time.

### Existing exceptions (FE-01), and where they end

| import | why it exists | ends when |
| --- | --- | --- |
| `stores/capacityStore.ts` → `components/panels/capacityRun.ts` | the comparison's one store runs the panel's state machine (rule 234 g) | `capacityRun.ts` moves beside its store |
| `stores/viewerStore.ts` → `components/layout/workflow.ts` | the stage → tab mapping | the mapping moves below the stores |
| `stores/viewerStore.ts` → `walkthrough/cameraView.ts`, `temporalPlan.ts`, `vehicle.ts` | walk defaults and the temporal session identity kept in the viewer store | they move below the stores |
| `timeline/excavationReveal.ts` → `walkthrough/temporalPlan.ts` | one function resolves the ramp's owning artifact for the 4D reveal and the temporal walk (rule 113) | it moves into `timeline/` |
| `walkthrough/WalkRuntimeNotice.tsx`, `lazyRuntime.ts` → `components/ui/chunkFailure.ts` | the shared wording of a failed chunk | `chunkFailure.ts` moves below the views |

The frontend has no runtime import cycle, so none is recorded and a new one
fails.

## Keeping the policy honest

- An exception is `rule + from + to + kind`, narrowed to symbols where it
  names them, with a reason, the commit it was recorded at and the condition
  that removes it. There is no folder-wide exemption, no limit on a total
  count, and no file is regenerated by the CI: an exception is added by a
  person, in the pull request that needs it, where a review sees it.
- An exception that no import uses any more, a recorded cycle that no longer
  exists and a writer that no longer writes fail until they are removed — a
  debt that shrinks takes its exception with it. Duplicates, unknown rules,
  files that do not exist and an entry without a reason are named.
- The same number of violations in another place fails: nothing is counted.
- The exception list was fixed on the baseline tree, before any A2 code, and
  what A2 added was held against it unchanged: the A2 product code passed the
  A1 policy as committed (0 problems, the same 6 exceptions, 4 cycles and 80
  writers). The policy then gained exactly two lines for A2 — the new module
  in the evaluation boundary, and the same module as the one
  `publicEvaluation` entry of BE-05 — and no exception.
- Phase 24 changed three things in the policy and the checker, all additive
  and none an exception: the `experiments` owner is described as in use; the
  role table lets `services`, `api` and the composition root import it (an
  experiment still imports `core`, itself and the public evaluation entry
  only); and the write-authority table gained the 21 functions above. The
  recorded demo cycle gained the new router as a member with its two edges.

## Acceptance tests

| ID | where |
| --- | --- |
| A1-01 determinism from any directory, an empty / missing root, a parse failure, an import that cannot be placed, a file without one owner | `test_module_boundaries.py::test_a1_01_*`; `moduleBoundaries.test.ts` "A1-01 (frontend)" |
| A1-02 Python relative import, alias, package re-export, on-demand import, detour through another domain package; allowed uses | `test_a1_02_*` |
| A1-03 three-module cycle, lazy cycle, type-only reference, self-import, a new edge inside a recorded cycle, a cycle that grows | `test_a1_03_*` |
| A1-04 TypeScript `@/`, `../`, index re-export, `export *`, dynamic import, mixed type import, side-effect import | `moduleBoundaries.test.ts` "A1-04" |
| A1-05 a chart reached statically through a middle module and a barrel; the same behind a dynamic import | "A1-05" |
| A1-06 one exception removed and the same number added elsewhere; duplicate, stale, typo, unknown rule, missing reason, symbol and kind narrowing | `test_a1_06_*`; "A1-06 (frontend)" |
| A1-07 `write_economics` under an alias, a new publishing / deleting function, a local wrapper, a typed receiver; `production_rate` and the economics PUT pass | `test_a1_07_*`; the calculators' side of it: `test_ev_01_*` |
| A1-08 a comparison changing the baseline scene; the 4D reading the comparison store; virtual experiment and optimizer modules | "A1-08"; `test_be_05_*` |
| A1-09 the files of a current-format mine before and after analysis, what-if, sensitivity and capacity, success and refusal; the migration of an older document on a separate copy | `test_read_only_requests.py::test_a1_09_*` |
| A2-12 the real `analysis/evaluation.py`: six forbidden accesses planted one at a time; a virtual experiment that uses the entry, and five that go behind it | `test_module_boundaries.py::test_a2_12_*` |
| A1-10 the same requests at the parent and at the final commit | `python scripts/a2_api_baseline.py collect …` at each commit, then `compare` (the comparison itself: `test_a2_api_baseline_script.py`) |
| R1 (PR #68 review) a provenance that is not the record of the inputs: the same data restored, another mine, one revision moved, the assumptions, a derived artifact; a restored snapshot after the mine is gone | `test_evaluation_contract.py::test_r1_*` (FAST), `test_evaluation_snapshot.py::test_r1_*` (real mines) |
| R2 a file function under any name planted in the real entry; module / function / local aliases, star imports, modules loaded by name; a path object replaced or renamed; `str.replace`, `dataclasses.replace` and a local `replace` stay allowed; one classification for both checks | `test_module_boundaries.py::test_r2_*` |
| R3 a comparison changing what it compares through a destructured state, a selector, a local alias and 20 more spellings, in the comparison panel and in a virtual experiment module; reads, strings, comments and the editing screen stay allowed | `moduleBoundaries.test.ts` "R3 (PR #68 review)" |
| R4 an internal of the calculation imported from the public entry or reached as a member of it; the `__all__` as the one criterion; the public names and the direct import of the calculator as before | `test_module_boundaries.py::test_r4_*` |
| A05 (Phase 24) the real `experiments` package imports `core`, itself and the public entry only; nine imports planted one at a time in the real tree — the calculator behind the entry (directly, and as a non-public name of the entry), a type of it, the scenario store, the experiment store, the composition root, and the other direction: two domain packages and `core` importing an experiment; a write outside the table in the run, in the service and in a view; the evaluation entry coming to know the store; what the scan does not say | `test_module_boundaries.py::test_a05_*` (FAST); the running half: `test_experiment_store.py::test_a05_*` (FAST), `test_experiments_api.py::test_a05_*` (FULL) |

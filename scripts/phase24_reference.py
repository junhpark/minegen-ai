"""Phase 24 (directive §7) — the 40 reference evaluations: four mines, a 3 × 3
grid of developmentRate × miningRate and one economics-only control each.

The same 40 are collected two ways and held against each other::

    # the EXISTING single what-if route (any commit: before or after Phase 24)
    python scripts/phase24_reference.py single --store "$STORE" --output "$OUT/single.json"
    # the same 40 as experiments (a commit that has Phase 24)
    python scripts/phase24_reference.py experiments --store "$STORE" --output "$OUT/exp.json"
    python scripts/phase24_reference.py compare "$OUT/single.json" "$OUT/exp.json"
    # … and against a set collected elsewhere (the directive's attachment)
    python scripts/phase24_reference.py reference "$OUT/exp.json" path/to/Reference.json
    python scripts/phase24_reference.py table "$OUT/exp.json"
    python scripts/phase24_reference.py selftest "$OUT/single.json"

``$STORE`` holds the four reference mines of ``scripts/e2_compare_capacity.py``
(``<run>/store``: L, C1, C2, R, seed 1, the demo economics). Nothing in it is
written: every request is made on a COPY that keeps each file's size, bytes
and modification time (a revision is a hash of name, size and ``mtime_ns``,
so two collections from one store report the same ``sources`` and whole
outcomes can be compared exactly). The store and the copy are checked before
and after; the experiment store is a directory of its own beside the copy.

``single`` asks ``POST /scenarios/{id}/analysis/what-if`` ten times per mine.
``experiments`` defines two experiments per mine (the grid by its two axes,
BASE + the control as a list), runs them and reads the stored results back
through ``GET /experiments/{id}/runs/{runId}`` — after closing the service
and opening a NEW one on the same directory, so what is compared is what a
later server would serve. It also records what a run did besides evaluating:
how often the timeline builder ran, and that no generator of the mine did.

``compare``: outcome for outcome, in order — exactly (``--tolerant``:
numbers within relative 1e-9 or absolute 1e-6, the tolerance of the existing
H3 tests; everything else exactly either way). ``reference``: one collection
against ``rows[mine].cases[]`` / ``economicControl`` of a file collected on
another machine — matched by the REQUEST, never by a label; numbers within
the tolerance, ``sources`` (that machine's stat revisions) left out,
everything else exactly. ``selftest``: the comparison must FAIL on a changed
value, a missing case, another order and other factors — a comparison that
cannot fail proves nothing.

Exit 0: collected / equal. Exit 1: a difference or a changed source file.
Exit 2: usage. This script reads the application; it is not imported by it.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import json
import math
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

FORMAT = "phase24-reference-v1"
ROWS: dict[str, str] = {
    "L": "e1-l-longhole",
    "C1": "e1-c1-cut-fill",
    "C2": "e1-c2-cut-fill-panel-lift",
    "R": "e2-r-room-pillar",
}
LEVELS = (0.8, 1.0, 1.2)
#: the right-most axis changes fastest: (0.8, 0.8), (0.8, 1.0), … — the
#: baseline is the 5th of 9 and D120 the 8th
GRID_AXES: list[dict[str, Any]] = [
    {"key": "developmentRate", "values": list(LEVELS)},
    {"key": "miningRate", "values": list(LEVELS)},
]
GRID: list[dict[str, float]] = [
    {k: v for k, v in (("developmentRate", d), ("miningRate", m)) if v != 1.0}
    for d in LEVELS
    for m in LEVELS
]
CONTROL: dict[str, float] = {"developmentCost": 1.2}
REL_TOL, ABS_TOL = 1e-9, 1e-6


def label_of(request: dict[str, float]) -> str:
    if not request:
        return "BASE"
    short = {"developmentRate": "D", "miningRate": "M", "developmentCost": "DC"}
    return "_".join(f"{short.get(k, k)}{round(v * 100):03d}" for k, v in request.items())


# --------------------------------------------------------------------------- #
# files
# --------------------------------------------------------------------------- #
def tree_state(root: Path) -> dict[str, list[Any]]:
    """Every file under ``root``: size, ``mtime_ns`` and content hash."""
    return {
        str(p.relative_to(root)): [
            p.stat().st_size,
            p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest(),
        ]
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def copy_tree(source: Path, target: Path) -> dict[str, list[Any]]:
    """A copy that keeps size, bytes and ``mtime_ns`` — or a refusal."""
    shutil.copytree(source, target, copy_function=shutil.copy2)
    before, after = tree_state(source), tree_state(target)
    if before != after:
        moved = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        raise SystemExit(f"the copy of {source} does not keep its files: {moved[:5]}")
    return after


def changed(before: dict[str, list[Any]], after: dict[str, list[Any]]) -> list[str]:
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


def source_tree() -> dict[str, Any]:
    """The commit the imported application was read from."""
    import minegen

    root = Path(minegen.__file__).resolve().parents[3]

    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(
                ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
            )
        except (OSError, subprocess.CalledProcessError):
            return None
        return done.stdout.strip()

    status = git("status", "--porcelain")
    return {
        "gitSha": git("rev-parse", "HEAD"),
        "gitDirty": None if status is None else status != "",
    }


def versions() -> dict[str, str]:
    from importlib.metadata import version

    names = ("fastapi", "pydantic", "numpy", "scipy", "networkx", "starlette")
    return {"python": platform.python_version(), **{n: version(n) for n in names}}


# --------------------------------------------------------------------------- #
# the two ways to the same 40 evaluations
# --------------------------------------------------------------------------- #
def _single(work: Path, rows: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The existing route, one request per case."""
    from fastapi.testclient import TestClient

    from minegen.api.deps import get_analysis_service, get_scenario_store
    from minegen.main import create_app
    from minegen.services.analysis_service import AnalysisService
    from minegen.services.scenario_service import ScenarioStore

    store = ScenarioStore(work)
    app = create_app(autobake=False)
    app.dependency_overrides[get_scenario_store] = lambda: store
    app.dependency_overrides[get_analysis_service] = lambda: AnalysisService(store)
    client = TestClient(app)
    out: dict[str, Any] = {}
    seconds: dict[str, Any] = {}
    for label in rows:
        sid = ROWS[label]

        def ask(request: dict[str, float], _sid: str = sid) -> dict[str, Any]:
            r = client.post(f"/api/v1/scenarios/{_sid}/analysis/what-if", json=request)
            if r.status_code != 200:
                raise SystemExit(f"{_sid} {request}: HTTP {r.status_code} {r.text[:200]}")
            body: dict[str, Any] = r.json()
            return body

        started = time.perf_counter()
        cases = [{"label": label_of(q), "request": q, "expected": ask(q)} for q in GRID]
        control = {"label": label_of(CONTROL), "request": CONTROL, "expected": ask(CONTROL)}
        seconds[label] = round(time.perf_counter() - started, 3)
        out[label] = {"scenarioId": sid, "cases": cases, "economicControl": control}
    return out, {"seconds": seconds}


@contextlib.contextmanager
def _counted(owner: Any, name: str) -> Iterator[list[int]]:
    calls: list[int] = []
    real = getattr(owner, name)

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(*args, **kwargs)

    setattr(owner, name, counting)
    try:
        yield calls
    finally:
        setattr(owner, name, real)


def _experiments(work: Path, root: Path, rows: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The same 40 as kept experiments, read back by a NEW service."""
    from fastapi.testclient import TestClient

    from minegen.api.deps import (
        get_analysis_service,
        get_experiment_service,
        get_scenario_store,
    )
    from minegen.main import create_app
    from minegen.scheduling.builder import MineTimelineBuilder
    from minegen.services.analysis_service import AnalysisService
    from minegen.services.design_service import DesignService
    from minegen.services.experiment_service import ExperimentService
    from minegen.services.experiment_store import ExperimentStore
    from minegen.services.scenario_service import ScenarioStore
    from minegen.services.world_service import WorldService

    scenarios = ScenarioStore(work)

    def opened() -> tuple[Any, Any]:
        analysis = AnalysisService(scenarios)
        service = ExperimentService(analysis, ExperimentStore(root))
        app = create_app(autobake=False)
        app.dependency_overrides[get_scenario_store] = lambda: scenarios
        app.dependency_overrides[get_analysis_service] = lambda: analysis
        app.dependency_overrides[get_experiment_service] = lambda: service
        service.start()
        return TestClient(app), service

    def ok(response: Any, status: int) -> dict[str, Any]:
        if response.status_code != status:
            raise SystemExit(
                f"HTTP {response.status_code} (wanted {status}): {response.text[:300]}"
            )
        body: dict[str, Any] = response.json()
        return body

    generators = [
        (DesignService, name)
        for name in dir(DesignService)
        if name.startswith(("generate_", "select_", "activate_", "set_", "reset_"))
    ] + [(WorldService, "generate")]
    kept: dict[str, dict[str, str]] = {}
    did: dict[str, Any] = {"seconds": {}, "timelineBuilds": {}, "generatorCalls": {}, "runs": {}}
    client, service = opened()
    with contextlib.ExitStack() as stack:
        generated = [stack.enter_context(_counted(owner, name)) for owner, name in generators]
        for label in rows:
            sid = ROWS[label]
            revision = ok(client.get(f"/api/v1/scenarios/{sid}/analysis"), 200)["sources"][
                "scenarioRevision"
            ]
            head = {"kind": "WHAT_IF", "expectedScenarioRevision": revision}
            grid = ok(
                client.post(
                    f"/api/v1/scenarios/{sid}/experiments", json={**head, "axes": GRID_AXES}
                ),
                201,
            )
            pair = ok(
                client.post(
                    f"/api/v1/scenarios/{sid}/experiments",
                    json={
                        **head,
                        "cases": [
                            {"label": "BASE", "factors": {}},
                            {"label": label_of(CONTROL), "factors": CONTROL},
                        ],
                    },
                ),
                201,
            )
            started = time.perf_counter()
            runs: dict[str, str] = {}
            builds: dict[str, int] = {}
            for name, experiment in (("grid", grid), ("control", pair)):
                eid = experiment["experimentId"]
                with _counted(MineTimelineBuilder, "build") as built:
                    run = ok(client.post(f"/api/v1/experiments/{eid}/runs"), 202)
                    service.wait(eid, run["runId"], 1800.0)
                builds[name] = len(built)
                runs[name] = f"{eid}/{run['runId']}"
            did["seconds"][label] = round(time.perf_counter() - started, 3)
            did["timelineBuilds"][label] = builds
            kept[label] = runs
        did["generatorCalls"] = {
            f"{owner.__name__}.{name}": len(calls)
            for (owner, name), calls in zip(generators, generated, strict=True)
            if calls
        }
    service.close()

    # what a later server serves: a new service on the same directory
    client, service = opened()
    out: dict[str, Any] = {}
    try:
        for label in rows:
            views = {}
            for name, where in kept[label].items():
                eid, rid = where.split("/")
                views[name] = ok(client.get(f"/api/v1/experiments/{eid}/runs/{rid}"), 200)
            grid_run, pair_run = views["grid"], views["control"]
            did["runs"][label] = {
                name: {
                    "run": kept[label][name],
                    "status": view["status"],
                    "counts": view["counts"],
                    "evaluations": view["evaluations"],
                    "baselineOrdinal": next(
                        (c["ordinal"] for c in view["cases"] if c["baseline"]), None
                    ),
                }
                for name, view in views.items()
            }

            def case(view_case: dict[str, Any]) -> dict[str, Any]:
                request = {k: v for k, v in view_case["factors"].items() if v != 1.0}
                return {
                    "label": label_of(request),
                    "request": request,
                    "expected": view_case["outcome"],
                    "caseId": view_case["caseId"],
                    "execution": view_case["execution"],
                }

            out[label] = {
                "scenarioId": ROWS[label],
                "cases": [case(c) for c in grid_run["cases"]],
                "economicControl": case(pair_run["cases"][1]),
                "controlBaseline": case(pair_run["cases"][0]),
            }
    finally:
        service.close()
    return out, did


def collect(args: argparse.Namespace) -> int:
    store: Path = args.store
    rows = [r for r in args.rows.split(",") if r]
    unknown = [r for r in rows if r not in ROWS]
    if unknown or not rows:
        print(f"unknown rows {unknown}; known: {sorted(ROWS)}", file=sys.stderr)
        return 2
    missing = [ROWS[r] for r in rows if not (store / ROWS[r] / "scenario.json").is_file()]
    if missing:
        print(f"--store {store} holds no {missing}", file=sys.stderr)
        return 2
    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    store_before = {r: tree_state(store / ROWS[r]) for r in rows}
    with tempfile.TemporaryDirectory(prefix="phase24-reference-") as tmp:
        work = Path(tmp) / "store"
        work.mkdir()
        copies = {r: copy_tree(store / ROWS[r], work / ROWS[r]) for r in rows}
        if args.mode == "single":
            found, did = _single(work, rows)
        else:
            root = Path(tmp) / "experiments"
            found, did = _experiments(work, root, rows)
            did["experimentStore"] = {
                "files": sum(1 for p in root.rglob("*") if p.is_file()),
                "bytes": sum(p.stat().st_size for p in root.rglob("*") if p.is_file()),
            }
            if did["generatorCalls"]:
                problems.append(f"a generator of the mine was called: {did['generatorCalls']}")
        for r in rows:
            moved = changed(copies[r], tree_state(work / ROWS[r]))
            found[r]["fileCount"] = len(copies[r])
            found[r]["filesChanged"] = moved
            if moved:
                problems.append(f"{r}: the mine's files changed: {moved[:5]}")
    store_moved = [
        f"{r}/{k}" for r in rows for k in changed(store_before[r], tree_state(store / ROWS[r]))
    ]
    if store_moved:
        problems.append(f"the store itself changed: {store_moved[:5]}")
    document = {
        "format": FORMAT,
        "mode": args.mode,
        "source": source_tree(),
        "versions": versions(),
        "rows": found,
        "did": did,
        "storeUnchanged": not store_moved,
        "problems": problems,
    }
    output.write_text(json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    evaluations = sum(len(found[r]["cases"]) + 1 for r in rows)
    print(
        f"{args.mode}: {evaluations} evaluations on {len(rows)} mines "
        f"({sum(found[r]['fileCount'] for r in rows)} source files, unchanged: "
        f"{not problems}) at {document['source']['gitSha']} "
        f"dirty={document['source']['gitDirty']} -> {output}"
    )
    for line in problems:
        print(f"  PROBLEM {line}")
    return 0 if not problems else 1


# --------------------------------------------------------------------------- #
# compare
# --------------------------------------------------------------------------- #
def differences(
    a: Any, b: Any, path: str = "", *, tolerant: bool = False, skip: frozenset[str] = frozenset()
) -> list[str]:
    """Where two JSON values differ. ``tolerant``: numbers may differ within
    the tolerance; everything else (type, key set, order, null, the sign
    across zero, text) must be equal either way."""
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for key in sorted(a.keys() | b.keys()):
            if key in skip:
                continue
            where = f"{path}.{key}" if path else key
            if key not in a or key not in b:
                out.append(f"{where}: only in the {'second' if key not in a else 'first'}")
            else:
                out.extend(differences(a[key], b[key], where, tolerant=tolerant, skip=skip))
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: {len(a)} items against {len(b)}"]
        return [
            d
            for i, (x, y) in enumerate(zip(a, b, strict=True))
            for d in differences(x, y, f"{path}[{i}]", tolerant=tolerant, skip=skip)
        ]
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        return [] if a is b else [f"{path}: {a!r} against {b!r}"]
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if a == b:
            return []
        close = tolerant and math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL)
        same_sign = (a < 0) == (b < 0) or max(abs(a), abs(b)) <= ABS_TOL
        return [] if close and same_sign else [f"{path}: {a!r} against {b!r}"]
    return [] if a == b and type(a) is type(b) else [f"{path}: {a!r} against {b!r}"]


def _cases(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The ten evaluations of one mine as (request, outcome), in order."""
    return [{"request": c["request"], "expected": c["expected"]} for c in row["cases"]] + [
        {
            "request": row["economicControl"]["request"],
            "expected": row["economicControl"]["expected"],
        }
    ]


def compare_rows(
    first: dict[str, Any],
    second: dict[str, Any],
    *,
    tolerant: bool,
    skip: frozenset[str] = frozenset(),
) -> tuple[int, list[str]]:
    found: list[str] = []
    compared = 0
    for label in sorted(first.keys() | second.keys()):
        if label not in first or label not in second:
            found.append(f"{label}: only in the {'second' if label not in first else 'first'}")
            continue
        a, b = _cases(first[label]), _cases(second[label])
        compared += min(len(a), len(b))
        found.extend(differences(a, b, label, tolerant=tolerant, skip=skip))
    return compared, found


def _load(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if loaded.get("format") != FORMAT:
        raise SystemExit(f"{path} is not a {FORMAT} collection")
    return loaded


def compare(args: argparse.Namespace) -> int:
    first, second = _load(args.first), _load(args.second)
    compared, found = compare_rows(first["rows"], second["rows"], tolerant=args.tolerant)
    for run, name in ((first, "first"), (second, "second")):
        if run["problems"] or not run["storeUnchanged"]:
            found.append(f"the {name} collection reported problems: {run['problems'][:3]}")
    print(
        f"first  {first['mode']:<11} {first['source']['gitSha']} "
        f"dirty={first['source']['gitDirty']}\n"
        f"second {second['mode']:<11} {second['source']['gitSha']} "
        f"dirty={second['source']['gitDirty']}\n"
        f"compared: {compared} evaluations on {len(first['rows'])} mines "
        f"({'numbers within the tolerance' if args.tolerant else 'exactly'})"
    )
    for line in found[:40]:
        print(f"  DIFFERENT {line}")
    print(f"verdict {'EQUAL' if not found else f'DIFFERENT ({len(found)})'}")
    return 0 if not found else 1


def _request_key(request: dict[str, Any]) -> str:
    return json.dumps({k: v for k, v in sorted(request.items()) if v != 1.0})


def reference(args: argparse.Namespace) -> int:
    """One collection against a file collected elsewhere: ``rows[mine]`` with
    ``cases[]`` and ``economicControl``, each ``{request, expected}``. A case
    is found by its REQUEST; a label is never an identity."""
    run = _load(args.run)
    ref = json.loads(args.reference.read_text(encoding="utf-8"))
    found: list[str] = []
    compared = 0
    skip = frozenset({"sources"})  # another machine's stat revisions
    by_id = {sid: label for label, sid in ROWS.items()}
    for name, row in ref["rows"].items():
        label = name if name in ROWS else by_id.get(str(row.get("scenarioId", name)), name)
        if label not in run["rows"]:
            found.append(f"{name}: not in the collection")
            continue
        mine = run["rows"][label]
        have = {_request_key(c["request"]): c["expected"] for c in _cases(mine)}
        wanted = [*row["cases"], row["economicControl"]]
        for case in wanted:
            key = _request_key(case["request"])
            where = f"{label} {key}"
            if key not in have:
                found.append(f"{where}: not in the collection")
                continue
            compared += 1
            found.extend(differences(case["expected"], have[key], where, tolerant=True, skip=skip))
        order = [_request_key(c["request"]) for c in row["cases"]]
        if order != [_request_key(c["request"]) for c in mine["cases"]]:
            found.append(f"{label}: the grid is in another order than the reference")
    print(f"compared {compared} recorded outcomes of {args.reference.name} with {args.run}")
    for line in found[:40]:
        print(f"  DIFFERENT {line}")
    print(f"verdict {'EQUAL' if not found else f'DIFFERENT ({len(found)})'}")
    return 0 if not found else 1


# --------------------------------------------------------------------------- #
# the directive's table, and the control of the comparison
# --------------------------------------------------------------------------- #
#: directive §7 — end day (d) and planning NPV (USD) of three evaluations of L,
#: as printed there (six and two decimals)
DIRECTIVE_TABLE: tuple[tuple[str, dict[str, float], str, str], ...] = (
    ("L BASE", {}, "1095.037728", "170961788.14"),
    ("L D120", {"developmentRate": 1.2}, "925.173218", "179155585.09"),
    ("L economics control", {"developmentCost": 1.2}, "1095.037728", "157040320.43"),
)


def table(args: argparse.Namespace) -> int:
    run = _load(args.run)
    if "L" not in run["rows"]:
        print("the collection has no row L", file=sys.stderr)
        return 2
    have = {_request_key(c["request"]): c["expected"] for c in _cases(run["rows"]["L"])}
    found: list[str] = []
    for name, request, end_day, npv in DIRECTIVE_TABLE:
        outcome = have[_request_key(request)]
        got = (f"{outcome['endDay']:.6f}", f"{outcome['planningNpv']:.2f}")
        ok = got == (end_day, npv)
        print(f"{name:<22} endDay {got[0]:>14} NPV {got[1]:>16}  {'=' if ok else '!='} directive")
        if not ok:
            found.append(f"{name}: {got} against {(end_day, npv)}")
    base = have[_request_key({})]["planningIrr"]
    first = have[_request_key({"developmentRate": 0.8})]["planningIrr"]
    statuses = (base["status"], base.get("reason"), first["status"])
    print(f"L BASE IRR {statuses[0]} / {statuses[1]}; developmentRate 0.8 IRR {statuses[2]}")
    if statuses != ("NOT_DEFINED", "MULTIPLE_SIGN_CHANGES", "DEFINED"):
        found.append(f"IRR statuses {statuses}")
    print(f"verdict {'EQUAL' if not found else f'DIFFERENT ({len(found)})'}")
    return 0 if not found else 1


def _tamperings() -> dict[str, Callable[[dict[str, Any]], None]]:
    """Changes that are NOT a difference between two machines: each must be
    noticed by the tolerant comparison too."""

    def first(rows: dict[str, Any]) -> dict[str, Any]:
        row: dict[str, Any] = rows[sorted(rows)[0]]
        return row

    def scaled(rows: dict[str, Any], index: int, key: str, by: float) -> None:
        outcome = first(rows)["cases"][index]["expected"]
        outcome[key] = outcome[key] * (1 + by)

    return {
        "a date in the ninth digit": lambda rows: scaled(rows, 7, "endDay", 1e-8),
        "a value twice the tolerance": lambda rows: scaled(rows, 4, "planningNpv", 2e-9),
        "a status": lambda rows: first(rows)["cases"][0]["expected"].update(status="FAILED"),
        "a number that became null": lambda rows: first(rows)["cases"][3]["expected"].update(
            planningNpv=None
        ),
        "a flag": lambda rows: first(rows)["cases"][4]["expected"].update(scheduleRebuilt=True),
        "a case missing": lambda rows: first(rows)["cases"].pop(),
        "two cases swapped": lambda rows: first(rows)["cases"].insert(
            0, first(rows)["cases"].pop(1)
        ),
        "other factors": lambda rows: first(rows)["cases"][7]["request"].update(
            developmentRate=1.1
        ),
        "the control of another case": lambda rows: first(rows).update(
            economicControl=copy.deepcopy(first(rows)["cases"][4])
        ),
        "a mine missing": lambda rows: rows.pop(sorted(rows)[-1]),
    }


def selftest(args: argparse.Namespace) -> int:
    """The comparison holds a collection equal to itself — and fails on every
    change it is there for. What the tolerance lets through is said, not
    hidden: a number may differ by relative 1e-9 (on an NPV of 1.7e8 USD that
    is 0.17 USD), so one cent passes the TOLERANT comparison and only the
    exact one — two collections on one machine — notices it."""
    rows = _load(args.run)["rows"]
    failed: list[str] = []
    if compare_rows(rows, copy.deepcopy(rows), tolerant=False)[1]:
        failed.append("a collection is not equal to itself")
    for what, change in _tamperings().items():
        changed_rows = copy.deepcopy(rows)
        change(changed_rows)
        noticed = compare_rows(rows, changed_rows, tolerant=True)[1]
        print(f"  {'noticed' if noticed else 'MISSED '} {what}")
        if not noticed:
            failed.append(f"not noticed: {what}")
    # the edge of the tolerance, from both sides
    label = sorted(rows)[0]
    for what, by, exact, tolerant in (
        ("the last bits (1e-12)", 1e-12, True, False),
        ("half the tolerance (5e-10)", 5e-10, True, False),
        ("twice the tolerance (2e-9)", 2e-9, True, True),
    ):
        near = copy.deepcopy(rows)
        outcome = near[label]["cases"][4]["expected"]
        outcome["planningNpv"] = outcome["planningNpv"] * (1 + by)
        got = (
            bool(compare_rows(rows, near, tolerant=False)[1]),
            bool(compare_rows(rows, near, tolerant=True)[1]),
        )
        print(
            f"  {what}: exact {'differs' if got[0] else 'equal'}, "
            f"tolerant {'differs' if got[1] else 'equal'}"
        )
        if got != (exact, tolerant):
            failed.append(f"{what}: exact/tolerant {got}, expected {(exact, tolerant)}")
    cent = copy.deepcopy(rows)
    npv = cent[label]["cases"][4]["expected"]["planningNpv"]
    cent[label]["cases"][4]["expected"]["planningNpv"] = npv + 0.01
    exact_sees = bool(compare_rows(rows, cent, tolerant=False)[1])
    tolerant_sees = bool(compare_rows(rows, cent, tolerant=True)[1])
    print(
        f"  one cent on {npv:,.2f}: exact {'differs' if exact_sees else 'equal'}, tolerant "
        f"{'differs' if tolerant_sees else 'equal'} (relative {0.01 / abs(npv):.1e})"
    )
    if not exact_sees or tolerant_sees != (max(REL_TOL * abs(npv), ABS_TOL) < 0.01):
        failed.append("one cent is not judged as the stated tolerance says")
    print(f"verdict {'PASS' if not failed else f'FAIL ({len(failed)})'}")
    for line in failed:
        print(f"  {line}")
    return 0 if not failed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for mode in ("single", "experiments"):
        c = sub.add_parser(mode)
        c.add_argument("--store", type=Path, required=True)
        c.add_argument("--output", type=Path, required=True)
        c.add_argument("--rows", default=",".join(ROWS))
        c.set_defaults(handler=collect, mode=mode)
    p = sub.add_parser("compare")
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    p.add_argument("--tolerant", action="store_true")
    p.set_defaults(handler=compare)
    r = sub.add_parser("reference")
    r.add_argument("run", type=Path)
    r.add_argument("reference", type=Path)
    r.set_defaults(handler=reference)
    t = sub.add_parser("table")
    t.add_argument("run", type=Path)
    t.set_defaults(handler=table)
    s = sub.add_parser("selftest")
    s.add_argument("run", type=Path)
    s.set_defaults(handler=selftest)
    args = parser.parse_args(argv)
    code: int = args.handler(args)
    return code


if __name__ == "__main__":
    sys.exit(main())

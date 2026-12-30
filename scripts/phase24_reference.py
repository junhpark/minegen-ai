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

THE TWO DESIGN CASES (Phase 24C, rule 238) are not among the 40: a what-if
changes assumptions on fixed geometry, a design comparison designs two layout
candidates again. They are collected and held against the same attachment by
three commands of their own::

    python scripts/phase24_reference.py design --store "$STORE" --output "$OUT/design.json"
    python scripts/phase24_reference.py design-reference "$OUT/design.json" path/to/Reference.json
    python scripts/phase24_reference.py design-selftest "$OUT/design.json" path/to/Reference.json

``design`` defines THREE design experiments on a copy of mine L — the two
candidates in order, reversed (the same baseline), and with the baseline
exchanged — runs them, and reads the stored results back through a NEW
service. The candidates are the catalogue's first and third unless
``--candidates A,B`` names them. ``design-reference`` holds what was stored
against ``designComparison`` of the attachment: a candidate is found by its
ID (never by a rank or a position), its outcome within the tolerance and
everything else exactly, in each of the three runs; the catalogue's ranking
and winner are the attachment's; the rows are in the order of each
definition; the reversed run has the SAME differences as the first and the
exchanged baseline the same numbers with the other sign. ``design-selftest``:
that comparison must FAIL on a changed value, a status, a missing candidate,
two candidates taken for each other, a moved baseline, another order.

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


# --------------------------------------------------------------------------- #
# the two design cases (Phase 24C): two layout candidates designed again
# --------------------------------------------------------------------------- #
DESIGN_FORMAT = "phase24-design-v1"
DESIGN_ROW = "L"
#: the three definitions on the same two candidates: (name, reversed, baseline)
DESIGN_RUNS: tuple[tuple[str, bool, int], ...] = (
    ("forward", False, 0),
    ("reverse", True, 0),
    ("swapped", False, 1),
)
DIFFERENCE_KEYS = (
    "planningNpv",
    "undiscountedNetCashflow",
    "mineDurationDays",
    "firstProductionDay",
    "endDay",
)


def _design(
    work: Path, root: Path, sid: str, wanted: list[str] | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three design experiments on the two candidates, read back by a NEW
    service; what the mine says of its own catalogue and selection, before
    and after."""
    from fastapi.testclient import TestClient

    from minegen.api.deps import (
        get_analysis_service,
        get_design_service,
        get_experiment_service,
        get_scenario_store,
        get_world_service,
    )
    from minegen.main import create_app
    from minegen.services.analysis_service import AnalysisService
    from minegen.services.design_service import DesignService
    from minegen.services.experiment_service import ExperimentService
    from minegen.services.experiment_store import ExperimentStore
    from minegen.services.scenario_service import ScenarioStore
    from minegen.services.world_service import WorldService

    scenarios = ScenarioStore(work)
    worlds = WorldService(scenarios)
    mine_design = DesignService(scenarios, worlds)

    def opened() -> tuple[Any, Any]:
        analysis = AnalysisService(scenarios)
        service = ExperimentService(analysis, ExperimentStore(root))
        app = create_app(autobake=False)
        app.dependency_overrides[get_scenario_store] = lambda: scenarios
        app.dependency_overrides[get_world_service] = lambda: worlds
        app.dependency_overrides[get_design_service] = lambda: mine_design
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

    def facts(client: Any) -> dict[str, Any]:
        catalogue = ok(client.get(f"/api/v1/scenarios/{sid}/design/layout-v2"), 200)
        selected = ok(client.get(f"/api/v1/scenarios/{sid}/design/layout-v2/selected"), 200)
        source = ok(client.get(f"/api/v1/scenarios/{sid}/design/ramp-source"), 200)
        return {
            "winnerId": catalogue["winnerId"],
            "ranking": catalogue["ranking"],
            "selectedCandidateId": selected["candidateId"],
            "activeSource": source["activeSource"],
        }

    client, service = opened()
    out: dict[str, Any] = {"runs": {}}
    did: dict[str, Any] = {"seconds": {}, "workBytes": {}, "stageSeconds": {}}
    kept: dict[str, tuple[str, str]] = {}
    try:
        out["mineBefore"] = facts(client)
        listing = ok(client.get(f"/api/v1/scenarios/{sid}/experiments/design-candidates"), 200)
        if not listing["supported"]:
            raise SystemExit(f"{sid}: no candidate can be designed again: {listing['reasons']}")
        ranked = [c for c in listing["candidates"] if c["eligible"]]
        pair = wanted or [ranked[0]["candidateId"], ranked[2]["candidateId"]]
        out["candidates"] = pair
        out["catalogue"] = {
            "layoutRevision": listing["layoutRevision"],
            "winnerId": listing["winnerId"],
            "ranking": [c["candidateId"] for c in ranked],
        }
        for name, backwards, baseline in DESIGN_RUNS:
            started = time.perf_counter()
            experiment = ok(
                client.post(
                    f"/api/v1/scenarios/{sid}/experiments",
                    json={
                        "kind": "LAYOUT_CANDIDATE",
                        "name": f"reference {name}",
                        "expectedScenarioRevision": listing["scenarioRevision"],
                        "expectedLayoutRevision": listing["layoutRevision"],
                        "candidateIds": pair[::-1] if backwards else pair,
                        "baselineCandidateId": pair[baseline],
                    },
                ),
                201,
            )
            run = ok(client.post(f"/api/v1/experiments/{experiment['experimentId']}/runs"), 202)
            service.wait(experiment["experimentId"], run["runId"], timeout=1800)
            kept[name] = (experiment["experimentId"], run["runId"])
            did["seconds"][name] = round(time.perf_counter() - started, 3)
        out["mineAfter"] = facts(client)
    finally:
        service.close()
    # what a LATER server serves: a new service on the same directory
    client, service = opened()
    try:
        for name, (experiment_id, run_id) in kept.items():
            run = ok(client.get(f"/api/v1/experiments/{experiment_id}/runs/{run_id}"), 200)
            out["runs"][name] = {
                "experimentId": experiment_id,
                "runId": run_id,
                "status": run["status"],
                "counts": run["counts"],
                "baselineCaseId": run["baselineCaseId"],
                "warnings": run["warnings"],
                "cases": [
                    {
                        "candidateId": c["candidateId"],
                        "rank": c["rank"],
                        "ordinal": c["ordinal"],
                        "baseline": c["baseline"],
                        "caseId": c["caseId"],
                        "execution": c["execution"],
                        "expected": c["outcome"],
                        "difference": c["difference"],
                        "error": c["error"],
                    }
                    for c in run["cases"]
                ],
            }
            did["workBytes"][name] = [
                (c["provenance"] or {}).get("workBytes") for c in run["cases"]
            ]
            did["stageSeconds"][name] = [
                {s["stage"]: s["seconds"] for s in c["stages"] or []} for c in run["cases"]
            ]
    finally:
        service.close()
    return out, did


def collect_design(args: argparse.Namespace) -> int:
    store: Path = args.store
    sid = ROWS[DESIGN_ROW]
    if not (store / sid / "scenario.json").is_file():
        print(f"--store {store} holds no {sid}", file=sys.stderr)
        return 2
    wanted = [c for c in (args.candidates or "").split(",") if c] or None
    if wanted is not None and len(wanted) != 2:
        print("--candidates takes exactly two candidate ids: A,B", file=sys.stderr)
        return 2
    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    store_before = tree_state(store / sid)
    with tempfile.TemporaryDirectory(prefix="phase24-design-") as tmp:
        work = Path(tmp) / "store"
        work.mkdir()
        copied = copy_tree(store / sid, work / sid)
        root = Path(tmp) / "experiments"
        found, did = _design(work, root, sid, wanted)
        moved = changed(copied, tree_state(work / sid))
        if moved:
            problems.append(f"the mine's files changed: {moved[:5]}")
        left = sorted(p.name for p in (Path(tmp) / "experiments-work").glob("*/*"))
        if left:
            problems.append(f"a design run left its private root behind: {left[:5]}")
    store_moved = changed(store_before, tree_state(store / sid))
    if store_moved:
        problems.append(f"the store itself changed: {store_moved[:5]}")
    if found["mineBefore"] != found["mineAfter"]:
        problems.append("the mine's own ranking, winner or selection changed")
    for name, run in found["runs"].items():
        if run["status"] != "SUCCEEDED":
            problems.append(f"{name}: the run ended {run['status']}")
    document = {
        "format": DESIGN_FORMAT,
        "mode": "design",
        "source": source_tree(),
        "versions": versions(),
        "scenarioId": sid,
        **found,
        "did": did,
        "fileCount": len(copied),
        "filesChanged": moved,
        "storeUnchanged": not store_moved,
        "problems": problems,
    }
    output.write_text(json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"design: {len(found['candidates'])} candidates of {sid} designed again in "
        f"{len(found['runs'])} runs ({len(copied)} source files, unchanged: {not problems}) at "
        f"{document['source']['gitSha']} dirty={document['source']['gitDirty']} -> {output}"
    )
    for line in problems:
        print(f"  PROBLEM {line}")
    return 0 if not problems else 1


def _load_design(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if loaded.get("format") != DESIGN_FORMAT:
        raise SystemExit(f"{path} is not a {DESIGN_FORMAT} collection")
    return loaded


def design_differences(run: dict[str, Any], ref: dict[str, Any]) -> tuple[int, list[str]]:
    """Where a design collection is not what ``designComparison`` of a file
    collected elsewhere says. Returns how many recorded outcomes were held
    against it, and every difference."""
    found: list[str] = []
    skip = frozenset({"sources"})  # another machine's stat revisions
    wanted = {case["candidateId"]: case for case in ref["cases"]}
    if run.get("scenarioId") != ref.get("scenarioId"):
        found.append(f"scenario {run.get('scenarioId')!r} against {ref.get('scenarioId')!r}")
    catalogue = run.get("catalogue", {})
    if catalogue.get("ranking") != ref.get("rankOrder"):
        found.append("the catalogue ranks its candidates in another order than the reference")
    if catalogue.get("winnerId") != ref.get("winnerId"):
        found.append(f"winner {catalogue.get('winnerId')!r} against {ref.get('winnerId')!r}")
    pair = list(run.get("candidates", []))
    if sorted(pair) != sorted(wanted):
        found.append(f"candidates {pair} against {sorted(wanted)}")
        return 0, found
    for problem in run.get("problems", []):
        found.append(f"the collection reported a problem: {problem}")
    compared = 0
    by_run: dict[str, dict[str, dict[str, Any]]] = {}
    for name, backwards, baseline in DESIGN_RUNS:
        stored = run.get("runs", {}).get(name)
        if stored is None:
            found.append(f"{name}: not in the collection")
            continue
        order = pair[::-1] if backwards else pair
        rows = stored["cases"]
        if [c["candidateId"] for c in rows] != order:
            found.append(f"{name}: the rows are not in the order of the definition")
        if [c["ordinal"] for c in rows] != list(range(1, len(rows) + 1)):
            found.append(f"{name}: the ordinals are not 1, 2 in the order of the rows")
        if [c["candidateId"] for c in rows if c["baseline"]] != [pair[baseline]]:
            found.append(f"{name}: the baseline is not {pair[baseline]}")
        if stored["status"] != "SUCCEEDED":
            found.append(f"{name}: the run ended {stored['status']}")
        by_run[name] = {c["candidateId"]: c for c in rows}
        for candidate, case in wanted.items():
            have = by_run[name].get(candidate)
            where = f"{name} {candidate}"
            if have is None:
                found.append(f"{where}: not in the run")
                continue
            if have["execution"] != "COMPLETED" or have["expected"] is None:
                found.append(f"{where}: {have['execution']}, no outcome")
                continue
            if have["rank"] != case["rank"]:
                found.append(f"{where}: rank {have['rank']} against {case['rank']}")
            if name == "forward":
                compared += 1
            found.extend(
                differences(case["expected"], have["expected"], where, tolerant=True, skip=skip)
            )
    # one candidate is one case in every run, and two candidates are two
    identities = {
        candidate: {rows[candidate]["caseId"] for rows in by_run.values() if candidate in rows}
        for candidate in pair
    }
    if any(len(ids) != 1 for ids in identities.values()):
        found.append("a candidate is not the same case in every run")
    elif len({next(iter(ids)) for ids in identities.values()}) != len(pair):
        found.append("the two candidates are one case")
    if len(by_run) == len(DESIGN_RUNS) and not found:
        first, second = pair
        against_first = by_run["forward"][second]["difference"]
        # a difference is the plain subtraction of two STORED numbers of the
        # same run: it is held against the run's own outcomes, exactly. (Held
        # against the reference it would have to be allowed the cancellation
        # of two numbers that are each only within the tolerance.)
        stored = by_run["forward"]
        for key in DIFFERENCE_KEYS:
            made = stored[second]["expected"][key] - stored[first]["expected"][key]
            if against_first[key] != made:
                found.append(
                    f"forward difference.{key}: {against_first[key]!r} is not "
                    f"candidate - baseline of the stored outcomes ({made!r})"
                )
        if by_run["reverse"][second]["difference"] != against_first:
            found.append("reverse: another order of the SAME baseline changed a difference")
        exchanged = by_run["swapped"][first]["difference"]
        for key in DIFFERENCE_KEYS:
            if exchanged[key] != -against_first[key] or exchanged[key] == 0:
                found.append(f"swapped: {key} is not the same number with the other sign")
        for name, _backwards, baseline in DESIGN_RUNS:
            own = by_run[name][pair[baseline]]["difference"]
            if any(own[key] != 0 for key in DIFFERENCE_KEYS):
                found.append(f"{name}: the baseline differs from itself")
    return compared, found


def design_reference(args: argparse.Namespace) -> int:
    run = _load_design(args.run)
    ref = json.loads(args.reference.read_text(encoding="utf-8"))["designComparison"]
    compared, found = design_differences(run, ref)
    print(
        f"compared {compared} recorded design outcomes of {args.reference.name} with "
        f"{args.run} (each in {len(DESIGN_RUNS)} runs: in order, reversed, baseline exchanged)"
    )
    for line in found[:40]:
        print(f"  DIFFERENT {line}")
    print(f"verdict {'EQUAL' if not found else f'DIFFERENT ({len(found)})'}")
    return 0 if not found else 1


def _design_tamperings() -> dict[str, Callable[[dict[str, Any]], None]]:
    def row(run: dict[str, Any], name: str, index: int) -> dict[str, Any]:
        case: dict[str, Any] = run["runs"][name]["cases"][index]
        return case

    def exchanged(run: dict[str, Any]) -> None:
        a, b = run["runs"]["forward"]["cases"]
        a["expected"], b["expected"] = b["expected"], a["expected"]

    def renamed(run: dict[str, Any]) -> None:
        a, b = run["runs"]["reverse"]["cases"]
        a["candidateId"], b["candidateId"] = b["candidateId"], a["candidateId"]

    def baseline_moved(run: dict[str, Any]) -> None:
        a, b = run["runs"]["forward"]["cases"]
        a["baseline"], b["baseline"] = b["baseline"], a["baseline"]

    def scaled(run: dict[str, Any], key: str, by: float) -> None:
        outcome = row(run, "forward", 1)["expected"]
        outcome[key] = outcome[key] * (1 + by)

    return {
        "a value twice the tolerance": lambda run: scaled(run, "planningNpv", 2e-9),
        "a date in the ninth digit": lambda run: scaled(run, "firstProductionDay", 1e-8),
        "a status": lambda run: row(run, "swapped", 0)["expected"].update(status="FAILED"),
        "a number that became null": lambda run: row(run, "reverse", 0)["expected"].update(
            planningNpv=None
        ),
        "an IRR that became defined": lambda run: row(run, "forward", 0)["expected"][
            "planningIrr"
        ].update(status="DEFINED", annualRate=0.1, reason=None),
        "a candidate missing": lambda run: run["runs"]["forward"]["cases"].pop(),
        "a candidate that was not run": lambda run: row(run, "forward", 1).update(
            execution="NOT_RUN", expected=None
        ),
        "the outcomes of the two candidates exchanged": exchanged,
        "one candidate taken for the other": renamed,
        "the baseline moved": baseline_moved,
        "another order of the rows": lambda run: run["runs"]["forward"]["cases"].reverse(),
        "a rank": lambda run: row(run, "forward", 1).update(rank=2),
        "a difference with the other sign": lambda run: row(run, "forward", 1)["difference"].update(
            planningNpv=-row(run, "forward", 1)["difference"]["planningNpv"]
        ),
        "the exchanged baseline with the same sign": lambda run: row(run, "swapped", 0)[
            "difference"
        ].update(endDay=row(run, "forward", 1)["difference"]["endDay"]),
        "a run missing": lambda run: run["runs"].pop("reverse"),
        "a run that did not succeed": lambda run: run["runs"]["swapped"].update(status="PARTIAL"),
        "another ranking of the catalogue": lambda run: run["catalogue"]["ranking"].reverse(),
        "another winner": lambda run: run["catalogue"].update(winnerId="SOMEBODY-ELSE"),
        "another mine": lambda run: run.update(scenarioId="another-mine"),
        "another pair of candidates": lambda run: run["candidates"].__setitem__(1, "X"),
        "one case for two candidates": lambda run: (
            [
                run["runs"][name]["cases"][index].update(caseId="case_0000000000000000")
                for name in run["runs"]
                for index in (0, 1)
            ]
            and None
        ),
        "a problem of the collection": lambda run: run["problems"].append("it happened"),
    }


def design_selftest(args: argparse.Namespace) -> int:
    """The design comparison holds a collection equal to the reference — and
    fails on every change it is there for. The same on the REFERENCE side: a
    reference value that was changed is a difference too, never a new truth."""
    run = _load_design(args.run)
    ref = json.loads(args.reference.read_text(encoding="utf-8"))["designComparison"]
    failed: list[str] = []
    if design_differences(run, ref)[1]:
        failed.append("the collection is not equal to the reference to begin with")
    for what, change in _design_tamperings().items():
        changed_run = copy.deepcopy(run)
        change(changed_run)
        noticed = design_differences(changed_run, ref)[1]
        print(f"  {'noticed' if noticed else 'MISSED '} {what}")
        if not noticed:
            failed.append(f"not noticed: {what}")
    for what, change_ref in (
        (
            "a reference value changed",
            lambda r: r["cases"][0]["expected"].update(
                planningNpv=r["cases"][0]["expected"]["planningNpv"] + 1.0
            ),
        ),
        ("a reference candidate missing", lambda r: r["cases"].pop()),
        ("a reference status changed", lambda r: r["cases"][1]["expected"].update(status="X")),
        (
            "the reference candidates exchanged",
            lambda r: r["cases"][0].update(candidateId=r["cases"][1]["candidateId"]),
        ),
    ):
        changed_ref = copy.deepcopy(ref)
        change_ref(changed_ref)
        noticed = design_differences(run, changed_ref)[1]
        print(f"  {'noticed' if noticed else 'MISSED '} {what}")
        if not noticed:
            failed.append(f"not noticed: {what}")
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
    d = sub.add_parser("design")
    d.add_argument("--store", type=Path, required=True)
    d.add_argument("--output", type=Path, required=True)
    d.add_argument("--candidates", default="", help="two candidate ids: A,B")
    d.set_defaults(handler=collect_design)
    for name, handler in (
        ("design-reference", design_reference),
        ("design-selftest", design_selftest),
    ):
        q = sub.add_parser(name)
        q.add_argument("run", type=Path)
        q.add_argument("reference", type=Path)
        q.set_defaults(handler=handler)
    args = parser.parse_args(argv)
    code: int = args.handler(args)
    return code


if __name__ == "__main__":
    sys.exit(main())

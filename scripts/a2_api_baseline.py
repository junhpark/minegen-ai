"""A1+A2 (directive §7) — what the EXISTING what-if and sensitivity API answers
on the reference mines, what it leaves on disk and what a request costs.

One command, run unchanged at the parent commit and at the final commit::

    python scripts/a2_api_baseline.py collect --store "$STORE" --output-dir "$OUT"
    python scripts/a2_api_baseline.py compare "$PARENT_OUT" "$FINAL_OUT"
    python scripts/a2_api_baseline.py reference "$OUT" path/to/reference.json

``$STORE`` holds the four reference mines of ``scripts/e2_compare_capacity.py``
(``<run>/store``: L, C1, C2, R with the demo economics). Nothing in it is
written: every request is made on a COPY that keeps each file's size, bytes
and modification time (a revision is a hash of name, size and ``mtime_ns``,
so two runs from one store report the same ``sources`` and whole responses
can be compared exactly). The copy is checked before and after.

``collect`` records, per run: the commit and whether the tree was clean, the
20 single what-ifs (five requests on four mines), the default sensitivity
of every mine, the nine extra requests of the directive on separate copies
of L (no economics, no timeline, a broken economics file, refused inputs),
the OpenAPI document, the state of every source file before and after, and —
with ``--measure`` — seconds (a warm-up, then ``--repeat`` runs, median and
each run), peak Python allocations (a separate run under ``tracemalloc``) and
how often the sources were observed and the timeline builder ran.

``compare`` holds two runs against each other, value for value, sources
included; ``reference`` holds one run against an externally collected set of
responses (another machine: revisions are not comparable there and are the
one thing left out; numbers within the tolerance the existing H3 test uses,
relative 1e-9 or absolute 1e-6; everything else exactly).

Exit 0: collected / equal. Exit 1: a difference or a changed source file.
Exit 2: usage. This script reads the application; it is not imported by it.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import platform
import shutil
import statistics
import subprocess
import sys
import time
import tracemalloc
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

ROWS: dict[str, str] = {
    "L": "e1-l-longhole",
    "C1": "e1-c1-cut-fill",
    "C2": "e1-c2-cut-fill-panel-lift",
    "R": "e2-r-room-pillar",
}
WHAT_IF: dict[str, dict[str, float]] = {
    "BASE": {},
    "D120": {"developmentRate": 1.2},
    "M120": {"miningRate": 1.2},
    "MIX": {"developmentRate": 1.2, "miningRate": 0.8, "discountRate": 1.2},
    "DR120": {"discountRate": 1.2},
}
#: (setup of a separate copy of L, method, operation, request)
ADDITIONAL: tuple[tuple[str, str, str, dict[str, Any]], ...] = (
    ("no_economics", "POST", "what-if", {"developmentRate": 1.2}),
    ("no_economics", "GET", "sensitivity", {"perturbationPct": [5, -5, 5]}),
    ("no_timeline", "POST", "what-if", {"developmentRate": 1.2}),
    ("no_timeline", "GET", "sensitivity", {"perturbationPct": [5, -5, 5]}),
    ("broken_economics", "POST", "what-if", {"developmentRate": 1.2}),
    ("broken_economics", "GET", "sensitivity", {"perturbationPct": [5, -5, 5]}),
    ("unchanged", "POST", "what-if", {"developmentRate": 0}),
    ("unchanged", "GET", "sensitivity", {"perturbationPct": [0]}),
    ("unchanged", "GET", "sensitivity", {"perturbationPct": [5, -5, 5]}),
)
#: (row, name, method, operation, request) — what ``--measure`` times
MEASURED: tuple[tuple[str, str, str, str, dict[str, Any]], ...] = (
    ("L", "BASE", "POST", "what-if", {}),
    ("L", "D120", "POST", "what-if", {"developmentRate": 1.2}),
    ("C2", "BASE", "POST", "what-if", {}),
    ("C2", "D120", "POST", "what-if", {"developmentRate": 1.2}),
    ("L", "SENSITIVITY", "GET", "sensitivity", {}),
)
REL_TOL, ABS_TOL = 1e-9, 1e-6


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


# --------------------------------------------------------------------------- #
# the application under measurement
# --------------------------------------------------------------------------- #
def open_api(store_root: Path) -> Any:
    """The real routers on ``store_root`` (no demo baking, no other service)."""
    from fastapi.testclient import TestClient

    from minegen.api.deps import get_analysis_service, get_scenario_store
    from minegen.main import create_app
    from minegen.services.analysis_service import AnalysisService
    from minegen.services.scenario_service import ScenarioStore

    store = ScenarioStore(store_root)
    app = create_app(autobake=False)
    app.dependency_overrides[get_scenario_store] = lambda: store
    app.dependency_overrides[get_analysis_service] = lambda: AnalysisService(store)
    return TestClient(app)


def call(
    client: Any, scenario_id: str, method: str, operation: str, request: dict[str, Any]
) -> Any:
    url = f"/api/v1/scenarios/{scenario_id}/analysis/{operation}"
    if method == "POST":
        return client.post(url, json=request)
    return client.get(url, params=request)


def answer(response: Any) -> dict[str, Any]:
    return {"httpStatus": response.status_code, "body": response.json()}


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
        "gitStatus": status,
    }


def versions() -> dict[str, str]:
    from importlib.metadata import version

    names = ("fastapi", "pydantic", "numpy", "scipy", "networkx", "starlette")
    return {"python": platform.python_version(), **{n: version(n) for n in names}}


# --------------------------------------------------------------------------- #
# collect
# --------------------------------------------------------------------------- #
def extra_copy(source: Path, target: Path, setup: str, scenario_id: str) -> None:
    """A separate copy of one mine, prepared as the directive names it."""
    copy_tree(source / scenario_id, target / scenario_id)
    mine = target / scenario_id
    if setup == "no_economics":
        (mine / "economics.json").unlink()
    elif setup == "no_timeline":
        (mine / "derived" / "timeline.json").unlink()
    elif setup == "broken_economics":
        (mine / "economics.json").write_text("{", encoding="utf-8")
    elif setup != "unchanged":
        raise SystemExit(f"unknown setup {setup}")


def collect(args: argparse.Namespace) -> int:
    store: Path = args.store
    out: Path = args.output_dir
    rows = [r.strip() for r in args.rows.split(",") if r.strip()]
    if not rows or any(r not in ROWS for r in rows):
        print(f"--rows must name some of {', '.join(ROWS)}", file=sys.stderr)
        return 2
    missing = [ROWS[r] for r in rows if not (store / ROWS[r] / "scenario.json").is_file()]
    if missing:
        print(f"--store {store} has no {', '.join(missing)}", file=sys.stderr)
        return 2
    if out.exists() and any(out.iterdir()):
        print(f"--output-dir {out} is not empty", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    source_before = {r: tree_state(store / ROWS[r]) for r in rows}
    work = out / "work"
    main_store = work / "main"
    main_store.mkdir(parents=True)
    for r in rows:
        copy_tree(store / ROWS[r], main_store / ROWS[r])
    client = open_api(main_store)
    problems: list[str] = []
    report: dict[str, Any] = {
        "formatVersion": 1,
        "source": source_tree(),
        "versions": versions(),
        "script": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "rows": {},
        "additional": [],
    }
    for r in rows:
        sid = ROWS[r]
        before = tree_state(main_store / sid)
        what_if = {
            name: answer(call(client, sid, "POST", "what-if", request))
            for name, request in WHAT_IF.items()
        }
        sensitivity = answer(call(client, sid, "GET", "sensitivity", {}))
        moved = changed(before, tree_state(main_store / sid))
        if moved:
            problems.append(f"{r}: source files changed by the requests: {moved[:5]}")
        report["rows"][r] = {
            "scenarioId": sid,
            "fileCount": len(before),
            "files": before,
            "sourceUnchanged": not moved,
            "whatIf": what_if,
            "sensitivityDefault": sensitivity,
        }
        print(
            f"{r}: "
            + ", ".join(
                f"{n} {a['httpStatus']} {a['body'].get('status')} end {a['body'].get('endDay')}"
                for n, a in what_if.items()
            )
            + f"; sensitivity {sensitivity['httpStatus']} cases "
            f"{len(sensitivity['body'].get('cases', []))}",
            flush=True,
        )
    if "L" in rows:
        prepared: dict[str, Any] = {}
        for index, (setup, method, operation, request) in enumerate(ADDITIONAL):
            if setup not in prepared:
                root = work / f"extra-{setup}"
                extra_copy(store, root, setup, ROWS["L"])
                prepared[setup] = (root, open_api(root))
            root, extra_client = prepared[setup]
            before = tree_state(root)
            got = answer(call(extra_client, ROWS["L"], method, operation, request))
            moved = changed(before, tree_state(root))
            if moved:
                problems.append(f"additional {index} ({setup}): files changed: {moved[:5]}")
            report["additional"].append(
                {
                    "setup": setup,
                    "method": method,
                    "operation": operation,
                    "request": request,
                    "sourceUnchanged": not moved,
                    **got,
                }
            )
            print(
                f"additional {index}: {setup} {method} {operation} → {got['httpStatus']}",
                flush=True,
            )
    openapi = client.get("/openapi.json")
    report["openapi"] = {
        "httpStatus": openapi.status_code,
        "sha256": hashlib.sha256(
            json.dumps(openapi.json(), sort_keys=True).encode("utf-8")
        ).hexdigest(),
    }
    (out / "openapi.json").write_text(
        json.dumps(openapi.json(), indent=1, sort_keys=True), encoding="utf-8"
    )
    if args.measure:
        report["measured"] = measure(store, work / "measure", rows, args.repeat)
    source_after = {r: tree_state(store / ROWS[r]) for r in rows}
    for r in rows:
        moved = changed(source_before[r], source_after[r])
        if moved:
            problems.append(f"{r}: the store given with --store changed: {moved[:5]}")
    report["storeUnchanged"] = source_before == source_after
    report["problems"] = problems
    report["seconds"] = round(time.perf_counter() - started, 1)
    report["verdict"] = "COLLECTED" if not problems else "FAILED"
    (out / "responses.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    if not args.keep_work:
        shutil.rmtree(work, ignore_errors=True)
    print(f"verdict {report['verdict']} in {report['seconds']} s → {out / 'responses.json'}")
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    return 0 if not problems else 1


# --------------------------------------------------------------------------- #
# measure
# --------------------------------------------------------------------------- #
@contextlib.contextmanager
def counted() -> Iterator[dict[str, int]]:
    """How often one request observed its sources and ran the timeline
    builder — counted on the functions themselves, wherever they are called
    from (so the same counters read the code before and after a refactor)."""
    import minegen.analysis.economics as economics
    from minegen.scheduling.builder import MineTimelineBuilder
    from minegen.services.artifact_reader import ArtifactReader
    from minegen.services.scenario_service import ScenarioStore

    counts = {
        "artifactSnapshots": 0,
        "scenarioReads": 0,
        "economicsObservations": 0,
        "timelineBuilds": 0,
    }
    undo: list[Callable[[], None]] = []

    def wrap(owner: Any, name: str, key: str) -> None:
        original = getattr(owner, name)

        def counting(*a: Any, **k: Any) -> Any:
            counts[key] += 1
            return original(*a, **k)

        setattr(owner, name, counting)
        undo.append(lambda: setattr(owner, name, original))

    wrap(ArtifactReader, "snapshot", "artifactSnapshots")
    wrap(ScenarioStore, "get", "scenarioReads")
    wrap(MineTimelineBuilder, "build", "timelineBuilds")
    observe = economics.observe_economics

    def observing(*a: Any, **k: Any) -> Any:
        counts["economicsObservations"] += 1
        return observe(*a, **k)

    # the function is imported by name: rebind it in every module that holds it
    for module in list(sys.modules.values()):
        if module is None or not getattr(module, "__name__", "").startswith("minegen"):
            continue
        for attribute, value in list(vars(module).items()):
            if value is observe:
                setattr(module, attribute, observing)
                undo.append(lambda m=module, a=attribute: setattr(m, a, observe))
    try:
        yield counts
    finally:
        for step in reversed(undo):
            step()


def measure(store: Path, work: Path, rows: list[str], repeat: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    root = work / "store"
    root.mkdir(parents=True)
    wanted = sorted({r for r, *_ in MEASURED if r in rows})
    for r in wanted:
        copy_tree(store / ROWS[r], root / ROWS[r])
    client = open_api(root)
    for r, name, method, operation, request in MEASURED:
        if r not in rows:
            continue
        sid = ROWS[r]
        call(client, sid, method, operation, request)  # warm-up
        seconds: list[float] = []
        for _ in range(repeat):
            t0 = time.perf_counter()
            response = call(client, sid, method, operation, request)
            seconds.append(time.perf_counter() - t0)
            assert response.status_code == 200, response.text[:200]
        with counted() as counts:
            call(client, sid, method, operation, request)
        tracemalloc.start()
        call(client, sid, method, operation, request)
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        row = {
            "row": r,
            "request": name,
            "secondsEach": [round(s, 4) for s in seconds],
            "secondsMedian": round(statistics.median(seconds), 4),
            "peakPythonAllocationsMb": round(peak / 1e6, 1),
            "responseBytes": len(response.content),
            **counts,
        }
        out.append(row)
        print(f"measured {r} {name}: {row}", flush=True)
    return out


# --------------------------------------------------------------------------- #
# compare
# --------------------------------------------------------------------------- #
def differences(
    a: Any, b: Any, path: str = "", *, tolerant: bool = False, skip: frozenset[str] = frozenset()
) -> list[str]:
    """Where two JSON values differ. ``tolerant``: numbers may differ within
    the H3 tolerance; everything else (type, key set, order, null, sign of a
    zero-crossing, text) must be equal either way."""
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


def _load(run: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((run / "responses.json").read_text(encoding="utf-8"))
    return loaded


def compare(args: argparse.Namespace) -> int:
    first, second = _load(args.first), _load(args.second)
    found: list[str] = []
    for key in ("rows", "additional"):
        found.extend(differences(first[key], second[key], key))
    if first["openapi"] != second["openapi"]:
        found.append(f"openapi: {first['openapi']['sha256']} against {second['openapi']['sha256']}")
    for run, label in ((first, "first"), (second, "second")):
        if run["problems"] or not run["storeUnchanged"]:
            found.append(f"the {label} run reported problems: {run['problems'][:3]}")
    single = sum(len(r["whatIf"]) for r in first["rows"].values())
    cases = sum(
        len(r["sensitivityDefault"]["body"].get("cases", [])) for r in first["rows"].values()
    )
    print(
        f"first  {first['source']['gitSha']} dirty={first['source']['gitDirty']}\n"
        f"second {second['source']['gitSha']} dirty={second['source']['gitDirty']}\n"
        f"compared: {single} what-if responses, {len(first['rows'])} default sensitivities "
        f"({cases} cases), {len(first['additional'])} additional requests, "
        f"{sum(r['fileCount'] for r in first['rows'].values())} source file states, OpenAPI"
    )
    for line in found[:40]:
        print(f"  DIFFERENT {line}")
    print(f"verdict {'EQUAL' if not found else f'DIFFERENT ({len(found)})'}")
    return 0 if not found else 1


def reference(args: argparse.Namespace) -> int:
    """One run against responses collected elsewhere (the directive's JSON)."""
    run = _load(args.run)
    ref = json.loads(args.reference.read_text(encoding="utf-8"))
    found: list[str] = []
    compared = 0
    skip = frozenset({"sources"})  # another machine's stat revisions
    for label, row in ref["rows"].items():
        if label not in run["rows"]:
            continue
        for name, expected in row["expected"].items():
            got = run["rows"][label]["whatIf"][name]
            compared += 1
            if got["httpStatus"] != 200:
                found.append(f"{label}.{name}: HTTP {got['httpStatus']}")
            found.extend(
                differences(expected, got["body"], f"{label}.{name}", tolerant=True, skip=skip)
            )
    if "L" in run["rows"] and "longholeGetSensitivityDefault" in ref:
        compared += 1
        found.extend(
            differences(
                ref["longholeGetSensitivityDefault"],
                run["rows"]["L"]["sensitivityDefault"]["body"],
                "L.sensitivityDefault",
                tolerant=True,
                skip=skip,
            )
        )
    for index, expected in enumerate(ref.get("additionalChecks", [])):
        if index >= len(run["additional"]):
            break
        got = run["additional"][index]
        compared += 1
        where = f"additional[{index}] {expected['setup']} {expected['operation']}"
        for key in ("setup", "method", "operation", "request"):
            if expected[key] != got[key]:
                found.append(f"{where}: {key} {expected[key]!r} against {got[key]!r}")
        if expected["httpStatus"] != got["httpStatus"]:
            found.append(f"{where}: HTTP {expected['httpStatus']} against {got['httpStatus']}")
            continue
        body, want = got["body"], dict(expected["expected"])
        count = want.pop("caseCount", None)
        if count is not None and len(body.get("cases", [])) != count:
            found.append(f"{where}: {count} cases against {len(body.get('cases', []))}")
        # a successful GET is recorded there in part: the recorded fields only
        part = {k: body.get(k) for k in want} if expected["method"] == "GET" else body
        if expected["httpStatus"] == 422:
            continue  # the validation text names the framework's version
        found.extend(differences(want, part, where, tolerant=True, skip=skip))
    print(f"compared {compared} recorded answers of {args.reference.name} with {args.run}")
    for line in found[:40]:
        print(f"  DIFFERENT {line}")
    print(f"verdict {'EQUAL' if not found else f'DIFFERENT ({len(found)})'}")
    return 0 if not found else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--store", type=Path, required=True)
    c.add_argument("--output-dir", type=Path, required=True)
    c.add_argument("--rows", default=",".join(ROWS))
    c.add_argument("--measure", action="store_true")
    c.add_argument("--repeat", type=int, default=5)
    c.add_argument("--keep-work", action="store_true")
    c.set_defaults(handler=collect)
    p = sub.add_parser("compare")
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    p.set_defaults(handler=compare)
    r = sub.add_parser("reference")
    r.add_argument("run", type=Path)
    r.add_argument("reference", type=Path)
    r.set_defaults(handler=reference)
    args = parser.parse_args(argv)
    if args.command == "collect" and args.repeat < 3:
        parser.error("--repeat must be at least 3")
    result: int = args.handler(args)
    return result


if __name__ == "__main__":
    sys.exit(main())

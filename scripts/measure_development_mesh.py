#!/usr/bin/env python
"""Measure one development-mesh build of a stored mine, stage by stage.

Run from the repository root, with the pinned verification environment, while
NOTHING ELSE of weight runs on the machine (the numbers of a shared machine are
the numbers of the other work):

    python scripts/measure_development_mesh.py \
        --store "$OUT/e2/store" --scenario e1-l-longhole \
        --work "$OUT/measure" --runs 3 --output "$OUT/development_mesh.json"

``--store`` is only read: the mine is copied to ``--work`` (new or empty) once
per run and generated there, through ``DesignService.generate_development_mesh``
— the function the job runs. Every file of the source mine is compared before
and after (name, size, ``mtime_ns``, SHA-256).

Each run is its own process, so the peak resident size is the run's own and no
run inherits another's caches. Recorded per run:

* wall and CPU seconds of the whole call, the peak resident size;
* wall seconds per stage — sweep, junction envelopes, junction cuts, render
  rebuild of the cut tubes, report, render merge, GLB write, publish — taken at
  the builder's own function boundaries (the functions are wrapped by name; no
  product code is changed by measuring);
* every progress event the build emitted, with the second it arrived and the
  longest silence between two events;
* the junctions: how many, the seconds of each, the ten slowest;
* the result: triangles, GLB bytes, the GLB's SHA-256 and the report's
  ``generationSeconds``.

The summary gives the median, the minimum and the maximum of the runs and says
whether every run produced the same GLB bytes.

EXIT CODE: 0 when every run succeeded, produced the same bytes and left the
source untouched; 1 otherwise; 2 for a usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "backend" / "src"

#: the stages, in the order the build passes through them
STAGES = (
    "sweep",
    "junctionEnvelopes",
    "junctionCuts",
    "junctionRender",
    "report",
    "renderMerge",
    "glbWrite",
    "publish",
)


def _tree(path: Path) -> dict[str, tuple[int, int, str]]:
    out: dict[str, tuple[int, int, str]] = {}
    for file in sorted(p for p in path.rglob("*") if p.is_file()):
        stat = file.stat()
        out[str(file.relative_to(path))] = (
            stat.st_size,
            stat.st_mtime_ns,
            hashlib.sha256(file.read_bytes()).hexdigest(),
        )
    return out


def _one(store: Path, scenario_id: str, work: Path) -> dict[str, Any]:
    """One build, in this process. ``work`` holds a private copy of the mine."""
    sys.path.insert(0, str(SRC))
    os.environ["MINEGEN_DEMOS_AUTOBAKE"] = "0"
    scenarios = work / "scenarios"
    shutil.copytree(store / scenario_id, scenarios / scenario_id)

    from minegen.design import development_mesh as dm
    from minegen.design import glb_writer
    from minegen.services import design_service as ds
    from minegen.services.scenario_service import ScenarioStore
    from minegen.services.world_service import WorldService

    seconds: dict[str, float] = dict.fromkeys(STAGES, 0.0)
    calls: dict[str, int] = dict.fromkeys(STAGES, 0)
    junction_seconds: dict[str, float] = {}
    inside_cuts = [False]

    def timed(stage: str, fn: Any) -> Any:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            t0 = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                seconds[stage] += time.perf_counter() - t0
                calls[stage] += 1

        return wrapper

    def per_junction(fn: Any, junction_arg: int) -> Any:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            t0 = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                junction = args[junction_arg]
                node = getattr(junction, "node_id", "?")
                junction_seconds[node] = junction_seconds.get(node, 0.0) + time.perf_counter() - t0

        return wrapper

    builder = dm.DevelopmentMeshBuilder
    original_open = builder._open_junctions
    original_render = builder.render
    original_sweep = builder.sweep
    original_envelope = dm.TubeEnvelope.build

    def open_junctions(self: Any, *args: Any, **kwargs: Any) -> Any:
        # everything inside the junction pass that is not an envelope build or
        # a render rebuild is the cutting itself
        t0 = time.perf_counter()
        before = seconds["junctionEnvelopes"] + seconds["junctionRender"]
        inside_cuts[0] = True
        try:
            return original_open(self, *args, **kwargs)
        finally:
            inside_cuts[0] = False
            other = seconds["junctionEnvelopes"] + seconds["junctionRender"] - before
            seconds["junctionCuts"] += time.perf_counter() - t0 - other
            calls["junctionCuts"] += 1

    def render(self: Any, *args: Any, **kwargs: Any) -> Any:
        if not inside_cuts[0]:  # the sweep's own first render is part of the sweep
            return original_render(self, *args, **kwargs)
        return timed("junctionRender", original_render)(self, *args, **kwargs)

    def envelope(*args: Any, **kwargs: Any) -> Any:
        if not inside_cuts[0]:
            return original_envelope(*args, **kwargs)
        return timed("junctionEnvelopes", original_envelope)(*args, **kwargs)

    builder._open_junctions = open_junctions  # type: ignore[method-assign]
    builder.render = render  # type: ignore[method-assign]
    builder.sweep = timed("sweep", original_sweep)  # type: ignore[method-assign]
    dm.TubeEnvelope.build = staticmethod(envelope)  # type: ignore[method-assign]
    builder._report = timed("report", builder._report)  # type: ignore[method-assign]
    dm.batch_render = timed("renderMerge", dm.batch_render)
    glb_writer.write_glb = timed("glbWrite", glb_writer.write_glb)
    dm.cut_tube = per_junction(dm.cut_tube, 3)
    ds.publish_bytes = timed("publish", ds.publish_bytes)
    ds.publish_text = timed("publish", ds.publish_text)

    events: list[dict[str, Any]] = []
    t_start = [0.0]

    def on_progress(event: Any) -> None:
        record = event.to_dict()
        record["atSeconds"] = time.perf_counter() - t_start[0]
        events.append(record)

    store_obj = ScenarioStore(scenarios)
    service = ds.DesignService(store_obj, WorldService(store_obj))
    cpu0 = time.process_time()
    t_start[0] = time.perf_counter()
    report = service.generate_development_mesh(scenario_id, on_progress)
    wall = time.perf_counter() - t_start[0]
    cpu = time.process_time() - cpu0

    glb = scenarios / scenario_id / "derived" / "development_mesh.glb"
    data = glb.read_bytes() if glb.exists() else b""
    at = [0.0] + [e["atSeconds"] for e in events] + [wall]
    gaps = [b - a for a, b in itertools.pairwise(at)]
    slowest = sorted(junction_seconds.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    junctions = report.get("junctions") or {}
    return {
        "status": report.get("status"),
        "failureReason": report.get("failureReason"),
        "wallSeconds": wall,
        "cpuSeconds": cpu,
        "peakResidentMiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0,
        "stageSeconds": seconds,
        "stageCalls": calls,
        "unattributedSeconds": wall - sum(seconds.values()),
        "progressEventCount": len(events),
        "progressStages": sorted({str(e.get("stage")) for e in events}),
        "firstProgressAtSeconds": events[0]["atSeconds"] if events else None,
        "lastProgressAtSeconds": events[-1]["atSeconds"] if events else None,
        "lastProgressBeforeTheEnd": events[-2] if len(events) > 1 else None,
        "longestSilenceSeconds": max(gaps) if gaps else wall,
        "highestProgressBeforeTheEnd": max(
            (float(e.get("progress", 0.0)) for e in events[:-1]), default=None
        ),
        "developmentCount": report.get("developmentCount"),
        "junctionCount": junctions.get("count"),
        "junctionsCut": len(junction_seconds),
        "junctionSecondsTotal": sum(junction_seconds.values()),
        "slowestJunctions": [{"nodeId": k, "seconds": v} for k, v in slowest],
        "triangleCount": report.get("triangleCount"),
        "renderVertexCount": report.get("renderVertexCount"),
        "glbBytes": len(data),
        "glbSha256": hashlib.sha256(data).hexdigest() if data else None,
        "reportGenerationSeconds": report.get("generationSeconds"),
    }


def _environment() -> dict[str, Any]:
    sys.path.insert(0, str(SRC))
    import numpy

    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=False
    ).stdout.strip()
    return {
        "head": head,
        "workingTreeClean": dirty == "",
        "python": platform.python_version(),
        "numpy": numpy.__version__,
        "cpuCount": os.cpu_count(),
        "loadAverageAtStart": list(os.getloadavg()),
        "threadVariables": {
            name: os.environ.get(name)
            for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
        },
    }


def _spread(values: list[float]) -> dict[str, float]:
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--store", required=True, type=Path)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.one:
        print(json.dumps(_one(args.store, args.scenario, args.work)))
        return 0

    source = args.store / args.scenario
    if not (source / "scenario.json").is_file():
        print(f"no mine '{args.scenario}' in {args.store}", file=sys.stderr)
        return 2
    if args.runs < 1:
        print("--runs must be at least 1", file=sys.stderr)
        return 2
    if args.work.exists() and any(args.work.iterdir()):
        print(f"{args.work} is not empty", file=sys.stderr)
        return 2
    args.work.mkdir(parents=True, exist_ok=True)

    before = _tree(source)
    environment = _environment()
    runs: list[dict[str, Any]] = []
    for index in range(args.runs):
        completed = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--one",
                "--store",
                str(args.store),
                "--scenario",
                args.scenario,
                "--work",
                str(args.work / f"run{index + 1}"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            print(completed.stderr[-4000:], file=sys.stderr)
            print(f"run {index + 1} did not finish", file=sys.stderr)
            return 1
        run = json.loads(completed.stdout.strip().splitlines()[-1])
        runs.append(run)
        print(
            f"run {index + 1}: {run['status']} wall {run['wallSeconds']:.2f} s, "
            f"cpu {run['cpuSeconds']:.2f} s, peak {run['peakResidentMiB']:.0f} MiB, "
            f"longest silence {run['longestSilenceSeconds']:.2f} s",
            flush=True,
        )
    after = _tree(source)

    hashes = sorted({str(run["glbSha256"]) for run in runs})
    summary = {
        "scenario": args.scenario,
        "environment": environment,
        "runs": runs,
        "wallSeconds": _spread([r["wallSeconds"] for r in runs]),
        "cpuSeconds": _spread([r["cpuSeconds"] for r in runs]),
        "peakResidentMiB": _spread([r["peakResidentMiB"] for r in runs]),
        "longestSilenceSeconds": _spread([r["longestSilenceSeconds"] for r in runs]),
        "stageSeconds": {
            stage: _spread([r["stageSeconds"][stage] for r in runs]) for stage in STAGES
        },
        "glbSha256": hashes,
        "sameBytesEveryRun": len(hashes) == 1,
        "sourceFiles": len(before),
        "sourceUnchanged": before == after,
    }
    text = json.dumps(summary, indent=2, sort_keys=True)
    if args.output is not None:
        args.output.write_text(text + "\n", encoding="utf-8")
    wall = summary["wallSeconds"]
    print(
        f"{args.scenario}: wall median {wall['median']:.2f} s "
        f"(min {wall['min']:.2f}, max {wall['max']:.2f}) over {len(runs)} runs; "
        f"same bytes every run: {summary['sameBytesEveryRun']}; "
        f"source unchanged: {summary['sourceUnchanged']}"
    )
    for stage in STAGES:
        spread = summary["stageSeconds"][stage]
        print(f"  {stage:<18} median {spread['median']:8.2f} s")
    ok = (
        all(run["status"] == "SUCCESS" for run in runs)
        and summary["sameBytesEveryRun"]
        and summary["sourceUnchanged"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

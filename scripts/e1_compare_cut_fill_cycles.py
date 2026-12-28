#!/usr/bin/env python
"""E1 (rule 232) — compare the Cut & Fill fill cycles on the reference mine.

Run from the repository root, with the pinned verification environment:

    OUT=$(mktemp -d)
    python scripts/e1_compare_cut_fill_cycles.py --output-dir "$OUT" --sensitivity

The output directory must be new or EMPTY: nothing is ever overwritten, and
no stored scenario, user file or baked demo is written to (a stored demo
directory given with ``--stored-demos`` is only read, and its file hashes are
compared before and after).

Rows (all generated through the application's own HTTP routes, exactly as the
demo baker does — ``minegen.demos.bake.DemoBaker``):

    D-longhole   the built-in Longhole demo recipe (BASELINE, seed 1, one
                 fault, one production shaft), regenerated
    D-cut-fill   the built-in Cut & Fill demo recipe, regenerated
    L            the same orebody, Longhole, NO shaft
    C1           the same orebody, Cut & Fill, PER_CUT_V1 (no shaft)
    C2           C1's scenario + fillCycle PANEL_LIFT_V2 (``--fill-prep-days``
                 per cycle, declared strike limit ``--fill-strike-limit-m``)

For every row the script reports the inputs (with normalized hashes), the
quantities, the schedule milestones, the critical path and its decomposition,
the concurrency actually reached and — when planning economics are
configured — the Planning NPV. ``--sensitivity`` adds the one-factor-at-a-time
experiments of C1 and C2, each on an in-memory clone (nothing is persisted;
the store's file hashes are compared before and after).

INDEPENDENT RECHECK. ``recheck_schedule`` / ``critical_path`` read ONLY the
task list of a ``timeline.json`` — ids, durations, dependencies, stored days —
and never call the production scheduler: missing or duplicate ids, cycles,
non-finite or negative values are refused, every earliest start / end is
recomputed in topological order and compared with the stored value, and the
critical path is walked back from the last-ending task.

EXIT CODE (PR #65 review B3 — a run that verified nothing is never a success):

    0  PASS            every requested row was generated and its schedule
                       rechecked; every requested experiment ran and holds;
                       no store or stored-demo file changed
    1  FAILED          a row could not be generated, a requested row or
                       experiment is missing, no schedule was verified, a
                       recheck / reconciliation / experiment check does not
                       hold, or a file changed
    2  usage           an input is not valid — refused BEFORE anything is
                       generated (a non-positive or non-finite fill-cycle
                       input, an unknown row, ``--sensitivity`` without C1 /
                       C2, a non-empty output directory)
    3  NOT_APPLICABLE  nothing failed, but a requested row or experiment is
                       not applicable: the production reported the typed
                       ``FILL_CYCLE_STRIKE_LIMIT_EXCEEDED`` (a declared limit
                       the panels exceed). The comparison was NOT made.

``run.json`` records ``verdict``, ``exitCode`` and every reason.

Everything here is a synthetic PLANNING comparison of two declared scheduling
scenarios. It is not a production forecast, a mine life, an equipment or
fill-plant capacity statement, or a ranking of the two cycles.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND / "src") not in sys.path:
    sys.path.insert(0, str(BACKEND / "src"))

YEAR_DAYS = 365.0
DAY_TOLERANCE = 1e-6
EXIT_PASS, EXIT_FAILED, EXIT_USAGE, EXIT_NOT_APPLICABLE = 0, 1, 2, 3
#: the ONE production failure that is a RESULT of the comparison rather than
#: an error of the run: the declared strike-length limit is below the actual
#: panels. Identified by the typed code the persisted production result
#: carries — never by which row failed and never from an exception's text.
NOT_APPLICABLE_CODE = "FILL_CYCLE_STRIKE_LIMIT_EXCEEDED"
DEVELOPMENT = "DEVELOPMENT"
PREP = "STOPE_PREPARATION"
STOPING = "STOPING"
MUCKING = "MUCKING"
BACKFILL = "BACKFILL"
CURE = "CURE_BACKFILL"
#: the critical-path categories, in report order
CATEGORIES = (
    "development",
    "preparation",
    "stoping",
    "mucking",
    "backfill",
    "curePlain",
    "cureCemented",
)

# --------------------------------------------------------------------------- #
# 1. Independent recheck — task list and dependencies ONLY
# --------------------------------------------------------------------------- #


class ScheduleRecheckError(ValueError):
    """The task list is not a schedule (missing / duplicate id, cycle, bad number)."""


def recheck_schedule(tasks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Recompute every earliest start / end from ``durationDays`` and
    ``dependencies`` alone and compare with the stored ``startDay`` /
    ``endDay``. Raises ``ScheduleRecheckError`` on a structural defect;
    returns the recomputed windows and the largest disagreement."""
    by_id: dict[str, Mapping[str, Any]] = {}
    for t in tasks:
        tid = str(t["id"])
        if tid in by_id:
            raise ScheduleRecheckError(f"duplicate task id {tid}")
        for key in ("durationDays", "startDay", "endDay"):
            value = t[key]
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ScheduleRecheckError(f"task {tid} {key} is not a number: {value!r}")
            if not math.isfinite(float(value)):
                raise ScheduleRecheckError(f"task {tid} {key} is not finite: {value!r}")
        if float(t["durationDays"]) < 0.0 or float(t["startDay"]) < 0.0:
            raise ScheduleRecheckError(f"task {tid} has a negative duration or start")
        deps = [str(d) for d in t["dependencies"]]
        if len(set(deps)) != len(deps):
            raise ScheduleRecheckError(f"task {tid} lists a dependency twice")
        if tid in deps:
            raise ScheduleRecheckError(f"task {tid} depends on itself")
        by_id[tid] = t
    indegree = dict.fromkeys(by_id, 0)
    dependents: dict[str, list[str]] = {tid: [] for tid in by_id}
    for tid, t in by_id.items():
        for dep in t["dependencies"]:
            if dep not in by_id:
                raise ScheduleRecheckError(f"task {tid} depends on missing task {dep}")
            indegree[tid] += 1
            dependents[str(dep)].append(tid)
    ready = sorted((tid for tid, n in indegree.items() if n == 0), reverse=True)
    window: dict[str, tuple[float, float]] = {}
    while ready:
        tid = ready.pop()
        t = by_id[tid]
        start = max((window[str(d)][1] for d in t["dependencies"]), default=0.0)
        window[tid] = (start, start + float(t["durationDays"]))
        released = []
        for nxt in dependents[tid]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                released.append(nxt)
        if released:
            ready.extend(released)
            ready.sort(reverse=True)
    if len(window) != len(by_id):
        stuck = sorted(tid for tid, n in indegree.items() if n > 0)[:5]
        raise ScheduleRecheckError(f"the task graph has a cycle (unresolved: {stuck})")
    worst = 0.0
    worst_id = None
    for tid, t in by_id.items():
        start, end = window[tid]
        diff = max(abs(start - float(t["startDay"])), abs(end - float(t["endDay"])))
        if diff > worst:
            worst, worst_id = diff, tid
    return {
        "taskCount": len(by_id),
        "dependencyCount": sum(len(t["dependencies"]) for t in by_id.values()),
        "maxAbsDayDifference": worst,
        "worstTaskId": worst_id,
        "recomputedEndDay": max((end for _, end in window.values()), default=0.0),
        "agrees": worst <= DAY_TOLERANCE,
        "window": window,
    }


def critical_path(
    tasks: Sequence[Mapping[str, Any]],
    window: Mapping[str, tuple[float, float]],
    target_id: str | None = None,
) -> dict[str, Any]:
    """Walk back from ``target_id`` (default: the task that ends last; ties →
    the smallest id, all ties recorded) through, at every step, the
    predecessor that ends latest (ties → the smallest id, recorded). The
    durations of the tasks on the path add up to the target's end day — a
    predecessor's time is counted once, as that task, never again as
    'waiting'."""
    by_id = {str(t["id"]): t for t in tasks}
    if target_id is None:
        last = max(end for _, end in window.values())
        enders = sorted(tid for tid, (_, end) in window.items() if abs(end - last) <= DAY_TOLERANCE)
        target_id = enders[0]
        end_ties = enders[1:]
    else:
        end_ties = []
    path: list[dict[str, Any]] = []
    current: str | None = target_id
    while current is not None:
        t = by_id[current]
        start, end = window[current]
        deps = sorted(str(d) for d in t["dependencies"])
        if deps:
            latest = max(window[d][1] for d in deps)
            binding = [d for d in deps if abs(window[d][1] - latest) <= DAY_TOLERANCE]
            predecessor: str | None = binding[0]
            ties = binding[1:]
            slack_start = start - latest
        else:
            predecessor, ties, slack_start = None, [], start
        path.append(
            {
                "taskId": current,
                "taskType": str(t["taskType"]),
                "targetKind": str(t["targetKind"]),
                "targetId": str(t["targetId"]),
                "startDay": start,
                "endDay": end,
                "durationDays": float(t["durationDays"]),
                "criticalPredecessor": predecessor,
                "tiedPredecessors": ties,
                # > 0 only if a task starts later than its predecessors allow
                "unexplainedGapDays": slack_start,
            }
        )
        current = predecessor
    path.reverse()
    return {"targetTaskId": target_id, "endTies": end_ties, "path": path}


# --------------------------------------------------------------------------- #
# 2. Reading a generated row (documents only)
# --------------------------------------------------------------------------- #


def canonical_hash(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def file_hashes(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def arrays_hash(path: Path) -> str:
    """Normalized hash of ``arrays.npz``: every array's name, dtype, shape and
    bytes (the container's own timestamps do not enter)."""
    import numpy as np

    digest = hashlib.sha256()
    with np.load(path) as data:
        for name in sorted(data.files):
            array = np.ascontiguousarray(data[name])
            digest.update(name.encode())
            digest.update(str(array.dtype).encode())
            digest.update(str(array.shape).encode())
            digest.update(array.tobytes())
    return digest.hexdigest()[:16]


def _strip(value: Any, drop: frozenset[str]) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v, drop) for k, v in value.items() if k not in drop}
    if isinstance(value, list):
        return [_strip(v, drop) for v in value]
    return value


#: provenance keys that differ between two generations of the same content
#: (file revisions are stat-based, rule 60) — dropped before a content hash
REVISION_KEYS = frozenset(
    {
        "sourceRevision",
        "scenarioRevision",
        "arraysRevision",
        "levelsRevision",
        "networkRevision",
        "networkSourceRevision",
        "catalogueRevision",
        "selectionRevision",
        "shaftsRevision",
        "publication",
    }
)


def content_hash(document: Any, extra_drop: Iterable[str] = ()) -> str:
    return canonical_hash(_strip(document, REVISION_KEYS | frozenset(extra_drop)))


def load_row(store: Path, scenario_id: str) -> dict[str, Any]:
    root = store / scenario_id
    derived = root / "derived"

    def read(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    return {
        "scenarioId": scenario_id,
        "root": root,
        "scenario": read(root / "scenario.json"),
        "economics": read(root / "economics.json"),
        "world": read(derived / "world.json"),
        "levels": read(derived / "levels.json"),
        "network": read(derived / "network.json"),
        "stopes": read(derived / "stopes.json"),
        "timeline": read(derived / "timeline.json"),
        "shafts": read(derived / "shafts.json"),
    }


def input_summary(row: Mapping[str, Any]) -> dict[str, Any]:
    scenario = row["scenario"]
    mining = scenario["mining"]
    return {
        "seed": scenario.get("seed"),
        "method": mining["method"],
        "methodParameters": mining.get("methodParameters"),
        "sublevelInterval": mining["sublevelInterval"],
        "shaftSpecs": len((scenario.get("shafts") or {}).get("specs") or []),
        "orebody": scenario["orebody"],
        "faults": scenario["geology"]["faults"],
        "schedule": scenario["schedule"],
        "economicsConfigured": row["economics"] is not None,
        "hashes": {
            "worldArrays": arrays_hash(row["root"] / "arrays.npz"),
            "worldStats": canonical_hash((row["world"] or {}).get("stats")),
            "world": canonical_hash(scenario["world"]),
            "terrain": canonical_hash(scenario["terrain"]),
            "orebody": canonical_hash(scenario["orebody"]),
            "geology": canonical_hash(scenario["geology"]),
            "design": canonical_hash(scenario["design"]),
            "ramp": canonical_hash(scenario["ramp"]),
            "layout": canonical_hash(scenario.get("layout")),
            "tunnelProfile": canonical_hash(scenario["tunnelProfile"]),
            "schedule": canonical_hash(scenario["schedule"]),
            "economics": canonical_hash(row["economics"]),
            "levelsContent": content_hash(row["levels"]),
            "networkContent": content_hash(row["network"]),
            "productionContent": content_hash(row["stopes"]),
            "productionGeometry": content_hash(row["stopes"], ("fillCyclePlan",)),
            "timelineContent": content_hash(row["timeline"]),
        },
    }


#: scenario sections two rows of the SAME reference mine must share
COMMON_SECTIONS = (
    "seed",
    "world",
    "terrain",
    "orebody",
    "geology",
    "design",
    "ramp",
    "layout",
    "portal",
    "tunnelProfile",
    "fieldSampling",
    "schedule",
)


def common_input_comparison(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    """Which declared inputs two rows share — judged section by section and
    on the generated world itself, never on the seed alone."""
    sa, sb = a["scenario"], b["scenario"]
    sections = {key: sa.get(key) == sb.get(key) for key in COMMON_SECTIONS}
    sections["mining.sublevelInterval"] = (
        sa["mining"]["sublevelInterval"] == sb["mining"]["sublevelInterval"]
    )
    return {
        "sections": sections,
        "worldArraysIdentical": arrays_hash(a["root"] / "arrays.npz")
        == arrays_hash(b["root"] / "arrays.npz"),
        "worldStatsIdentical": (a["world"] or {}).get("stats") == (b["world"] or {}).get("stats"),
        "economicsIdentical": a["economics"] == b["economics"],
        "differs": sorted(
            key for key in ("mining", "shafts", "name") if sa.get(key) != sb.get(key)
        ),
        "allCommonInputsEqual": all(sections.values()),
    }


# --------------------------------------------------------------------------- #
# 3. Schedule analysis of one row (documents only)
# --------------------------------------------------------------------------- #


def _max_overlap(windows: Iterable[tuple[float, float, float]]) -> tuple[int, float]:
    """Largest number of half-open windows [start, end) open at once, and the
    largest simultaneous sum of their weights."""
    events: list[tuple[float, int, float]] = []
    for start, end, weight in windows:
        if end > start:
            events.append((start, 1, weight))
            events.append((end, -1, weight))
    events.sort(key=lambda e: (e[0], e[1]))  # an end before a start on the same day
    count = best = 0
    total = best_total = 0.0
    for _, kind, weight in events:
        count += kind
        total += kind * weight
        best = max(best, count)
        best_total = max(best_total, total)
    return best, best_total


def _category(task: Mapping[str, Any], cemented_cure: frozenset[str]) -> str:
    kind = str(task["taskType"])
    if str(task["targetKind"]) == DEVELOPMENT:
        return "development"
    if kind == PREP:
        return "preparation"
    if kind == STOPING:
        return "stoping"
    if kind == MUCKING:
        return "mucking"
    if kind == BACKFILL:
        return "backfill"
    if kind == CURE:
        return "cureCemented" if str(task["id"]) in cemented_cure else "curePlain"
    raise ValueError(f"unknown task type {kind}")


def schedule_summary(row: Mapping[str, Any]) -> dict[str, Any]:
    """Everything the report says about a row's schedule, from its persisted
    documents: the recheck, the milestones, the task-day totals, the critical
    paths with their decomposition and gates, the concurrency reached and the
    yearly tonnes."""
    timeline = row["timeline"]
    production = row["stopes"]
    tasks: list[dict[str, Any]] = timeline["tasks"]
    check = recheck_schedule(tasks)
    window: dict[str, tuple[float, float]] = check.pop("window")
    by_id = {str(t["id"]): t for t in tasks}
    production_tasks = [t for t in tasks if t["targetKind"] != DEVELOPMENT]
    # -- which cures are cemented sill-mat cures (production artifact) -------- #
    cemented_cut = {
        str(b["sourceCutId"]) for b in production.get("backfills", []) if b.get("cemented")
    }
    cycles = ((timeline.get("production") or {}).get("fillCycles")) or []
    cure_cycle = {str(c["cureTaskId"]): c for c in cycles}
    cemented_cure = frozenset(
        str(t["id"])
        for t in production_tasks
        if t["taskType"] == CURE
        and (
            cure_cycle[str(t["id"])]["cemented"]
            if str(t["id"]) in cure_cycle
            else str(t["targetId"]) in cemented_cut
        )
    )
    # -- panel / block of every production target (Cut & Fill) ---------------- #
    cut_panel = {str(c["id"]): str(c["panelId"]) for c in production.get("cuts", [])}
    cut_block = {str(c["id"]): str(c["blockId"]) for c in production.get("cuts", [])}
    cut_index = {str(c["id"]): int(c["panelIndex"]) for c in production.get("cuts", [])}

    def gate_kind(task: Mapping[str, Any], predecessor: Mapping[str, Any]) -> str:
        if str(predecessor["targetKind"]) == DEVELOPMENT:
            return "ACCESS_DEVELOPMENT"
        if task["taskType"] != PREP:
            return "IN_SEQUENCE"
        a, b = str(task["targetId"]), str(predecessor["targetId"])
        if a not in cut_panel or b not in cut_panel:
            return "PREVIOUS_UNIT"
        if cut_panel[a] == cut_panel[b]:
            return "PANEL_SERIAL"
        if cut_block[a] != cut_block[b] and cut_index[a] == cut_index[b]:
            return "VERTICAL_GATE"
        return "PANEL_SLOT"

    def decompose(target: str | None) -> dict[str, Any]:
        result = critical_path(tasks, window, target)
        path = result["path"]
        by_category = dict.fromkeys(CATEGORIES, 0.0)
        gates: dict[str, int] = {}
        gate_examples: list[dict[str, Any]] = []
        for step in path:
            task = by_id[step["taskId"]]
            by_category[_category(task, cemented_cure)] += step["durationDays"]
            if step["criticalPredecessor"] is not None and task["targetKind"] != DEVELOPMENT:
                kind = gate_kind(task, by_id[step["criticalPredecessor"]])
                step["gate"] = kind
                if task["taskType"] == PREP or kind == "ACCESS_DEVELOPMENT":
                    gates[kind] = gates.get(kind, 0) + 1
                    if kind in ("PANEL_SLOT", "VERTICAL_GATE") and len(gate_examples) < 12:
                        gate_examples.append(
                            {
                                "taskId": step["taskId"],
                                "blockedBy": step["criticalPredecessor"],
                                "gate": kind,
                                "day": step["startDay"],
                                "tied": [
                                    {"taskId": d, "gate": gate_kind(task, by_id[d])}
                                    for d in step["tiedPredecessors"]
                                ],
                            }
                        )
        end = path[-1]["endDay"]
        total = math.fsum(by_category.values())
        gap = math.fsum(max(0.0, s["unexplainedGapDays"]) for s in path)
        return {
            "targetTaskId": result["targetTaskId"],
            "endTies": result["endTies"],
            "endDay": end,
            "taskCount": len(path),
            "daysByCategory": by_category,
            "sumOfCategories": total,
            "unexplainedGapDays": gap,
            # the decomposition IS the end day: Σ categories + gaps == end
            "reconciles": abs(total + gap - end) <= 1e-6 * max(1.0, end),
            "gatesOnPath": dict(sorted(gates.items())),
            "gateExamples": gate_examples,
            "pathTaskTypes": _run_lengths([s["taskType"] for s in path]),
            "path": path,
        }

    of_type: dict[str, list[dict[str, Any]]] = {}
    for t in production_tasks:
        of_type.setdefault(str(t["taskType"]), []).append(t)
    stoping, mucking = of_type.get(STOPING, []), of_type.get(MUCKING, [])
    filling, curing = of_type.get(BACKFILL, []), of_type.get(CURE, [])
    last_mucking = max(mucking, key=lambda t: (t["endDay"], t["id"]))["id"] if mucking else None
    task_days = dict.fromkeys(CATEGORIES, 0.0)
    for t in tasks:
        task_days[_category(t, cemented_cure)] += float(t["durationDays"])
    # -- concurrency actually reached ----------------------------------------- #
    panel_windows: dict[str, tuple[float, float]] = {}
    for t in production_tasks:
        pid = cut_panel.get(str(t["targetId"]))
        if pid is None:
            continue
        lo, hi = panel_windows.get(pid, (math.inf, -math.inf))
        panel_windows[pid] = (min(lo, t["startDay"]), max(hi, t["endDay"]))
    concurrency: dict[str, Any] = {
        "maxOpenPanels": (
            _max_overlap((s, e, 1.0) for s, e in panel_windows.values())[0]
            if panel_windows
            else None
        ),
    }
    for label, group in (("Stoping", stoping), ("Mucking", mucking), ("Backfill", filling)):
        count, rate = _max_overlap(
            (t["startDay"], t["endDay"], float(t["basis"]["rate"])) for t in group
        )
        concurrency[f"max{label}TasksAtOnce"] = count
        concurrency[f"max{label}RateAtOnce"] = rate
        concurrency[f"{label.lower()}RateUnit"] = group[0]["basis"]["rateUnit"] if group else None
    end_day = float(timeline["endDay"])
    first_stoping = min((t["startDay"] for t in stoping), default=None)
    last_mucked = max((t["endDay"] for t in mucking), default=None)
    tonnes = math.fsum(float(t["basis"]["quantity"]) for t in stoping)
    return {
        "recheck": check,
        "taskCount": len(tasks),
        "developmentTaskCount": len(tasks) - len(production_tasks),
        "productionTaskCount": len(production_tasks),
        "productionTasksByType": {k: len(v) for k, v in sorted(of_type.items())},
        "fillCycleMode": (timeline.get("production") or {}).get("fillCycleMode", "PER_CUT_V1")
        if production.get("method") == "CUT_AND_FILL"
        else None,
        "fillCycleCount": (
            len(cycles) if cycles else (len(of_type.get(PREP, [])) if cut_panel else None)
        ),
        "cementedCureCount": len(cemented_cure),
        "milestones": {
            "rampCompletionDay": timeline["metrics"]["rampCompletionDay"],
            "firstStopingStart": first_stoping,
            "firstMuckingEnd": min((t["endDay"] for t in mucking), default=None),
            "lastMuckingEnd": last_mucked,
            "lastBackfillEnd": max((t["endDay"] for t in filling), default=None),
            "lastCureEnd": max((t["endDay"] for t in curing), default=None),
            "endDay": end_day,
        },
        # task-days are the SUM of durations over every task of a category —
        # a different quantity from the elapsed days of the schedule
        "taskDays": task_days,
        "productionTaskDays": math.fsum(float(t["durationDays"]) for t in production_tasks),
        "elapsedDays": end_day,
        "criticalPathToEnd": decompose(None),
        "criticalPathToLastMucking": decompose(last_mucking) if last_mucking else None,
        "concurrency": concurrency,
        "yearly": yearly_tonnes(stoping, mucking, end_day),
        "averages": {
            "plannedTonnes": tonnes,
            "tonnesPerDayOverProductionPeriod": (
                tonnes / (last_mucked - first_stoping)
                if first_stoping is not None and last_mucked is not None
                else None
            ),
            "productionPeriodDays": (
                last_mucked - first_stoping
                if first_stoping is not None and last_mucked is not None
                else None
            ),
            "tonnesPerDayOverWholeSchedule": tonnes / end_day if end_day > 0 else None,
            "denominators": (
                "production period = first STOPING start … last MUCKING end; "
                "whole schedule = day 0 … schedule end"
            ),
        },
    }


def _run_lengths(types: Sequence[str]) -> list[list[Any]]:
    runs: list[list[Any]] = []
    for kind in types:
        if runs and runs[-1][0] == kind:
            runs[-1][1] += 1
        else:
            runs.append([kind, 1])
    return runs


def yearly_tonnes(
    stoping: Sequence[Mapping[str, Any]], mucking: Sequence[Mapping[str, Any]], end_day: float
) -> list[dict[str, Any]]:
    """Stoped and mucked tonnes per 365-day year from day 0, each task's
    tonnes spread LINEARLY over its own window (the allocation rule of the
    analysis time series). The last year is flagged when it is partial."""
    years = max(1, math.ceil(end_day / YEAR_DAYS - 1e-12))
    out = [
        {
            "year": i + 1,
            "startDay": i * YEAR_DAYS,
            "endDay": min((i + 1) * YEAR_DAYS, end_day),
            "partial": (i + 1) * YEAR_DAYS > end_day + 1e-9,
            "stopedTonnes": 0.0,
            "muckedTonnes": 0.0,
        }
        for i in range(years)
    ]
    for key, group in (("stopedTonnes", stoping), ("muckedTonnes", mucking)):
        for t in group:
            start, end, quantity = float(t["startDay"]), float(t["endDay"]), t["basis"]["quantity"]
            if end <= start:
                continue
            first = int(start // YEAR_DAYS)
            last = min(years - 1, int((end - 1e-12) // YEAR_DAYS))
            for i in range(first, last + 1):
                lo, hi = max(start, i * YEAR_DAYS), min(end, (i + 1) * YEAR_DAYS)
                if hi > lo:
                    out[i][key] += float(quantity) * (hi - lo) / (end - start)
    return out


def quantity_summary(row: Mapping[str, Any]) -> dict[str, Any]:
    """Quantities with their units and their different meanings kept apart:
    the mineralized body, the designed production, what is mucked, what is
    filled, what is left in place. A fraction is given only against the ONE
    denominator both methods share (the analytic orebody volume)."""
    production, network = row["stopes"], row["network"]
    metrics, nm = production["metrics"], network["metrics"]
    orebody = row["scenario"]["orebody"]
    analytic_volume = (
        float(orebody["length"]) * float(orebody["height"]) * float(orebody["thickness"])
    )
    stats = (row["world"] or {}).get("stats") or {}
    tasks = row["timeline"]["tasks"]
    mined_volume = float(
        metrics.get("totalGeometricVolumeM3") or metrics.get("totalMinedVolumeM3") or 0.0
    )
    return {
        "analyticOrebodyVolumeM3": analytic_volume,
        "analyticOrebodyTonnes": analytic_volume * float(orebody["density"]),
        "blockModelOrebodyStats": stats.get("orebody"),
        "designProductionVolumeM3": mined_volume,
        "designProductionTonnes": float(metrics.get("totalTonnes") or 0.0),
        "productionObjectCount": metrics.get("cutCount") or metrics.get("stopeCount"),
        "scheduledStopedTonnes": math.fsum(
            float(t["basis"]["quantity"]) for t in tasks if t["taskType"] == STOPING
        ),
        "scheduledMuckedTonnes": math.fsum(
            float(t["basis"]["quantity"]) for t in tasks if t["taskType"] == MUCKING
        ),
        "scheduledBackfillM3": math.fsum(
            float(t["basis"]["quantity"]) for t in tasks if t["taskType"] == BACKFILL
        ),
        "cementedBackfillM3": metrics.get("cementedBackfillVolumeM3"),
        "retainedRibPillarVolumeM3": metrics.get("totalRibPillarVolumeM3"),
        "retainedRibPillarTonnesEquivalent": metrics.get("totalRibPillarTonnesEquivalent"),
        "weightedMeanGradeProxy": metrics.get("weightedMeanGradeProxy"),
        # ONE denominator for both methods; a GEOMETRIC fraction of the
        # analytic body — never a mining or a metallurgical recovery
        "geometricFractionOfAnalyticOrebody": mined_volume / analytic_volume,
        "unminedAnalyticVolumeM3": analytic_volume - mined_volume,
        "development": {
            "rampM": nm["totalRampLength3d"],
            "levelAccessM": nm["totalLevelAccessLength3d"],
            "driftM": nm["totalDriftLength3d"],
            "crosscutM": nm["totalCrosscutLength3d"],
            "shaftM": nm["totalShaftLength3d"],
            "shaftStationAccessM": nm["totalShaftStationAccessLength3d"],
            "totalM": math.fsum(float(e["length3d"]) for e in network["edges"]),
            "crosscutCount": nm["crosscutEdgeCount"],
            "productionAccessCount": nm["stopeAccessCount"],
            "edgeCount": nm["edgeCount"],
        },
    }


def geometry_equivalence(c1: Mapping[str, Any], c2: Mapping[str, Any]) -> dict[str, Any]:
    """C1 ↔ C2: the SAME production geometry. Compared exactly (revisions and
    the plan block aside): cut ids and order, geometry, tonnes, grade, rib
    pillars, fill class, access ids, blocks, panels, lifts, sequencing,
    metrics; and the same levels, network and development schedule."""
    p1, p2 = c1["stopes"], c2["stopes"]
    compared = (
        "cuts",
        "backfills",
        "blocks",
        "panels",
        "lifts",
        "ribPillars",
        "sequencing",
        "metrics",
        "status",
        "method",
        "cutFillModelVersion",
    )
    identical = {key: p1.get(key) == p2.get(key) for key in compared}
    dev1 = [t for t in c1["timeline"]["tasks"] if t["targetKind"] == DEVELOPMENT]
    dev2 = [t for t in c2["timeline"]["tasks"] if t["targetKind"] == DEVELOPMENT]
    return {
        "comparedProductionKeys": list(compared),
        "excludedProductionKeys": ["sourceRevision", "fillCyclePlan"],
        "productionKeysIdentical": identical,
        "cutIdsAndOrderIdentical": [c["id"] for c in p1["cuts"]] == [c["id"] for c in p2["cuts"]],
        "accessIdsIdentical": [c["accessDevelopmentId"] for c in p1["cuts"]]
        == [c["accessDevelopmentId"] for c in p2["cuts"]],
        "fillClassIdentical": [b["cemented"] for b in p1["backfills"]]
        == [b["cemented"] for b in p2["backfills"]],
        "onlyC2CarriesAPlan": "fillCyclePlan" not in p1 and "fillCyclePlan" in p2,
        "levelsContentIdentical": content_hash(c1["levels"]) == content_hash(c2["levels"]),
        "networkContentIdentical": content_hash(c1["network"]) == content_hash(c2["network"]),
        "developmentTasksIdentical": dev1 == dev2,
        "developmentProgressIdentical": c1["timeline"]["developments"]
        == c2["timeline"]["developments"],
        "allIdentical": all(identical.values()) and dev1 == dev2,
    }


# --------------------------------------------------------------------------- #
# 4. Generating the rows (the application's own routes)
# --------------------------------------------------------------------------- #

ROW_ORDER = ("D-longhole", "D-cut-fill", "L", "C1", "C2")
ROW_IDS = {
    "D-longhole": "demo-tabular-longhole",
    "D-cut-fill": "demo-tabular-cut-fill",
    "L": "e1-l-longhole",
    "C1": "e1-c1-cut-fill",
    "C2": "e1-c2-cut-fill-panel-lift",
}


def failure_code(reason: Any) -> str | None:
    """The typed code a production / schedule failure reason starts with
    (``CODE: detail``); ``None`` when the reason carries none."""
    if not isinstance(reason, str) or ":" not in reason:
        return None
    code = reason.split(":", 1)[0].strip()
    return code if code and code.replace("_", "").isalnum() and code.upper() == code else None


def not_applicable_reason(store: Path, scenario_id: str) -> str | None:
    """The failure reason of the row's PERSISTED production result when — and
    only when — that result is a FAILED Cut & Fill production carrying the
    typed ``NOT_APPLICABLE_CODE``. Every other failure (an invalid input, an
    exception, another production failure, no production at all) is ``None``:
    it is a failure of the run and is reported as one."""
    path = store / scenario_id / "derived" / "stopes.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    if document.get("method") != "CUT_AND_FILL" or document.get("status") != "FAILED":
        return None
    reason = document.get("failureReason")
    return str(reason) if failure_code(reason) == NOT_APPLICABLE_CODE else None


def base_document(recipe: Any) -> Any:
    """The scenario document of a row's recipe — the demo baker's own
    realization (BASELINE preset, seed 1, one fault)."""
    from minegen.demos.bake import realize_recipe

    return realize_recipe(recipe)


def generate_rows(
    out: Path,
    labels: Sequence[str],
    fill: Mapping[str, Any],
    log: Callable[[str], None],
) -> tuple[Any, dict[str, dict[str, Any]]]:
    from minegen.core.enums import MiningMethodType, ScenarioPreset
    from minegen.core.models import ScenarioCreate
    from minegen.demos.bake import DEMO_RECIPES, FULL_STAGES, DemoBaker, DemoRecipe

    demos = {r.id: r for r in DEMO_RECIPES}

    def reference(label: str, method: MiningMethodType) -> DemoRecipe:
        return DemoRecipe(
            id=ROW_IDS[label],
            title=f"E1 {label}",
            description=f"E1 reference row {label}",
            preset=ScenarioPreset.BASELINE,
            seed=1,
            fault_count=1,
            method=method,
            stages=FULL_STAGES,
            name=f"E1 {label}",
        )

    recipes = {
        "D-longhole": demos[ROW_IDS["D-longhole"]],
        "D-cut-fill": demos[ROW_IDS["D-cut-fill"]],
        "L": reference("L", MiningMethodType.LONGHOLE_OPEN_STOPING),
        "C1": reference("C1", MiningMethodType.CUT_AND_FILL),
        "C2": reference("C2", MiningMethodType.CUT_AND_FILL),
    }

    def plain(recipe: DemoRecipe) -> ScenarioCreate:
        document: ScenarioCreate = base_document(recipe)
        return document

    def with_fill_cycle(recipe: DemoRecipe) -> ScenarioCreate:
        document = base_document(recipe).model_dump(mode="json", by_alias=True)
        parameters = dict(document["mining"]["methodParameters"])
        parameters["fillCycle"] = dict(fill)
        document["mining"]["methodParameters"] = parameters
        return ScenarioCreate.model_validate(document)

    baker = DemoBaker(out / "store")
    record: dict[str, dict[str, Any]] = {}
    for label in labels:
        recipe = recipes[label]
        started = time.monotonic()
        entry: dict[str, Any] = {
            "scenarioId": recipe.id,
            "recipe": {
                "preset": recipe.preset.value,
                "seed": recipe.seed,
                "faultCount": recipe.fault_count,
                "method": recipe.method.value,
                "shaft": recipe.shaft,
                "stages": list(recipe.stages),
            },
        }
        if label == "C2":
            entry["recipe"]["fillCycle"] = dict(fill)
        try:
            baker.bake(recipe, document=with_fill_cycle if label == "C2" else plain, log=log)
            entry["status"] = "GENERATED"
        except Exception as err:
            # A failure is a FAILURE of the run (exit 1) — an invalid input, an
            # exception, any production failure — with ONE exception that is
            # a result: the persisted production says, by its typed code,
            # that the declared strike-length limit is below the panels.
            # Which row failed decides nothing (PR #65 review B3).
            reason = not_applicable_reason(out / "store", recipe.id)
            if reason is not None:
                entry.update(status="NOT_APPLICABLE", failureCode=NOT_APPLICABLE_CODE)
                entry["reason"] = reason
            else:
                entry["status"] = "FAILED"
                entry["reason"] = f"{type(err).__name__}: {err}"
        entry["seconds"] = round(time.monotonic() - started, 1)
        record[label] = entry
        log(f"{label}: {entry['status']} in {entry['seconds']} s")
    return baker, record


def planning_economics(baker: Any, scenario_id: str) -> dict[str, Any] | None:
    r = baker.client.get(f"/api/v1/scenarios/{scenario_id}/analysis")
    if r.status_code != 200:
        return {"availability": "ERROR", "reason": f"{r.status_code}: {r.text[:300]}"}
    economics = r.json()["economics"]
    summary = economics.get("summary")
    return {
        "availability": economics["availability"],
        "reason": economics.get("reason"),
        "currencyCode": economics.get("currencyCode"),
        "annualDiscountRate": economics.get("annualDiscountRate"),
        "cashflowBucketDays": economics.get("cashflowBucketDays"),
        "summary": summary,
        # no economics configuration → no NPV (never a zero)
        "planningNpv": summary["npv"] if summary else None,
    }


# --------------------------------------------------------------------------- #
# 5. One-factor-at-a-time experiments (in-memory clones; nothing persisted)
# --------------------------------------------------------------------------- #


def sensitivity_cases(fill_mode: str) -> list[tuple[str, str, Any]]:
    """(variable, level label, value) — every factor is an experiment value
    chosen to see the model respond, never a calibrated range."""
    prep = (
        "fillCycle.preparationDaysPerCycle"
        if fill_mode == "PANEL_LIFT_V2"
        else ("schedule.stopePreparationDays")
    )
    cases: list[tuple[str, str, Any]] = [("base", "1", None)]
    cases += [("maxConcurrentPanels", str(n), n) for n in (1, 4)]
    for variable in (
        prep,
        "schedule.backfillCureDays",
        "methodParameters.sillMatCureDays",
        "schedule.stopingTonnesPerDay",
        "schedule.muckingTonnesPerDay",
        "schedule.backfillM3PerDay",
        "methodParameters.cutLengthM",
    ):
        cases += [(variable, f"x{f:g}", f) for f in (0.5, 2.0)]
    return cases


def run_sensitivity(
    baker: Any, label: str, scenario_id: str, log: Callable[[str], None]
) -> list[dict[str, Any]]:
    from minegen.analysis.builder import AnalysisInputs, SourceRead, build_analysis
    from minegen.analysis.economics import EconomicsConfig
    from minegen.core.models import MiningConfig
    from minegen.design.constraints import DesignContext
    from minegen.design.cost_field import DesignCostEvaluator
    from minegen.mining.methods.registry import plan_for
    from minegen.mining.models import parse_production_payload
    from minegen.scheduling.builder import MineTimelineBuilder
    from minegen.scheduling.models import TimelinePayload

    design = baker.design
    scenario, world, _ = design.evaluator(scenario_id)
    levels = design.levels(scenario_id).model_dump(mode="json", by_alias=True)
    network_model = design.network(scenario_id)
    network = network_model.model_dump(mode="json", by_alias=True)
    ramp = design.effective_ramp(scenario_id)
    accesses = design.active_level_accesses(scenario_id)
    shafts_model = design.shafts_if_present(scenario_id)
    shafts = shafts_model.model_dump(mode="json", by_alias=True) if shafts_model else None
    stored_production = design.production(scenario_id).model_dump(mode="json", by_alias=True)
    evaluator = DesignCostEvaluator(world, scenario.design, DesignContext.crosscut(scenario.design))
    economics_path = baker.store.scenario_path(scenario_id).parent / "economics.json"
    economics = (
        EconomicsConfig.model_validate(json.loads(economics_path.read_text(encoding="utf-8")))
        if economics_path.exists()
        else None
    )
    base_mining = scenario.mining.model_dump(mode="json", by_alias=True)
    fill_mode = "PANEL_LIFT_V2" if "fillCycle" in base_mining["methodParameters"] else "PER_CUT_V1"

    def variant(variable: str, value: Any) -> Any:
        mining = json.loads(json.dumps(base_mining))
        parameters = mining["methodParameters"]
        schedule_update: dict[str, float] = {}
        if variable == "maxConcurrentPanels":
            parameters["maxConcurrentPanels"] = int(value)
        elif variable.startswith("methodParameters."):
            key = variable.split(".", 1)[1]
            parameters[key] = float(parameters[key]) * float(value)
        elif variable.startswith("fillCycle."):
            key = variable.split(".", 1)[1]
            parameters["fillCycle"][key] = float(parameters["fillCycle"][key]) * float(value)
        elif variable.startswith("schedule."):
            field = {
                "stopePreparationDays": "stope_preparation_days",
                "backfillCureDays": "backfill_cure_days",
                "stopingTonnesPerDay": "stoping_tonnes_per_day",
                "muckingTonnesPerDay": "mucking_tonnes_per_day",
                "backfillM3PerDay": "backfill_m3_per_day",
            }[variable.split(".", 1)[1]]
            schedule_update[field] = float(getattr(scenario.schedule, field)) * float(value)
        update: dict[str, Any] = {"mining": MiningConfig.model_validate(mining)}
        if schedule_update:
            update["schedule"] = scenario.schedule.model_copy(update=schedule_update)
        return scenario.model_copy(update=update)

    results: list[dict[str, Any]] = []
    for variable, level, value in sensitivity_cases(fill_mode):
        started = time.monotonic()
        sc = scenario if variable == "base" else variant(variable, value)
        entry: dict[str, Any] = {
            "row": label,
            "fillCycleMode": fill_mode,
            "variable": variable,
            "level": level,
            "inputHash": canonical_hash(
                {
                    "mining": sc.mining.model_dump(mode="json", by_alias=True),
                    "schedule": sc.schedule.model_dump(mode="json", by_alias=True),
                }
            ),
        }
        regenerated = sc.mining != scenario.mining
        if regenerated:
            payload = plan_for(sc.mining.method).generate_production(
                sc, world, levels, evaluator, "e1-oat"
            )
            production = payload.model_dump(mode="json", by_alias=True)
        else:
            production = stored_production
        entry["productionRegenerated"] = regenerated
        if production["status"] != "SUCCESS":
            code = failure_code(production["failureReason"])
            entry.update(
                status="NOT_APPLICABLE" if code == NOT_APPLICABLE_CODE else "FAILED",
                failureCode=code,
                reason=production["failureReason"],
            )
            results.append(entry)
            continue
        built = MineTimelineBuilder(sc).build(
            network,
            production,
            ramp,
            levels,
            "e1-oat",
            accesses_payload=accesses,
            shafts_payload=shafts,
        )
        if built.status != "SUCCESS":
            entry.update(status="FAILED", reason=built.failure_reason)
            results.append(entry)
            continue
        timeline = built.model_dump(mode="json", by_alias=True)
        row = {"stopes": production, "timeline": timeline, "network": network}
        summary = schedule_summary(row)
        metrics = production["metrics"]
        to_end = summary["criticalPathToEnd"]
        entry.update(
            status="OK",
            cutCount=metrics["cutCount"],
            fillCycleCount=summary["fillCycleCount"],
            productionTaskCount=summary["productionTaskCount"],
            productionGeometryHash=content_hash(production, ("fillCyclePlan", "sequencing")),
            totalTonnes=metrics["totalTonnes"],
            totalVolumeM3=metrics["totalGeometricVolumeM3"],
            weightedMeanGradeProxy=metrics["weightedMeanGradeProxy"],
            recheckAgrees=summary["recheck"]["agrees"],
            recheckMaxAbsDayDifference=summary["recheck"]["maxAbsDayDifference"],
            maxOpenPanels=summary["concurrency"]["maxOpenPanels"],
            **{f"milestone.{k}": v for k, v in summary["milestones"].items()},
            **{f"taskDays.{k}": v for k, v in summary["taskDays"].items()},
            **{f"criticalDays.{k}": v for k, v in to_end["daysByCategory"].items()},
            criticalPathReconciles=to_end["reconciles"],
            **{f"gates.{k}": v for k, v in to_end["gatesOnPath"].items()},
            yearlyStopedTonnes=[round(y["stopedTonnes"], 3) for y in summary["yearly"]],
        )
        if economics is not None:
            analysis = build_analysis(
                AnalysisInputs(
                    scenario=sc,
                    scenario_revision="e1-oat",
                    world_generated=True,
                    network=SourceRead(network_model, network, "e1-oat"),
                    production=SourceRead(
                        parse_production_payload(production), production, "e1-oat"
                    ),
                    timeline=SourceRead(
                        TimelinePayload.model_validate(timeline), timeline, "e1-oat"
                    ),
                    economics=economics,
                    economics_revision="e1-oat",
                )
            )
            eco = analysis.economics
            entry["planningNpv"] = eco.summary.npv if eco.summary is not None else None
            entry["currencyCode"] = eco.currency_code
            entry["undiscountedNetCashflow"] = (
                eco.summary.undiscounted_net_cashflow if eco.summary is not None else None
            )
        else:
            entry["planningNpv"] = None
            entry["currencyCode"] = None
        entry["seconds"] = round(time.monotonic() - started, 1)
        results.append(entry)
        log(
            f"  {label} {variable} {level}: end {entry['milestone.endDay']:.1f} d, "
            f"{entry['fillCycleCount']} cycles ({entry['seconds']} s)"
        )
    return results


def sensitivity_checks(results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """What each experiment is expected to change — verified, not assumed."""
    by_row: dict[str, dict[tuple[str, str], Mapping[str, Any]]] = {}
    for r in results:
        if r.get("status") == "OK":
            by_row.setdefault(str(r["row"]), {})[(str(r["variable"]), str(r["level"]))] = r
    checks: list[dict[str, Any]] = []

    def close(a: float, b: float) -> bool:
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6)

    for row, cases in by_row.items():
        base = cases.get(("base", "1"))
        if base is None:
            continue
        for (variable, level), r in sorted(cases.items()):
            if variable == "base":
                continue
            factor = float(level[1:]) if level.startswith("x") else None
            name = f"{row} {variable} {level}"
            if variable.endswith("stopePreparationDays") or variable.endswith(
                "preparationDaysPerCycle"
            ):
                # Δ total preparation task-days = number of preparations × Δ days
                assert factor is not None
                checks.append(
                    {
                        "check": f"{name}: preparation task-days scale with the factor, "
                        "nothing else changes",
                        "holds": close(
                            r["taskDays.preparation"], base["taskDays.preparation"] * factor
                        )
                        and all(
                            close(r[f"taskDays.{k}"], base[f"taskDays.{k}"])
                            for k in CATEGORIES
                            if k != "preparation"
                        ),
                    }
                )
            elif variable.endswith("backfillCureDays") or variable.endswith("sillMatCureDays"):
                assert factor is not None
                mine = "curePlain" if variable.endswith("backfillCureDays") else "cureCemented"
                other = "cureCemented" if mine == "curePlain" else "curePlain"
                checks.append(
                    {
                        "check": f"{name}: only the {mine} task-days change",
                        "holds": close(r[f"taskDays.{mine}"], base[f"taskDays.{mine}"] * factor)
                        and close(r[f"taskDays.{other}"], base[f"taskDays.{other}"])
                        and all(
                            close(r[f"taskDays.{k}"], base[f"taskDays.{k}"])
                            for k in ("preparation", "stoping", "mucking", "backfill")
                        ),
                    }
                )
            elif variable.startswith("schedule.") and variable.endswith("PerDay"):
                assert factor is not None
                mine = {
                    "schedule.stopingTonnesPerDay": "stoping",
                    "schedule.muckingTonnesPerDay": "mucking",
                    "schedule.backfillM3PerDay": "backfill",
                }[variable]
                checks.append(
                    {
                        "check": f"{name}: only the {mine} task-days change, inversely to the rate",
                        "holds": close(r[f"taskDays.{mine}"], base[f"taskDays.{mine}"] / factor)
                        and all(
                            close(r[f"taskDays.{k}"], base[f"taskDays.{k}"])
                            for k in CATEGORIES
                            if k not in (mine, "development")
                        ),
                    }
                )
            elif variable == "maxConcurrentPanels":
                checks.append(
                    {
                        "check": f"{name}: at most {level} panels open; every task-day "
                        "total unchanged",
                        "holds": int(r["maxOpenPanels"]) <= int(level)
                        and all(
                            close(r[f"taskDays.{k}"], base[f"taskDays.{k}"]) for k in CATEGORIES
                        ),
                    }
                )
            elif variable.endswith("cutLengthM"):
                same_cycles = r["fillCycleMode"] == "PANEL_LIFT_V2"
                checks.append(
                    {
                        "check": f"{name}: "
                        + (
                            "PANEL_LIFT_V2 — the cycle count and the preparation + cure "
                            "task-days do not depend on the cut partition"
                            if same_cycles
                            else "PER_CUT_V1 — the cycle count follows the cut count"
                        ),
                        "holds": (
                            r["fillCycleCount"] == base["fillCycleCount"]
                            and close(r["taskDays.preparation"], base["taskDays.preparation"])
                            and close(
                                r["taskDays.curePlain"] + r["taskDays.cureCemented"],
                                base["taskDays.curePlain"] + base["taskDays.cureCemented"],
                            )
                        )
                        if same_cycles
                        else r["fillCycleCount"] == r["cutCount"],
                        "cutCount": r["cutCount"],
                        "baseCutCount": base["cutCount"],
                        "tonnesDifference": r["totalTonnes"] - base["totalTonnes"],
                        "volumeDifferenceM3": r["totalVolumeM3"] - base["totalVolumeM3"],
                        "gradeProxyDifference": r["weightedMeanGradeProxy"]
                        - base["weightedMeanGradeProxy"],
                    }
                )
    return checks


# --------------------------------------------------------------------------- #
# 6. Report
# --------------------------------------------------------------------------- #


def flat_row(label: str, row: Mapping[str, Any]) -> dict[str, Any]:
    s, q = row["schedule"], row["quantities"]
    path = s["criticalPathToEnd"]
    flat: dict[str, Any] = {
        "row": label,
        "scenarioId": row["scenarioId"],
        "method": row["inputs"]["method"],
        "fillCycleMode": s["fillCycleMode"],
        "shaftSpecs": row["inputs"]["shaftSpecs"],
        "worldArraysHash": row["inputs"]["hashes"]["worldArrays"],
        "orebodyHash": row["inputs"]["hashes"]["orebody"],
        "productionGeometryHash": row["inputs"]["hashes"]["productionGeometry"],
        "productionObjects": q["productionObjectCount"],
        "fillCycles": s["fillCycleCount"],
        "tasks": s["taskCount"],
        "developmentTasks": s["developmentTaskCount"],
        "productionTasks": s["productionTaskCount"],
        "developmentTotalM": q["development"]["totalM"],
        "crosscutM": q["development"]["crosscutM"],
        "designTonnes": q["designProductionTonnes"],
        "designVolumeM3": q["designProductionVolumeM3"],
        "backfillM3": q["scheduledBackfillM3"],
        "geometricFractionOfAnalyticOrebody": q["geometricFractionOfAnalyticOrebody"],
        **{k: v for k, v in s["milestones"].items()},
        "productionTaskDays": s["productionTaskDays"],
        **{f"critical.{k}": v for k, v in path["daysByCategory"].items()},
        "criticalPathReconciles": path["reconciles"],
        "recheckAgrees": s["recheck"]["agrees"],
        "recheckMaxAbsDayDifference": s["recheck"]["maxAbsDayDifference"],
        "maxOpenPanels": s["concurrency"]["maxOpenPanels"],
        "maxBackfillTasksAtOnce": s["concurrency"]["maxBackfillTasksAtOnce"],
        "maxBackfillRateAtOnce": s["concurrency"]["maxBackfillRateAtOnce"],
    }
    economics = row.get("economics")
    flat["planningNpv"] = economics["planningNpv"] if economics else None
    flat["currencyCode"] = economics["currencyCode"] if economics else None
    return flat


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    if not rows:
        return
    columns: list[str] = []
    for r in rows:
        for key in r:
            if key not in columns:
                columns.append(key)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for r in rows:
            writer.writerow(
                {k: json.dumps(v) if isinstance(v, list | dict) else v for k, v in r.items()}
            )


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _without_paths(value: Any) -> Any:
    """Summary form: the full task lists of the critical paths live in their
    own files."""
    if isinstance(value, dict):
        return {k: _without_paths(v) for k, v in value.items() if k not in ("path", "root")}
    if isinstance(value, list):
        return [_without_paths(v) for v in value]
    return value


def git_sha() -> str:
    import subprocess

    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return "unknown"


def git_dirty() -> bool | None:
    import subprocess

    try:
        out = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
    except Exception:
        return None
    return bool(out.strip())


def fill_cycle_input_problem(fill: Mapping[str, Any]) -> str | None:
    """The application's OWN input contract for the declared fill cycle
    (``CutFillFillCycle``: both numbers finite and positive) — judged before
    a single row is generated, so an invalid input is a usage error and never
    a row that "does not apply"."""
    from pydantic import ValidationError

    from minegen.core.models import CutFillFillCycle

    try:
        CutFillFillCycle.model_validate(dict(fill))
    except ValidationError as err:
        return "; ".join(
            f"{'.'.join(str(part) for part in e['loc'])}: {e['msg']}" for e in err.errors()
        )
    return None


def _verified(row: Mapping[str, Any] | None) -> bool:
    """A row whose schedule was generated AND agrees with the independent
    recheck and the critical-path reconciliation."""
    if not row or "schedule" not in row:
        return False
    schedule = row["schedule"]
    path = schedule.get("criticalPathToEnd")
    return bool(schedule["recheck"]["agrees"] and path is not None and path["reconciles"])


def judge_run(
    *,
    labels: Sequence[str],
    report: Mapping[str, Any],
    sensitivity_requested: bool,
    sensitivity: Sequence[Mapping[str, Any]],
    failed_checks: Sequence[Mapping[str, Any]],
    hashes_identical: bool | None,
    stored_unchanged: bool | None,
    stored_missing: Sequence[str] = (),
) -> tuple[str, list[str], list[str]]:
    """``(verdict, problems, not applicable)`` of a run — PR #65 review B3.

    PASS only when EVERY requested row was generated and verified, at least
    one schedule was verified, every requested experiment ran and holds and
    no file changed. A problem makes the run FAILED. With no problem, a row
    or experiment the production itself declared not applicable (the typed
    ``NOT_APPLICABLE_CODE``) makes it NOT_APPLICABLE — the comparison was not
    made, and that is never reported as a pass."""
    problems: list[str] = []
    not_applicable: list[str] = []
    for label in labels:
        row = report.get(label)
        if row is None:
            problems.append(f"row {label} was requested and is missing from the report")
        elif "schedule" in row:
            if not _verified(row):
                problems.append(
                    f"row {label}: the independent recheck or the critical-path reconciliation "
                    "does not hold"
                )
        elif row.get("status") == "NOT_APPLICABLE" and (
            row.get("failureCode") == NOT_APPLICABLE_CODE
        ):
            not_applicable.append(f"row {label}: {row.get('reason')}")
        else:
            problems.append(f"row {label} {row.get('status')}: {row.get('reason')}")
    if not any(_verified(report.get(label)) for label in labels):
        if problems or not not_applicable:
            problems.append("no schedule was generated and verified")
        else:
            # nothing failed and nothing was verified: every requested row is
            # not applicable — NOT_APPLICABLE (exit 3), never a pass
            not_applicable.append("no schedule was generated and verified")
    for label, row in report.items():
        if label not in labels and "schedule" in row and not _verified(row):
            problems.append(f"{label}: the independent recheck does not hold")
    for label in stored_missing:
        problems.append(f"row {label}: no stored demo to compare with under --stored-demos")
    if sensitivity_requested:
        for label in (x for x in ("C1", "C2") if x in labels):
            cases = [c for c in sensitivity if c.get("row") == label]
            if not _verified(report.get(label)):
                continue  # the row itself is already a problem / not applicable above
            mode = str(report[label]["schedule"]["fillCycleMode"])
            wanted = {(variable, level) for variable, level, _ in sensitivity_cases(mode)}
            found = {(str(c["variable"]), str(c["level"])) for c in cases}
            for variable, level in sorted(wanted - found):
                problems.append(f"experiment {label} {variable} {level} was not run")
            for case in cases:
                name = f"experiment {label} {case['variable']} {case['level']}"
                if case.get("status") == "OK":
                    if not (case.get("recheckAgrees") and case.get("criticalPathReconciles")):
                        problems.append(f"{name}: the independent recheck does not hold")
                elif case.get("status") == "NOT_APPLICABLE" and (
                    case.get("failureCode") == NOT_APPLICABLE_CODE
                ):
                    not_applicable.append(f"{name}: {case.get('reason')}")
                else:
                    problems.append(f"{name} {case.get('status')}: {case.get('reason')}")
        for check in failed_checks:
            problems.append(f"sensitivity check does not hold — {check['check']}")
        if hashes_identical is not True:
            problems.append("the store changed while the experiments ran")
    if stored_unchanged is False:
        problems.append("a stored demo file changed")
    verdict = "FAILED" if problems else ("NOT_APPLICABLE" if not_applicable else "PASS")
    return verdict, problems, not_applicable


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output-dir", type=Path, required=True, help="a new or EMPTY directory")
    parser.add_argument("--sensitivity", action="store_true", help="one-factor experiments")
    parser.add_argument(
        "--rows", default=",".join(ROW_ORDER), help=f"comma-separated subset of {ROW_ORDER}"
    )
    parser.add_argument(
        "--fill-prep-days",
        type=float,
        default=5.0,
        help="C2 preparationDaysPerCycle (default 5 — the directive's test value)",
    )
    parser.add_argument(
        "--fill-strike-limit-m",
        type=float,
        default=60.0,
        help="C2 declared maxCycleStrikeM (default 60 — the explicit panel length of the "
        "recipe; an actual cycle above it makes C2 NOT_APPLICABLE, it is never raised)",
    )
    parser.add_argument(
        "--stored-demos",
        type=Path,
        default=None,
        help="a directory of already-baked demos to READ beside the regenerated ones "
        "(never written; its file hashes are compared before and after)",
    )
    args = parser.parse_args(argv)
    out: Path = args.output_dir
    # -- every input is judged BEFORE anything is created or generated (B3):
    #    ``parser.error`` exits with EXIT_USAGE (2)
    labels = [x.strip() for x in args.rows.split(",") if x.strip()]
    unknown = sorted(set(labels) - set(ROW_ORDER))
    if unknown:
        parser.error(f"unknown rows {unknown}")
    labels = [x for x in ROW_ORDER if x in labels]
    if not labels:
        parser.error("--rows selects no row")
    fill = {
        "mode": "PANEL_LIFT_V2",
        "preparationDaysPerCycle": float(args.fill_prep_days),
        "maxCycleStrikeM": float(args.fill_strike_limit_m),
    }
    invalid = fill_cycle_input_problem(fill)
    if invalid is not None:
        parser.error(f"the fill-cycle input of C2 is not valid — {invalid}")
    if args.sensitivity and not {"C1", "C2"} & set(labels):
        parser.error("--sensitivity runs the experiments of C1 and C2: neither is in --rows")
    if args.stored_demos is not None and not args.stored_demos.is_dir():
        parser.error(f"--stored-demos {args.stored_demos} is not a directory")
    if out.exists() and any(out.iterdir()):
        parser.error(f"--output-dir {out} is not empty: nothing is ever overwritten")
    out.mkdir(parents=True, exist_ok=True)

    def log(message: str) -> None:
        print(message, flush=True)

    stored_before = file_hashes(args.stored_demos) if args.stored_demos else None
    started = time.monotonic()
    baker, generation = generate_rows(out, labels, fill, log)
    store = out / "store"
    try:
        report: dict[str, Any] = {}
        for label in labels:
            if generation[label]["status"] != "GENERATED":
                report[label] = {"scenarioId": ROW_IDS[label], **generation[label]}
                continue
            row = load_row(store, ROW_IDS[label])
            summary = schedule_summary(row)
            report[label] = {
                "scenarioId": ROW_IDS[label],
                "generation": generation[label],
                "inputs": input_summary(row),
                "quantities": quantity_summary(row),
                "schedule": summary,
                "economics": planning_economics(baker, ROW_IDS[label]),
                "shaftsGenerated": row["shafts"] is not None,
            }
            for name in ("criticalPathToEnd", "criticalPathToLastMucking"):
                if summary[name] is not None:
                    write_json(out / f"critical_path_{label}_{name}.json", summary[name]["path"])
            write_csv(out / f"yearly_{label}.csv", summary["yearly"])
        stored_missing: list[str] = []
        if args.stored_demos:
            for label in ("D-longhole", "D-cut-fill"):
                sid = ROW_IDS[label]
                if (
                    label in labels
                    and not (args.stored_demos / sid / "derived" / "timeline.json").exists()
                ):
                    stored_missing.append(label)
                if (args.stored_demos / sid / "derived" / "timeline.json").exists():
                    row = load_row(args.stored_demos, sid)
                    report[f"{label} (stored)"] = {
                        "scenarioId": sid,
                        "storedAt": str(args.stored_demos),
                        "inputs": input_summary(row),
                        "quantities": quantity_summary(row),
                        "schedule": schedule_summary(row),
                        "economics": None,
                        "shaftsGenerated": row["shafts"] is not None,
                    }
                    if label in report and "inputs" in report[label]:
                        a, b = (
                            report[f"{label} (stored)"]["inputs"]["hashes"],
                            report[label]["inputs"]["hashes"],
                        )
                        report[f"{label} (stored)"]["sameContentAsRegenerated"] = {
                            key: a[key] == b[key] for key in sorted(a)
                        }
        comparisons: dict[str, Any] = {}

        def generated(label: str) -> bool:
            return label in report and "inputs" in report[label]

        if generated("L") and generated("C1"):
            comparisons["L_vs_C1_commonInputs"] = common_input_comparison(
                load_row(store, ROW_IDS["L"]), load_row(store, ROW_IDS["C1"])
            )
        if generated("C1") and generated("C2"):
            c1, c2 = load_row(store, ROW_IDS["C1"]), load_row(store, ROW_IDS["C2"])
            comparisons["C1_vs_C2_commonInputs"] = common_input_comparison(c1, c2)
            comparisons["C1_vs_C2_geometry"] = geometry_equivalence(c1, c2)
            e1, e2 = report["C1"]["economics"], report["C2"]["economics"]
            if e1 and e2 and e1.get("summary") and e2.get("summary"):
                s1, s2 = e1["summary"], e2["summary"]
                comparisons["C1_vs_C2_economics"] = {
                    "currencyCode": e1["currencyCode"],
                    "directVariableCostsIdentical": {
                        key: math.isclose(s1[key], s2[key], rel_tol=1e-12)
                        for key in (
                            "developmentCost",
                            "productionMiningCost",
                            "processingCost",
                            "backfillCost",
                            "totalRevenue",
                            "initialCapitalCost",
                        )
                    },
                    "fixedOperatingCostDifference": s1["fixedOperatingCost"]
                    - s2["fixedOperatingCost"],
                    "undiscountedNetDifference": s2["undiscountedNetCashflow"]
                    - s1["undiscountedNetCashflow"],
                    "planningNpvC1": s1["npv"],
                    "planningNpvC2": s2["npv"],
                    "note": (
                        "the undiscounted difference is exactly the fixed operating cost of "
                        "the days the shorter schedule does not run; the NPV also reflects "
                        "the timing of revenue and cost — a planning figure of a declared "
                        "scenario, never a target"
                    ),
                }
        if generated("D-cut-fill") and generated("C1"):
            a = report["D-cut-fill"]["inputs"]["hashes"]
            b = report["C1"]["inputs"]["hashes"]
            comparisons["D-cut-fill_vs_C1"] = {
                "note": "the Cut & Fill demo recipe and C1 are the same recipe under two ids",
                "sameContent": {key: a[key] == b[key] for key in sorted(a)},
            }
        if generated("D-longhole") and generated("L"):
            dl, ll = report["D-longhole"], report["L"]
            comparisons["shaftOnCriticalPath"] = {
                "endDayWithShaft": dl["schedule"]["milestones"]["endDay"],
                "endDayWithoutShaft": ll["schedule"]["milestones"]["endDay"],
                "shaftTasksOnCriticalPath": sum(
                    1
                    for step in dl["schedule"]["criticalPathToEnd"]["path"]
                    if "SHAFT" in step["taskType"]
                ),
            }
        sensitivity: list[dict[str, Any]] = []
        checks: list[dict[str, Any]] = []
        hashes_identical: bool | None = None
        if args.sensitivity:
            before = file_hashes(store)
            write_json(out / "store_hashes_before_sensitivity.json", before)
            for label in ("C1", "C2"):
                if generated(label):
                    log(f"sensitivity {label}")
                    sensitivity += run_sensitivity(baker, label, ROW_IDS[label], log)
            after = file_hashes(store)
            write_json(out / "store_hashes_after_sensitivity.json", after)
            hashes_identical = before == after
            checks = sensitivity_checks(sensitivity)
            write_json(out / "sensitivity.json", {"cases": sensitivity, "checks": checks})
            write_csv(out / "sensitivity.csv", sensitivity)
    finally:
        baker.close()
    stored_unchanged = (
        file_hashes(args.stored_demos) == stored_before if args.stored_demos else None
    )
    failed = [c for c in checks if not c["holds"]]
    verdict, problems, not_applicable = judge_run(
        labels=labels,
        report=report,
        sensitivity_requested=bool(args.sensitivity),
        sensitivity=sensitivity,
        failed_checks=failed,
        hashes_identical=hashes_identical,
        stored_unchanged=stored_unchanged,
        stored_missing=stored_missing,
    )
    exit_code = {"PASS": EXIT_PASS, "NOT_APPLICABLE": EXIT_NOT_APPLICABLE}.get(verdict, EXIT_FAILED)
    run = {
        "script": "scripts/e1_compare_cut_fill_cycles.py",
        "gitSha": git_sha(),
        "gitDirty": git_dirty(),
        "python": sys.version.split()[0],
        "rows": labels,
        "fillCycleOfC2": fill,
        "yearDays": YEAR_DAYS,
        "sensitivity": bool(args.sensitivity),
        "storedDemos": str(args.stored_demos) if args.stored_demos else None,
        "storedDemosUnchanged": stored_unchanged,
        "storeUnchangedBySensitivity": hashes_identical,
        "verdict": verdict,
        "exitCode": exit_code,
        "problems": problems,
        "notApplicable": not_applicable,
        "seconds": round(time.monotonic() - started, 1),
        "disclaimer": (
            "Synthetic planning comparison of declared scheduling scenarios. Not a production "
            "forecast, a mine life, an equipment or fill-plant capacity statement, or a ranking."
        ),
    }
    write_json(out / "run.json", run)
    write_json(out / "report.json", _without_paths({"rows": report, "comparisons": comparisons}))
    write_csv(
        out / "rows.csv",
        [flat_row(label, row) for label, row in report.items() if "schedule" in row],
    )
    log("")
    log(f"{'row':<22}{'mode':<15}{'cuts/stopes':>12}{'cycles':>8}{'tasks':>8}{'end day':>12}")
    for label, row in report.items():
        if "schedule" not in row:
            log(f"{label:<22}{row.get('status')}: {str(row.get('reason'))[:120]}")
            continue
        s = row["schedule"]
        log(
            f"{label:<22}{s['fillCycleMode'] or '-':<15}"
            f"{row['quantities']['productionObjectCount']!s:>12}"
            f"{s['fillCycleCount']!s:>8}{s['taskCount']:>8}{s['milestones']['endDay']:>12.2f}"
        )
    verified = [label for label in labels if _verified(report.get(label))]
    log("")
    log(f"schedules generated and independently rechecked: {len(verified)} of {len(labels)}")
    if args.sensitivity:
        log(f"sensitivity checks: {len(checks) - len(failed)} of {len(checks)} hold")
        log(f"store unchanged by the experiments: {hashes_identical}")
    if args.stored_demos:
        log(f"stored demos unchanged: {stored_unchanged}")
    for item in not_applicable:
        log(f"NOT APPLICABLE — {item}")
    for item in problems:
        log(f"PROBLEM — {item}")
    log(f"verdict: {verdict} (exit code {exit_code})")
    log(f"written to {out} in {run['seconds']} s")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

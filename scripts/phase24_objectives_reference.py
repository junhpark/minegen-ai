"""Phase 24E (rule 239, directive §7) — the 54 reference comparisons: nine
ended runs, six questions each.

The 42 reference evaluations of Phase 24 (``scripts/phase24_reference.py``:
four 3 × 3 grids, four cost controls, two design candidates) are NINE runs —
a grid and a cost pair per mine, and one design pair on mine L. Each is asked
the six questions of the reference (``PROFILES``) through

    GET /api/v1/experiments/{experimentId}/runs/{runId}/objectives

and every answer is held three ways::

    python scripts/phase24_objectives_reference.py \\
        --store "$OUT/store" --reference "$REF24E" --output "$OUT/objectives.json"

1. against a decision WRITTEN IN THIS SCRIPT from the JSON of
   ``GET …/runs/{runId}`` (``independent``) — another reading of the same
   stored numbers than the application's;
2. against the fixed answers of the reference file (``--reference``; a file
   given from outside the program, never written here): the state, the
   comparable cases, the cases without data and their stored reasons, the
   cases outside a condition, the non-dominated cases and EVERY dominator of
   each dominated case. A reference label is an alias: a grid or cost case is
   found by its nine factors, a design case by its candidate — one to one,
   checked first; the order of a run and its baseline are compared apart. The
   stored numbers are the reference's within relative 1e-9 or absolute 1e-6;
   the tolerance is for reproducing a number and never for a judgement;
3. against itself, tampered with (the self-test): the comparison must FAIL on
   a direction turned round, a missing answer, a missing case, two cases
   taken for each other, a dropped dominator, another state, a moved
   baseline, another order, another reason and a changed number — on copies
   of the answers only. A comparison that cannot fail proves nothing.

``$OUT/store`` holds the four reference mines of ``scripts/e2_compare_capacity.py``.
Nothing in it is written: the runs are made on a COPY that keeps each file's
size, bytes and modification time, in an experiment store of its own. The
runs are made FIRST, by one service; the questions are asked AFTERWARDS, of a
NEW service on the same directories — and while they are asked no case is
evaluated, no schedule built, no candidate designed and no generator of a
mine called, and not one file of the mines or of the experiment store appears
or changes (size, modification time and content hash of every file, before
and after). Without ``--reference`` everything but (2) is done.

    python scripts/phase24_objectives_reference.py \\
        --check "$OUT/objectives.json" --reference "$REF24E"

holds an answer file collected earlier against the reference again, without a
store. Exit 0: every check held. Exit 1: a difference, an evaluation, a
changed file. Exit 2: usage. This script reads the application; it is not
imported by it.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import importlib.util
import json
import math
import statistics
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

FORMAT = "phase24-objectives-v1"
REFERENCE_FORMAT = "minegen-phase24e-independent-v1"
DAY, NPV = "firstProductionDay", "planningNpv"
CASH, IRR, LIFE = "undiscountedNetCashflow", "planningIrr", "mineDurationDays"
#: the six questions, as the reference asks them
PROFILES: dict[str, dict[str, Any]] = {
    "EARLY_VALUE": {"x": DAY, "y": NPV},
    "EARLY_VALUE_NONNEGATIVE": {"x": DAY, "y": NPV, "minPlanningNpv": 0},
    "EARLY_VALUE_BY_400": {"x": DAY, "y": NPV, "maxFirstProductionDay": 400},
    "SHORT_VALUE": {"x": LIFE, "y": NPV},
    "EARLY_CASH": {"x": DAY, "y": CASH},
    "RETURN_VALUE": {"x": IRR, "y": NPV},
}
#: which way each stored number is better — stated HERE, not read from the
#: application (the application's own statement is held against it)
BETTER: dict[str, str] = {DAY: "MIN", LIFE: "MIN", NPV: "MAX", CASH: "MAX", IRR: "MAX"}
FACTORS = (
    "grossRevenuePerMinedTonne",
    "developmentCost",
    "miningCost",
    "processingCost",
    "backfillCost",
    "initialCapital",
    "discountRate",
    "developmentRate",
    "miningRate",
)
LEVELS = (0.8, 1.0, 1.2)
REL_TOL, ABS_TOL = 1e-9, 1e-6
DESIGN_ROW = "L"


def _sibling() -> ModuleType:
    """``phase24_reference.py`` beside this file: the copy of a store that
    keeps every file, the mines, the grid and the commit of the source."""
    path = Path(__file__).with_name("phase24_reference.py")
    spec = importlib.util.spec_from_file_location("phase24_reference", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------- #
# what a case is called
# --------------------------------------------------------------------------- #
def grid_label(factors: dict[str, float]) -> str:
    """The reference's name of a case of the 3 × 3: ``GRIDn`` by its position
    (development rate slowest), ``BASE`` for every factor 1 and ``D120`` for
    the development rate alone at 1.2."""
    development, mining = factors["developmentRate"], factors["miningRate"]
    if development == 1.0 and mining == 1.0:
        return "BASE"
    if development == 1.2 and mining == 1.0:
        return "D120"
    return f"GRID{LEVELS.index(development) * 3 + LEVELS.index(mining) + 1}"


def case_label(group: str, case: dict[str, Any]) -> str:
    """What a case of a run is called in a group — from what the case IS (its
    factors, its candidate), never from its position or a stored label."""
    if "candidateId" in case:
        return str(case["candidateId"])
    factors: dict[str, float] = case["factors"]
    changed = {key: value for key, value in factors.items() if value != 1.0}
    if group.endswith("-cost"):
        if not changed:
            return "BASE"
        if changed == {"developmentCost": 1.2}:
            return "COST120"
        raise SystemExit(f"{group}: a case with factors {changed} is not one of the cost pair")
    if set(changed) - {"developmentRate", "miningRate"}:
        raise SystemExit(f"{group}: a case with factors {changed} is not a case of the grid")
    return grid_label(factors)


def labels_of(group: str, run: dict[str, Any]) -> dict[str, str]:
    """caseId → label for every case of a run: one label per case and one
    case per label, or the run is not the group it is taken for."""
    named = {case["caseId"]: case_label(group, case) for case in run["cases"]}
    if len(set(named.values())) != len(named):
        raise SystemExit(f"{group}: two cases of the run have the same label: {named}")
    return named


# --------------------------------------------------------------------------- #
# a decision written here, from the JSON of a run
# --------------------------------------------------------------------------- #
def _stored(case: dict[str, Any], key: str) -> tuple[float | None, str | None]:
    """The number a stored case has of a metric, and — when it has none — why,
    in the words that are stored."""
    if case["execution"] != "COMPLETED":
        error = case.get("error")
        return None, (error or {}).get("code") or case["execution"]
    outcome = case["outcome"]
    if outcome is None or outcome["status"] != "AVAILABLE":
        return None, None if outcome is None else (outcome["reason"] or outcome["status"])
    if key == IRR:
        rate = outcome["planningIrr"]
        if rate["status"] != "DEFINED":
            return None, rate["reason"] or rate["status"]
        value = rate["annualRate"]
    else:
        value = outcome[key]
    if type(value) not in (int, float) or not math.isfinite(value):
        return None, "NO_VALUE"
    return value, None


def independent(
    run: dict[str, Any], profile: dict[str, Any], *, better: dict[str, str] | None = None
) -> dict[str, Any]:
    """The answer to a question, decided here from what a run stores. Case
    ids; every list in the order of the run. ``better`` turns a direction
    round (the self-test); nothing else calls it with one."""
    better = BETTER if better is None else better
    x, y = profile["x"], profile["y"]
    at_least, at_most = profile.get("minPlanningNpv"), profile.get("maxFirstProductionDay")
    needed = [x, y]
    if at_least is not None and NPV not in needed:
        needed.append(NPV)
    if at_most is not None and DAY not in needed:
        needed.append(DAY)
    eligible: list[str] = []
    outside: list[str] = []
    unavailable: dict[str, str] = {}
    points: dict[str, tuple[float, float]] = {}
    for case in run["cases"]:
        case_id = case["caseId"]
        if case["execution"] != "COMPLETED" or (case["outcome"] or {}).get("status") != "AVAILABLE":
            unavailable[case_id] = str(_stored(case, x)[1])
            continue
        missing = [why for value, why in (_stored(case, key) for key in needed) if value is None]
        if missing:
            unavailable[case_id] = "+".join(str(why) for why in missing)
            continue
        npv, day = _stored(case, NPV)[0], _stored(case, DAY)[0]
        if (at_least is not None and npv is not None and npv < at_least) or (
            at_most is not None and day is not None and day > at_most
        ):
            outside.append(case_id)
            continue
        eligible.append(case_id)
        a, b = _stored(case, x)[0], _stored(case, y)[0]
        assert a is not None and b is not None
        points[case_id] = (a if better[x] == "MAX" else -a, b if better[y] == "MAX" else -b)
    dominated_by: dict[str, list[str]] = {}
    front: list[str] = []
    if len(eligible) >= 2:
        for mine in eligible:
            by = [
                other
                for other in eligible
                if other != mine
                and points[other][0] >= points[mine][0]
                and points[other][1] >= points[mine][1]
                and points[other] != points[mine]
            ]
            if by:
                dominated_by[mine] = by
            else:
                front.append(mine)
    return {
        "state": "READY" if len(eligible) >= 2 else "INSUFFICIENT",
        "eligible": eligible,
        "unavailable": unavailable,
        "outside": outside,
        "front": front,
        "dominatedBy": dominated_by,
    }


def said(answer: dict[str, Any]) -> dict[str, Any]:
    """An answer of the route in the shape of ``independent``."""
    rows = answer["rows"]

    def why(row: dict[str, Any]) -> str:
        return "+".join(str(r["reason"] or r["status"]) for r in row["reasons"])

    return {
        "state": answer["state"],
        "eligible": [r["caseId"] for r in rows if r["eligibility"] == "ELIGIBLE"],
        "unavailable": {r["caseId"]: why(r) for r in rows if r["eligibility"] == "UNAVAILABLE"},
        "outside": [r["caseId"] for r in rows if r["eligibility"] == "OUTSIDE"],
        "front": list(answer["frontCaseIds"]),
        "dominatedBy": {
            r["caseId"]: list(r["dominatedByCaseIds"]) for r in rows if r["dominatedByCaseIds"]
        },
    }


def renamed(decision: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """A decision with every case id written as its label."""
    return {
        "state": decision["state"],
        "eligible": [names[c] for c in decision["eligible"]],
        "unavailable": {names[c]: why for c, why in decision["unavailable"].items()},
        "outside": [names[c] for c in decision["outside"]],
        "front": [names[c] for c in decision["front"]],
        "dominatedBy": {
            names[c]: [names[o] for o in by] for c, by in decision["dominatedBy"].items()
        },
    }


def answer_problems(
    answer: dict[str, Any], run: dict[str, Any], profile: dict[str, Any]
) -> list[str]:
    """What an answer says beside its judgement, held against the run it is
    of and the question it was asked: the run, every case in its order with
    the numbers as they are stored, the directions, the conditions, the counts."""
    problems: list[str] = []
    source = answer["source"]
    for key in ("experimentId", "runId", "parentRunId", "scenarioId", "snapshotId", "contentId"):
        if source[key] != run[key]:
            problems.append(f"source.{key} is {source[key]!r}, the run's is {run[key]!r}")
    if (source["runStatus"], source["baselineCaseId"]) != (run["status"], run["baselineCaseId"]):
        problems.append("the status or the baseline is not the run's")
    if answer["format"] != "experiment-objectives-v1":
        problems.append(f"format {answer['format']!r}")
    for axis in ("x", "y"):
        key = profile[axis]
        if (answer[axis]["key"], answer[axis]["direction"]) != (key, BETTER[key]):
            problems.append(f"{axis} is {answer[axis]['key']} / {answer[axis]['direction']}")
    for name in ("minPlanningNpv", "maxFirstProductionDay"):
        applied = answer["constraints"][name]
        asked = profile.get(name)
        if (None if applied is None else applied["value"]) != asked:
            problems.append(f"{name}: asked {asked!r}, applied {applied!r}")
    rows = answer["rows"]
    if [(r["caseId"], r["ordinal"]) for r in rows] != [
        (c["caseId"], c["ordinal"]) for c in run["cases"]
    ]:
        problems.append("the rows are not the cases of the run in its order")
        return problems
    for row, case in zip(rows, run["cases"], strict=True):
        for key in BETTER:
            if row["values"][key] != _stored(case, key)[0]:
                problems.append(f"case {row['ordinal']}: {key} is not the stored number")
        if row["baseline"] != case["baseline"]:
            problems.append(f"case {row['ordinal']}: the baseline flag differs")
    coverage = answer["coverage"]
    counted = {
        name: sum(1 for r in rows if r["eligibility"] == name.upper())
        for name in ("unavailable", "outside", "eligible")
    }
    if coverage["total"] != len(rows) or any(coverage[k] != v for k, v in counted.items()):
        problems.append(f"the counts {coverage} are not the rows' {counted}")
    if sum(counted.values()) != len(rows):
        problems.append("total is not unavailable + outside + eligible")
    return problems


# --------------------------------------------------------------------------- #
# asking: the 54 questions of nine runs
# --------------------------------------------------------------------------- #
def analyse(client: Any, runs: dict[str, tuple[str, str]]) -> tuple[dict[str, Any], list[str]]:
    """Every question of ``PROFILES`` asked of every run of ``runs``
    (group → experiment id, run id): what was answered, in case ids and in
    labels, how long it took and how large it was — and what is wrong with it
    against the decision written here. Reads only."""
    problems: list[str] = []
    groups: dict[str, Any] = {}
    for group, (experiment_id, run_id) in runs.items():
        shown = client.get(f"/api/v1/experiments/{experiment_id}/runs/{run_id}")
        if shown.status_code != 200:
            raise SystemExit(f"{group}: HTTP {shown.status_code} {shown.text[:200]}")
        run = shown.json()
        names = labels_of(group, run)
        checks: dict[str, Any] = {}
        for name, profile in PROFILES.items():
            started = time.perf_counter()
            response = client.get(
                f"/api/v1/experiments/{experiment_id}/runs/{run_id}/objectives", params=profile
            )
            seconds = time.perf_counter() - started
            if response.status_code != 200:
                problems.append(
                    f"{group} {name}: HTTP {response.status_code} {response.text[:200]}"
                )
                continue
            answer = response.json()
            mine, theirs = independent(run, profile), said(answer)
            if mine != theirs:
                problems.append(
                    f"{group} {name}: the answer is not the decision written here: "
                    + "; ".join(differences(renamed(mine, names), renamed(theirs, names)))
                )
            problems.extend(f"{group} {name}: {p}" for p in answer_problems(answer, run, profile))
            checks[name] = {
                "said": renamed(theirs, names),
                "caseIds": theirs,
                "seconds": round(seconds, 6),
                "bytes": len(response.content),
            }
        baseline = next((c for c in run["cases"] if c["baseline"]), None)
        groups[group] = {
            "experimentId": experiment_id,
            "runId": run_id,
            "status": run["status"],
            "kind": run.get("kind", "WHAT_IF"),
            "order": [names[c["caseId"]] for c in run["cases"]],
            "baseline": None if baseline is None else names[baseline["caseId"]],
            "cases": {
                names[c["caseId"]]: {
                    "caseId": c["caseId"],
                    "ordinal": c["ordinal"],
                    "execution": c["execution"],
                    "values": {key: _stored(c, key)[0] for key in BETTER},
                    "irr": None
                    if c["outcome"] is None
                    else {
                        "status": c["outcome"]["planningIrr"]["status"],
                        "reason": c["outcome"]["planningIrr"]["reason"],
                    },
                }
                for c in run["cases"]
            },
            "checks": checks,
        }
    return groups, problems


# --------------------------------------------------------------------------- #
# the reference: fixed answers, and the stored numbers they were made from
# --------------------------------------------------------------------------- #
def close(a: Any, b: Any) -> bool:
    """Two stored numbers are the same number within the tolerance of a
    reproduction (never used for a judgement)."""
    if a is None or b is None:
        return a is None and b is None
    return bool(math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL))


def differences(want: dict[str, Any], got: dict[str, Any]) -> list[str]:
    """What differs between two decisions in labels. An absent list of
    dominators is an empty one; nothing else is the same as anything else."""
    out: list[str] = []
    for key in ("state", "eligible", "unavailable", "outside", "front"):
        if want.get(key) != got.get(key):
            out.append(f"{key}: wanted {want.get(key)!r}, got {got.get(key)!r}")
    wanted = {c: by for c, by in (want.get("dominatedBy") or {}).items() if by}
    given = {c: by for c, by in (got.get("dominatedBy") or {}).items() if by}
    for case in sorted(wanted.keys() | given.keys()):
        if wanted.get(case, []) != given.get(case, []):
            out.append(
                f"dominatedBy[{case}]: wanted {wanted.get(case, [])!r}, got {given.get(case, [])!r}"
            )
    return out


def _reference_numbers(reference: dict[str, Any], group: str) -> dict[str, dict[str, Any]]:
    """label → the outcome the reference was made from, and the request (the
    factors that are not 1) or candidate that names the case."""
    source = reference["sourceReference"]
    mine, kind = group.rsplit("-", 1)
    if kind == "design":
        return {
            case["candidateId"]: {"expected": case["expected"], "candidateId": case["candidateId"]}
            for case in source["designComparison"]["cases"]
        }
    row = source["rows"][mine]
    found = {case["label"]: case for case in row["cases"]}
    if kind == "cost":
        control = row["economicControl"]
        base = next(case for case in row["cases"] if case["request"] in ({}, _all_one()))
        return {
            "BASE": {"expected": base["expected"], "request": {}},
            "COST120": {"expected": control["expected"], "request": control["request"]},
        }
    return {
        label: {"expected": case["expected"], "request": case["request"]}
        for label, case in found.items()
    }


def _all_one() -> dict[str, float]:
    return {"developmentRate": 1.0, "miningRate": 1.0}


def _full(request: dict[str, float]) -> dict[str, float]:
    """A request completed with 1: the nine factors a case IS."""
    return {**dict.fromkeys(FACTORS, 1.0), **request}


def compare_reference(document: dict[str, Any], reference: dict[str, Any]) -> tuple[int, list[str]]:
    """The collected answers against the fixed ones. Returns how many checks
    were held and what differs."""
    problems: list[str] = []
    if reference.get("format") != REFERENCE_FORMAT:
        return 0, [f"the reference is {reference.get('format')!r}, not {REFERENCE_FORMAT!r}"]
    if reference.get("profiles") != PROFILES:
        problems.append("the reference asks other questions than this script")
    held = 0
    groups = document["groups"]
    for group, fixed in reference["groups"].items():
        found = groups.get(group)
        if found is None:
            problems.append(f"{group}: no run was collected for it")
            continue
        # ONE TO ONE, first: every label of the reference is one case of the
        # run — by what the case IS — and every case of the run is one label
        numbers = _reference_numbers(reference, group)
        labels = set(fixed["order"])
        if labels != set(found["order"]) or len(found["order"]) != len(labels):
            problems.append(
                f"{group}: the cases of the run {sorted(found['order'])} are not the "
                f"reference's {sorted(labels)}, one to one"
            )
            continue
        if set(numbers) != labels:
            problems.append(f"{group}: the reference does not say what {labels ^ set(numbers)} is")
            continue
        for label, case in found["cases"].items():
            named = numbers[label]
            is_candidate = "candidateId" in named
            if is_candidate != (case.get("candidateId") is not None):
                problems.append(f"{group} {label}: a candidate is taken for a factor case")
            elif is_candidate and case["candidateId"] != named["candidateId"]:
                problems.append(f"{group} {label}: the case is candidate {case['candidateId']}")
            elif not is_candidate and case["factors"] != _full(named["request"]):
                problems.append(f"{group} {label}: the case's factors are {case['factors']}")
            expected = named["expected"]
            for key in BETTER:
                wanted = (
                    expected["planningIrr"]["annualRate"]
                    if key == IRR and expected["planningIrr"]["status"] == "DEFINED"
                    else None
                    if key == IRR
                    else expected[key]
                )
                if not close(case["values"][key], wanted):
                    problems.append(
                        f"{group} {label}: {key} is {case['values'][key]!r}, "
                        f"the reference has {wanted!r}"
                    )
            irr = expected["planningIrr"]
            if case["irr"] != {"status": irr["status"], "reason": irr["reason"]}:
                problems.append(f"{group} {label}: the IRR is {case['irr']}")
        # the order of the run and its baseline: compared apart
        if found["order"] != fixed["order"]:
            problems.append(f"{group}: the order is {found['order']}, wanted {fixed['order']}")
        if found["baseline"] != fixed["baseline"]:
            problems.append(
                f"{group}: the baseline is {found['baseline']}, wanted {fixed['baseline']}"
            )
        for name, want in fixed["checks"].items():
            check = found["checks"].get(name)
            if check is None:
                problems.append(f"{group} {name}: no answer")
                continue
            held += 1
            problems.extend(f"{group} {name}: {d}" for d in differences(want, check["said"]))
    for group in groups:
        if group not in reference["groups"]:
            problems.append(f"{group}: a run the reference does not have")
    return held, problems


def own_reference(document: dict[str, Any]) -> dict[str, Any]:
    """The collected answers as a reference would state them: what the
    self-test tampers with when no reference file is given."""
    return {
        "format": REFERENCE_FORMAT,
        "profiles": copy.deepcopy(PROFILES),
        "groups": {
            group: {
                "order": list(found["order"]),
                "baseline": found["baseline"],
                "checks": {name: copy.deepcopy(c["said"]) for name, c in found["checks"].items()},
            }
            for group, found in document["groups"].items()
        },
        "sourceReference": None,
    }


def compare_own(document: dict[str, Any], fixed: dict[str, Any]) -> tuple[int, list[str]]:
    """``compare_reference`` without the stored numbers of a reference file:
    the judgement, the order and the baseline."""
    problems: list[str] = []
    held = 0
    for group, want in fixed["groups"].items():
        found = document["groups"].get(group)
        if found is None:
            problems.append(f"{group}: no run was collected for it")
            continue
        if found["order"] != want["order"]:
            problems.append(f"{group}: the order is {found['order']}")
        if found["baseline"] != want["baseline"]:
            problems.append(f"{group}: the baseline is {found['baseline']}")
        for name, check in want["checks"].items():
            got = found["checks"].get(name)
            if got is None:
                problems.append(f"{group} {name}: no answer")
                continue
            held += 1
            problems.extend(f"{group} {name}: {d}" for d in differences(check, got["said"]))
    return held, problems


# --------------------------------------------------------------------------- #
# the self-test: the comparison must fail on what it is there for
# --------------------------------------------------------------------------- #
def _first(document: dict[str, Any], want: Callable[[dict[str, Any]], bool]) -> tuple[str, str]:
    for group, found in document["groups"].items():
        for name, check in found["checks"].items():
            if want(check["said"]):
                return group, name
    raise SystemExit("the self-test found no answer to tamper with: it proves nothing here")


def tamperings(runs: dict[str, dict[str, Any]]) -> dict[str, Callable[[dict[str, Any]], None]]:
    """Each changes a COPY of the collected answers the way a wrong program
    would have answered. ``runs``: group → the JSON of its run (for the
    answer a direction turned round would have given)."""

    def turned(axis: str) -> Callable[[dict[str, Any]], None]:
        def change(document: dict[str, Any]) -> None:
            for group, found in document["groups"].items():
                names = labels_of(group, runs[group])
                for name, profile in PROFILES.items():
                    key = profile[axis]
                    flipped = {**BETTER, key: "MIN" if BETTER[key] == "MAX" else "MAX"}
                    found["checks"][name]["said"] = renamed(
                        independent(runs[group], profile, better=flipped), names
                    )

        return change

    def missing_answer(document: dict[str, Any]) -> None:
        group, name = _first(document, lambda s: True)
        del document["groups"][group]["checks"][name]

    def missing_case(document: dict[str, Any]) -> None:
        group, name = _first(document, lambda s: len(s["eligible"]) >= 2)
        document["groups"][group]["checks"][name]["said"]["eligible"].pop()

    def swapped_cases(document: dict[str, Any]) -> None:
        group, name = _first(document, lambda s: bool(s["front"]) and bool(s["dominatedBy"]))
        found = document["groups"][group]
        check = found["checks"][name]["said"]
        a, b = check["front"][0], sorted(check["dominatedBy"])[0]
        other = {label: label for label in found["order"]} | {a: b, b: a}
        found["checks"][name]["said"] = renamed(check, other)

    def dropped_dominator(document: dict[str, Any]) -> None:
        group, name = _first(
            document, lambda s: any(len(by) >= 1 for by in s["dominatedBy"].values())
        )
        by = document["groups"][group]["checks"][name]["said"]["dominatedBy"]
        by[sorted(by)[0]].pop()

    def another_state(document: dict[str, Any]) -> None:
        group, name = _first(document, lambda s: s["state"] == "READY")
        document["groups"][group]["checks"][name]["said"]["state"] = "INSUFFICIENT"

    def judged_alone(document: dict[str, Any]) -> None:
        group, name = _first(
            document, lambda s: s["state"] == "INSUFFICIENT" and len(s["eligible"]) == 1
        )
        check = document["groups"][group]["checks"][name]["said"]
        check["state"], check["front"] = "READY", list(check["eligible"])

    def outside_taken_in(document: dict[str, Any]) -> None:
        group, name = _first(document, lambda s: bool(s["outside"]))
        check = document["groups"][group]["checks"][name]["said"]
        check["eligible"].append(check["outside"].pop())

    def another_reason(document: dict[str, Any]) -> None:
        group, name = _first(document, lambda s: bool(s["unavailable"]))
        check = document["groups"][group]["checks"][name]["said"]
        check["unavailable"][sorted(check["unavailable"])[0]] = "NO_SIGN_CHANGE_OR_SO"

    def missing_data_as_outside(document: dict[str, Any]) -> None:
        group, name = _first(document, lambda s: bool(s["unavailable"]))
        check = document["groups"][group]["checks"][name]["said"]
        label = sorted(check["unavailable"])[0]
        del check["unavailable"][label]
        check["outside"].append(label)

    def moved_baseline(document: dict[str, Any]) -> None:
        group = next(iter(document["groups"]))
        found = document["groups"][group]
        found["baseline"] = next(label for label in found["order"] if label != found["baseline"])

    def another_order(document: dict[str, Any]) -> None:
        group = next(iter(document["groups"]))
        order = document["groups"][group]["order"]
        order[0], order[1] = order[1], order[0]

    return {
        "the X direction turned round": turned("x"),
        "the Y direction turned round": turned("y"),
        "an answer is missing": missing_answer,
        "a comparable case is missing": missing_case,
        "two cases are taken for each other": swapped_cases,
        "a dominator is dropped": dropped_dominator,
        "READY answered as INSUFFICIENT": another_state,
        "one case alone is judged": judged_alone,
        "a case outside a condition is compared": outside_taken_in,
        "another reason is given": another_reason,
        "a case without data is counted as left out by a condition": missing_data_as_outside,
        "the baseline moved": moved_baseline,
        "the order changed": another_order,
    }


def number_tamperings() -> dict[str, tuple[Callable[[dict[str, Any]], None], bool]]:
    """Changes of a stored NUMBER, and whether the comparison with a
    reference file must notice: beyond the tolerance yes, within it no."""

    def moved(by: float) -> Callable[[dict[str, Any]], None]:
        def change(document: dict[str, Any]) -> None:
            group = next(iter(document["groups"]))
            cases = document["groups"][group]["cases"]
            label = next(label for label, case in cases.items() if case["values"][NPV] is not None)
            cases[label]["values"][NPV] *= 1.0 + by

        return change

    return {
        "a stored number changed beyond the tolerance": (moved(1e-6), True),
        "a stored number within the tolerance of a reproduction": (moved(1e-12), False),
    }


def selftest(
    document: dict[str, Any], runs: dict[str, dict[str, Any]], reference: dict[str, Any] | None
) -> tuple[dict[str, bool], list[str]]:
    """Every tampering on a copy; ``True``: the comparison noticed. With a
    reference file the fixed answers are held; without one, the collected
    answers themselves (the comparison still has to notice each change)."""
    fixed = reference if reference is not None else own_reference(document)
    held = compare_reference if reference is not None else compare_own
    before = json.dumps(document, sort_keys=True)
    problems: list[str] = []
    if held(document, fixed)[1]:
        problems.append("the answers do not hold before anything is tampered with")
    noticed: dict[str, bool] = {}
    for name, change in tamperings(runs).items():
        tampered = copy.deepcopy(document)
        change(tampered)
        noticed[name] = bool(held(tampered, fixed)[1])
        if not noticed[name]:
            problems.append(f"the comparison did not notice: {name}")
    if reference is not None:
        for name, (change, must) in number_tamperings().items():
            tampered = copy.deepcopy(document)
            change(tampered)
            noticed[name] = bool(held(tampered, fixed)[1])
            if noticed[name] != must:
                problems.append(f"the comparison {'did not notice' if must else 'refused'}: {name}")
    if json.dumps(document, sort_keys=True) != before:
        problems.append("the self-test changed the collected answers")
    return noticed, problems


# --------------------------------------------------------------------------- #
# the nine runs on a copy of the store
# --------------------------------------------------------------------------- #
@contextlib.contextmanager
def watched() -> Iterator[dict[str, list[int]]]:
    """Everything that would be a computation while a question is asked:
    an evaluation of a case, a schedule, a candidate, a generator of a mine,
    a capture of a mine. Counted; nothing is prevented."""
    import minegen.experiments.runner as runner
    from minegen.scheduling.builder import MineTimelineBuilder
    from minegen.services.analysis_service import AnalysisService
    from minegen.services.design_service import DesignService
    from minegen.services.experiment_design import DesignWorkshop
    from minegen.services.world_service import WorldService

    targets: list[tuple[Any, str]] = [
        (runner, "evaluate_case"),
        (MineTimelineBuilder, "build"),
        (DesignWorkshop, "design"),
        (WorldService, "generate"),
    ]
    targets += [
        (DesignService, name)
        for name in dir(DesignService)
        if name.startswith(("generate_", "select_", "activate_", "set_", "reset_"))
    ]
    targets += [
        (AnalysisService, name) for name in dir(AnalysisService) if name.startswith("capture")
    ]
    sibling = _sibling()
    with contextlib.ExitStack() as stack:
        counts = {
            f"{getattr(owner, '__name__', owner)}.{name}": stack.enter_context(
                sibling._counted(owner, name)
            )
            for owner, name in targets
        }
        yield counts


def _opened(work: Path, root: Path) -> tuple[Any, Any]:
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


def prepare(
    work: Path, root: Path, rows: list[str], design_pair: tuple[list[str], str] | None
) -> tuple[dict[str, tuple[str, str]], dict[str, Any]]:
    """The nine runs: per mine a 3 × 3 grid and the cost pair, and on mine L
    the design pair (``design_pair``: the two candidates in their order and
    which of them is the baseline; ``None``: the catalogue's first and third,
    the first the baseline). Evaluates."""
    sibling = _sibling()
    client, service = _opened(work, root)

    def ok(response: Any, status: int) -> dict[str, Any]:
        if response.status_code != status:
            raise SystemExit(
                f"HTTP {response.status_code} (wanted {status}): {response.text[:300]}"
            )
        body: dict[str, Any] = response.json()
        return body

    runs: dict[str, tuple[str, str]] = {}
    seconds: dict[str, float] = {}

    def run_of(group: str, sid: str, body: dict[str, Any]) -> None:
        started = time.perf_counter()
        experiment = ok(client.post(f"/api/v1/scenarios/{sid}/experiments", json=body), 201)
        eid = experiment["experimentId"]
        run = ok(client.post(f"/api/v1/experiments/{eid}/runs"), 202)
        ended = service.wait(eid, run["runId"], 1800.0)
        if ended.status != "SUCCEEDED":
            raise SystemExit(f"{group}: the run ended {ended.status}")
        runs[group] = (eid, run["runId"])
        seconds[group] = round(time.perf_counter() - started, 3)

    try:
        for label in rows:
            sid = sibling.ROWS[label]
            revision = ok(client.get(f"/api/v1/scenarios/{sid}/analysis"), 200)["sources"][
                "scenarioRevision"
            ]
            head = {"kind": "WHAT_IF", "expectedScenarioRevision": revision}
            run_of(f"{label}-grid", sid, {**head, "axes": sibling.GRID_AXES})
            run_of(
                f"{label}-cost",
                sid,
                {
                    **head,
                    "cases": [
                        {"label": "BASE", "factors": {}},
                        {"label": "COST120", "factors": sibling.CONTROL},
                    ],
                },
            )
        if DESIGN_ROW in rows:
            sid = sibling.ROWS[DESIGN_ROW]
            listing = ok(client.get(f"/api/v1/scenarios/{sid}/experiments/design-candidates"), 200)
            if not listing["supported"]:
                raise SystemExit(f"{sid}: no candidate can be designed again: {listing['reasons']}")
            ranked = [c["candidateId"] for c in listing["candidates"] if c["eligible"]]
            pair, baseline = design_pair or ([ranked[0], ranked[2]], ranked[0])
            run_of(
                f"{DESIGN_ROW}-design",
                sid,
                {
                    "kind": "LAYOUT_CANDIDATE",
                    "name": "reference pair",
                    "expectedScenarioRevision": listing["scenarioRevision"],
                    "expectedLayoutRevision": listing["layoutRevision"],
                    "candidateIds": pair,
                    "baselineCandidateId": baseline,
                },
            )
    finally:
        service.close()
    return runs, {"prepareSeconds": seconds}


def _with_identity(groups: dict[str, Any], client: Any) -> dict[str, dict[str, Any]]:
    """The JSON of each run (for the self-test), and what each case IS put
    beside its label (its factors or its candidate)."""
    runs: dict[str, dict[str, Any]] = {}
    for group, found in groups.items():
        run = client.get(
            f"/api/v1/experiments/{found['experimentId']}/runs/{found['runId']}"
        ).json()
        runs[group] = run
        names = labels_of(group, run)
        for case in run["cases"]:
            entry = found["cases"][names[case["caseId"]]]
            entry["candidateId"] = case.get("candidateId")
            entry["factors"] = case.get("factors")
    return runs


def timing(groups: dict[str, Any]) -> dict[str, Any]:
    """How long an answer took and how large it was, by the number of cases."""
    by_size: dict[int, list[tuple[float, int]]] = {}
    for found in groups.values():
        for check in found["checks"].values():
            by_size.setdefault(len(found["order"]), []).append((check["seconds"], check["bytes"]))
    return {
        str(size): {
            "answers": len(taken),
            "secondsMedian": round(statistics.median(s for s, _ in taken), 6),
            "secondsMax": round(max(s for s, _ in taken), 6),
            "bytesMedian": int(statistics.median(b for _, b in taken)),
            "bytesMax": max(b for _, b in taken),
        }
        for size, taken in sorted(by_size.items())
    }


def collect(args: argparse.Namespace) -> int:
    sibling = _sibling()
    store: Path = args.store
    rows = [r for r in args.rows.split(",") if r]
    unknown = [r for r in rows if r not in sibling.ROWS]
    missing = [r for r in rows if not (store / sibling.ROWS.get(r, r) / "scenario.json").is_file()]
    if unknown or missing or not rows:
        print(f"--store {store}: unknown rows {unknown}, missing mines {missing}", file=sys.stderr)
        return 2
    reference = _load_reference(args.reference) if args.reference else None
    design_pair: tuple[list[str], str] | None = None
    if reference is not None and f"{DESIGN_ROW}-design" in reference["groups"]:
        fixed = reference["groups"][f"{DESIGN_ROW}-design"]
        design_pair = (list(fixed["order"]), fixed["baseline"])
    reference_before = _file_state(args.reference) if args.reference else None
    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    store_before = {r: sibling.tree_state(store / sibling.ROWS[r]) for r in rows}
    with tempfile.TemporaryDirectory(prefix="phase24-objectives-") as tmp:
        work = Path(tmp) / "store"
        work.mkdir()
        for r in rows:
            sibling.copy_tree(store / sibling.ROWS[r], work / sibling.ROWS[r])
        root = Path(tmp) / "experiments"
        runs, did = prepare(work, root, rows, design_pair)
        # -- the questions: a NEW service, and everything it could do counted -- #
        mines_before = sibling.tree_state(work)
        records_before = sibling.tree_state(root)
        client, service = _opened(work, root)
        try:
            with watched() as calls:
                groups, found = analyse(client, runs)
                counted = {name: len(taken) for name, taken in calls.items() if taken}
            problems.extend(found)
            run_json = _with_identity(groups, client)
        finally:
            service.close()
        mines_moved = sibling.changed(mines_before, sibling.tree_state(work))
        records_moved = sibling.changed(records_before, sibling.tree_state(root))
        left = sorted(p.name for p in (Path(tmp) / "experiments-work").glob("*/*"))
        if counted:
            problems.append(f"asking computed something: {counted}")
        if mines_moved:
            problems.append(f"files of the mines changed while asking: {mines_moved[:5]}")
        if records_moved:
            problems.append(
                f"files of the experiment store changed while asking: {records_moved[:5]}"
            )
        if left:
            problems.append(f"a private work root was left behind: {left[:5]}")
        files = {"mines": len(mines_before), "experimentStore": len(records_before)}
    store_moved = sorted(
        f"{r}/{name}"
        for r in rows
        for name in sibling.changed(store_before[r], sibling.tree_state(store / sibling.ROWS[r]))
    )
    if store_moved:
        problems.append(f"the store itself changed: {store_moved[:5]}")
    document: dict[str, Any] = {
        "format": FORMAT,
        "source": sibling.source_tree(),
        "versions": sibling.versions(),
        "rows": rows,
        "profiles": PROFILES,
        "groups": groups,
        "answers": sum(len(g["checks"]) for g in groups.values()),
        "states": _states(groups),
        "timing": timing(groups),
        "did": did,
        "whileAsking": {
            "calls": counted,
            "filesChecked": files,
            "minesChanged": mines_moved,
            "experimentStoreChanged": records_moved,
            "storeChanged": store_moved,
        },
    }
    held = 0
    if reference is not None:
        held, differing = compare_reference(document, reference)
        problems.extend(differing)
        if _file_state(args.reference) != reference_before:
            problems.append("the reference file changed")
    noticed, failed = selftest(document, run_json, reference)
    problems.extend(failed)
    document["reference"] = (
        None
        if reference is None
        else {"sha256": reference_before[2] if reference_before else None, "checksHeld": held}
    )
    document["selfTest"] = noticed
    document["problems"] = problems
    output.write_text(json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"objectives: {document['answers']} answers of {len(groups)} runs "
        f"({document['states']}); asking computed {sum(counted.values())} things and changed "
        f"{len(mines_moved) + len(records_moved) + len(store_moved)} of "
        f"{files['mines'] + files['experimentStore']} files; "
        + (f"{held} checks of the reference held; " if reference is not None else "no reference; ")
        + f"self-test noticed {sum(noticed.values())} of {len(noticed)} at "
        f"{document['source']['gitSha']} dirty={document['source']['gitDirty']} -> {output}"
    )
    for line in problems:
        print(f"  PROBLEM {line}")
    return 0 if not problems else 1


def _states(groups: dict[str, Any]) -> dict[str, int]:
    states = {"READY": 0, "INSUFFICIENT": 0}
    for found in groups.values():
        for check in found["checks"].values():
            states[check["said"]["state"]] += 1
    return states


def _file_state(path: Path) -> tuple[int, int, str]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest()


def _load_reference(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if loaded.get("format") != REFERENCE_FORMAT:
        raise SystemExit(f"{path} is not a {REFERENCE_FORMAT} file")
    return loaded


def check(args: argparse.Namespace) -> int:
    """An answer file collected earlier against a reference file, again."""
    document: dict[str, Any] = json.loads(args.check.read_text(encoding="utf-8"))
    if document.get("format") != FORMAT:
        print(f"{args.check} is not a {FORMAT} file", file=sys.stderr)
        return 2
    reference = _load_reference(args.reference)
    held, problems = compare_reference(document, reference)
    print(f"objectives: {held} checks of the reference held against {args.check}")
    for line in problems:
        print(f"  PROBLEM {line}")
    return 0 if not problems else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--store", type=Path, help="the four reference mines (never written)")
    parser.add_argument("--reference", type=Path, help="the fixed answers (given from outside)")
    parser.add_argument("--output", type=Path, help="where the collected answers are written")
    parser.add_argument("--rows", default="L,C1,C2,R")
    parser.add_argument("--check", type=Path, help="an answer file collected earlier")
    args = parser.parse_args(argv)
    if args.check is not None:
        if args.reference is None or args.store is not None:
            parser.error("--check takes --reference and no --store")
        return check(args)
    if args.store is None or args.output is None:
        parser.error("--store and --output are needed (or --check with --reference)")
    return collect(args)


if __name__ == "__main__":
    raise SystemExit(main())

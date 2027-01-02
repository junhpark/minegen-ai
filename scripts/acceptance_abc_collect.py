#!/usr/bin/env python
"""Acceptance A·B·C — collect what the application says for the four schedules
and the 24 days an independent reference is compared with.

Run from the repository root, with the pinned verification environment and the
frontend's dependencies installed (``npm ci`` in ``frontend/``):

    OUT=$(mktemp -d)
    python scripts/e2_compare_capacity.py --output-dir "$OUT/e2"
    python scripts/acceptance_abc_collect.py \\
        --store "$OUT/e2/store" --work "$OUT/work" --output "$OUT/collected.json"

WHAT IS COLLECTED. Four cases:

    C1      the reference Cut & Fill mine, fill per cut          (read in --store)
    C2      the same mine, fill per panel and lift (5 d, 60 m)   (read in --store)
    V1-42   BASELINE, seed 42, one fault, no shaft, Cut & Fill defaults,
            the layout-v2 winner activated — no ``fillCycle`` key
    V2-42   the same document + fillCycle PANEL_LIFT_V2, 5 days, 60 m

The two seed-42 mines are generated in ``--work`` through the application's
own routes (world → layout → levels → network → capability graph → production
→ schedule). ``--store`` is only read: every file's size, modification time
and SHA-256 is recorded before and after, and a difference fails the run.

WHERE EVERY NUMBER COMES FROM. Nothing is recomputed here.

* the schedule of a case — task counts, the milestones, the days of the chain
  that ends the schedule per task type — is ``GET …/analysis/schedule-facts``;
* the totals are ``GET …/analysis/playback`` (``totals``); the Planning NPV is
  ``GET …/analysis`` (``economics.summary.npv``);
* the twelve days of C1 and C2 are taken from the stored timeline
  (``GET …/design/timeline``): the first and the last day, 29.9 / 30 / 30.1,
  the first production day and 0.01 before it, the middle of the first
  STOPING, MUCKING and BACKFILL task, the last whole 30-day boundary and half
  a day before the end;
* the figures AT a day are read by the FRONTEND's own lookup —
  ``frontend/src/timeline/playbackSeries.ts::quantitiesAt``, the function the
  4D results card calls — bundled as it is and run with Node on the playback
  answer. This script contains no lookup, interpolation or sum of its own;
* at three representative days (the first day, the first production day, the
  last day) the 4D results card itself — ``FourDResultsBody``, the component
  the browser mounts — is rendered with Node, and the text it shows is held
  against the collected figures (``rendered`` in the output).

This script never reads a reference file and contains no expected value. The
output is compared OUTSIDE the repository.

OUTPUT. ``--output`` is UTF-8 JSON: ``format`` (``minegen-acceptance-abc-
actual-v1``), ``cases`` (the four keys above; each sample's ``expected`` is
the value observed here) and ``collector`` — the commit, the command, the
revisions and sources of every case and the unchanged-store evidence.

EXIT CODE (a run that collected nothing is never a success):

    0  every case collected, every rendering agrees, --store unchanged
    1  a case could not be read or generated, a rendering disagrees with the
       collected figures, or a file of --store changed
    2  usage — an input is not valid; nothing is read or generated
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
sys.path.insert(0, str(BACKEND / "src"))

FORMAT = "minegen-acceptance-abc-actual-v1"
#: the reference mines of ``e2_compare_capacity.py`` / ``e1_compare_cut_fill_cycles.py``
STORE_IDS = {"C1": "e1-c1-cut-fill", "C2": "e1-c2-cut-fill-panel-lift"}
WORK_IDS = {"V1-42": "abc-v1-42-cut-fill", "V2-42": "abc-v2-42-cut-fill-panel-lift"}
CASES = ("C1", "C2", "V1-42", "V2-42")
#: the fill cycle of V2-42 (the reference mine C2 carries the same one)
PANEL_LIFT_V2 = {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 5.0, "maxCycleStrikeM": 60.0}
V42_STAGES = ("WORLD", "LAYOUT", "LEVELS", "NETWORK", "CAPABILITY", "PRODUCTION", "SCHEDULE")
BUCKET_DAYS = 30.0
QUANTITIES = (
    "developmentLengthM",
    "developmentExcavationM3",
    "developmentTonnes",
    "productionTonnes",
    "backfillM3",
    "cementedBackfillM3",
    "cost",
    "revenue",
    "netCashflow",
)
RENDERED_KEYS = ("start", "first", "end")


class CollectError(Exception):
    """A case could not be collected; the message says which and why."""


# --------------------------------------------------------------------------- #
# the store is only read
# --------------------------------------------------------------------------- #
def tree_state(root: Path) -> dict[str, tuple[int, int, str]]:
    """Every file under ``root``: size, modification time (ns), SHA-256."""
    state: dict[str, tuple[int, int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            stat = path.stat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            state[path.relative_to(root).as_posix()] = (stat.st_size, stat.st_mtime_ns, digest)
    return state


def tree_digest(state: Mapping[str, tuple[int, int, str]]) -> str:
    return hashlib.sha256(json.dumps(sorted(state.items())).encode()).hexdigest()


# --------------------------------------------------------------------------- #
# the application's own answers
# --------------------------------------------------------------------------- #
def get(client: Any, scenario_id: str, tail: str) -> dict[str, Any]:
    url = f"/api/v1/scenarios/{scenario_id}{tail}"
    response = client.get(url)
    if response.status_code != 200:
        raise CollectError(f"GET {url} → {response.status_code}: {response.text[:300]}")
    document: dict[str, Any] = response.json()
    return document


def available(document: Mapping[str, Any], what: str, scenario_id: str) -> None:
    if document.get("availability") != "AVAILABLE":
        raise CollectError(
            f"{scenario_id}: {what} is {document.get('availability')}: {document.get('reason')}"
        )


def schedule_of(client: Any, scenario_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The schedule fields of one case and where they were read."""
    scenario = get(client, scenario_id, "")
    scene = get(client, scenario_id, "/scene")
    facts = get(client, scenario_id, "/analysis/schedule-facts")
    playback = get(client, scenario_id, "/analysis/playback")
    available(facts, "the schedule facts", scenario_id)
    available(playback, "the playback", scenario_id)
    f = facts["facts"]
    if f["fillCycles"] is None:
        raise CollectError(f"{scenario_id}: the schedule has no fill cycles (not Cut & Fill)")
    if not f["criticalPath"]["reconciles"]:
        raise CollectError(f"{scenario_id}: the chain that ends the schedule does not add up")
    milestones = f["milestones"]
    case: dict[str, Any] = {
        "scenarioId": scenario_id,
        "seed": scenario["seed"],
        "candidateId": scene["rampSource"]["candidateId"],
        "mode": f["fillCycles"]["mode"],
        "taskCounts": f["taskCounts"],
        "firstProductionDay": milestones["firstProductionDay"],
        "lastDevelopmentDay": milestones["lastDevelopmentDay"],
        "lastStopingDay": milestones["lastStopingDay"],
        "lastMuckingDay": milestones["lastMuckingDay"],
        "lastBackfillDay": milestones["lastBackfillDay"],
        "lastCureDay": milestones["lastCureDay"],
        "endDay": milestones["endDay"],
        "criticalPathDays": f["criticalPath"]["daysByTaskType"],
        "productionTonnes": playback["totals"]["productionTonnes"],
        "backfillM3": playback["totals"]["backfillM3"],
    }
    provenance = {
        "scenarioId": scenario_id,
        "sources": playback["sources"],
        "identity": playback["identity"],
        "timelineSourceRevision": playback["timelineSourceRevision"],
        "fillCycleStored": scenario["mining"]["methodParameters"].get("fillCycle"),
        "criticalPath": {
            key: f["criticalPath"][key]
            for key in ("targetTaskId", "taskCount", "taskDays", "gapDays", "tiedChoices")
        },
        "fillCycleCount": f["fillCycles"]["fillCycleCount"],
        "read": [
            f"GET /api/v1/scenarios/{scenario_id}",
            f"GET /api/v1/scenarios/{scenario_id}/scene",
            f"GET /api/v1/scenarios/{scenario_id}/analysis/schedule-facts",
            f"GET /api/v1/scenarios/{scenario_id}/analysis/playback",
        ],
    }
    return case, {"provenance": provenance, "playback": playback}


def sample_days(timeline: Mapping[str, Any], first_production: float) -> list[tuple[str, float]]:
    """The twelve days of a case, from the stored timeline alone."""
    start, end = float(timeline["startDay"]), float(timeline["endDay"])

    def middle_of_first(task_type: str) -> float:
        tasks = [t for t in timeline["tasks"] if t["taskType"] == task_type]
        if not tasks:
            raise CollectError(f"the timeline has no {task_type} task")
        first = min(tasks, key=lambda t: (t["startDay"], t["id"]))
        return 0.5 * (float(first["startDay"]) + float(first["endDay"]))

    return [
        ("start", start),
        ("before30", 29.9),
        ("day30", 30.0),
        ("after30", 30.1),
        ("beforeFirst", first_production - 0.01),
        ("first", first_production),
        ("midFirstSTOPING", middle_of_first("STOPING")),
        ("midFirstMUCKING", middle_of_first("MUCKING")),
        ("midFirstBACKFILL", middle_of_first("BACKFILL")),
        ("lastComplete", math.floor(end / BUCKET_DAYS) * BUCKET_DAYS),
        ("lastHalfDay", end - 0.5),
        ("end", end),
    ]


# --------------------------------------------------------------------------- #
# the frontend's own lookup and card, run with Node
# --------------------------------------------------------------------------- #
RUNNER = """\
const { readFileSync } = require('node:fs')
const { quantitiesAt } = require('./playbackSeries.cjs')
const { renderFigures } = require('./card.cjs')

const input = JSON.parse(readFileSync(process.argv[2], 'utf8'))
const out = {}
for (const [name, one] of Object.entries(input)) {
  out[name] = {
    // the lookup the 4D results card calls, on the playback answer as it is
    samples: one.days.map((day) => quantitiesAt(one.playback.series, day)),
    // the card itself at the representative days
    rendered: one.render.map((day) => renderFigures(one.playback, day)),
  }
}
process.stdout.write(JSON.stringify(out))
"""

CARD_ENTRY = """\
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { FourDResultsBody } from '@/components/timeline/FourDResults'
import { useLocaleStore } from '@/i18n/locale'

/** the label → text rows the card shows for `day` (charts left out), in the
 * English source wording: the figures are the same in every language */
export function renderFigures(playback, day) {
  useLocaleStore.getState().setLocale('en')
  const html = renderToStaticMarkup(
    createElement(FourDResultsBody, {
      playback,
      series: null,
      timelineRevision: playback.timelineSourceRevision,
      economicsRevision: playback.sources.economicsRevision,
      currentDay: day,
      loading: false,
      error: null,
    }),
  )
  const start = html.indexOf('data-testid="fourd-as-of"')
  const end = html.indexOf('data-testid="fourd-whole-schedule"')
  if (start < 0 || end < 0) return { error: 'the card shows no figures', html: html.slice(0, 300) }
  const rows = {}
  const row = /<span class="text-mute">([^<]*)<\\/span><span[^>]*>(.*?)<\\/span><\\/div>/g
  for (const match of html.slice(start, end).matchAll(row)) {
    rows[match[1]] = match[2].replace(/<[^>]+>/g, '').replace(/&amp;/g, '&')
  }
  return { rows }
}
"""


def build_frontend_lookup(work: Path) -> Path:
    """Bundle the frontend's lookup and its 4D card, unchanged, for Node."""
    esbuild = FRONTEND / "node_modules" / ".bin" / "esbuild"
    if shutil.which("node") is None:
        raise CollectError("node is not on the PATH: the frontend's lookup cannot be run")
    if not esbuild.is_file():
        raise CollectError(f"{esbuild} is missing: run `npm ci` in {FRONTEND}")
    out = work / "node"
    out.mkdir(parents=True)
    (out / "run.cjs").write_text(RUNNER, encoding="utf-8")
    # CommonJS: the server renderer of React requires Node's own modules
    common = ["--bundle", "--format=cjs", "--platform=node", "--log-level=warning"]
    # the card's entry is handed over on stdin: its imports are then resolved
    # from the frontend directory (its node_modules), not from --work
    commands: list[tuple[list[str], str | None]] = [
        (
            [
                str(esbuild),
                str(FRONTEND / "src" / "timeline" / "playbackSeries.ts"),
                *common,
                f"--outfile={out / 'playbackSeries.cjs'}",
            ],
            None,
        ),
        (
            [
                str(esbuild),
                *common,
                f"--alias:@={FRONTEND / 'src'}",
                f"--tsconfig={FRONTEND / 'tsconfig.app.json'}",
                "--jsx=automatic",
                "--define:import.meta.env={}",
                f"--outfile={out / 'card.cjs'}",
            ],
            CARD_ENTRY,
        ),
    ]
    for command, entry in commands:
        done = subprocess.run(
            command, cwd=FRONTEND, input=entry, capture_output=True, text=True, check=False
        )
        if done.returncode != 0:
            raise CollectError(f"esbuild failed: {done.stderr.strip()[:600]}")
    return out


def run_frontend(node_dir: Path, request: Mapping[str, Any]) -> dict[str, Any]:
    (node_dir / "request.json").write_text(json.dumps(request), encoding="utf-8")
    done = subprocess.run(
        ["node", str(node_dir / "run.cjs"), str(node_dir / "request.json")],
        cwd=FRONTEND,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise CollectError(f"the frontend lookup failed under node: {done.stderr.strip()[:800]}")
    answer: dict[str, Any] = json.loads(done.stdout)
    return answer


# --------------------------------------------------------------------------- #
# the card's text against the collected figures
# --------------------------------------------------------------------------- #
def whole(value: float) -> str:
    """A number as the card writes it: no decimals, thousands separated, half
    away from zero, the sign of a negative kept even when it rounds to zero
    (``Intl.NumberFormat('en-US', {maximumFractionDigits: 0})``)."""
    rounded = int(Decimal(repr(abs(value))).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return f"{'-' if math.copysign(1.0, value) < 0 else ''}{rounded:,}"


def rendering_problems(
    rows: Mapping[str, str], figures: Mapping[str, Any], currency: str | None
) -> list[str]:
    """What the card shows that is not the collected figure (empty: it agrees)."""
    expected = {
        "Production": f"{whole(figures['productionTonnes'])} t",
        "Cost": None if figures["cost"] is None else f"{currency} {whole(figures['cost'])}",
        "Revenue": (
            None if figures["revenue"] is None else f"{currency} {whole(figures['revenue'])}"
        ),
        "Net cashflow (undiscounted)": (
            None
            if figures["netCashflow"] is None
            else f"{currency} {whole(figures['netCashflow'])}"
        ),
    }
    problems = []
    for label, text in expected.items():
        shown = rows.get(label)
        if shown != text:
            problems.append(f"{label}: the card shows {shown!r}, the lookup gives {text!r}")
    development = (
        f"{whole(figures['developmentLengthM'])} m · "
        f"{whole(figures['developmentExcavationM3'])} m³ excavated development rock"
    )
    if rows.get("Development") != development:
        problems.append(
            f"Development: the card shows {rows.get('Development')!r}, "
            f"the lookup gives {development!r}"
        )
    return problems


# --------------------------------------------------------------------------- #
# the two seed-42 mines
# --------------------------------------------------------------------------- #
def generate_v42(work: Path, log: Callable[[str], None]) -> tuple[Any, dict[str, Any]]:
    from minegen.core.enums import MiningMethodType, ScenarioPreset
    from minegen.core.models import ScenarioCreate
    from minegen.demos.bake import DemoBaker, DemoRecipe, realize_recipe

    def recipe_of(label: str) -> Any:
        return DemoRecipe(
            id=WORK_IDS[label],
            title=f"ABC {label}",
            description=f"Acceptance ABC schedule row {label}",
            preset=ScenarioPreset.BASELINE,
            seed=42,
            fault_count=1,
            method=MiningMethodType.CUT_AND_FILL,
            stages=V42_STAGES,
            name=f"ABC {label}",
        )

    def document_of(label: str) -> Callable[[Any], Any]:
        def build(recipe: Any) -> Any:
            document = realize_recipe(recipe)
            dumped = document.model_dump(mode="json", by_alias=True)
            parameters = dict(dumped["mining"]["methodParameters"])
            # V1 has NO fillCycle key; V2 states PANEL_LIFT_V2 with both numbers
            parameters.pop("fillCycle", None)
            if label == "V2-42":
                parameters["fillCycle"] = dict(PANEL_LIFT_V2)
            dumped["mining"]["methodParameters"] = parameters
            return ScenarioCreate.model_validate(dumped)

        return build

    baker = DemoBaker(work / "store")
    record: dict[str, Any] = {}
    for label in ("V1-42", "V2-42"):
        started = time.monotonic()
        baker.bake(recipe_of(label), document=document_of(label), log=log)
        record[label] = {
            "scenarioId": WORK_IDS[label],
            "stages": list(V42_STAGES),
            "seconds": round(time.monotonic() - started, 1),
        }
        log(f"{label}: generated in {record[label]['seconds']} s")
    return baker, record


# --------------------------------------------------------------------------- #
# the run
# --------------------------------------------------------------------------- #
def git_head() -> str | None:
    done = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or None if done.returncode == 0 else None


def collect(store: Path, work: Path, log: Callable[[str], None]) -> dict[str, Any]:
    from minegen.demos.bake import DemoBaker

    before = tree_state(store)
    cases: dict[str, Any] = {}
    provenance: dict[str, Any] = {}
    request: dict[str, Any] = {}
    days: dict[str, list[tuple[str, float]]] = {}
    currency: dict[str, str | None] = {}
    reader = DemoBaker(store)
    try:
        for label in ("C1", "C2"):
            sid = STORE_IDS[label]
            case, read = schedule_of(reader.client, sid)
            analysis = get(reader.client, sid, "/analysis")
            summary = analysis["economics"]["summary"]
            if summary is None:
                raise CollectError(
                    f"{sid}: planning economics is {analysis['economics']['availability']}"
                )
            case["planningNpv"] = summary["npv"]
            timeline = get(reader.client, sid, "/design/timeline")
            days[label] = sample_days(timeline, case["firstProductionDay"])
            playback = read["playback"]
            currency[label] = playback["economics"]["currencyCode"]
            request[label] = {
                "playback": playback,
                "days": [day for _, day in days[label]],
                "render": [day for key, day in days[label] if key in RENDERED_KEYS],
            }
            read["provenance"]["read"] += [
                f"GET /api/v1/scenarios/{sid}/analysis",
                f"GET /api/v1/scenarios/{sid}/design/timeline",
            ]
            cases[label], provenance[label] = case, read["provenance"]
            log(f"{label}: read {sid} (ends day {case['endDay']:.3f})")
    finally:
        reader.close()

    node_dir = build_frontend_lookup(work)
    answer = run_frontend(node_dir, request)
    rendering: dict[str, Any] = {}
    problems: list[str] = []
    for label in ("C1", "C2"):
        figures = answer[label]["samples"]
        cases[label]["samples"] = [
            {"key": key, "day": day, "expected": {name: row[name] for name in QUANTITIES}}
            for (key, day), row in zip(days[label], figures, strict=True)
        ]
        shown = dict(zip(RENDERED_KEYS, answer[label]["rendered"], strict=True))
        by_key = {sample["key"]: sample["expected"] for sample in cases[label]["samples"]}
        rendering[label] = {}
        for key in RENDERED_KEYS:
            if "rows" not in shown[key]:
                problems.append(f"{label} {key}: {shown[key].get('error')}")
                continue
            found = rendering_problems(shown[key]["rows"], by_key[key], currency[label])
            rendering[label][key] = {"rows": shown[key]["rows"], "agrees": not found}
            problems += [f"{label} {key}: {p}" for p in found]
    log(f"figures at {sum(len(v) for v in days.values())} days read by the frontend lookup")

    baker, generated = generate_v42(work, log)
    try:
        for label in ("V1-42", "V2-42"):
            cases[label], read = schedule_of(baker.client, WORK_IDS[label])
            provenance[label] = {**read["provenance"], "generated": generated[label]}
    finally:
        baker.close()

    after = tree_state(store)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if changed:
        problems.append(f"--store changed: {changed[:8]}")
    return {
        "format": FORMAT,
        "cases": {label: cases[label] for label in CASES},
        "collector": {
            "commit": git_head(),
            "command": " ".join(sys.argv),
            "python": sys.version.split()[0],
            "lookup": "frontend/src/timeline/playbackSeries.ts::quantitiesAt",
            "lookupRunWith": "node, an esbuild bundle of the file as it is",
            "card": "frontend/src/components/timeline/FourDResults.tsx::FourDResultsBody",
            "store": {
                "files": len(before),
                "digestBefore": tree_digest(before),
                "digestAfter": tree_digest(after),
                "unchanged": not changed,
            },
            "cases": provenance,
            "rendered": rendering,
            "problems": problems,
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument(
        "--store",
        type=Path,
        required=True,
        help="the reference mines of e2_compare_capacity.py (only read)",
    )
    parser.add_argument(
        "--work",
        type=Path,
        required=True,
        help="a new or empty directory for the seed-42 mines and the Node bundle",
    )
    parser.add_argument("--output", type=Path, required=True, help="the collected JSON")
    args = parser.parse_args(argv)
    store, work, output = args.store.resolve(), args.work.resolve(), args.output.resolve()
    missing = [
        sid
        for sid in STORE_IDS.values()
        if not (store / sid / "derived" / "timeline.json").is_file()
    ]
    if missing:
        print(f"usage: --store {store} has no timeline.json for {missing}", file=sys.stderr)
        return 2
    if work.exists() and (not work.is_dir() or any(work.iterdir())):
        print(f"usage: --work {work} must be new or empty", file=sys.stderr)
        return 2
    if work == store or store in work.parents or work in store.parents:
        print("usage: --work must be outside --store", file=sys.stderr)
        return 2
    if not output.parent.is_dir():
        print(f"usage: the directory of --output {output} does not exist", file=sys.stderr)
        return 2
    work.mkdir(parents=True, exist_ok=True)

    def log(message: str) -> None:
        print(message, flush=True)

    try:
        document = collect(store, work, log)
    except CollectError as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    output.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    problems = document["collector"]["problems"]
    for problem in problems:
        print(f"FAILED: {problem}", file=sys.stderr)
    print(
        f"{'FAILED' if problems else 'collected'}: {len(document['cases'])} cases, "
        f"{sum(len(c.get('samples', [])) for c in document['cases'].values())} day samples "
        f"→ {output}"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

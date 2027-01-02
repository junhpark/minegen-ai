"""Acceptance B1 + C1 over the API, on mines built through it:

    GET …/analysis/schedule-facts
    GET …/analysis/playback

Every number is held against something the projection did not compute it
from: the milestones and the counts against the stored timeline document read
task by task; the chain that ends the schedule against the longest chain of
the dependency graph found by a different method (a forward pass over ALL
tasks, not a walk back from the end); panel concurrency against a count at
every task start; the playback against the bucketed time series and the
analysis summary.

Mines: the session's ``evaluation_mines`` (never changed); a test that changes
a file works on ``copy_of``. Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from minegen.analysis.playback import PlaybackSeries, value_at
from tests.evaluation_support import Mine, Mines, copy_of, state, unchanged

FACTS = "/analysis/schedule-facts"
PLAYBACK = "/analysis/playback"
METHODS = ("longhole", "cut_fill_v1", "cut_fill_v2", "room_pillar")
OCCUPYING = ("STOPE_PREPARATION", "STOPING", "MUCKING", "BACKFILL", "CURE_BACKFILL")


def _get(mine: Mine, tail: str) -> dict[str, Any]:
    r = mine.client.get(mine.url(tail))
    assert r.status_code == 200, (tail, r.text[:300])
    out: dict[str, Any] = r.json()
    return out


def _code(response: Any) -> Any:
    return response.json()["detail"]["code"]


def _last(tasks: list[dict[str, Any]]) -> float | None:
    return max((t["endDay"] for t in tasks), default=None)


@pytest.mark.parametrize("name", METHODS)
def test_b1_milestones_and_counts_are_the_stored_tasks_read_one_by_one(
    evaluation_mines: Mines, name: str
) -> None:
    mine = evaluation_mines[name]
    with unchanged(mine):
        got = _get(mine, FACTS)
    assert (got["status"], got["availability"], got["reason"]) == ("SUCCESS", "AVAILABLE", None)
    assert got["schedule"] == "STORED_BASELINE"
    timeline = _get(mine, "/design/timeline")
    tasks = timeline["tasks"]
    of = {
        kind: [t for t in tasks if t["taskType"] == kind] for kind in {t["taskType"] for t in tasks}
    }
    facts = got["facts"]
    assert facts["taskCounts"] == {kind: len(of[kind]) for kind in sorted(of)}
    stoping = of.get("STOPING", [])
    assert stoping, "every production method of these mines stopes"
    assert facts["milestones"] == {
        "startDay": timeline["startDay"],
        "firstProductionDay": min(t["startDay"] for t in stoping),
        "lastDevelopmentDay": _last([t for t in tasks if t["targetKind"] == "DEVELOPMENT"]),
        "lastStopingDay": _last(stoping),
        "lastMuckingDay": _last(of.get("MUCKING", [])),
        "lastBackfillDay": _last(of.get("BACKFILL", [])),
        "lastCureDay": _last(of.get("CURE_BACKFILL", [])),
        "endDay": timeline["endDay"],
        "durationDays": timeline["endDay"] - timeline["startDay"],
    }
    milestones = facts["milestones"]
    # development and production overlap: production starts before development ends
    assert milestones["firstProductionDay"] < milestones["lastDevelopmentDay"]
    # a task type the schedule does not have is not applicable — null, never 0
    for key, kind in (("lastBackfillDay", "BACKFILL"), ("lastCureDay", "CURE_BACKFILL")):
        assert (milestones[key] is None) is (kind not in of), (name, key)
    assert state(mine) == evaluation_mines.built_state(name)


@pytest.mark.parametrize("name", METHODS)
def test_b1_the_chain_that_ends_the_schedule_is_the_longest_chain_of_the_graph(
    evaluation_mines: Mines, name: str
) -> None:
    mine = evaluation_mines[name]
    path = _get(mine, FACTS)["facts"]["criticalPath"]
    timeline = _get(mine, "/design/timeline")
    tasks = {t["id"]: t for t in timeline["tasks"]}
    # a forward pass: the longest chain of durations ending at each task, and
    # the days of each task type along it
    longest: dict[str, float] = {}
    by_type: dict[str, dict[str, float]] = {}
    for task in sorted(tasks.values(), key=lambda t: (t["startDay"], t["endDay"], t["id"])):
        best = max(task["dependencies"], key=lambda d: (longest[d], d), default=None)
        duration = task["endDay"] - task["startDay"]
        longest[task["id"]] = duration + (longest[best] if best is not None else 0.0)
        days = dict(by_type[best]) if best is not None else {}
        days[task["taskType"]] = days.get(task["taskType"], 0.0) + duration
        by_type[task["id"]] = days
    whole = timeline["endDay"] - timeline["startDay"]
    assert max(longest.values()) == pytest.approx(whole, rel=1e-12)
    assert path["reconciles"] is True
    assert path["taskDays"] + path["gapDays"] == pytest.approx(whole, rel=1e-12)
    # an earliest-start schedule has no slack on the chain that ends it
    assert path["gapDays"] == pytest.approx(0.0, abs=1e-6)
    assert path["taskDays"] == pytest.approx(longest[path["targetTaskId"]], rel=1e-12)
    assert tasks[path["targetTaskId"]]["endDay"] == timeline["endDay"]
    # every task type of the schedule is named, and the parts are the whole
    assert set(path["daysByTaskType"]) == {t["taskType"] for t in tasks.values()}
    assert math.fsum(path["daysByTaskType"].values()) == pytest.approx(path["taskDays"], rel=1e-12)
    if path["tiedChoices"] == 0:
        # one longest chain: the forward pass found the same days per task type
        expected = by_type[path["targetTaskId"]]
        for kind, days in path["daysByTaskType"].items():
            assert days == pytest.approx(expected.get(kind, 0.0), rel=1e-9, abs=1e-6), kind
    assert 0 < path["taskCount"] <= len(tasks)


@pytest.mark.parametrize("name", ["cut_fill_v1", "cut_fill_v2"])
def test_b1_fill_cycles_are_counted_from_the_tasks_and_the_plan(
    evaluation_mines: Mines, name: str
) -> None:
    mine = evaluation_mines[name]
    cycles = _get(mine, FACTS)["facts"]["fillCycles"]
    production = _get(mine, "/design/production")
    tasks = _get(mine, "/design/timeline")["tasks"]
    cures = [t for t in tasks if t["taskType"] == "CURE_BACKFILL"]
    preparations = [t for t in tasks if t["taskType"] == "STOPE_PREPARATION"]
    per_cut = name == "cut_fill_v1"
    assert cycles["mode"] == ("PER_CUT_V1" if per_cut else "PANEL_LIFT_V2")
    assert (cycles["blockCount"], cycles["panelCount"], cycles["liftCount"]) == (
        len(production["blocks"]),
        len(production["panels"]),
        len(production["lifts"]),
    )
    assert cycles["cutCount"] == len(production["cuts"])
    assert cycles["fillCycleCount"] == len(cures)
    if per_cut:
        # every cut is prepared, filled and cured on its own
        assert len(cures) == len(preparations) == len(production["cuts"])
        assert (cycles["preparationDaysPerCycle"], cycles["maxCycleStrikeM"]) == (None, None)
        cemented = sum(1 for b in production["backfills"] if b["cemented"])
    else:
        # the cuts of a panel lift share one preparation and one cure
        assert len(cures) == len(preparations) < len(production["cuts"])
        plan = production["fillCyclePlan"]
        assert cycles["preparationDaysPerCycle"] == plan["preparationDaysPerCycle"] == 12.0
        assert cycles["maxCycleStrikeM"] == plan["maxCycleStrikeM"] == 50.0
        cemented_cuts = {b["sourceCutId"] for b in production["backfills"] if b["cemented"]}
        panel_lift = {(c["panelId"], c["liftIndexInBlock"]) for c in production["cuts"]}
        assert len(cures) == len(panel_lift)
        cemented = len(
            {
                (c["panelId"], c["liftIndexInBlock"])
                for c in production["cuts"]
                if c["id"] in cemented_cuts
            }
        )
    assert cycles["cementedFillCycleCount"] == cemented
    # every task is in exactly one duration group, with the days it carries
    for groups, group_tasks in ((cycles["preparation"], preparations), (cycles["cure"], cures)):
        assert sum(g["count"] for g in groups) == len(group_tasks)
        assert {g["days"] for g in groups} == {
            round(t["endDay"] - t["startDay"], 9) for t in group_tasks
        }
    assert sum(g["count"] for g in cycles["cure"] if g["cemented"]) == cemented
    assert all(g["cemented"] is None for g in cycles["preparation"])

    # panel concurrency, counted at every task start (a peak starts at one)
    panel_of = {c["id"]: c["panelId"] for c in production["cuts"]}
    production_tasks = [t for t in tasks if t["taskType"] in OCCUPYING]

    def peak(kinds: tuple[str, ...]) -> int:
        spans = [
            (t["startDay"], t["endDay"], panel_of[t["targetId"]])
            for t in production_tasks
            if t["taskType"] in kinds and t["endDay"] > t["startDay"]
        ]
        return max(
            len({p for a, b, p in spans if a <= day < b}) for day in {a for a, _, _ in spans}
        )

    concurrency = cycles["concurrency"]
    assert concurrency["declaredLimit"] == production["sequencing"]["maxConcurrentPanels"]
    assert concurrency["peakOccupiedPanels"] == peak(OCCUPYING)
    assert concurrency["peakStopingPanels"] == peak(("STOPING",))
    assert concurrency["peakStopingPanels"] <= concurrency["peakOccupiedPanels"]
    assert concurrency["peakOccupiedPanels"] <= concurrency["declaredLimit"]
    assert concurrency["stopingPanelDays"] <= concurrency["occupiedPanelDays"]
    assert concurrency["occupiedCounts"] == list(OCCUPYING)
    assert concurrency["intervalRule"] == "HALF_OPEN_START_INCLUSIVE"


@pytest.mark.parametrize("name", ["longhole", "room_pillar"])
def test_b1_a_method_without_fill_cycles_has_no_fill_cycle_block(
    evaluation_mines: Mines, name: str
) -> None:
    assert _get(evaluation_mines[name], FACTS)["facts"]["fillCycles"] is None


# --------------------------------------------------------------------------- #
# C1 — the playback
# --------------------------------------------------------------------------- #
QUANTITIES = (
    "developmentLengthM",
    "developmentExcavationM3",
    "productionTonnes",
    "backfillM3",
    "cementedBackfillM3",
)
MONEY = ("cost", "revenue", "netCashflow")


def _series(document: dict[str, Any]) -> PlaybackSeries:
    return PlaybackSeries.model_validate(document)


@pytest.mark.parametrize("name", METHODS)
def test_c1_the_playback_is_the_ledger_of_the_time_series_read_at_a_day(
    evaluation_mines: Mines, name: str
) -> None:
    mine = evaluation_mines[name]
    with unchanged(mine):
        playback = _get(mine, PLAYBACK)
    assert (playback["status"], playback["availability"]) == ("SUCCESS", "AVAILABLE")
    assert playback["semantics"] == "CUMULATIVE_AT_DAY_EVENTS_OF_THE_DAY_INCLUDED"
    assert playback["schedule"] == "STORED_BASELINE"
    assert playback["economics"]["availability"] == "AVAILABLE"
    buckets = _get(mine, "/analysis/timeseries?bucketDays=30")
    summary = _get(mine, "/analysis")["economics"]["summary"]
    facts = _get(mine, FACTS)
    # one identity over the same sources as the schedule facts
    assert playback["identity"] == facts["identity"]
    assert playback["sources"] == facts["sources"] == buckets["sources"]
    assert (playback["startDay"], playback["endDay"]) == (buckets["startDay"], buckets["endDay"])
    assert playback["endDay"] == facts["facts"]["milestones"]["endDay"]
    # the timeline the figures belong to is the one the scene draws
    scene_timeline = _get(mine, "/scene")["timeline"]
    assert playback["timelineSourceRevision"] == scene_timeline["sourceRevision"]
    assert playback["timelineSourceRevision"] == _get(mine, "/design/timeline")["sourceRevision"]
    for key in (*QUANTITIES, *MONEY):
        series = _series(playback["series"][key])
        assert series.days[0] == playback["startDay"] and series.days[-1] == playback["endDay"]
        assert playback["totals"][key] == series.cumulative[-1]
        for bucket in buckets["buckets"]:
            assert value_at(series, bucket["endDay"]) == pytest.approx(
                bucket["cumulative"][key], rel=1e-9, abs=1e-6
            ), (key, bucket["index"])
    totals = playback["totals"]
    assert totals["cost"] == pytest.approx(summary["totalCost"], rel=1e-12)
    assert totals["revenue"] == pytest.approx(summary["totalRevenue"], rel=1e-12)
    assert totals["netCashflow"] == pytest.approx(summary["undiscountedNetCashflow"], rel=1e-12)
    # the initial capital is spent ON day 0, not at the end of the first bucket
    assert playback["series"]["cost"]["cumulative"][0] == summary["initialCapitalCost"] > 0.0
    assert playback["series"]["netCashflow"]["cumulative"][0] == -summary["initialCapitalCost"]
    # production has not started before the first production day and is under
    # way right after it
    first = facts["facts"]["milestones"]["firstProductionDay"]
    tonnes = _series(playback["series"]["productionTonnes"])
    assert value_at(tonnes, first) == 0.0
    assert value_at(tonnes, first + 0.5) > 0.0
    # no backfill on a mine that has none: zero is the answer, not null
    if facts["facts"]["milestones"]["lastBackfillDay"] is None:
        assert totals["backfillM3"] == 0.0
    assert state(mine) == evaluation_mines.built_state(name)


def test_c1_b1_a_mine_without_economics_or_without_a_schedule_answers_what_it_has(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    source = evaluation_mines["cut_fill_v2"]
    bare = copy_of(source, tmp_path / "no-economics")
    try:
        (bare.root / "economics.json").unlink()
        with unchanged(bare):
            playback, facts = _get(bare, PLAYBACK), _get(bare, FACTS)
        assert playback["availability"] == "AVAILABLE"
        assert playback["economics"]["availability"] == "NOT_CONFIGURED"
        assert [playback["series"][key] for key in MONEY] == [None, None, None]
        assert [playback["totals"][key] for key in MONEY] == [None, None, None]
        assert playback["totals"]["productionTonnes"] > 0.0
        # the schedule facts do not depend on the economics; the identity does
        assert facts["facts"] == _get(source, FACTS)["facts"]
        assert facts["identity"] == playback["identity"] != _get(source, PLAYBACK)["identity"]
    finally:
        bare.close()

    unscheduled = copy_of(source, tmp_path / "no-timeline")
    try:
        (unscheduled.derived / "timeline.json").unlink()
        with unchanged(unscheduled):
            playback, facts = _get(unscheduled, PLAYBACK), _get(unscheduled, FACTS)
        for answer in (playback, facts):
            assert answer["availability"] == "NOT_AVAILABLE"
            assert "schedule" in answer["reason"]
        assert playback["series"] is None and playback["totals"] is None
        assert facts["facts"] is None
    finally:
        unscheduled.close()

    broken = copy_of(source, tmp_path / "inconsistent-end-day")
    try:
        path = broken.derived / "timeline.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["endDay"] = float(document["endDay"]) + 10.0
        path.write_text(json.dumps(document), encoding="utf-8")
        with unchanged(broken):
            for tail in (PLAYBACK, FACTS):
                r = broken.client.get(broken.url(tail))
                assert (r.status_code, _code(r)) == (409, "ARTIFACT_MALFORMED"), (
                    tail,
                    r.text[:200],
                )
    finally:
        broken.close()
    for tail in (PLAYBACK, FACTS):
        r = source.client.get(f"/api/v1/scenarios/no-such-mine{tail}")
        assert (r.status_code, _code(r)) == (404, "SCENARIO_NOT_FOUND"), (tail, r.text[:200])
    assert state(source) == evaluation_mines.built_state("cut_fill_v2")

"""A1-09 — what the static scan cannot follow, held on the files themselves.

``module_boundary_support`` pins who can REACH a write through calls it can
resolve. A call through an object whose class is not declared is not followed,
so the read-only analysis requests are driven here for real — accepted and
refused — against mines built through the API, and after every group of
requests the mine must be exactly what it was: the same list of files, each
with the same size, SHA-256, modification time and store revision, and not
one publication, deletion or rename in between (a file written and removed
again would leave the state unchanged, but not the count).

The one read that DOES write is the documented one: ``ScenarioStore.get``
migrates a scenario document of an earlier schema version on read (rules
40/46, Phase 18). It is driven on a copy and recorded as it is today.

Mines: the session's ``evaluation_mines`` (never changed); every test that
changes a file works on ``copy_of``. Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from minegen.core.models import SCENARIO_SCHEMA_VERSION
from tests.evaluation_support import (
    Mine,
    Mines,
    Watch,
    as_version_1,
    copy_of,
    state,
    unchanged,
)

WHAT_IF = "/analysis/what-if"
SENSITIVITY = "/analysis/sensitivity"
CAPACITY = "/analysis/capacity"
FILL_CYCLES = "/analysis/fill-cycle-comparison"

#: the five requests of the directive's reference (§7.1)
WHAT_IFS: dict[str, dict[str, float]] = {
    "BASE": {},
    "D120": {"developmentRate": 1.2},
    "M120": {"miningRate": 1.2},
    "MIX": {"developmentRate": 1.2, "miningRate": 0.8, "discountRate": 1.2},
    "DR120": {"discountRate": 1.2},
}
LIMITS = {
    "policy": "FIFO_NONPREEMPTIVE_V1",
    "limits": {"preparation": 2, "stoping": 2, "mucking": 2, "backfill": 1},
}
READS = (
    "",
    "/analysis",
    "/analysis/timeseries",
    "/analysis/playback",
    "/analysis/schedule-facts",
    "/analysis/economics-config",
    "/analysis/layout-comparison",
    SENSITIVITY,
    f"{SENSITIVITY}?perturbationPct=5&perturbationPct=-5&perturbationPct=5",
    CAPACITY,
    "/design/timeline",
    "/scene",
)


def _code(response: Any) -> Any:
    return response.json()["detail"]["code"]


@pytest.mark.parametrize("name", ["longhole", "cut_fill_v2", "legacy_shaft"])
def test_a1_09_accepted_requests_leave_every_file_as_it_was(
    evaluation_mines: Mines, name: str
) -> None:
    mine = evaluation_mines[name]
    with unchanged(mine):
        for url in READS:
            r = mine.client.get(mine.url(url))
            assert r.status_code == 200, (url, r.text[:300])
        for label, body in WHAT_IFS.items():
            r = mine.client.post(mine.url(WHAT_IF), json=body)
            assert r.status_code == 200, (label, r.text[:300])
            assert r.json()["status"] == "AVAILABLE", (label, r.json()["reason"])
            assert r.json()["scheduleRebuilt"] is (label in ("D120", "M120", "MIX"))
        r = mine.client.post(mine.url(CAPACITY), json=LIMITS)
        assert r.status_code == 200 and r.json()["status"] == "AVAILABLE", r.text[:300]
        # acceptance B2: the other fill cycle is generated in memory and dropped
        r = mine.client.post(mine.url(FILL_CYCLES), json={"mode": "PER_CUT_V1"})
        if name == "cut_fill_v2":
            assert r.status_code == 200 and r.json()["persisted"] is False, r.text[:300]
            assert r.json()["alternative"]["status"] == "SUCCESS"
        else:
            assert (r.status_code, _code(r)) == (422, "FILL_CYCLE_COMPARISON_INVALID")
    assert state(mine) == evaluation_mines.built_state(name)


def test_a1_09_refused_requests_leave_every_file_as_it_was(evaluation_mines: Mines) -> None:
    mine = evaluation_mines["longhole"]
    scenarios = sorted(p.name for p in mine.store.root.iterdir())
    with unchanged(mine):
        for body in (
            {"developmentRate": 0},
            {"developmentRate": 10.5},
            {"miningRate": -1},
            {"discountRate": "fast"},
            {"concurrency": 2},
        ):
            r = mine.client.post(mine.url(WHAT_IF), json=body)
            assert (r.status_code, _code(r)) == (422, "VALIDATION_ERROR"), (body, r.text[:200])
        r = mine.client.post(
            mine.url(WHAT_IF),
            content=b'{"developmentRate": NaN}',
            headers={"content-type": "application/json"},
        )
        assert r.status_code == 422, r.text[:200]
        for query in ("perturbationPct=0", "perturbationPct=901", "perturbationPct=-99.5"):
            r = mine.client.get(mine.url(f"{SENSITIVITY}?{query}"))
            assert (r.status_code, _code(r)) == (422, "VALIDATION_ERROR"), (query, r.text[:200])
        for body in ({}, {"policy": "FIFO_NONPREEMPTIVE_V1"}, {**LIMITS, "limits": {"stoping": 0}}):
            r = mine.client.post(mine.url(CAPACITY), json=body)
            assert r.status_code == 422, (body, r.text[:200])
        # a mine that does not exist is 404 and creates nothing
        for url, send in (
            ("/analysis", None),
            (SENSITIVITY, None),
            (CAPACITY, None),
            (WHAT_IF, {}),
            (CAPACITY, LIMITS),
        ):
            path = f"/api/v1/scenarios/no-such-mine{url}"
            r = mine.client.get(path) if send is None else mine.client.post(path, json=send)
            assert (r.status_code, _code(r)) == (404, "SCENARIO_NOT_FOUND"), (url, r.text[:200])
    assert sorted(p.name for p in mine.store.root.iterdir()) == scenarios


def _each_request(mine: Mine) -> dict[str, Any]:
    out: dict[str, Any] = {}
    out["analysis"] = mine.client.get(mine.url("/analysis"))
    out["what-if BASE"] = mine.client.post(mine.url(WHAT_IF), json={})
    out["what-if D120"] = mine.client.post(mine.url(WHAT_IF), json=WHAT_IFS["D120"])
    out["sensitivity"] = mine.client.get(mine.url(SENSITIVITY))
    out["capacity baseline"] = mine.client.get(mine.url(CAPACITY))
    out["capacity"] = mine.client.post(mine.url(CAPACITY), json=LIMITS)
    return out


def test_a1_09_answers_that_depend_on_a_missing_or_unusable_file_write_nothing(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    source = evaluation_mines["longhole"]

    # 1. the assumptions are not there: a schedule answer, no economics
    bare = copy_of(source, tmp_path / "no-economics")
    try:
        (bare.root / "economics.json").unlink()
        with unchanged(bare):
            got = _each_request(bare)
            assert {k: r.status_code for k, r in got.items()} == dict.fromkeys(got, 200)
            assert got["what-if BASE"].json()["status"] == "AVAILABLE"
            assert got["what-if BASE"].json()["planningNpv"] is None
            assert got["what-if BASE"].json()["reason"] == "Planning economics is not configured."
            assert got["sensitivity"].json()["availability"] == "NOT_CONFIGURED"
            assert len(got["sensitivity"].json()["cases"]) == 54
            assert got["analysis"].json()["economics"]["availability"] == "NOT_CONFIGURED"
    finally:
        bare.close()

    # 2. the assumptions are there and not usable: the typed 409, every time
    broken = copy_of(source, tmp_path / "broken-economics")
    try:
        (broken.root / "economics.json").write_text('{"version": 1', encoding="utf-8")
        with unchanged(broken):
            got = _each_request(broken)
            assert {k: (r.status_code, _code(r)) for k, r in got.items()} == dict.fromkeys(
                got, (409, "ARTIFACT_MALFORMED")
            )
    finally:
        broken.close()

    # 3. the schedule is not there: NOT_AVAILABLE answers, never a refusal
    unscheduled = copy_of(source, tmp_path / "no-timeline")
    try:
        (unscheduled.derived / "timeline.json").unlink()
        with unchanged(unscheduled):
            got = _each_request(unscheduled)
            assert {k: r.status_code for k, r in got.items()} == dict.fromkeys(got, 200)
            for key in ("what-if BASE", "what-if D120"):
                assert got[key].json()["status"] == "NOT_AVAILABLE"
                assert got[key].json()["reason"] == "SOURCE_NOT_AVAILABLE: requires schedule"
            assert got["sensitivity"].json()["availability"] == "NOT_AVAILABLE"
            assert got["sensitivity"].json()["cases"] == []
            assert got["capacity"].json()["status"] == "NOT_AVAILABLE"
            assert got["analysis"].json()["schedule"]["availability"] == "NOT_AVAILABLE"
    finally:
        unscheduled.close()

    # 4. the schedule is there and its stored end day is not the end of its
    #    tasks: the reader's typed 409, every time
    inconsistent = copy_of(source, tmp_path / "inconsistent-end-day")
    try:
        path = inconsistent.derived / "timeline.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["endDay"] = float(document["endDay"]) + 10.0
        path.write_text(json.dumps(document), encoding="utf-8")
        with unchanged(inconsistent):
            got = _each_request(inconsistent)
            assert {k: (r.status_code, _code(r)) for k, r in got.items()} == dict.fromkeys(
                got, (409, "ARTIFACT_MALFORMED")
            )
    finally:
        inconsistent.close()
    assert state(source) == evaluation_mines.built_state("longhole")


def test_a1_09_the_one_read_that_writes_is_the_documented_migration(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """Recorded as it is at the baseline (the existing contract, unchanged by
    this work): an analysis request on a scenario document of schema version 1
    migrates it — the document is rewritten at the current version and every
    derived file and the world arrays are removed; the assumption document
    beside it is not a derived file and stays."""
    source = evaluation_mines["longhole"]
    legacy = copy_of(source, tmp_path / "legacy-document")
    try:
        path = legacy.root / "scenario.json"
        current = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(as_version_1(current), indent=2), encoding="utf-8")
        before = state(legacy)
        assert "arrays.npz" in before and "derived/timeline.json" in before
        with Watch() as watch:
            r = legacy.client.post(legacy.url(WHAT_IF), json={})
        assert r.status_code == 200, r.text[:300]
        assert r.json()["status"] == "NOT_AVAILABLE"
        assert r.json()["reason"] == (
            "SOURCE_NOT_AVAILABLE: requires development, production, schedule"
        )
        after = state(legacy)
        assert sorted(after) == ["economics.json", "scenario.json"]
        assert after["economics.json"] == before["economics.json"]
        assert after["scenario.json"] != before["scenario.json"]
        migrated = json.loads(path.read_text(encoding="utf-8"))
        assert migrated["schemaVersion"] == SCENARIO_SCHEMA_VERSION
        assert "blockModel" not in migrated
        assert migrated["fieldSampling"] == current["fieldSampling"]
        # the document published once (one temporary file, written and renamed
        # onto it), the arrays and every derived file removed — nothing else
        # but the directories the store makes sure exist
        writes = dict(watch.writes)
        assert writes.pop("os.mkdir") >= 1
        assert writes == {
            "os.open(write)": 1,
            "open(wb)": 1,
            "os.replace": 1,
            "os.unlink": len(before) - 2,
        }
        # the second request finds a current document and writes nothing
        with unchanged(legacy):
            again = legacy.client.post(legacy.url(WHAT_IF), json={})
            assert again.json() == r.json()
    finally:
        legacy.close()
    assert state(source) == evaluation_mines.built_state("longhole")

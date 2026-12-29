"""A2 (rule 236) — capture once, evaluate from memory, on REAL mines.

    A2-01  one capture, BASE → D120 → BASE, and no store / file / socket call
    A2-02  nothing nested can be changed from outside            (real inputs)
    A2-03  order, threads, two mines                             (real inputs)
    A2-04  the assumptions replaced after the capture; the mine gone
    A2-05  an unexpected revision; a change right after the bound read, right
           before the capture is handed out, and while a live request computes
    A2-06  every observed file, moved one at a time — LEGACY and LAYOUT_V2
    A2-07  an older scenario document, a demo, the supported PER_CUT_V1
    A2-08  the same numbers as the existing calculator and the live API
    A2-09  the grid: default, chosen, bounds, refused
    A2-10  not configured, a rate missing, IRR defined / not, no schedule,
           a damaged source, a reschedule that fails
    A2-11  PANEL_LIFT_V2 is never read as V1; E2 is what it was

The mines are the session's ``evaluation_mines`` (built through the API, never
changed); every test that changes a file works on ``copy_of`` — a copy that
keeps each file's modification time, and with it every revision. Moments are
set by hooks on the functions themselves (the change happens when a named
step returns), never by waiting. The guarantees that need no mine are
``tests/test_evaluation_contract.py`` (FAST); the static half of A2-12 is
``tests/test_module_boundaries.py``. Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import minegen.analysis.sensitivity as sensitivity_module
import minegen.services.analysis_service as service_module
from minegen.analysis.economics import EconomicsConfig, observe_economics, write_economics
from minegen.analysis.evaluation import (
    EvaluationProvenanceMismatchError,
    EvaluationSnapshot,
    evaluate_case,
    evaluate_sensitivity,
)
from minegen.analysis.integrity import AnalysisSourceInconsistentError
from minegen.analysis.sensitivity import (
    DEFAULT_PERTURBATIONS_PCT,
    PARAMETERS,
    WhatIfFactors,
    evaluate_what_if,
    scaled_schedule,
)
from minegen.core.models import SCENARIO_SCHEMA_VERSION
from minegen.core.revision import file_revision
from minegen.core.world_record import WORLD_RECORD_FILE
from minegen.scheduling.builder import MineTimelineBuilder
from minegen.services.analysis_service import SENSITIVITY_ARTIFACTS, AnalysisService
from minegen.services.artifact_errors import (
    ArtifactMalformedError,
    ReadSnapshotChangedError,
    WorldPublicationStaleError,
)
from minegen.services.artifact_reader import ArtifactReader
from minegen.services.scenario_migration import UnsupportedSchemaVersionError
from minegen.services.scenario_service import (
    DemoReadOnlyError,
    ScenarioNotFoundError,
    ScenarioStore,
    ScenarioUpgradeRequiredError,
)
from tests import analysis_support as fx
from tests.evaluation_support import (
    RECIPES,
    Mine,
    Mines,
    Watch,
    as_version_1,
    copy_of,
    state,
    unchanged,
)
from tests.test_read_only_requests import CAPACITY, LIMITS, SENSITIVITY, WHAT_IF

BASE = WhatIfFactors()
D120 = WhatIfFactors(development_rate=1.2)

#: what-if bodies as the route takes them: the directive's five, and the rest
#: of A2-08 (economics only, each schedule rate alone, both, everything)
BODIES: dict[str, dict[str, float]] = {
    "BASE": {},
    "D120": {"developmentRate": 1.2},
    "M120": {"miningRate": 1.2},
    "MIX": {"developmentRate": 1.2, "miningRate": 0.8, "discountRate": 1.2},
    "DR120": {"discountRate": 1.2},
    "REVENUE": {"grossRevenuePerMinedTonne": 1.1},
    "COSTS": {
        "developmentCost": 0.9,
        "miningCost": 1.2,
        "processingCost": 1.1,
        "backfillCost": 1.5,
        "initialCapital": 2.0,
    },
    "BOTH_RATES": {"developmentRate": 0.8, "miningRate": 1.3},
    "ALL": {
        "grossRevenuePerMinedTonne": 0.95,
        "developmentCost": 1.1,
        "miningCost": 0.9,
        "processingCost": 1.05,
        "backfillCost": 0.7,
        "initialCapital": 1.5,
        "discountRate": 0.5,
        "developmentRate": 1.5,
        "miningRate": 0.75,
    },
}
RESCHEDULES = {"D120", "M120", "MIX", "BOTH_RATES", "ALL"}


def _dump(model: Any) -> dict[str, Any]:
    out: dict[str, Any] = model.model_dump(mode="json", by_alias=True)
    return out


def _factors(label: str) -> WhatIfFactors:
    return WhatIfFactors.model_validate(BODIES[label])


def _capture(mine: Mine, **kw: Any) -> EvaluationSnapshot:
    return AnalysisService(mine.store).capture_evaluation(mine.sid, **kw)


def _api(mine: Mine, label: str) -> dict[str, Any]:
    r = mine.client.post(mine.url(WHAT_IF), json=BODIES[label])
    assert r.status_code == 200, (label, r.text[:300])
    out: dict[str, Any] = r.json()
    return out


def _refusal(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["code"]


def _same_bytes_again(path: Path) -> None:
    """Write the file's own bytes: the content is what it was, the revision
    is not (a revision is a hash of name, size and modification time)."""
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))


@contextmanager
def _counted(owner: Any, name: str) -> Iterator[list[tuple[Any, ...]]]:
    calls: list[tuple[Any, ...]] = []
    real = getattr(owner, name)

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        return real(*args, **kwargs)

    setattr(owner, name, counting)
    try:
        yield calls
    finally:
        setattr(owner, name, real)


@contextmanager
def _after(owner: Any, name: str, then: Callable[[], None]) -> Iterator[None]:
    """Run ``then`` once, at the moment the named step has returned."""
    real = getattr(owner, name)
    done: list[bool] = []

    def hooked(*args: Any, **kwargs: Any) -> Any:
        out = real(*args, **kwargs)
        if not done:
            done.append(True)
            then()
        return out

    setattr(owner, name, hooked)
    try:
        yield
    finally:
        setattr(owner, name, real)
    assert done, f"{name} was never reached"


# --------------------------------------------------------------------------- #
# A2-01 — one capture; BASE → D120 → BASE; nothing but memory
# --------------------------------------------------------------------------- #
def test_a2_01_one_capture_evaluated_three_times_reads_nothing_but_the_snapshot(
    evaluation_mines: Mines,
) -> None:
    mine = evaluation_mines["longhole"]
    with unchanged(mine):
        snapshot = _capture(mine)
        identifier = snapshot.content_id()
        evaluate_case(snapshot, D120)  # modules imported on first use are imported here
        with (
            _counted(MineTimelineBuilder, "build") as builds,
            _counted(sensitivity_module, "verified_base") as verifications,
            Watch(reads=True) as watch,
        ):
            first = evaluate_case(snapshot, BASE)
            faster = evaluate_case(snapshot, D120)
            last = evaluate_case(snapshot, BASE)
            after_three = len(builds)
            grid = evaluate_sensitivity(snapshot)
        # not one store method, file-system call or socket — reading or writing
        assert dict(watch.reads) == {} and dict(watch.writes) == {}
        assert _dump(first) == _dump(last) and first is not last
        assert (first.schedule_rebuilt, faster.schedule_rebuilt, last.schedule_rebuilt) == (
            False,
            True,
            False,
        )
        assert after_three == 1  # D120 alone ran the timeline builder
        assert len(builds) == 1 + 12  # the grid: 2 schedule parameters × 6
        assert verifications == []  # the baseline was verified by the capture, once
        assert faster.end_day is not None and first.end_day is not None
        assert faster.end_day < first.end_day
        assert faster.first_production_day < first.first_production_day  # type: ignore[operator]
        assert faster.planning_npv != first.planning_npv
        assert len(grid.cases) == 54 and sum(c.outcome.schedule_rebuilt for c in grid.cases) == 12
        assert snapshot.is_intact() and snapshot.content_id() == identifier
    # and they are the answers of the live API for the same mine
    assert _dump(first) == _api(mine, "BASE")
    assert _dump(faster) == _api(mine, "D120")
    assert _dump(grid) == mine.client.get(mine.url(SENSITIVITY)).json()
    assert snapshot.sources.model_dump(by_alias=True) == _dump(grid)["sources"]


# --------------------------------------------------------------------------- #
# A2-02 / A2-03 — on the inputs of a real mine (a reschedule reads raw documents)
# --------------------------------------------------------------------------- #
def test_a2_02_changing_what_a_snapshot_handed_out_changes_no_later_answer(
    evaluation_mines: Mines,
) -> None:
    mine = evaluation_mines["cut_fill_v2"]
    snapshot = _capture(mine)
    identifier = snapshot.content_id()
    before = {label: _dump(evaluate_case(snapshot, _factors(label))) for label in ("BASE", "MIX")}

    handed = snapshot.inputs()
    a = handed.analysis
    assert a.production is not None and a.timeline is not None and a.network is not None
    assert a.economics is not None and handed.levels_payload is not None
    # the raw documents the reschedule reads, the typed models, the assumptions
    a.production.raw["cuts"] = a.production.raw["cuts"][:1]
    a.production.raw["fillCyclePlan"]["maxCycleStrikeM"] = 1.0
    a.network.raw["edges"].clear()
    handed.levels_payload.clear()
    assert handed.ramp_payload is not None
    handed.ramp_payload.clear()
    a.timeline.model.tasks.clear()
    a.scenario.schedule.ramp_advance_m_per_day = 1e-3
    a.economics.production_costs.cut_and_fill_per_tonne = 1e9
    with pytest.raises((AnalysisSourceInconsistentError, AssertionError, KeyError, ValueError)):
        evaluate_what_if(handed, _factors("MIX"))  # what was handed out IS changed

    for label, expected in before.items():
        assert _dump(evaluate_case(snapshot, _factors(label))) == expected
    assert snapshot.is_intact() and snapshot.content_id() == identifier
    fresh = snapshot.inputs()
    assert fresh.analysis.production is not None and fresh.levels_payload
    assert len(fresh.analysis.production.raw["cuts"]) > 1
    # a second capture of the same files is the same content, in other objects
    again = _capture(mine)
    assert again.content_id() == identifier and again is not snapshot
    assert again.provenance == snapshot.provenance


def test_a2_02_the_content_id_of_a_legacy_ramp_is_its_content_not_its_file_revision(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """The Effective Ramp contract stamps a LEGACY ramp with the stat revision
    of ``decline_smoothed.json``. The same bytes under another modification
    time are another PROVENANCE and the same CONTENT."""
    mine = copy_of(evaluation_mines["legacy_shaft"], tmp_path / "legacy-rewritten")
    try:
        ramp_file = mine.derived / "decline_smoothed.json"
        first = _capture(mine)
        assert first.provenance.active_ramp_source == "LEGACY"
        stamped = first.inputs().ramp_payload
        assert stamped is not None and stamped["sourceRevision"] == file_revision(ramp_file)
        identifier = first.content_id()
        reference = _dump(evaluate_case(first, D120))

        _same_bytes_again(ramp_file)
        second = _capture(mine)
        restamped = second.inputs().ramp_payload
        assert restamped is not None
        assert restamped["sourceRevision"] == file_revision(ramp_file) != stamped["sourceRevision"]
        assert second.provenance != first.provenance
        assert second.provenance.fingerprint() != first.provenance.fingerprint()
        assert second.content_id() == identifier
        assert _dump(evaluate_case(second, D120)) == reference
        # and a mine copied somewhere else is the same content
        assert _capture(evaluation_mines["legacy_shaft"]).content_id() == identifier
    finally:
        mine.close()


def test_a2_03_two_mines_in_any_order_and_in_threads(evaluation_mines: Mines) -> None:
    snapshots = {name: _capture(evaluation_mines[name]) for name in ("longhole", "cut_fill_v2")}
    labels = ("BASE", "D120", "REVENUE", "MIX", "DR120")
    forward = {
        (name, label): _dump(evaluate_case(snapshots[name], _factors(label)))
        for name in snapshots
        for label in labels
    }
    backward = {
        (name, label): _dump(evaluate_case(snapshots[name], _factors(label)))
        for name in reversed(list(snapshots))
        for label in reversed(labels)
    }
    assert backward == forward
    jobs = [(name, label) for _ in range(2) for label in labels for name in snapshots]
    with ThreadPoolExecutor(max_workers=6) as pool:
        threaded = list(
            pool.map(lambda j: _dump(evaluate_case(snapshots[j[0]], _factors(j[1]))), jobs)
        )
    assert all(got == forward[job] for job, got in zip(jobs, threaded, strict=True))
    # each is its own mine's answer: the live API of that mine says the same
    for name in snapshots:
        for label in ("BASE", "MIX"):
            assert forward[(name, label)] == _api(evaluation_mines[name], label)
    assert forward[("longhole", "BASE")]["endDay"] != forward[("cut_fill_v2", "BASE")]["endDay"]
    assert all(s.is_intact() for s in snapshots.values())


# --------------------------------------------------------------------------- #
# A2-04 — the mine changes after the capture, or is gone
# --------------------------------------------------------------------------- #
def _config_b() -> dict[str, Any]:
    document = fx.config_doc()
    document["grossRevenuePerMinedTonne"] = 9.0
    document["annualDiscountRate"] = 0.05
    return document


def test_a2_04_assumptions_replaced_after_the_capture(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "a-then-b")
    try:
        service = AnalysisService(mine.store)
        a = service.capture_evaluation(mine.sid)
        base_a = _dump(evaluate_case(a, BASE))
        d120_a = _dump(evaluate_case(a, D120))
        grid_a = _dump(evaluate_sensitivity(a, (10.0, -10.0)))
        assert base_a == _api(mine, "BASE")

        r = mine.client.put(mine.url("/analysis/economics-config"), json=_config_b())
        assert r.status_code == 200, r.text

        # the fixed inputs of A reproduce A — values and where they came from
        assert _dump(evaluate_case(a, BASE)) == base_a
        assert _dump(evaluate_case(a, D120)) == d120_a
        assert _dump(evaluate_sensitivity(a, (10.0, -10.0))) == grid_a
        assert a.is_intact()

        # a new capture is B, and so is the live API
        b = service.capture_evaluation(mine.sid)
        base_b = _dump(evaluate_case(b, BASE))
        assert base_b == _api(mine, "BASE") and base_b != base_a
        assert base_b["planningNpv"] != base_a["planningNpv"]
        assert base_b["endDay"] == base_a["endDay"]  # the assumptions move no day
        assert b.content_id() != a.content_id()
        pa, pb = a.provenance, b.provenance
        assert pb.economics_revision == r.json()["revision"] != pa.economics_revision
        assert pb.economics_file_revision != pa.economics_file_revision
        assert (pb.scenario_revision, pb.arrays_revision, pb.world_record, pb.files) == (
            pa.scenario_revision,
            pa.arrays_revision,
            pa.world_record,
            pa.files,
        )
        assert a.sources.economics_revision == pa.economics_revision  # still A's
        assert grid_a["sources"]["economicsRevision"] == pa.economics_revision
        # a capture bound to the document the caller means
        bound = service.capture_evaluation(
            mine.sid, expected_scenario_revision=pa.scenario_revision
        )
        assert bound.content_id() == b.content_id()
    finally:
        mine.close()


def test_a2_04_the_mine_is_gone_and_the_snapshot_still_evaluates(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "gone")
    snapshot = _capture(mine)
    reference = {label: _dump(evaluate_case(snapshot, _factors(label))) for label in BODIES}
    grid = _dump(evaluate_sensitivity(snapshot))
    store, sid = mine.store, mine.sid
    mine.close()
    shutil.rmtree(tmp_path / "gone")
    assert not store.scenario_path(sid).exists()

    with Watch(reads=True) as watch:
        for label in BODIES:
            assert _dump(evaluate_case(snapshot, _factors(label))) == reference[label], label
        assert _dump(evaluate_sensitivity(snapshot)) == grid
    assert dict(watch.reads) == {} and dict(watch.writes) == {}
    # there is nothing to capture any more — and asking creates nothing
    with pytest.raises(ScenarioNotFoundError):
        AnalysisService(store).capture_evaluation(sid)
    assert not (tmp_path / "gone" / "scenarios" / sid).exists()


# --------------------------------------------------------------------------- #
# A2-05 — a capture is of ONE state of the mine, a live answer too
# --------------------------------------------------------------------------- #
def test_a2_05_a_capture_that_is_not_of_one_state_is_not_handed_out(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "raced-capture")
    try:
        service = AnalysisService(mine.store)
        reference = service.capture_evaluation(mine.sid)
        revision = reference.provenance.scenario_revision
        scenario_json = mine.root / "scenario.json"
        assert revision == file_revision(scenario_json)

        # 1. another revision than the caller means
        with pytest.raises(ReadSnapshotChangedError, match="not the expected 0123456789abcdef"):
            service.capture_evaluation(mine.sid, expected_scenario_revision="0123456789abcdef")
        assert (
            service.capture_evaluation(mine.sid, expected_scenario_revision=revision).content_id()
            == reference.content_id()
        )

        # 2. the document is written right after the bound read returned it
        stat = scenario_json.stat()
        with (
            _after(ScenarioStore, "read_bound", lambda: _same_bytes_again(scenario_json)),
            pytest.raises(ReadSnapshotChangedError, match=r"scenario\.json changed"),
        ):
            service.capture_evaluation(mine.sid)
        os.utime(scenario_json, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert service.capture_evaluation(mine.sid).provenance == reference.provenance

        # 3. the assumptions become B after everything was read and checked,
        #    right before the snapshot would be handed out
        config_b = EconomicsConfig.model_validate(_config_b())
        with (
            _after(
                EvaluationSnapshot,
                "verify",
                lambda: write_economics(mine.store, mine.sid, config_b) and None,
            ),
            pytest.raises(ReadSnapshotChangedError, match="evaluation inputs were captured"),
        ):
            service.capture_evaluation(mine.sid)
        # the next capture is of ONE state again — B
        after = service.capture_evaluation(mine.sid)
        assert after.provenance.economics_revision != reference.provenance.economics_revision
        assert _dump(evaluate_case(after, BASE)) == _api(mine, "BASE")
    finally:
        mine.close()


@pytest.mark.parametrize("operation", ["what-if", "sensitivity"])
def test_a2_05_a_live_request_whose_mine_becomes_b_while_it_computes_a_is_a_409(
    evaluation_mines: Mines, tmp_path: Path, operation: str
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / f"raced-{operation}")
    try:
        config_b = EconomicsConfig.model_validate(_config_b())

        def become_b() -> None:
            write_economics(mine.store, mine.sid, config_b)

        def ask() -> Any:
            if operation == "what-if":
                return mine.client.post(mine.url(WHAT_IF), json=BODIES["D120"])
            return mine.client.get(mine.url(SENSITIVITY))

        answer_a = ask()
        assert answer_a.status_code == 200
        step = "evaluate_case" if operation == "what-if" else "evaluate_sensitivity"
        with _after(service_module, step, become_b):
            raced = ask()  # A was computed in full; the mine is B when it is checked
        assert _refusal(raced) == (409, "READ_SNAPSHOT_CHANGED")
        assert f"while the {operation} was computed" in raced.json()["detail"]["message"]
        answer_b = ask()
        assert answer_b.status_code == 200 and answer_b.json() != answer_a.json()
        captured = _capture(mine)
        if operation == "what-if":
            assert answer_b.json() == _dump(evaluate_case(captured, D120))
        else:
            assert answer_b.json() == _dump(evaluate_sensitivity(captured))
    finally:
        mine.close()


# --------------------------------------------------------------------------- #
# A2-06 — every observed file, one at a time
# --------------------------------------------------------------------------- #
OPTIONAL_FILES = {"shafts.json", "economics.json"}


@pytest.mark.parametrize("name", ["legacy_shaft", "layout_shaft"])
def test_a2_06_a_move_of_any_observed_file_is_seen_by_the_capture_and_by_a_live_request(
    evaluation_mines: Mines, tmp_path: Path, name: str
) -> None:
    mine = copy_of(evaluation_mines[name], tmp_path / name)
    try:
        service = AnalysisService(mine.store)
        reference = service.capture_evaluation(mine.sid)
        provenance = reference.provenance
        assert provenance.active_ramp_source == (
            "LEGACY" if name == "legacy_shaft" else "LAYOUT_V2"
        )
        observed = {f.name: f.present for f in provenance.files}
        # the whole read set of the what-if, not the three analysis artifacts
        reader = ArtifactReader(mine.store)
        assert set(observed) == set(reader._files_of(SENSITIVITY_ARTIFACTS))
        assert {
            "network.json",
            "stopes.json",
            "timeline.json",
            "levels.json",
            "shafts.json",
            "ramp_source.json",
            "decline_smoothed.json",
            "layout_v2_selected.json",
            "level_accesses.json",
        } <= set(observed)
        assert observed["shafts.json"] and observed["levels.json"]
        targets: dict[str, Path] = {
            "scenario.json": mine.root / "scenario.json",
            "arrays.npz": mine.root / "arrays.npz",
            WORLD_RECORD_FILE: mine.derived / WORLD_RECORD_FILE,
            "economics.json": mine.root / "economics.json",
            **{file: mine.derived / file for file in observed},
        }
        assert provenance.world_record.present and provenance.arrays_revision is not None

        def public_five() -> tuple[Any, ...]:
            """The five revisions a response shows."""
            return (
                file_revision(targets["scenario.json"]),
                file_revision(targets["network.json"]),
                file_revision(targets["stopes.json"]),
                file_revision(targets["timeline.json"]),
                observe_economics(mine.store, mine.sid).revision,
            )

        baseline = state(mine)
        five = public_five()
        hidden: set[str] = set()  # moves the five public revisions do not show
        checked = 0
        for label, path in sorted(targets.items()):
            present = path.exists()
            saved = path.read_bytes() if present else None
            stat = path.stat() if present else None
            moves: dict[str, Callable[[], None]] = {}
            if present:
                moves["written again with the same bytes"] = lambda p=path: _same_bytes_again(p)
                moves["removed"] = lambda p=path: p.unlink()
            else:
                moves["created"] = lambda p=path: p.write_text("{}", encoding="utf-8") and None
            if label == "economics.json":
                same = observe_economics(mine.store, mine.sid).config
                assert same is not None
                moves["published again with the same content"] = lambda c=same: (
                    write_economics(mine.store, mine.sid, c) and None
                )

            def restore(p: Path = path, data: bytes | None = saved, st: Any = stat) -> None:
                if data is None:
                    p.unlink(missing_ok=True)
                    return
                p.write_bytes(data)
                os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))

            for how, move in moves.items():
                seen: list[tuple[Any, ...]] = []

                def moved(move: Callable[[], None] = move, seen: list[Any] = seen) -> None:
                    move()
                    seen.append(public_five())

                # the capture: the move lands after everything was read and
                # verified, before the snapshot is handed out
                with (
                    _after(EvaluationSnapshot, "verify", moved),
                    pytest.raises(ReadSnapshotChangedError),
                ):
                    service.capture_evaluation(mine.sid)
                if seen[-1] == five:
                    hidden.add(f"{label}: {how}")
                restore()
                assert state(mine) == baseline, (label, how)
                # a live request: the move lands while the answer is computed
                with _after(service_module, "evaluate_case", moved):
                    raced = mine.client.post(mine.url(WHAT_IF), json={})
                assert _refusal(raced) == (409, "READ_SNAPSHOT_CHANGED"), (label, how)
                restore()
                assert state(mine) == baseline, (label, how)
                checked += 1
        # with every file back, the capture is the reference again
        assert service.capture_evaluation(mine.sid).provenance == provenance
        assert checked >= 2 * len(targets) - 4
        # what a comparison of the five public revisions would have let through:
        # the world, the levels, the shaft, the ramp of the ACTIVE source and
        # its switch (a file that is not there on a LEGACY mine: its creation)
        for label in ("arrays.npz", WORLD_RECORD_FILE, "levels.json", "shafts.json"):
            assert f"{label}: written again with the same bytes" in hidden, sorted(hidden)
            assert f"{label}: removed" in hidden, sorted(hidden)
        assert "economics.json: published again with the same content" in hidden
        active = "decline_smoothed.json" if name == "legacy_shaft" else "layout_v2_selected.json"
        assert f"{active}: written again with the same bytes" in hidden
        switch = "created" if name == "legacy_shaft" else "written again with the same bytes"
        assert observed["ramp_source.json"] is (name == "layout_shaft")
        assert f"ramp_source.json: {switch}" in hidden
        assert any(h.endswith(": created") for h in hidden)  # a file that was not there
        # … and what they do show is not in that set
        for label in ("scenario.json", "network.json", "stopes.json", "timeline.json"):
            assert not any(h.startswith(f"{label}: ") for h in hidden), sorted(hidden)
    finally:
        mine.close()


# --------------------------------------------------------------------------- #
# A2-07 — a capture never writes: older documents, demos, PER_CUT_V1
# --------------------------------------------------------------------------- #
def _write_document(mine: Mine, document: dict[str, Any]) -> None:
    (mine.root / "scenario.json").write_text(json.dumps(document, indent=2), encoding="utf-8")


def test_a2_07_an_older_document_is_refused_before_anything_is_written(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    source = evaluation_mines["longhole"]
    mine = copy_of(source, tmp_path / "older")
    try:
        current = json.loads((mine.root / "scenario.json").read_text(encoding="utf-8"))
        _write_document(mine, as_version_1(current))
        with unchanged(mine):
            for _ in range(2):
                with pytest.raises(ScenarioUpgradeRequiredError) as refused:
                    _capture(mine)
            error = refused.value
            assert (error.found_version, error.current_version) == (1, SCENARIO_SCHEMA_VERSION)
            assert error.reason == "SCENARIO_UPGRADE_REQUIRED" and mine.sid in str(error)
            with pytest.raises(ScenarioUpgradeRequiredError):
                mine.store.read_bound(mine.sid)
        assert "derived/timeline.json" in state(mine) and "arrays.npz" in state(mine)

        # a NEWER document is not this backend's to read: the existing error
        _write_document(mine, {**current, "schemaVersion": SCENARIO_SCHEMA_VERSION + 1})
        with unchanged(mine), pytest.raises(UnsupportedSchemaVersionError):
            _capture(mine)
        # a document that is not JSON, and one that is not a scenario
        (mine.root / "scenario.json").write_text('{"schemaVersion": 2,', encoding="utf-8")
        with unchanged(mine), pytest.raises(json.JSONDecodeError):
            _capture(mine)
        _write_document(mine, {**current, "seed": "not a number"})
        with unchanged(mine), pytest.raises(ValueError, match="validation error"):
            _capture(mine)
        # ANOTHER valid document under the same id is not this mine: the world
        # on disk was generated from a different document (the existing typed
        # refusal of the reader — the id alone never makes two sources one)
        _write_document(mine, {**current, "name": "another document, the same id"})
        with unchanged(mine), pytest.raises(WorldPublicationStaleError):
            _capture(mine)
        assert _refusal(mine.client.post(mine.url(WHAT_IF), json={})) == (
            409,
            "WORLD_PUBLICATION_STALE",
        )

        # THE EXISTING HTTP PATH IS WHAT IT WAS (A1-09 records it): the live
        # route migrates the same older document on read
        _write_document(mine, as_version_1(current))
        before = state(mine)
        r = mine.client.post(mine.url(WHAT_IF), json={})
        assert r.status_code == 200 and r.json()["status"] == "NOT_AVAILABLE"
        assert sorted(state(mine)) == ["economics.json", "scenario.json"]
        assert state(mine)["scenario.json"] != before["scenario.json"]
        # … after which the document is current, and a capture is possible —
        # of a mine without a world
        with unchanged(mine):
            migrated = _capture(mine)
        assert migrated.provenance.world_generated is False
        assert migrated.provenance.active_ramp_source is None
        assert _dump(evaluate_case(migrated, BASE)) == r.json()
    finally:
        mine.close()
    assert state(source) == evaluation_mines.built_state("longhole")


def test_a2_07_a_demo_is_captured_in_place_and_an_older_demo_is_refused(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    source = evaluation_mines["longhole"]
    demo_root = tmp_path / "demos"
    shutil.copytree(source.root, demo_root / source.sid, copy_function=shutil.copy2)
    store = ScenarioStore(tmp_path / "saved", demo_root=demo_root)
    assert store.is_demo(source.sid)
    demo = Mine("demo", store, source.sid, source.client, lambda: None)
    assert demo.root == demo_root / source.sid and state(demo) == state(source)

    with unchanged(demo):
        snapshot = AnalysisService(store).capture_evaluation(source.sid)
        outcome = _dump(evaluate_case(snapshot, D120))
    reference = _capture(source)
    # the same files (every revision kept by the copy) are the same capture
    assert snapshot.provenance == reference.provenance
    assert snapshot.content_id() == reference.content_id()
    assert outcome == _dump(evaluate_case(reference, D120))
    assert list((tmp_path / "saved").iterdir()) == []  # nothing was cloned to capture it

    current = json.loads((demo.root / "scenario.json").read_text(encoding="utf-8"))
    _write_document(demo, as_version_1(current))
    with unchanged(demo):
        with pytest.raises(ScenarioUpgradeRequiredError):
            AnalysisService(store).capture_evaluation(source.sid)
        # the existing read refuses a demo migration too — as a write to a demo
        with pytest.raises(DemoReadOnlyError):
            store.get(source.sid)
    assert state(source) == evaluation_mines.built_state("longhole")


def test_a2_07_a_current_document_with_per_cut_v1_is_supported_as_it_is(
    evaluation_mines: Mines,
) -> None:
    v1, v2 = evaluation_mines["cut_fill_v1"], evaluation_mines["cut_fill_v2"]
    with unchanged(v1), unchanged(v2):
        one, two = _capture(v1), _capture(v2)
        raw_one = one.inputs().analysis.production.raw  # type: ignore[union-attr]
        raw_two = two.inputs().analysis.production.raw  # type: ignore[union-attr]
        # what V1 does not write is NOT there — never filled in from a model
        # default and then read as a cycle plan
        assert "fillCyclePlan" not in raw_one and "fillCyclePlan" in raw_two
        assert raw_two["fillCyclePlan"]["mode"] == "PANEL_LIFT_V2"
        scenario_one = one.inputs().analysis.scenario
        assert scenario_one.schema_version == SCENARIO_SCHEMA_VERSION
        for label in ("BASE", "D120", "MIX"):
            assert _dump(evaluate_case(one, _factors(label))) == _api(v1, label)
            assert _dump(evaluate_case(two, _factors(label))) == _api(v2, label)
        assert evaluate_case(one, BASE).end_day != evaluate_case(two, BASE).end_day


# --------------------------------------------------------------------------- #
# A2-08 — the numbers of the existing calculator and of the live API
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "name", ["longhole", "cut_fill_v1", "cut_fill_v2", "room_pillar", "legacy_shaft"]
)
def test_a2_08_every_factor_set_is_the_existing_calculation(
    evaluation_mines: Mines, name: str
) -> None:
    mine = evaluation_mines[name]
    snapshot = _capture(mine)
    independent = snapshot.inputs()  # other objects, no shared verified baseline
    schedule = independent.analysis.scenario.schedule
    base = _dump(evaluate_case(snapshot, BASE))
    assert base["status"] == "AVAILABLE" and base["planningNpv"] is not None
    for label in BODIES:
        factors = _factors(label)
        with _counted(sensitivity_module, "verify_timeline") as verified:
            got = _dump(evaluate_case(snapshot, factors))
        assert got == _dump(evaluate_what_if(independent, factors)), label
        assert got == _api(mine, label), label
        assert got["status"] == "AVAILABLE", (label, got["reason"])
        assert got["scheduleRebuilt"] is (label in RESCHEDULES), label
        assert got["npvDelta"] is None and got["mineDurationDeltaDays"] is None
        if label in RESCHEDULES:
            # ONE in-memory timeline, verified against the schedule it was
            # built with — the scaled one — and the stored production document
            ((_args, kwargs),) = verified
            assert kwargs["schedule"] == scaled_schedule(schedule, factors)
            assert kwargs["schedule"].ramp_advance_m_per_day == pytest.approx(
                schedule.ramp_advance_m_per_day * factors.development_rate
            )
            assert kwargs["schedule"].shaft_sink_m_per_day == pytest.approx(
                schedule.shaft_sink_m_per_day * factors.development_rate
            )
            assert kwargs["schedule"].mucking_tonnes_per_day == pytest.approx(
                schedule.mucking_tonnes_per_day * factors.mining_rate
            )
            # what a rate does not touch
            for untouched in (
                "stope_preparation_days",
                "backfill_m3_per_day",
                "backfill_cure_days",
            ):
                assert getattr(kwargs["schedule"], untouched) == getattr(schedule, untouched)
            assert kwargs["production_raw"] is not None
        else:
            assert verified == []  # the stored schedule, as verified by the capture
            for key in ("firstProductionDay", "endDay", "mineDurationDays"):
                assert got[key] == base[key], (label, key)
    faster = _dump(evaluate_case(snapshot, D120))
    assert faster["endDay"] < base["endDay"]
    assert faster["firstProductionDay"] < base["firstProductionDay"]
    assert _dump(evaluate_case(snapshot, _factors("DR120")))["planningNpv"] != base["planningNpv"]
    if name == "legacy_shaft":
        inputs = snapshot.inputs()
        assert inputs.shafts_payload is not None and inputs.accesses_payload is None
        assert snapshot.provenance.active_ramp_source == "LEGACY"
    assert snapshot.is_intact()


# --------------------------------------------------------------------------- #
# A2-09 — the grid through the API and through the snapshot
# --------------------------------------------------------------------------- #
def test_a2_09_the_grid_default_chosen_and_refused(evaluation_mines: Mines) -> None:
    mine = evaluation_mines["longhole"]
    snapshot = _capture(mine)
    with unchanged(mine):
        with (
            _counted(ArtifactReader, "snapshot") as observations,
            _counted(ScenarioStore, "get") as documents,
            _counted(service_module, "observe_economics") as assumptions,
            _counted(MineTimelineBuilder, "build") as builds,
        ):
            r = mine.client.get(mine.url(SENSITIVITY))
        default = r.json()
        # ONE capture for the base and the 54 cases, and one re-observation
        assert (len(observations), len(documents), len(assumptions), len(builds)) == (2, 1, 2, 12)
        assert default == _dump(evaluate_sensitivity(snapshot))
        assert default["perturbationsPct"] == list(DEFAULT_PERTURBATIONS_PCT)
        cases = default["cases"]
        assert len(cases) == 54 == len(PARAMETERS) * 6
        assert [c["parameter"] for c in cases[::6]] == [key for key, _l, _k in PARAMETERS]
        assert [c["perturbationPct"] for c in cases[:6]] == [-30.0, -20.0, -10.0, 10.0, 20.0, 30.0]
        assert sum(c["outcome"]["scheduleRebuilt"] for c in cases) == 12
        assert {c["parameter"] for c in cases if c["outcome"]["scheduleRebuilt"]} == {
            "development_rate",
            "mining_rate",
        }
        assert default["label"] == "WHAT-IF OVERRIDE — NOT SCENARIO VALUE"
        # every case is the single what-if of its factor, plus plain differences
        by_alias = WhatIfFactors.model_fields
        for case in cases[::7]:
            alias = by_alias[case["parameter"]].alias
            assert alias is not None
            single = mine.client.post(mine.url(WHAT_IF), json={alias: case["factor"]}).json()
            outcome = dict(case["outcome"])
            assert outcome.pop("npvDelta") == pytest.approx(
                single["planningNpv"] - default["base"]["planningNpv"], rel=1e-12, abs=1e-6
            )
            assert outcome.pop("mineDurationDeltaDays") == pytest.approx(
                single["mineDurationDays"] - default["base"]["mineDurationDays"]
            )
            outcome.pop("firstProductionDeltaDays")
            for key in ("npvDelta", "mineDurationDeltaDays", "firstProductionDeltaDays"):
                assert single.pop(key) is None
            assert outcome == single

        # +5 / −5 / +5 over HTTP: de-duplicated, first-seen order, 18 cases
        chosen = mine.client.get(
            mine.url(f"{SENSITIVITY}?perturbationPct=5&perturbationPct=-5&perturbationPct=5")
        ).json()
        assert chosen["perturbationsPct"] == [5.0, -5.0] and len(chosen["cases"]) == 18
        assert chosen == _dump(evaluate_sensitivity(snapshot, (5.0, -5.0)))
        edges = mine.client.get(
            mine.url(f"{SENSITIVITY}?perturbationPct=-99&perturbationPct=900")
        ).json()
        assert len(edges["cases"]) == 18
        assert edges == _dump(evaluate_sensitivity(snapshot, (-99.0, 900.0)))
        assert [c["factor"] for c in edges["cases"][:2]] == pytest.approx([0.01, 10.0])

        for query in ("0", "-99.5", "900.5", "nan", "inf", "five"):
            r = mine.client.get(mine.url(f"{SENSITIVITY}?perturbationPct={query}"))
            assert r.status_code == 422, (query, r.text[:200])
        for body in ({"developmentRate": 0}, {"miningRate": 10.01}, {"concurrency": 2}):
            r = mine.client.post(mine.url(WHAT_IF), json=body)
            assert _refusal(r) == (422, "VALIDATION_ERROR"), body
    assert snapshot.is_intact()


# --------------------------------------------------------------------------- #
# A2-10 — what is missing, what is damaged and what fails are three things
# --------------------------------------------------------------------------- #
def _defined_irr_config() -> dict[str, Any]:
    """Capital first, then nothing but margin: ONE change of sign."""
    document = fx.config_doc()
    document["developmentCosts"] = dict.fromkeys(document["developmentCosts"], 0.0)
    document["fixedOperatingCostPerDay"] = 0.0
    document["backfillCostPerM3"] = 0.0
    document["initialCapitalCost"] = 2.0e7
    document["grossRevenuePerMinedTonne"] = 100.0
    return document


def test_a2_10_not_configured_not_defined_and_defined(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "states")
    try:
        configured = _capture(mine)
        base = evaluate_case(configured, BASE)
        assert base.planning_npv is not None and base.reason is None

        # an IRR that IS defined
        r = mine.client.put(mine.url("/analysis/economics-config"), json=_defined_irr_config())
        assert r.status_code == 200, r.text
        defined = _capture(mine)
        outcome = evaluate_case(defined, BASE)
        assert outcome.planning_irr.status == "DEFINED"
        assert outcome.planning_irr.annual_rate is not None and outcome.planning_irr.reason is None
        assert _dump(outcome) == _api(mine, "BASE")
        # … and the one that is not says why, and is not a number
        assert base.planning_irr.status == "NOT_DEFINED"
        assert base.planning_irr.annual_rate is None and base.planning_irr.reason is not None

        # no assumptions: the schedule answers, no amount is invented
        (mine.root / "economics.json").unlink()
        with unchanged(mine):
            bare = _capture(mine)
            assert bare.provenance.economics_revision is None
            assert bare.provenance.economics_file_revision is None
            for label in ("BASE", "D120", "DR120"):
                got = _dump(evaluate_case(bare, _factors(label)))
                assert got == _api(mine, label)
                assert got["status"] == "AVAILABLE"
                assert got["reason"] == "Planning economics is not configured."
                assert got["planningNpv"] is None and got["undiscountedNetCashflow"] is None
                assert got["planningIrr"]["status"] == "NOT_CONFIGURED"
                assert got["planningIrr"]["annualRate"] is None
                assert got["endDay"] is not None and got["firstProductionDay"] is not None
            grid = _dump(evaluate_sensitivity(bare))
            assert grid == mine.client.get(mine.url(SENSITIVITY)).json()
            assert grid["availability"] == "NOT_CONFIGURED" and len(grid["cases"]) == 54
            assert grid["reason"] == "Planning economics is not configured; schedule outputs only."
            assert all(c["outcome"]["planningNpv"] is None for c in grid["cases"])
            assert all(c["outcome"]["npvDelta"] is None for c in grid["cases"])
        # the three snapshots are three states: none took a value from another
        assert _dump(evaluate_case(configured, BASE)) == _dump(base)
        assert evaluate_case(defined, BASE).planning_irr.status == "DEFINED"

        # a rate of one method missing: a damaged document, not "not configured"
        partial = fx.config_doc()
        del partial["productionCosts"]["cutAndFillPerTonne"]
        (mine.root / "economics.json").write_text(json.dumps(partial), encoding="utf-8")
        with unchanged(mine):
            with pytest.raises(ArtifactMalformedError, match="EconomicsConfig"):
                _capture(mine)
            r = mine.client.post(mine.url(WHAT_IF), json={})
            assert _refusal(r) == (409, "ARTIFACT_MALFORMED")
    finally:
        mine.close()


def test_a2_10_no_schedule_a_damaged_schedule_and_a_reschedule_that_fails(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "schedule-states")
    try:
        good = _capture(mine)
        reference = {
            label: _dump(evaluate_case(good, _factors(label))) for label in ("BASE", "D120")
        }
        timeline = mine.derived / "timeline.json"
        saved, stat = timeline.read_bytes(), timeline.stat()

        # 1. the reschedule FAILS: a result with its reason, nothing borrowed
        def failing(self: Any, *args: Any, **kwargs: Any) -> Any:
            built = real_build(self, *args, **kwargs)
            return built.model_copy(update={"status": "FAILED", "failure_reason": "planted"})

        real_build = MineTimelineBuilder.build
        MineTimelineBuilder.build = failing  # type: ignore[method-assign]
        try:
            failed = _dump(evaluate_case(good, D120))
            untouched = _dump(evaluate_case(good, BASE))
            via_api = _api(mine, "D120")
        finally:
            MineTimelineBuilder.build = real_build  # type: ignore[method-assign]
        assert failed == via_api
        assert (failed["status"], failed["scheduleRebuilt"]) == ("FAILED", True)
        assert failed["reason"] == "in-memory reschedule FAILED: planted"
        for key in (
            "planningNpv",
            "mineDurationDays",
            "firstProductionDay",
            "endDay",
            "undiscountedNetCashflow",
        ):
            assert failed[key] is None, key
        assert failed["planningIrr"]["status"] == "NOT_CONFIGURED"
        assert untouched == reference["BASE"]
        assert _dump(evaluate_case(good, D120)) == reference["D120"]  # and the next one is whole

        # 2. no schedule: NOT_AVAILABLE answers from a capture that succeeds
        timeline.unlink()
        with unchanged(mine):
            absent = _capture(mine)
            for label in ("BASE", "D120"):
                got = _dump(evaluate_case(absent, _factors(label)))
                assert got == _api(mine, label)
                assert (got["status"], got["scheduleRebuilt"]) == ("NOT_AVAILABLE", False)
                assert got["reason"] == "SOURCE_NOT_AVAILABLE: requires schedule"
            grid = _dump(evaluate_sensitivity(absent))
            assert grid == mine.client.get(mine.url(SENSITIVITY)).json()
            assert grid["availability"] == "NOT_AVAILABLE" and grid["cases"] == []

        # 3. a schedule that is there and damaged is NOT "not available"
        timeline.write_bytes(saved[: len(saved) // 2])
        with unchanged(mine):
            with pytest.raises(ArtifactMalformedError):
                _capture(mine)
            r = mine.client.post(mine.url(WHAT_IF), json={})
            assert _refusal(r) == (409, "ARTIFACT_MALFORMED")
            assert _refusal(mine.client.get(mine.url(SENSITIVITY))) == (409, "ARTIFACT_MALFORMED")

        # back as it was, the capture is the first one again
        timeline.write_bytes(saved)
        os.utime(timeline, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert _capture(mine).provenance == good.provenance
        assert _dump(evaluate_case(good, BASE)) == reference["BASE"]
    finally:
        mine.close()


# --------------------------------------------------------------------------- #
# A2-11 — PANEL_LIFT_V2 stays V2; E2 is what it was
# --------------------------------------------------------------------------- #
def _capture_defects() -> dict[str, dict[str, Callable[[dict[str, Any]], None]]]:
    from tests.test_capacity_api import SOURCE_DEFECTS

    return SOURCE_DEFECTS


@pytest.mark.parametrize("defect", sorted(_capture_defects()))
def test_a2_11_a_defective_panel_lift_source_is_never_captured_as_per_cut(
    evaluation_mines: Mines, tmp_path: Path, defect: str
) -> None:
    from tests.test_capacity_api import _stored

    mine = copy_of(evaluation_mines["cut_fill_v2"], tmp_path / "v2")
    try:
        reference = _capture(mine)
        good = _dump(evaluate_case(reference, D120))
        with _stored(mine, **_capture_defects()[defect]):  # type: ignore[arg-type]
            with pytest.raises((ArtifactMalformedError, AnalysisSourceInconsistentError)):
                _capture(mine)
            for body in ({}, BODIES["D120"]):
                r = mine.client.post(mine.url(WHAT_IF), json=body)
                assert r.status_code == 409, (defect, r.text[:300])
                assert r.json()["detail"]["code"] in (
                    "ARTIFACT_MALFORMED",
                    "ANALYSIS_SOURCE_INCONSISTENT",
                )
            r = mine.client.get(mine.url(SENSITIVITY))
            assert r.status_code == 409, r.text[:300]
            # what was captured BEFORE the defect still answers what it answered
            assert _dump(evaluate_case(reference, D120)) == good
        # the files are back: a new capture is the reference
        assert _capture(mine).provenance == reference.provenance
        assert _api(mine, "D120") == good
    finally:
        mine.close()


def test_a2_11_the_cycle_survives_a_reschedule_and_e2_is_untouched(
    evaluation_mines: Mines,
) -> None:
    mine = evaluation_mines["cut_fill_v2"]
    with unchanged(mine):
        compared = mine.client.post(mine.url(CAPACITY), json=LIMITS).json()
        described = mine.client.get(mine.url(CAPACITY)).json()
        timeline_before = mine.client.get(mine.url("/design/timeline")).content
        snapshot = _capture(mine)
        with (
            _counted(sensitivity_module, "verify_timeline") as verified,
            _counted(MineTimelineBuilder, "build") as builds,
        ):
            slower = evaluate_case(snapshot, WhatIfFactors(mining_rate=0.5))
        assert slower.status == "AVAILABLE" and slower.schedule_rebuilt
        ((_args, kwargs),) = verified
        # the in-memory schedule was held to the fill-cycle contract of the
        # STORED production document, at the scaled rates
        assert kwargs["production_raw"]["fillCyclePlan"]["mode"] == "PANEL_LIFT_V2"
        assert kwargs["schedule"].stoping_tonnes_per_day == pytest.approx(
            snapshot.inputs().analysis.scenario.schedule.stoping_tonnes_per_day * 0.5
        )
        ((args, _kwargs),) = builds
        rebuilt_from = args[2]  # the production document the builder was handed
        assert rebuilt_from["fillCyclePlan"]["mode"] == "PANEL_LIFT_V2"
        base = evaluate_case(snapshot, BASE)
        assert slower.end_day > base.end_day  # type: ignore[operator]
        evaluate_sensitivity(snapshot, (10.0,))
        # E2 after all of it: the same comparison, the same baseline, the same 4D
        assert mine.client.post(mine.url(CAPACITY), json=LIMITS).json() == compared
        assert mine.client.get(mine.url(CAPACITY)).json() == described
        assert mine.client.get(mine.url("/design/timeline")).content == timeline_before
        assert compared["status"] == "AVAILABLE"
    assert snapshot.is_intact()


# --------------------------------------------------------------------------- #
# R1 (PR #68 review) — never one mine's data under another's record
# --------------------------------------------------------------------------- #
def _mix_refused(inputs: Any, provenance: Any) -> tuple[str, ...]:
    """Refused on BOTH construction paths, with the same mismatches, and
    without one file being looked at."""
    found: list[tuple[str, ...]] = []
    for build in (EvaluationSnapshot, EvaluationSnapshot.adopting):
        with (
            Watch(reads=True) as watch,
            pytest.raises(EvaluationProvenanceMismatchError) as refused,
        ):
            build(inputs, provenance)
        assert dict(watch.reads) == {} and dict(watch.writes) == {}
        found.append(refused.value.mismatches)
    assert found[0] == found[1] and found[0]
    return found[0]


def test_r1_every_mine_is_restored_from_what_its_snapshot_hands_out(
    evaluation_mines: Mines,
) -> None:
    for name in RECIPES:
        mine = evaluation_mines[name]
        with unchanged(mine):
            captured = _capture(mine)
            restored = EvaluationSnapshot(captured.inputs(), captured.provenance)
            assert restored.provenance == captured.provenance, name
            assert restored.content_id() == captured.content_id(), name
            for factors in (BASE, D120):
                assert _dump(evaluate_case(restored, factors)) == _dump(
                    evaluate_case(captured, factors)
                ), name
            assert restored.is_intact() and captured.is_intact()


def test_r1_the_data_of_one_mine_under_the_record_of_another_is_refused(
    evaluation_mines: Mines,
) -> None:
    """The review's reproduction. ``EvaluationSnapshot(l.inputs(), c2.provenance)``
    was accepted: ``scenario_id`` said C2, the data was L, ``verify()`` passed
    and ``is_intact()`` was true. Here: every pair of the six mines, both ways."""
    longhole, panel_lift = evaluation_mines["longhole"], evaluation_mines["cut_fill_v2"]
    with unchanged(longhole), unchanged(panel_lift):
        a, b = _capture(longhole), _capture(panel_lift)
        reference = _dump(evaluate_case(a, BASE)), _dump(evaluate_case(b, BASE))
        for inputs, record in ((a.inputs(), b.provenance), (b.inputs(), a.provenance)):
            named = " | ".join(_mix_refused(inputs, record))
            assert inputs.analysis.scenario.id in named and record.scenario_id in named
            for what in (
                "scenario id",
                "scenario.json revision",
                "network.json revision",
                "stopes.json revision",
                "timeline.json revision",
            ):
                assert what in named, (what, named)
        # each under its own record is what it was
        assert _dump(evaluate_case(a, BASE)) == reference[0]
        assert _dump(evaluate_case(b, BASE)) == reference[1]
        own = EvaluationSnapshot(a.inputs(), a.provenance)
        assert own.scenario_id == longhole.sid == own.inputs().analysis.scenario.id

    captured = {name: _capture(evaluation_mines[name]) for name in RECIPES}
    sources = {name: c.provenance.active_ramp_source for name, c in captured.items()}
    assert set(sources.values()) == {"LEGACY", "LAYOUT_V2"}, sources
    seen: set[str] = set()
    for data_of, held in captured.items():
        for record_of, other in captured.items():
            if data_of == record_of:
                continue
            named = " | ".join(_mix_refused(held.inputs(), other.provenance))
            assert "scenario id" in named, (data_of, record_of)
            if sources[data_of] != sources[record_of]:
                # a LEGACY ramp under the record of a LAYOUT_V2 mine, or the reverse
                assert "active ramp source" in named, (data_of, record_of, named)
                seen.add("source")
            elif sources[data_of] == "LEGACY":
                # the file revision the Effective Ramp contract stamped on it
                assert "decline_smoothed.json revision" in named, (data_of, record_of, named)
                seen.add("legacy revision")
    assert "source" in seen, sources


def test_r1_the_same_mine_with_one_thing_moved(evaluation_mines: Mines, tmp_path: Path) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "moved")
    try:
        service = AnalysisService(mine.store)
        a = service.capture_evaluation(mine.sid)
        base = _dump(evaluate_case(a, BASE))

        # 1. a REVISION only — the schedule file written again with its own
        #    bytes: the same content, another record
        _same_bytes_again(mine.derived / "timeline.json")
        b = service.capture_evaluation(mine.sid)
        assert b.content_id() == a.content_id() and b.provenance != a.provenance
        for inputs, record in ((a.inputs(), b.provenance), (b.inputs(), a.provenance)):
            (only,) = _mix_refused(inputs, record)
            assert "timeline.json" in only and "revision" in only, only
        #    … and the scenario document at another revision
        elsewhen = dataclasses.replace(b.provenance, scenario_revision="0" * 16)
        (only,) = _mix_refused(b.inputs(), elsewhen)
        assert "scenario.json revision" in only, only

        # 2. the assumptions — another CONTENT is refused …
        r = mine.client.put(mine.url("/analysis/economics-config"), json=_config_b())
        assert r.status_code == 200, r.text
        c = service.capture_evaluation(mine.sid)
        for inputs, record in ((b.inputs(), c.provenance), (c.inputs(), b.provenance)):
            (only,) = _mix_refused(inputs, record)
            assert "economics content revision" in only, only
        #    … the same content in a file written again is a FILE revision no
        #    input carries: recorded by the capture, not guessed by a snapshot
        _same_bytes_again(mine.root / "economics.json")
        d = service.capture_evaluation(mine.sid)
        pc, pd = c.provenance, d.provenance
        assert pd.economics_revision == pc.economics_revision == r.json()["revision"]
        assert pd.economics_file_revision != pc.economics_file_revision
        assert pd.fingerprint() != pc.fingerprint()
        assert EvaluationSnapshot(c.inputs(), pd).content_id() == c.content_id() == d.content_id()

        # 3. a derived artifact that is no longer there
        (mine.derived / "timeline.json").unlink()
        e = service.capture_evaluation(mine.sid)
        assert e.inputs().analysis.timeline is None
        (only,) = _mix_refused(d.inputs(), e.provenance)
        assert "timeline.json" in only and "absent" in only, only
        (only,) = _mix_refused(e.inputs(), d.provenance)
        assert "timeline.json" in only and "carry no" in only, only

        # every capture is still what it was under its own record
        assert _dump(evaluate_case(a, BASE)) == base and a.is_intact()
        for snapshot in (a, b, c, d, e):
            again = EvaluationSnapshot(snapshot.inputs(), snapshot.provenance)
            assert again.content_id() == snapshot.content_id()
    finally:
        mine.close()


def test_r1_a_restored_snapshot_evaluates_after_the_mine_is_gone(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "kept")
    captured = _capture(mine)
    kept_inputs, kept_record, kept_id = (
        captured.inputs(),
        captured.provenance,
        captured.content_id(),
    )
    reference = {label: _dump(evaluate_case(captured, _factors(label))) for label in BODIES}
    grid = _dump(evaluate_sensitivity(captured))
    del captured
    store, sid = mine.store, mine.sid
    mine.close()
    shutil.rmtree(tmp_path / "kept")
    assert not store.scenario_path(sid).exists()

    with Watch(reads=True) as watch:
        restored = EvaluationSnapshot(kept_inputs, kept_record)
        restored.verify()
        for _ in range(2):
            for label in BODIES:
                assert _dump(evaluate_case(restored, _factors(label))) == reference[label], label
        assert _dump(evaluate_sensitivity(restored)) == grid
        assert restored.content_id() == kept_id and restored.is_intact()
        assert restored.scenario_id == sid and restored.provenance == kept_record
    assert dict(watch.reads) == {} and dict(watch.writes) == {}

"""A2 (rule 236) — what an ``EvaluationSnapshot`` guarantees, on inputs built
in memory (the analysis support fixtures; no store, no file, FAST tier).

The same guarantees on real mines, the capture and the live requests are
``tests/test_evaluation_snapshot.py``.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import minegen.analysis.sensitivity as sensitivity_module
import minegen.services.scenario_service as scenario_service_module
from minegen.analysis.evaluation import (
    EvaluationProvenance,
    EvaluationSnapshot,
    ObservedFile,
    evaluate_case,
    evaluate_sensitivity,
)
from minegen.analysis.integrity import AnalysisSourceInconsistentError
from minegen.analysis.sensitivity import (
    DEFAULT_PERTURBATIONS_PCT,
    PARAMETERS,
    SensitivityInputs,
    WhatIfFactors,
    build_sensitivity,
    evaluate_what_if,
)
from minegen.core.models import SCENARIO_SCHEMA_VERSION, ScenarioCreate
from minegen.core.revision import file_revision
from minegen.services.artifact_errors import ReadSnapshotChangedError
from minegen.services.scenario_migration import UnsupportedSchemaVersionError
from minegen.services.scenario_service import (
    ScenarioNotFoundError,
    ScenarioStore,
    ScenarioUpgradeRequiredError,
)
from tests import analysis_support as fx
from tests.conftest import small_scenario
from tests.evaluation_support import as_version_1


def _inputs(**kw: Any) -> SensitivityInputs:
    return SensitivityInputs(
        analysis=fx.inputs(**kw),
        ramp_payload=None,
        levels_payload=None,
        accesses_payload=None,
        shafts_payload=None,
    )


def _provenance(**over: Any) -> EvaluationProvenance:
    base: dict[str, Any] = {
        "scenario_id": "in-memory",
        "scenario_revision": "scenario-rev",
        "arrays_revision": "arrays-rev",
        "world_record": ObservedFile("world.json", True, "world-rev"),
        "files": (
            ObservedFile("network.json", True, "net-rev"),
            ObservedFile("shafts.json", False, None),
            ObservedFile("stopes.json", True, "prod-rev"),
            ObservedFile("timeline.json", True, "tl-rev"),
        ),
        "economics_file_revision": "eco-file-rev",
        "economics_revision": "eco-rev",
        "world_generated": True,
        "active_ramp_source": "LEGACY",
    }
    base.update(over)
    return EvaluationProvenance(**base)


def _dump(model: Any) -> dict[str, Any]:
    out: dict[str, Any] = model.model_dump(mode="json", by_alias=True)
    return out


COSTLIER = WhatIfFactors(mining_cost=1.3, discount_rate=1.2)


# --------------------------------------------------------------------------- #
# A2-02 — the snapshot owns its data
# --------------------------------------------------------------------------- #
def _change_everything_nested(held: SensitivityInputs) -> None:
    """What a caller that still holds the objects could do to them: a field of
    a model inside a model, a list inside a raw document, a list of a typed
    model."""
    economics = held.analysis.economics
    assert economics is not None
    economics.development_costs.ramp_per_m *= 10.0
    economics.gross_revenue_per_mined_tonne = 0.0
    held.analysis.scenario.schedule.stoping_tonnes_per_day *= 3.0
    assert held.analysis.production is not None and held.analysis.timeline is not None
    held.analysis.production.raw["stopes"].pop()
    held.analysis.timeline.model.tasks.pop()


def test_a2_02_a_snapshot_built_from_objects_the_caller_keeps_shares_none_of_them() -> None:
    held = _inputs()
    snapshot = EvaluationSnapshot(held, _provenance())
    identifier = snapshot.content_id()
    before = {
        "base": _dump(evaluate_case(snapshot, WhatIfFactors())),
        "costlier": _dump(evaluate_case(snapshot, COSTLIER)),
        "grid": _dump(evaluate_sensitivity(snapshot)),
    }
    assert before["base"] == _dump(evaluate_what_if(_inputs(), WhatIfFactors()))

    _change_everything_nested(held)

    assert _dump(evaluate_case(snapshot, WhatIfFactors())) == before["base"]
    assert _dump(evaluate_case(snapshot, COSTLIER)) == before["costlier"]
    assert _dump(evaluate_sensitivity(snapshot)) == before["grid"]
    assert snapshot.is_intact() and snapshot.content_id() == identifier

    # THE TEETH. The same changes on objects that ARE shared change the
    # answer: `adopting` takes the objects over as they are (the capture's
    # ownership transfer), which is exactly what a shallow copy would amount
    # to here. A constructor that copied one level only would fail above.
    shared = _inputs()
    sharing = EvaluationSnapshot.adopting(dataclasses.replace(shared), _provenance())
    assert _dump(evaluate_case(sharing, COSTLIER)) == before["costlier"]
    economics = shared.analysis.economics
    assert economics is not None
    economics.development_costs.ramp_per_m *= 10.0
    assert _dump(evaluate_case(sharing, COSTLIER)) != before["costlier"]
    assert not sharing.is_intact() or sharing.content_id() != identifier
    # … and the sources that no longer agree with each other are refused by
    # the calculator itself when it is asked directly
    with pytest.raises(AnalysisSourceInconsistentError):
        evaluate_what_if(held, WhatIfFactors())


def test_a2_02_nothing_a_snapshot_hands_out_can_change_what_it_evaluates_next() -> None:
    snapshot = EvaluationSnapshot(_inputs(), _provenance())
    first = _dump(evaluate_case(snapshot, COSTLIER))
    identifier = snapshot.content_id()

    # 1. the inputs it hands out are a copy the caller owns
    handed = snapshot.inputs()
    _change_everything_nested(handed)
    assert _dump(evaluate_case(snapshot, COSTLIER)) == first
    again = snapshot.inputs()
    assert again is not handed and again.analysis is not handed.analysis
    assert again.analysis.economics == _inputs().analysis.economics
    assert again.analysis.production is not None
    assert again.analysis.production.raw == _inputs().analysis.production.raw  # type: ignore[union-attr]

    # 2. an outcome it returned, and the factors it was called with
    factors = WhatIfFactors(mining_cost=1.3, discount_rate=1.2)
    outcome = evaluate_case(snapshot, factors)
    kept = evaluate_case(snapshot, factors)
    assert outcome.factors is not factors and outcome.factors is not kept.factors
    assert outcome.planning_irr is not kept.planning_irr
    factors.mining_cost = 9.0
    outcome.factors.discount_rate = 7.0
    outcome.planning_npv = 0.0
    outcome.planning_irr.status = "DEFINED"
    outcome.status = "FAILED"
    assert _dump(kept) == first
    assert _dump(evaluate_case(snapshot, COSTLIER)) == first

    # 3. the sources and the grid are new objects on every read
    sources = snapshot.sources
    sources.scenario_revision = "someone else's"
    assert snapshot.sources.scenario_revision == "scenario-rev"
    grid = evaluate_sensitivity(snapshot)
    reference = _dump(grid)
    grid.cases.clear()
    grid.base.planning_npv = -1.0
    grid.perturbations_pct.append(99.0)
    assert _dump(evaluate_sensitivity(snapshot)) == reference

    assert snapshot.is_intact() and snapshot.content_id() == identifier


def test_a2_02_a_snapshot_is_fixed() -> None:
    snapshot = EvaluationSnapshot(_inputs(), _provenance())
    for name in ("_inputs", "_provenance", "_verified", "provenance", "anything"):
        with pytest.raises(AttributeError, match="fixed"):
            setattr(snapshot, name, None)
    with pytest.raises(AttributeError, match="fixed"):
        del snapshot._inputs
    assert not hasattr(snapshot, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        snapshot.provenance.scenario_revision = "moved"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        snapshot.provenance.files[0].revision = "moved"  # type: ignore[misc]
    assert isinstance(snapshot.provenance.files, tuple)
    # a copy of a fixed thing is the thing
    assert copy.copy(snapshot) is snapshot and copy.deepcopy(snapshot) is snapshot
    assert snapshot.scenario_id == "in-memory"
    assert "in-memory" in repr(snapshot) and "ramp" not in repr(snapshot)


# --------------------------------------------------------------------------- #
# the content identifier
# --------------------------------------------------------------------------- #
def _reordered(document: Any) -> Any:
    """The same JSON value with every object's keys written in reverse."""
    if isinstance(document, dict):
        return {k: _reordered(document[k]) for k in reversed(list(document))}
    if isinstance(document, list):
        return [_reordered(x) for x in document]
    return document


def test_the_content_id_is_what_an_evaluation_reads_and_nothing_else() -> None:
    scenario = fx.scenario()  # ONE document: a new scenario has a new id, which is content

    def identifier(inputs: SensitivityInputs, **provenance: Any) -> str:
        same_mine = dataclasses.replace(
            inputs, analysis=dataclasses.replace(inputs.analysis, scenario=scenario)
        )
        return EvaluationSnapshot(same_mine, _provenance(**provenance)).content_id()

    reference = identifier(_inputs())
    assert len(reference) == 64 and reference == identifier(_inputs())  # deterministic
    assert EvaluationSnapshot(_inputs(), _provenance()).content_id() != reference  # another id

    # where it came from is not content: other revisions, another mine id in
    # the record, the same content
    assert reference == identifier(
        _inputs(),
        scenario_id="elsewhere",
        scenario_revision="r2",
        economics_file_revision="f2",
        files=(),
    )
    moved = _inputs()
    renamed = dataclasses.replace(
        moved,
        analysis=dataclasses.replace(
            moved.analysis, scenario_revision="another", economics_revision="another"
        ),
    )
    assert identifier(renamed) == reference

    # the order a document's keys were written in is not content …
    assert identifier(_inputs(timeline=_reordered(fx.timeline_doc()))) == reference
    assert identifier(_inputs(stopes=_reordered(fx.stopes_doc()))) == reference
    # … the order of a task list is
    timeline = fx.timeline_doc()
    timeline["tasks"] = [timeline["tasks"][1], timeline["tasks"][0], *timeline["tasks"][2:]]
    assert identifier(_inputs(timeline=timeline)) != reference

    # a value, and what is not there
    config = fx.config_doc()
    config["annualDiscountRate"] = 0.1000001
    assert identifier(_inputs(config=config)) != reference
    assert identifier(_inputs(with_timeline=False)) != reference
    assert identifier(_inputs(world_generated=False)) != reference
    with_ramp = dataclasses.replace(_inputs(), ramp_payload={})
    assert identifier(with_ramp) != reference  # an empty document is not an absent one
    unconfigured = dataclasses.replace(_inputs(), analysis=fx.inputs_without_config())
    assert identifier(unconfigured) != reference


def test_the_content_id_leaves_out_where_the_ramp_was_read_from_and_never_raises() -> None:
    scenario = fx.scenario()

    def identifier(ramp: dict[str, Any] | None) -> str:
        base = _inputs()
        inputs = dataclasses.replace(
            base,
            analysis=dataclasses.replace(base.analysis, scenario=scenario),
            ramp_payload=ramp,
        )
        return EvaluationSnapshot(inputs, _provenance()).content_id()

    segments = [{"effectiveCenterline": {"points": [[0.0, 0.0, 0.0], [10.0, 0.0, -1.0]]}}]
    stamped = {"segments": segments, "activeSource": "LEGACY", "sourceRevision": "rev-monday"}
    # the stat revision the Effective Ramp contract stamps on the document is
    # where it came from: the same ramp read from a file written again
    assert identifier(stamped) == identifier({**stamped, "sourceRevision": "rev-tuesday"})
    assert identifier(stamped) == identifier({"segments": segments, "activeSource": "LEGACY"})
    # what the reschedule reads is content
    moved = [{"effectiveCenterline": {"points": [[0.0, 0.0, 0.0], [10.0, 0.0, -1.5]]}}]
    assert identifier({**stamped, "segments": moved}) != identifier(stamped)
    assert identifier({**stamped, "activeSource": "LAYOUT_V2"}) != identifier(stamped)
    assert identifier(None) != identifier({})
    # a key of that name deeper in the document is the document's own
    nested = {**stamped, "segments": [{**segments[0], "sourceRevision": "a"}]}
    assert identifier(nested) != identifier(stamped)
    # an identifier is total: a non-finite literal a foreign file may carry
    # (json.loads accepts it) is written as its token, deterministically
    odd = {**stamped, "totals": {"length": float("nan"), "depth": float("inf")}}
    assert identifier(odd) == identifier(odd) != identifier(stamped)


def test_a_snapshot_is_built_once_and_stays_in_its_process() -> None:
    files = [ObservedFile("network.json", True, "net-rev")]
    provenance = dataclasses.replace(_provenance(), files=files)  # type: ignore[arg-type]
    snapshot = EvaluationSnapshot(_inputs(), provenance)
    # the record is immutable whatever sequence it was built with
    assert snapshot.provenance.files == (ObservedFile("network.json", True, "net-rev"),)
    files.append(ObservedFile("stopes.json", False, None))
    assert len(snapshot.provenance.files) == 1
    # it is not serialized — said, instead of a lock that cannot be pickled
    import pickle

    with pytest.raises(TypeError, match=r"not serialized.*persist inputs\(\) and provenance"):
        pickle.dumps(snapshot)
    assert copy.deepcopy([snapshot])[0] is snapshot  # a fixed thing is not copied either

    # the outcome records the explicit fields of the request, as it always did
    asked = WhatIfFactors(mining_cost=1.3)
    outcome = evaluate_case(snapshot, asked)
    assert outcome.factors.model_fields_set == asked.model_fields_set == {"mining_cost"}
    assert evaluate_case(snapshot, WhatIfFactors()).factors.model_fields_set == set()
    assert outcome.factors == asked and outcome.factors is not asked


# --------------------------------------------------------------------------- #
# A2-07 — the read a capture uses: ``ScenarioStore.read_bound``
# --------------------------------------------------------------------------- #
def _store_with_one_scenario(tmp_path: Path) -> tuple[ScenarioStore, str]:
    store = ScenarioStore(tmp_path / "scenarios")
    document = small_scenario().model_dump(exclude={"id", "schema_version"})
    return store, store.create(ScenarioCreate.model_validate(document)).id


def test_a2_07_read_bound_is_the_bound_document_and_never_a_write(tmp_path: Path) -> None:
    store, sid = _store_with_one_scenario(tmp_path)
    path = store.scenario_path(sid)
    document, revision = store.read_bound(sid)
    assert revision == file_revision(path)
    assert (document, revision) == store.get_bound(sid)

    # nothing there: not found — decided before a lock exists for the id
    with pytest.raises(ScenarioNotFoundError):
        store.read_bound("nobody")
    assert "nobody" not in store._locks and not (store.root / "nobody").exists()
    # a directory where the document should be: not found, as ``get`` answers
    (store.root / "odd" / "scenario.json").mkdir(parents=True)
    for read in (store.read_bound, store.get):
        with pytest.raises(ScenarioNotFoundError):
            read("odd")
    assert "odd" not in store._locks

    # an older document: refused, bytes and modification time untouched
    current = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(as_version_1(current)), encoding="utf-8")
    before = (
        path.read_bytes(),
        path.stat().st_mtime_ns,
        sorted(p.name for p in path.parent.iterdir()),
    )
    with pytest.raises(ScenarioUpgradeRequiredError) as refused:
        store.read_bound(sid)
    assert (refused.value.found_version, refused.value.demo) == (1, False)
    assert "open the scenario through the application once" in str(refused.value)
    assert before == (
        path.read_bytes(),
        path.stat().st_mtime_ns,
        sorted(p.name for p in path.parent.iterdir()),
    )

    # the same older document as a demo: nobody migrates a demo — re-bake it
    demo_root = tmp_path / "demos"
    shutil.copytree(path.parent, demo_root / sid)
    demos = ScenarioStore(tmp_path / "saved", demo_root=demo_root)
    assert demos.is_demo(sid)
    with pytest.raises(ScenarioUpgradeRequiredError, match="re-bake the demo") as refused:
        demos.read_bound(sid)
    assert refused.value.demo is True and "through the application" not in str(refused.value)
    # a NEWER document is unsupported for a saved scenario and for a demo
    newer = json.dumps({**current, "schemaVersion": SCENARIO_SCHEMA_VERSION + 1})
    for owner, file in ((store, path), (demos, demo_root / sid / "scenario.json")):
        file.write_text(newer, encoding="utf-8")
        with pytest.raises(UnsupportedSchemaVersionError):
            owner.read_bound(sid)
        assert file.read_text(encoding="utf-8") == newer


def test_a2_07_read_bound_binds_the_bytes_it_parsed_to_the_revision_it_returns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, sid = _store_with_one_scenario(tmp_path)
    path = store.scenario_path(sid)
    real = scenario_service_module.file_revision
    script: list[str | None] = []

    def scripted(target: Path) -> str | None:
        return script.pop(0) if script and target == path else real(target)

    monkeypatch.setattr(scenario_service_module, "file_revision", scripted)
    # the document was replaced between the stat and the read: read again
    script[:] = ["a-revision-that-is-gone"]
    document, revision = store.read_bound(sid)
    assert revision == real(path) and document.id == sid and script == []
    # … and when it never holds still, no document is returned
    script[:] = ["r1", "r2", "r3", "r4", "r5", "r6"]
    with pytest.raises(ReadSnapshotChangedError, match="kept changing during the read"):
        store.read_bound(sid)
    assert script == []  # three attempts, a stat before and after each read
    # gone at the stat although it was there a moment before: read again
    script[:] = [None]
    document, revision = store.read_bound(sid)
    assert revision == real(path) and document.id == sid and script == []


def test_the_provenance_records_every_observed_file_and_its_fingerprint_moves_with_each() -> None:
    reference = _provenance().fingerprint()
    assert _provenance().fingerprint() == reference
    for change in (
        {"scenario_revision": "r2"},
        {"arrays_revision": None},
        {"world_record": ObservedFile("world.json", True, "w2")},
        {"world_record": ObservedFile("world.json", False, None)},
        {"economics_file_revision": "f2"},  # the same assumptions written again
        {"economics_file_revision": None},
        {
            "files": (
                ObservedFile("network.json", True, "net-rev"),
                ObservedFile("shafts.json", True, "new"),  # an optional file appeared
                ObservedFile("stopes.json", True, "prod-rev"),
                ObservedFile("timeline.json", True, "tl-rev"),
            )
        },
        {
            "files": (
                ObservedFile("network.json", True, "net-rev"),
                ObservedFile("shafts.json", False, None),
                ObservedFile("stopes.json", True, "prod-rev"),
                ObservedFile("timeline.json", False, None),  # one was removed
            )
        },
    ):
        assert _provenance(**change).fingerprint() != reference, change
    # the content revision of the assumptions is recorded, and is not what
    # "moved" means: the same content in a file written again has moved
    assert _provenance(economics_revision="other").fingerprint() == reference


# --------------------------------------------------------------------------- #
# A2-03 / A2-09 / A2-10 — order, threads, a failure in between, input checks
# --------------------------------------------------------------------------- #
CASES: dict[str, WhatIfFactors] = {
    "base": WhatIfFactors(),
    "revenue": WhatIfFactors(gross_revenue_per_mined_tonne=0.8),
    "costs": WhatIfFactors(development_cost=1.5, processing_cost=0.5, backfill_cost=2.0),
    "capital": WhatIfFactors(initial_capital=3.0),
    "discount": WhatIfFactors(discount_rate=1.2),
    "schedule": WhatIfFactors(development_rate=1.2),  # no centerlines here: NOT_AVAILABLE
}


def test_a2_03_order_threads_and_another_mine_do_not_change_an_answer() -> None:
    one = EvaluationSnapshot(_inputs(), _provenance())
    config = fx.config_doc()
    config["grossRevenuePerMinedTonne"] = 9.0
    other = EvaluationSnapshot(_inputs(config=config), _provenance(scenario_id="other"))
    bare = EvaluationSnapshot(
        dataclasses.replace(_inputs(), analysis=fx.inputs_without_config()),
        _provenance(scenario_id="bare", economics_revision=None, economics_file_revision=None),
    )
    snapshots = {"one": one, "other": other, "bare": bare}
    forward = {
        (s, c): _dump(evaluate_case(snapshot, CASES[c]))
        for s, snapshot in snapshots.items()
        for c in CASES
    }
    backward = {
        (s, c): _dump(evaluate_case(snapshots[s], CASES[c]))
        for s in reversed(list(snapshots))
        for c in reversed(list(CASES))
    }
    assert backward == forward
    jobs = [(s, c) for _ in range(4) for s in snapshots for c in CASES]
    with ThreadPoolExecutor(max_workers=8) as pool:
        threaded = list(
            pool.map(lambda j: _dump(evaluate_case(snapshots[j[0]], CASES[j[1]])), jobs)
        )
    assert all(got == forward[job] for job, got in zip(jobs, threaded, strict=True))

    # the mines did not mix: another revenue, and no assumptions at all
    assert forward[("one", "base")]["planningNpv"] != forward[("other", "base")]["planningNpv"]
    assert forward[("bare", "base")]["planningNpv"] is None
    assert forward[("bare", "base")]["reason"] == "Planning economics is not configured."
    assert forward[("bare", "base")]["planningIrr"]["status"] == "NOT_CONFIGURED"
    assert forward[("one", "base")]["reason"] is None
    assert forward[("one", "schedule")]["status"] == "NOT_AVAILABLE"
    assert all(snapshot.is_intact() for snapshot in snapshots.values())


def test_a2_03_a_case_that_fails_changes_nothing_for_the_next() -> None:
    snapshot = EvaluationSnapshot(_inputs(), _provenance())
    reference = _dump(evaluate_case(snapshot, COSTLIER))
    smuggled = WhatIfFactors()
    smuggled.development_rate = 0.0  # assignment is not validated by the model
    with pytest.raises(ValidationError):
        evaluate_case(snapshot, smuggled)
    with pytest.raises(ValueError, match="non-zero percentages"):
        evaluate_sensitivity(snapshot, (10.0, 0.0))
    assert _dump(evaluate_case(snapshot, COSTLIER)) == reference

    # sources that contradict each other raise on EVERY evaluation — the
    # failure is not remembered as a result, and not hidden as "not available"
    timeline = fx.timeline_doc()
    timeline["tasks"].pop()
    broken = EvaluationSnapshot(_inputs(timeline=timeline), _provenance(scenario_id="broken"))
    for _ in range(2):
        with pytest.raises(AnalysisSourceInconsistentError):
            evaluate_case(broken, WhatIfFactors())
        with pytest.raises(AnalysisSourceInconsistentError):
            broken.verify()
    assert _dump(evaluate_case(snapshot, COSTLIER)) == reference
    snapshot.verify()


def test_a2_09_factors_and_perturbations_are_checked_on_entry() -> None:
    snapshot = EvaluationSnapshot(_inputs(), _provenance())
    for field, value in (
        ("mining_rate", 0.0),
        ("mining_rate", -1.0),
        ("discount_rate", 10.5),
        ("initial_capital", float("nan")),
        ("initial_capital", float("inf")),
    ):
        factors = WhatIfFactors()
        setattr(factors, field, value)
        with pytest.raises(ValidationError):
            evaluate_case(snapshot, factors)
    with pytest.raises(ValidationError):
        WhatIfFactors.model_validate({"concurrency": 2})  # not a factor
    assert evaluate_case(snapshot, WhatIfFactors(discount_rate=10.0)).status == "AVAILABLE"
    for bad in ((0.0,), (-99.5,), (900.5,), (float("nan"),), (float("inf"),), (10.0, 0.0)):
        with pytest.raises(ValueError, match="non-zero percentages"):
            evaluate_sensitivity(snapshot, bad)
    edges = evaluate_sensitivity(snapshot, (-99.0, 900.0))
    assert [c.factor for c in edges.cases[:2]] == pytest.approx([0.01, 10.0])
    assert len(edges.cases) == 2 * len(PARAMETERS)
    # no perturbations given is the declared default; nothing is de-duplicated
    assert evaluate_sensitivity(snapshot, ()).perturbations_pct == list(DEFAULT_PERTURBATIONS_PCT)
    assert len(evaluate_sensitivity(snapshot, (5.0, -5.0, 5.0)).cases) == 3 * len(PARAMETERS)


def test_a2_09_the_grid_is_the_single_case_calculator_on_one_verified_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"verified_base": 0}
    real = sensitivity_module.verified_base

    def counted(inputs: SensitivityInputs) -> Any:
        calls["verified_base"] += 1
        return real(inputs)

    monkeypatch.setattr(sensitivity_module, "verified_base", counted)
    import minegen.analysis.evaluation as evaluation_module

    monkeypatch.setattr(evaluation_module, "verified_base", counted)

    held = _inputs()
    snapshot = EvaluationSnapshot(held, _provenance())
    grid = evaluate_sensitivity(snapshot)
    for factors in CASES.values():
        evaluate_case(snapshot, factors)
    assert calls["verified_base"] == 1  # the base and 54 cases and 6 more: once

    # the same grid the existing calculator builds from the same inputs, and
    # each case of it the single-case answer with the plain differences
    assert _dump(grid) == _dump(build_sensitivity(_inputs()))
    assert calls["verified_base"] == 2  # … which verifies once per grid too
    assert [c.perturbation_pct for c in grid.cases[:6]] == list(DEFAULT_PERTURBATIONS_PCT)
    assert [c.parameter for c in grid.cases[::6]] == [key for key, _label, _kind in PARAMETERS]
    assert grid.sources == snapshot.sources
    base = evaluate_case(snapshot, WhatIfFactors())
    assert _dump(grid.base) == _dump(base)
    for case in grid.cases:
        single = evaluate_case(snapshot, WhatIfFactors(**{case.parameter: case.factor}))
        assert (single.npv_delta, single.mine_duration_delta_days) == (None, None)
        expected = _dump(single)
        for delta, value in (
            ("npvDelta", "planningNpv"),
            ("mineDurationDeltaDays", "mineDurationDays"),
            ("firstProductionDeltaDays", "firstProductionDay"),
        ):
            both = expected[value] is not None and _dump(base)[value] is not None
            expected[delta] = expected[value] - _dump(base)[value] if both else None
        assert _dump(case.outcome) == expected

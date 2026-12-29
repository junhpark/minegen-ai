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

import minegen.analysis.evaluation as evaluation_module
import minegen.analysis.sensitivity as sensitivity_module
import minegen.services.scenario_service as scenario_service_module
from minegen.analysis.economics import config_revision
from minegen.analysis.evaluation import (
    EvaluationProvenance,
    EvaluationProvenanceMismatchError,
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
from tests.evaluation_support import Watch, as_version_1


def _inputs(**kw: Any) -> SensitivityInputs:
    """Inputs as a capture hands them over. The support fixture names a
    placeholder for the content revision of the assumptions; an input set
    carries the revision OF the configuration it holds."""
    analysis = fx.inputs(**kw)
    economics = analysis.economics
    return SensitivityInputs(
        analysis=dataclasses.replace(
            analysis,
            economics_revision=None if economics is None else config_revision(economics),
        ),
        ramp_payload=None,
        levels_payload=None,
        accesses_payload=None,
        shafts_payload=None,
    )


def _bare(inputs: SensitivityInputs) -> SensitivityInputs:
    """The same mine without assumptions."""
    return dataclasses.replace(
        inputs,
        analysis=dataclasses.replace(inputs.analysis, economics=None, economics_revision=None),
    )


LEGACY_RAMP = "decline_smoothed.json"
SELECTED_RAMP = "layout_v2_selected.json"


def _record(inputs: SensitivityInputs, **over: Any) -> EvaluationProvenance:
    """The provenance a capture of ``inputs`` records: every file the inputs
    were read from, at the revision the inputs carry, and the files nothing
    was read from as absent."""
    a = inputs.analysis
    ramp = inputs.ramp_payload
    source = None if not a.world_generated else "LEGACY" if ramp is None else ramp["activeSource"]
    owning = LEGACY_RAMP if source == "LEGACY" else SELECTED_RAMP
    observed: dict[str, str | None] = {
        "network.json": None if a.network is None else a.network.revision,
        "stopes.json": None if a.production is None else a.production.revision,
        "timeline.json": None if a.timeline is None else a.timeline.revision,
        LEGACY_RAMP: None,
        SELECTED_RAMP: None,
        "levels.json": None if inputs.levels_payload is None else "levels-rev",
        "level_accesses.json": None if inputs.accesses_payload is None else "accesses-rev",
        "shafts.json": None if inputs.shafts_payload is None else "shafts-rev",
        "ramp_source.json": None,
        "layout_v2.json": None,
    }
    if ramp is not None:
        observed[owning] = ramp["sourceRevision"] if source == "LEGACY" else "selected-rev"
    base: dict[str, Any] = {
        "scenario_id": a.scenario.id,
        "scenario_revision": a.scenario_revision,
        "arrays_revision": "arrays-rev" if a.world_generated else None,
        "world_record": ObservedFile("world.json", a.world_generated, "world-rev"),
        "files": tuple(
            ObservedFile(name, revision is not None, revision)
            for name, revision in sorted(observed.items())
        ),
        "economics_file_revision": None if a.economics is None else "eco-file-rev",
        "economics_revision": a.economics_revision,
        "world_generated": a.world_generated,
        "active_ramp_source": source,
    }
    base.update(over)
    return EvaluationProvenance(**base)


def _snapshot(inputs: SensitivityInputs | None = None) -> EvaluationSnapshot:
    held = _inputs() if inputs is None else inputs
    return EvaluationSnapshot(held, _record(held))


def _provenance(**over: Any) -> EvaluationProvenance:
    """A record with placeholder values — for what a record IS (its
    fingerprint); a snapshot takes the record of its inputs, ``_record``."""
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
    snapshot = EvaluationSnapshot(held, _record(held))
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
    sharing = EvaluationSnapshot.adopting(dataclasses.replace(shared), _record(shared))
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
    snapshot = _snapshot()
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
    snapshot = _snapshot()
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
    held = snapshot.inputs().analysis.scenario.id
    assert snapshot.scenario_id == held
    assert held in repr(snapshot) and "ramp" not in repr(snapshot)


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

    def same_mine(inputs: SensitivityInputs) -> SensitivityInputs:
        return dataclasses.replace(
            inputs, analysis=dataclasses.replace(inputs.analysis, scenario=scenario)
        )

    def identifier(inputs: SensitivityInputs, **record: Any) -> str:
        held = same_mine(inputs)
        return EvaluationSnapshot(held, _record(held, **record)).content_id()

    reference = identifier(_inputs())
    assert len(reference) == 64 and reference == identifier(_inputs())  # deterministic
    assert _snapshot().content_id() != reference  # another id

    # where it came from is not content. What only the record knows …
    assert reference == identifier(
        _inputs(),
        arrays_revision="a2",
        world_record=ObservedFile("world.json", True, "w2"),
        economics_file_revision="f2",
    )
    # … and every revision the inputs carry, moved in the inputs AND in the
    # record of them: the same documents read from files written again
    moved = _inputs()
    a = moved.analysis
    assert a.network is not None and a.production is not None and a.timeline is not None
    renamed = dataclasses.replace(
        moved,
        analysis=dataclasses.replace(
            a,
            scenario_revision="another",
            network=dataclasses.replace(a.network, revision="net-2"),
            production=dataclasses.replace(a.production, revision="prod-2"),
            timeline=dataclasses.replace(a.timeline, revision="tl-2"),
        ),
    )
    assert _record(same_mine(renamed)) != _record(same_mine(moved))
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
    with_ramp = dataclasses.replace(_inputs(), ramp_payload={**_legacy_ramp(), "segments": []})
    assert identifier(with_ramp) != reference  # an empty ramp is not an absent one
    assert identifier(_bare(_inputs())) != reference


def test_the_content_id_leaves_out_where_the_ramp_was_read_from_and_never_raises() -> None:
    scenario = fx.scenario()

    def on(ramp: dict[str, Any] | None) -> SensitivityInputs:
        base = _inputs()
        return dataclasses.replace(
            base,
            analysis=dataclasses.replace(base.analysis, scenario=scenario),
            ramp_payload=ramp,
        )

    def identifier(ramp: dict[str, Any] | None) -> str:
        return _snapshot(on(ramp)).content_id()

    stamped = _legacy_ramp("rev-monday")
    segments = stamped["segments"]
    # the stat revision the Effective Ramp contract stamps on the document is
    # where it came from: the same ramp read from a file written again
    assert identifier(stamped) == identifier({**stamped, "sourceRevision": "rev-tuesday"})
    # … and the key itself is no content (a document without it is no
    # captured ramp — a snapshot refuses it — so the identifier is asked)
    unstamped = {k: v for k, v in stamped.items() if k != "sourceRevision"}
    assert evaluation_module._content_id(on(unstamped)) == identifier(stamped)
    (only,) = _refused(on(unstamped), _record(on(stamped)))
    assert "decline_smoothed.json revision" in only
    # what the reschedule reads is content
    moved = [{"effectiveCenterline": {"points": [[0.0, 0.0, 0.0], [10.0, 0.0, -1.5]]}}]
    assert identifier({**stamped, "segments": moved}) != identifier(stamped)
    assert identifier({**_selected_ramp(), "segments": segments}) != identifier(stamped)
    assert identifier(None) != identifier({**stamped, "segments": []})
    # a key of that name deeper in the document is the document's own
    nested = {**stamped, "segments": [{**segments[0], "sourceRevision": "a"}]}
    assert identifier(nested) != identifier(stamped)
    # an identifier is total: a non-finite literal a foreign file may carry
    # (json.loads accepts it) is written as its token, deterministically
    odd = {**stamped, "totals": {"length": float("nan"), "depth": float("inf")}}
    assert identifier(odd) == identifier(odd) != identifier(stamped)


def test_a_snapshot_is_built_once_and_stays_in_its_process() -> None:
    held = _inputs()
    files = list(_record(held).files)
    provenance = dataclasses.replace(_record(held), files=files)  # type: ignore[arg-type]
    snapshot = EvaluationSnapshot(held, provenance)
    # the record is immutable whatever sequence it was built with
    assert snapshot.provenance.files == tuple(files) == _record(held).files
    files.append(ObservedFile("sensors.json", False, None))
    assert len(snapshot.provenance.files) == len(files) - 1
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
    one = _snapshot()
    config = fx.config_doc()
    config["grossRevenuePerMinedTonne"] = 9.0
    other = _snapshot(_inputs(config=config))
    bare = _snapshot(_bare(_inputs()))
    assert len({one.scenario_id, other.scenario_id, bare.scenario_id}) == 3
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
    snapshot = _snapshot()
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
    broken = _snapshot(_inputs(timeline=timeline))
    for _ in range(2):
        with pytest.raises(AnalysisSourceInconsistentError):
            evaluate_case(broken, WhatIfFactors())
        with pytest.raises(AnalysisSourceInconsistentError):
            broken.verify()
    assert _dump(evaluate_case(snapshot, COSTLIER)) == reference
    snapshot.verify()


def test_a2_09_factors_and_perturbations_are_checked_on_entry() -> None:
    snapshot = _snapshot()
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
    monkeypatch.setattr(evaluation_module, "verified_base", counted)

    held = _inputs()
    snapshot = EvaluationSnapshot(held, _record(held))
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


# --------------------------------------------------------------------------- #
# R1 (PR #68 review) — a provenance is the record of THESE inputs, or there is
# no snapshot. Both construction paths; before any evaluation; from memory.
# --------------------------------------------------------------------------- #
def _with_file(record: EvaluationProvenance, name: str, revision: str | None) -> Any:
    """The record with ONE file observed differently (``None`` = absent)."""
    return dataclasses.replace(
        record,
        files=tuple(
            ObservedFile(name, revision is not None, revision) if f.name == name else f
            for f in record.files
        ),
    )


def _without_record_of(record: EvaluationProvenance, name: str) -> EvaluationProvenance:
    return dataclasses.replace(record, files=tuple(f for f in record.files if f.name != name))


def _legacy_ramp(revision: str = "ramp-rev") -> dict[str, Any]:
    return {
        "segments": [{"effectiveCenterline": {"points": [[0.0, 0.0, 0.0], [10.0, 0.0, -1.0]]}}],
        "owningArtifact": LEGACY_RAMP,
        "activeSource": "LEGACY",
        "sourceRevision": revision,
    }


def _selected_ramp() -> dict[str, Any]:
    return {
        "segments": [{"effectiveCenterline": {"points": [[0.0, 0.0, 0.0], [10.0, 0.0, -1.0]]}}],
        "owningArtifact": SELECTED_RAMP,
        "activeSource": "LAYOUT_V2",
        "sourceRevision": "the catalogue's, not this file's",
    }


BUILDERS = {"constructor": EvaluationSnapshot, "adopting": EvaluationSnapshot.adopting}


def _refused(
    inputs: SensitivityInputs, provenance: EvaluationProvenance, *, by: str = "constructor"
) -> tuple[str, ...]:
    """The mismatches a refusal names — and that NOTHING was read or computed
    to find them: no file, no consistency check of the analysis, no case."""
    computed: list[str] = []
    real_base, real_case = evaluation_module.verified_base, evaluation_module.evaluate_what_if
    evaluation_module.verified_base = lambda *a, **k: computed.append("base")  # type: ignore[assignment]
    evaluation_module.evaluate_what_if = lambda *a, **k: computed.append("case")  # type: ignore[assignment]
    try:
        with Watch(reads=True) as watch, pytest.raises(ValueError) as refused:
            BUILDERS[by](inputs, provenance)
    finally:
        evaluation_module.verified_base = real_base
        evaluation_module.evaluate_what_if = real_case
    assert computed == [] and dict(watch.reads) == {} and dict(watch.writes) == {}
    assert type(refused.value) is EvaluationProvenanceMismatchError
    assert refused.value.mismatches and all(
        m in str(refused.value) for m in refused.value.mismatches
    )
    return refused.value.mismatches


@pytest.mark.parametrize("by", sorted(BUILDERS))
def test_r1_the_record_of_the_same_data_restores_the_snapshot(by: str) -> None:
    held = _inputs()
    captured = BUILDERS[by](held, _record(held))
    reference = {
        "base": _dump(evaluate_case(captured, WhatIfFactors())),
        "costlier": _dump(evaluate_case(captured, COSTLIER)),
        "grid": _dump(evaluate_sensitivity(captured, (10.0, -10.0))),
    }
    # what a caller would keep, and a snapshot built from it again
    kept_inputs, kept_record = captured.inputs(), captured.provenance
    restored = BUILDERS[by](kept_inputs, kept_record)
    assert restored is not captured and restored.provenance == captured.provenance
    assert restored.content_id() == captured.content_id()
    for _ in range(2):
        assert _dump(evaluate_case(restored, WhatIfFactors())) == reference["base"]
        assert _dump(evaluate_case(restored, COSTLIER)) == reference["costlier"]
        assert _dump(evaluate_sensitivity(restored, (10.0, -10.0))) == reference["grid"]
    assert restored.is_intact() and captured.is_intact()
    # every shape of inputs a capture hands over is the record of itself
    for shaped in (
        _inputs(world_generated=False, with_network=False, with_stopes=False, with_timeline=False),
        _inputs(with_timeline=False),
        _bare(_inputs()),
        dataclasses.replace(_inputs(), ramp_payload=_legacy_ramp(), levels_payload={"levels": []}),
        dataclasses.replace(
            _inputs(),
            ramp_payload=_selected_ramp(),
            levels_payload={"levels": []},
            accesses_payload={"accesses": []},
            shafts_payload={"shafts": []},
        ),
    ):
        assert BUILDERS[by](shaped, _record(shaped)).provenance == _record(shaped)


@pytest.mark.parametrize("by", sorted(BUILDERS))
def test_r1_the_inputs_of_one_mine_with_the_record_of_another_are_refused(by: str) -> None:
    """The review's reproduction: ``EvaluationSnapshot(a.inputs(), b.provenance)``
    was accepted, showed B's id over A's data and passed ``verify()``."""
    config = fx.config_doc()
    config["grossRevenuePerMinedTonne"] = 9.0
    a, b = _inputs(), _inputs(config=config, with_timeline=False)
    assert a.analysis.scenario.id != b.analysis.scenario.id
    one, other = BUILDERS[by](a, _record(a)), BUILDERS[by](b, _record(b))

    for inputs, record in ((one.inputs(), other.provenance), (other.inputs(), one.provenance)):
        mismatches = _refused(inputs, record, by=by)
        named = " | ".join(mismatches)
        assert "scenario id" in named and "economics content revision" in named
        assert "timeline.json" in named
        assert inputs.analysis.scenario.id in named and record.scenario_id in named
    # each with its own record is what it was
    assert BUILDERS[by](one.inputs(), one.provenance).content_id() == one.content_id()
    assert BUILDERS[by](other.inputs(), other.provenance).content_id() == other.content_id()


def _record_changes() -> dict[str, tuple[Any, str]]:
    """ONE thing of the record that the inputs contradict → what is named."""
    return {
        "scenario id": (
            lambda r: dataclasses.replace(r, scenario_id="another-mine"),
            "scenario id",
        ),
        "scenario revision": (
            lambda r: dataclasses.replace(r, scenario_revision="scenario-rev-2"),
            "scenario.json revision",
        ),
        "world generated": (
            lambda r: dataclasses.replace(r, world_generated=False),
            "world generated",
        ),
        "economics content": (
            lambda r: dataclasses.replace(r, economics_revision="0" * 64),
            "economics content revision",
        ),
        "economics without a file": (
            lambda r: dataclasses.replace(r, economics_file_revision=None),
            "economics.json",
        ),
        "network revision": (lambda r: _with_file(r, "network.json", "net-2"), "network.json"),
        "production revision": (lambda r: _with_file(r, "stopes.json", "prod-2"), "stopes.json"),
        "timeline revision": (lambda r: _with_file(r, "timeline.json", "tl-2"), "timeline.json"),
        "timeline absent": (lambda r: _with_file(r, "timeline.json", None), "timeline.json"),
        "timeline not observed": (
            lambda r: _without_record_of(r, "timeline.json"),
            "timeline.json",
        ),
        "ramp source": (
            lambda r: dataclasses.replace(r, active_ramp_source="LAYOUT_V2"),
            "active ramp source",
        ),
        "ramp revision": (lambda r: _with_file(r, LEGACY_RAMP, "ramp-2"), LEGACY_RAMP),
        "ramp absent": (lambda r: _with_file(r, LEGACY_RAMP, None), LEGACY_RAMP),
        "levels absent": (lambda r: _with_file(r, "levels.json", None), "levels.json"),
        "shafts present": (lambda r: _with_file(r, "shafts.json", "shafts-2"), "shafts.json"),
    }


@pytest.mark.parametrize("by", sorted(BUILDERS))
@pytest.mark.parametrize("change", sorted(_record_changes()))
def test_r1_one_thing_that_differs_is_refused_and_named(change: str, by: str) -> None:
    inputs = dataclasses.replace(
        _inputs(), ramp_payload=_legacy_ramp(), levels_payload={"levels": []}
    )
    record = _record(inputs)
    BUILDERS[by](inputs, record)  # the record of these inputs is accepted
    alter, named = _record_changes()[change]
    mismatches = _refused(inputs, alter(record), by=by)
    assert len(mismatches) == 1 and named in mismatches[0], mismatches
    # … and the same difference seen from the other side: inputs that moved
    # under a record that did not
    if change == "economics content":
        config = fx.config_doc()
        config["annualDiscountRate"] = 0.1000001
        moved = dataclasses.replace(
            _inputs(config=config),
            ramp_payload=inputs.ramp_payload,
            levels_payload=inputs.levels_payload,
        )
        moved = dataclasses.replace(
            moved, analysis=dataclasses.replace(moved.analysis, scenario=inputs.analysis.scenario)
        )
        (only,) = _refused(moved, record, by=by)
        assert "economics content revision" in only


@pytest.mark.parametrize("by", sorted(BUILDERS))
def test_r1_assumptions_that_are_not_in_the_record_at_all(by: str) -> None:
    inputs = _inputs()
    unrecorded = dataclasses.replace(
        _record(inputs), economics_revision=None, economics_file_revision=None
    )
    mismatches = _refused(inputs, unrecorded, by=by)
    assert len(mismatches) == 2 and all("economics" in m for m in mismatches), mismatches
    # and the other way: a record of assumptions the inputs do not carry
    bare = _bare(inputs)
    configured = dataclasses.replace(
        _record(bare), economics_revision="2" * 64, economics_file_revision="eco-file-rev"
    )
    mismatches = _refused(bare, configured, by=by)
    assert len(mismatches) == 2 and all("economics" in m for m in mismatches), mismatches


def test_r1_what_the_inputs_carry_and_what_they_do_not() -> None:
    """The other direction of every presence: a document in the inputs that
    no observed file accounts for, and an observed file the capture would
    have read that the inputs do not carry."""
    bare = _inputs(with_timeline=False)
    record = _record(bare)
    for name in ("timeline.json", LEGACY_RAMP, "levels.json", "shafts.json"):
        (only,) = _refused(bare, _with_file(record, name, "there"))
        assert name in only and "carry no" in only, only
    # the level accesses are read for a LAYOUT_V2 ramp only: a file beside a
    # LEGACY ramp is not something the inputs could carry
    EvaluationSnapshot(bare, _with_file(record, "level_accesses.json", "there"))
    layout = dataclasses.replace(_inputs(), ramp_payload=_selected_ramp())
    (only,) = _refused(layout, _with_file(_record(layout), "level_accesses.json", "there"))
    assert "level_accesses.json" in only
    (only,) = _refused(layout, _with_file(_record(layout), SELECTED_RAMP, None))
    assert SELECTED_RAMP in only
    # a document the record cannot account for
    for field, name in (
        ("levels_payload", "levels.json"),
        ("accesses_payload", "level_accesses.json"),
        ("shafts_payload", "shafts.json"),
    ):
        carrying = dataclasses.replace(layout, **{field: {"anything": []}})  # type: ignore[arg-type]
        (only,) = _refused(carrying, _record(layout))
        assert name in only, only
    # the inputs themselves: a configuration that is not the one they name
    economics = _inputs().analysis.economics
    assert economics is not None
    renamed = dataclasses.replace(
        bare, analysis=dataclasses.replace(bare.analysis, economics_revision="1" * 64)
    )
    mismatches = _refused(renamed, _record(bare))
    assert any("economics" in m for m in mismatches)
    # without a generated world nothing derived was read, whatever is on disk
    cold = _inputs(
        world_generated=False, with_network=False, with_stopes=False, with_timeline=False
    )
    left_over = _with_file(_with_file(_record(cold), "timeline.json", "old"), LEGACY_RAMP, "old")
    EvaluationSnapshot(cold, left_over)


def test_r1_what_the_inputs_cannot_tell_is_not_guessed() -> None:
    """A file REVISION no input carries is recorded, never checked: the world
    arrays and commit record, the assumption FILE (its content is checked),
    the ramp-source switch and the catalogue, a file outside the read set."""
    inputs = dataclasses.replace(_inputs(), ramp_payload=_legacy_ramp())
    record = _record(inputs)
    reference = EvaluationSnapshot(inputs, record)
    for other in (
        dataclasses.replace(record, arrays_revision="arrays-2"),
        dataclasses.replace(record, world_record=ObservedFile("world.json", True, "world-2")),
        dataclasses.replace(record, economics_file_revision="the same content, written again"),
        _with_file(record, "ramp_source.json", "switch-2"),
        _with_file(record, "layout_v2.json", "catalogue-2"),
        dataclasses.replace(record, files=(*record.files, ObservedFile("sensors.json", True, "s"))),
    ):
        assert other != record and other.fingerprint() != record.fingerprint()
        snapshot = EvaluationSnapshot(inputs, other)
        assert snapshot.provenance == other
        # … and where it came from is not what it is
        assert snapshot.content_id() == reference.content_id()

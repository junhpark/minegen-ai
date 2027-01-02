"""Acceptance A3 — production support is decided per orebody type × mining
method, by the mining-method registry, BEFORE anything is generated.

The defect it closes: a WARPED_VEIN mine reached layout, levels, network and
capability graph, and its production request answered 422
``UNSUPPORTED_OREBODY_FOR_LEGACY_LAYOUT`` — the refusal of the LEGACY decline
search, which production never runs, in words about a phase that has shipped.
An ELLIPSOID mine got as far as the plan and stored a FAILED production.

A3-1  the table: every orebody type × every registered method has one row;
      an implemented method is supported exactly where it declares it
A3-2  the declaration IS what the generator does: each plan refuses a body of
      an undeclared type with its typed FAILED payload, and the support
      verdict says so beforehand
A3-3  the service decides before the prerequisite check, before the world is
      loaded, and writes nothing
A3-4  the API: the production route answers the production stage's own
      refusal (422, its code, its stage, the verdict); the LEGACY routes keep
      theirs; the table route and the scene carry the same verdict
A3-5  a supported mine is untouched: the verdict is SUPPORTED and the refusal
      is never raised
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from minegen.core.enums import MiningMethodType, OrebodyType
from minegen.mining.methods.registry import all_plans, plan_for
from minegen.mining.methods.support import (
    BLOCKED_STAGES,
    production_support,
    production_support_table,
)
from minegen.services.design_service import (
    DesignService,
    ProductionUnsupportedForOrebodyError,
)
from minegen.services.scenario_realizer import realize_scenario
from minegen.services.scenario_service import ScenarioStore
from minegen.world.orebody import TabularOrebody, build_orebody

IMPLEMENTED = (
    MiningMethodType.LONGHOLE_OPEN_STOPING,
    MiningMethodType.CUT_AND_FILL,
    MiningMethodType.ROOM_AND_PILLAR,
)
RESERVED = (MiningMethodType.SUBLEVEL_CAVING, MiningMethodType.SHRINKAGE_STOPING)


# --------------------------------------------------------------------------- #
# A3-1 — the table
# --------------------------------------------------------------------------- #


def test_the_table_has_one_row_for_every_orebody_type_and_method() -> None:
    table = production_support_table()
    assert [(s.orebody_type, s.method) for s in table] == [
        (kind, method) for kind in OrebodyType for method in all_plans()
    ]
    assert set(all_plans()) == set(MiningMethodType)


@pytest.mark.parametrize("method", IMPLEMENTED)
def test_an_implemented_method_is_supported_exactly_where_it_declares_it(
    method: MiningMethodType,
) -> None:
    declared = plan_for(method).production_orebody_types
    assert declared == frozenset({OrebodyType.TABULAR})
    for kind in OrebodyType:
        verdict = production_support(kind, method)
        assert verdict.supported is (kind in declared), (kind, method)
        assert verdict.supported_orebody_types == (OrebodyType.TABULAR,)
        if verdict.supported:
            assert verdict.code == "SUPPORTED"
            assert verdict.blocked_stages == () and verdict.message == ""
        else:
            assert verdict.code == "PRODUCTION_UNSUPPORTED_FOR_OREBODY"
            assert verdict.blocked_stages == BLOCKED_STAGES == ("PRODUCTION", "SCHEDULE")
            # the sentence names the method, what it supports and what this body is …
            assert plan_for(method).display_name in verdict.message
            assert "TABULAR orebodies only" in verdict.message
            assert f"this orebody is {kind.value}" in verdict.message
            # … says what stays available, and forecasts no phase
            assert "layout" in verdict.message and "level development" in verdict.message
            assert "Phase" not in verdict.message and "legacy" not in verdict.message.lower()


@pytest.mark.parametrize("method", RESERVED)
def test_a_reserved_method_is_unsupported_for_every_orebody(method: MiningMethodType) -> None:
    assert plan_for(method).production_orebody_types == frozenset()
    for kind in OrebodyType:
        verdict = production_support(kind, method)
        assert verdict.code == "UNSUPPORTED_METHOD" and not verdict.supported
        assert verdict.supported_orebody_types == ()
        assert verdict.blocked_stages == BLOCKED_STAGES
        assert "is not implemented in this version" in verdict.message


def test_the_payload_is_the_verdict() -> None:
    payload = production_support(
        OrebodyType.WARPED_VEIN, MiningMethodType.CUT_AND_FILL
    ).to_payload()
    assert payload == {
        "supported": False,
        "code": "PRODUCTION_UNSUPPORTED_FOR_OREBODY",
        "orebodyType": "WARPED_VEIN",
        "method": "CUT_AND_FILL",
        "methodName": "Cut & Fill",
        "supportedOrebodyTypes": ["TABULAR"],
        "blockedStages": ["PRODUCTION", "SCHEDULE"],
        "message": payload["message"],
    }
    assert payload["message"].startswith("Cut & Fill production geometry is generated for TABULAR")


# --------------------------------------------------------------------------- #
# A3-2 — the declaration is what the generator does
# --------------------------------------------------------------------------- #


def _realized(preset: str, seed: int, faults: int, method: MiningMethodType) -> Any:
    from minegen.core.enums import ScenarioPreset

    document = realize_scenario(ScenarioPreset(preset), seed, faults)
    mining = document.mining.model_copy(update={"method": method, "method_parameters": None})
    return document.model_copy(update={"mining": mining})


@pytest.mark.parametrize("method", IMPLEMENTED)
@pytest.mark.parametrize(
    ("preset", "seed", "faults"), [("RANDOM_ELLIPSOID", 9, 0), ("RANDOM_WARPED_VEIN", 301, 1)]
)
def test_each_plan_refuses_the_body_the_verdict_says_it_does_not_support(
    method: MiningMethodType, preset: str, seed: int, faults: int
) -> None:
    """The plan is asked directly, with a world that only has its orebody: it
    answers its typed FAILED payload at the orebody check, and the verdict
    said PRODUCTION_UNSUPPORTED_FOR_OREBODY for exactly this combination."""
    scenario = _realized(preset, seed, faults, method)
    body = build_orebody(scenario.orebody)
    assert not isinstance(body, TabularOrebody)
    verdict = production_support(scenario.orebody.orebody_type, method)
    assert verdict.code == "PRODUCTION_UNSUPPORTED_FOR_OREBODY"
    payload = plan_for(method).generate_production(
        scenario,
        SimpleNamespace(orebody=body),  # type: ignore[arg-type]
        {"status": "SUCCESS"},
        None,  # type: ignore[arg-type]
        "0" * 16,
    )
    assert payload.status == "FAILED"
    assert payload.failure_reason is not None and "TABULAR" in payload.failure_reason


# --------------------------------------------------------------------------- #
# A3-3 — the service decides first and writes nothing
# --------------------------------------------------------------------------- #


def _stored(
    store: ScenarioStore, preset: str, seed: int, faults: int, method: MiningMethodType
) -> str:
    return store.create(_realized(preset, seed, faults, method)).id


def _files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


@pytest.mark.parametrize("method", IMPLEMENTED)
@pytest.mark.parametrize(
    ("preset", "seed", "faults", "kind"),
    [("RANDOM_ELLIPSOID", 9, 0, "ELLIPSOID"), ("RANDOM_WARPED_VEIN", 301, 1, "WARPED_VEIN")],
)
def test_the_service_refuses_before_any_prerequisite_and_writes_nothing(
    store: ScenarioStore,
    design_service: DesignService,
    method: MiningMethodType,
    preset: str,
    seed: int,
    faults: int,
    kind: str,
) -> None:
    """No world and no levels exist: the answer is still the support refusal —
    not WORLD_NOT_GENERATED, not LEVELS_NOT_GENERATED, and not the legacy
    evaluator's — and the scenario directory is what it was."""
    sid = _stored(store, preset, seed, faults, method)
    before = _files(store.root / sid)
    with pytest.raises(ProductionUnsupportedForOrebodyError) as raised:
        design_service.generate_production(sid)
    error = raised.value
    assert error.code == "PRODUCTION_UNSUPPORTED_FOR_OREBODY" and error.http_status == 422
    assert error.support == production_support(OrebodyType(kind), method)
    assert error.wire_extras() == {"stage": "PRODUCTION", "support": error.support.to_payload()}
    assert str(error).startswith(f"scenario '{sid}': ")
    assert _files(store.root / sid) == before


def test_a_supported_mine_is_never_refused_by_the_verdict(
    store: ScenarioStore, design_service: DesignService
) -> None:
    """A TABULAR mine passes the verdict and reaches the ordinary prerequisite
    check (its world does not exist yet) — the refusal is never raised."""
    from minegen.services.artifact_errors import WorldNotGeneratedError

    for method in IMPLEMENTED:
        sid = _stored(store, "BASELINE", 42, 1, method)
        assert design_service.production_support(sid).code == "SUPPORTED"
        with pytest.raises(WorldNotGeneratedError):
            design_service.generate_production(sid)


# --------------------------------------------------------------------------- #
# A3-4 — the API
# --------------------------------------------------------------------------- #


def _create(client: TestClient, preset: str, seed: int, faults: int, method: str) -> str:
    realized = client.post(
        "/api/v1/scenarios/realize", json={"preset": preset, "seed": seed, "faultCount": faults}
    ).json()
    realized["mining"]["method"] = method
    realized["mining"]["methodParameters"] = None
    created = client.post("/api/v1/scenarios", json=realized)
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


@pytest.mark.parametrize("method", [m.value for m in IMPLEMENTED])
@pytest.mark.parametrize(
    ("preset", "seed", "faults", "kind"),
    [("RANDOM_ELLIPSOID", 9, 0, "ELLIPSOID"), ("RANDOM_WARPED_VEIN", 301, 1, "WARPED_VEIN")],
)
def test_the_production_route_answers_the_production_stage(
    client: TestClient, method: str, preset: str, seed: int, faults: int, kind: str
) -> None:
    sid = _create(client, preset, seed, faults, method)
    for route in ("production", "stopes") if method == "LONGHOLE_OPEN_STOPING" else ("production",):
        r = client.post(f"/api/v1/scenarios/{sid}/design/{route}")
        assert r.status_code == 422, (route, r.text)
        detail = r.json()["detail"]
        assert detail["code"] == "PRODUCTION_UNSUPPORTED_FOR_OREBODY", (route, detail)
        assert detail["stage"] == "PRODUCTION"
        support = detail["support"]
        assert (
            support == production_support(OrebodyType(kind), MiningMethodType(method)).to_payload()
        )
        assert detail["message"] == f"scenario '{sid}': {support['message']}"
        # the refusal of another stage, and its forecast, are gone from this route
        assert "legacy" not in detail["message"].lower() and "Phase 20" not in detail["message"]
    # nothing was stored: there is still no production to read
    assert client.get(f"/api/v1/scenarios/{sid}/design/production").status_code == 409


def test_the_legacy_routes_keep_their_own_refusal(client: TestClient) -> None:
    """Rule 123 / 135: the LEGACY Hybrid-A* chain still refuses a non-tabular
    body with its own code, status and text — a separate contract."""
    sid = _create(client, "RANDOM_WARPED_VEIN", 301, 1, "CUT_AND_FILL")
    assert client.post(f"/api/v1/scenarios/{sid}/world/generate").status_code == 200
    r = client.post(f"/api/v1/scenarios/{sid}/design/targets")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "UNSUPPORTED_OREBODY_FOR_LEGACY_LAYOUT"
    assert "stage" not in r.json()["detail"] and "support" not in r.json()["detail"]
    # and the production route of the same mine answers its own
    r = client.post(f"/api/v1/scenarios/{sid}/design/production")
    assert r.json()["detail"]["code"] == "PRODUCTION_UNSUPPORTED_FOR_OREBODY"


def test_every_preset_realizes_the_orebody_type_it_declares() -> None:
    from minegen.core.enums import ScenarioPreset
    from minegen.services.scenario_realizer import PRESET_OREBODY_TYPE

    assert set(PRESET_OREBODY_TYPE) == set(ScenarioPreset)
    for preset, kind in PRESET_OREBODY_TYPE.items():
        faults = 1 if preset is ScenarioPreset.BASELINE else 0
        assert realize_scenario(preset, 7, faults).orebody.orebody_type is kind, preset


def test_the_table_route_is_the_registry_table(client: TestClient) -> None:
    r = client.get("/api/v1/mining/production-support")
    assert r.status_code == 200
    body = r.json()
    assert body["blockedStages"] == ["PRODUCTION", "SCHEDULE"]
    assert body["presetOrebodyTypes"] == {
        "BASELINE": "TABULAR",
        "RANDOM_TABULAR": "TABULAR",
        "RANDOM_ELLIPSOID": "ELLIPSOID",
        "RANDOM_WARPED_VEIN": "WARPED_VEIN",
    }
    assert body["rows"] == [s.to_payload() for s in production_support_table()]
    warped = [row for row in body["rows"] if row["orebodyType"] == "WARPED_VEIN"]
    assert [(row["method"], row["code"]) for row in warped] == [
        ("LONGHOLE_OPEN_STOPING", "PRODUCTION_UNSUPPORTED_FOR_OREBODY"),
        ("CUT_AND_FILL", "PRODUCTION_UNSUPPORTED_FOR_OREBODY"),
        ("ROOM_AND_PILLAR", "PRODUCTION_UNSUPPORTED_FOR_OREBODY"),
        ("SUBLEVEL_CAVING", "UNSUPPORTED_METHOD"),
        ("SHRINKAGE_STOPING", "UNSUPPORTED_METHOD"),
    ]
    tabular = {
        row["method"]: row["supported"] for row in body["rows"] if row["orebodyType"] == "TABULAR"
    }
    assert tabular == {
        "LONGHOLE_OPEN_STOPING": True,
        "CUT_AND_FILL": True,
        "ROOM_AND_PILLAR": True,
        "SUBLEVEL_CAVING": False,
        "SHRINKAGE_STOPING": False,
    }


@pytest.mark.parametrize(
    ("preset", "seed", "faults", "kind", "supported"),
    [("BASELINE", 42, 1, "TABULAR", True), ("RANDOM_WARPED_VEIN", 301, 1, "WARPED_VEIN", False)],
)
def test_the_scene_carries_the_verdict_of_the_stored_mine_and_of_every_method(
    client: TestClient, preset: str, seed: int, faults: int, kind: str, supported: bool
) -> None:
    sid = _create(client, preset, seed, faults, "CUT_AND_FILL")
    assert client.post(f"/api/v1/scenarios/{sid}/world/generate").status_code == 200
    block = client.get(f"/api/v1/scenarios/{sid}/scene").json()["miningMethod"]
    own = production_support(OrebodyType(kind), MiningMethodType.CUT_AND_FILL).to_payload()
    assert block["productionSupport"] == own and own["supported"] is supported
    for row in block["availableMethods"]:
        expected = production_support(
            OrebodyType(kind), MiningMethodType(row["method"])
        ).to_payload()
        assert row["productionSupport"] == expected, row["method"]

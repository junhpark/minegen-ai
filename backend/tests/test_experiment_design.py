"""Phase 24C / 24D (rule 238) without a mine (FAST tier): what a design
experiment IS, which records belong together, what a design run does and in
which order, and what an export says. The same on real mines and real files
is ``tests/test_experiment_design_api.py``.

C01  a case is its inputs, its catalogue and its candidate — not its order,
     its rank or which one is the baseline
C02  what a request is refused for, and that no candidate is ever replaced
C03  one candidate fails and the other is still designed; a stop between two
     stages leaves no result; damaged inputs stop the run
C05  a result is held against the candidate case it names
D04  an export is the stored run: every case in order, numbers as they are,
     a missing number an empty cell — and no cell a formula
"""

from __future__ import annotations

import csv
import io
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import pytest
from fastapi import Body, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from minegen.analysis.evaluation import (
    EvaluationBudget,
    WhatIfFactors,
    WhatIfOutcome,
    evaluate_case,
)
from minegen.api.deps import get_experiment_service
from minegen.api.experiments import _request_of, scenario_router
from minegen.experiments.definitions import FACTOR_KEYS, ExperimentRequest
from minegen.experiments.design import (
    CANDIDATE_COUNT,
    DESIGN_KIND,
    DESIGN_PROCEDURE,
    STAGES,
    CandidateCaseDefinition,
    CandidateFacts,
    CatalogueIdentity,
    DesignDefinition,
    DesignExperimentRequest,
    Stage,
    check_design_request,
    design_case_id,
    design_request_digest,
    eligibility_problems,
    is_directory_name,
    normalize_design,
    verify_design,
)
from minegen.experiments.errors import (
    ExperimentDefinitionError,
    ExperimentInputsDamagedError,
    ExperimentStorageError,
)
from minegen.experiments.export import (
    COLUMNS,
    EXPORT_FORMAT,
    export_csv,
    export_document,
    export_rows,
)
from minegen.experiments.integrity import (
    capture_problems,
    definition_digest,
    definition_problems,
    final_content_problems,
    final_problems,
    procedure_problem,
    result_problem,
    run_record_problems,
    snapshot_digest,
)
from minegen.experiments.ports import CandidateEvaluation, PublishedFile
from minegen.experiments.records import (
    CandidateCaseResult,
    CandidateError,
    CandidateProvenance,
    DesignCaptureRecord,
    DesignRunView,
    ExperimentRecord,
    Limits,
    RequestIdentity,
    RunView,
    ScenarioFacts,
    StageRecord,
    Units,
)
from minegen.experiments.runner import RunExecution
from minegen.experiments.views import run_view
from minegen.main import validation_exception_handler
from minegen.services.experiment_design import DesignWorkspace, record_problems
from tests.experiment_support import CONTRACTS, MemoryRunStore, experiment_record, run_record
from tests.test_evaluation_contract import _snapshot

INPUTS = "1f" * 32
CATALOGUE = CatalogueIdentity(
    layout_revision="0a1b2c3d4e5f6071",
    sha256="ca" * 32,
    size=1000,
    candidate_count=5,
    feasible_count=3,
    winner_id="SPIRAL-A",
)


def _facts(
    candidate_id: str,
    rank: int | None,
    *,
    status: str = "FEASIBLE",
    certified: bool = True,
    gradient: float = 0.12,
) -> CandidateFacts:
    return CandidateFacts(
        candidate_id=candidate_id,
        status=status,
        rank=rank,
        family="SPIRAL",
        target_gradient=gradient,
        certified=certified,
        failure_reasons=[] if status == "FEASIBLE" else ["MIN_RADIUS"],
    )


FACTS = {
    f.candidate_id: f
    for f in (
        _facts("SPIRAL-A", 1),
        _facts("SPIRAL-B", 2),
        _facts("SPIRAL-C", 3, gradient=0.10),
        _facts("SPIRAL-X", None, status="INFEASIBLE", certified=False),
        _facts("SPIRAL-Y", None, status="NOT_VALIDATED", certified=False),
        _facts("SPIRAL-Z", 4, certified=False),
    )
}


def _request(
    ids: list[str] | None = None, baseline: str | None = None, **over: Any
) -> DesignExperimentRequest:
    ids = ["SPIRAL-A", "SPIRAL-C"] if ids is None else ids
    return DesignExperimentRequest.model_validate(
        {
            "kind": "LAYOUT_CANDIDATE",
            "expectedScenarioRevision": "aaaa000011112222",
            "expectedLayoutRevision": CATALOGUE.layout_revision,
            "candidateIds": ids,
            "baselineCandidateId": ids[0] if baseline is None else baseline,
            **over,
        }
    )


def _defined(ids: list[str] | None = None, baseline: str | None = None) -> DesignDefinition:
    return normalize_design(
        _request(ids, baseline), facts=FACTS, design_inputs_id=INPUTS, catalogue=CATALOGUE
    )


def _refusal(call: Callable[[], Any]) -> ExperimentDefinitionError:
    with pytest.raises(ExperimentDefinitionError) as caught:
        call()
    assert caught.value.http_status == 422 and caught.value.code == "EXPERIMENT_DEFINITION_INVALID"
    return caught.value


# --------------------------------------------------------------------------- #
# C01 — the identity of a design case
# --------------------------------------------------------------------------- #
def test_c01_a_case_is_its_inputs_catalogue_and_candidate_whatever_the_order_or_baseline() -> None:
    forward = _defined(["SPIRAL-A", "SPIRAL-C"], "SPIRAL-A")
    reverse = _defined(["SPIRAL-C", "SPIRAL-A"], "SPIRAL-A")
    swapped = _defined(["SPIRAL-A", "SPIRAL-C"], "SPIRAL-C")
    by_candidate = {case.candidate_id: case.case_id for case in forward.cases}
    assert len(set(by_candidate.values())) == CANDIDATE_COUNT == 2  # two candidates, two cases
    for other in (reverse, swapped):
        assert {case.candidate_id: case.case_id for case in other.cases} == by_candidate
    assert by_candidate["SPIRAL-A"] == design_case_id(INPUTS, CATALOGUE.sha256, "SPIRAL-A")
    # what DOES differ is recorded with the definition: the position and the baseline
    assert [(c.candidate_id, c.ordinal, c.baseline) for c in forward.cases] == [
        ("SPIRAL-A", 1, True),
        ("SPIRAL-C", 2, False),
    ]
    assert [(c.candidate_id, c.ordinal, c.baseline) for c in reverse.cases] == [
        ("SPIRAL-C", 1, False),
        ("SPIRAL-A", 2, True),
    ]
    assert forward.baseline_case_id == reverse.baseline_case_id == by_candidate["SPIRAL-A"]
    assert swapped.baseline_case_id == by_candidate["SPIRAL-C"]
    # other kept inputs, or another catalogue: other cases — a rank or a name is no version
    assert design_case_id("2e" * 32, CATALOGUE.sha256, "SPIRAL-A") != by_candidate["SPIRAL-A"]
    assert design_case_id(INPUTS, "cb" * 32, "SPIRAL-A") != by_candidate["SPIRAL-A"]
    # the catalogue's facts are recorded with the case, and are no part of its identity
    assert [(c.rank, c.target_gradient) for c in forward.cases] == [(1, 0.12), (3, 0.10)]
    moved = dict(FACTS, **{"SPIRAL-A": _facts("SPIRAL-A", 9, gradient=0.5)})
    again = normalize_design(_request(), facts=moved, design_inputs_id=INPUTS, catalogue=CATALOGUE)
    assert [c.case_id for c in again.cases] == [c.case_id for c in forward.cases]
    # it is not the identity of a what-if case of the same nine factors either
    assert forward.kind == DESIGN_KIND and forward.procedure == DESIGN_PROCEDURE
    assert verify_design(forward) == verify_design(reverse) == verify_design(swapped) == []


def test_the_stages_of_a_candidate_are_one_fixed_order() -> None:
    assert STAGES == (
        "RESTORE",
        "ACTIVATE",
        "LEVELS",
        "NETWORK",
        "CAPABILITY",
        "PRODUCTION",
        "TIMELINE",
        "CAPTURE",
        "EVALUATE",
    )


# --------------------------------------------------------------------------- #
# C02 — what is refused, before a mine is read and on the catalogue
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("ids", "baseline", "says"),
    [
        (["SPIRAL-A"], "SPIRAL-A", "exactly 2 candidates"),
        (["SPIRAL-A", "SPIRAL-B", "SPIRAL-C"], "SPIRAL-A", "exactly 2 candidates"),
        ([], "SPIRAL-A", "exactly 2 candidates"),
        (["SPIRAL-A", "SPIRAL-A"], "SPIRAL-A", "more than once"),
        (["SPIRAL-A", "SPIRAL-C"], "SPIRAL-B", "is not one of the candidates"),
        (["SPIRAL-A", ""], "SPIRAL-A", "is not a candidate id"),
        (["SPIRAL-A", " SPIRAL-C"], "SPIRAL-A", "is not a candidate id"),
        (["SPIRAL-A", "x" * 201], "SPIRAL-A", "is not a candidate id"),
    ],
)
def test_c02_what_a_request_is_refused_for_without_a_mine(
    ids: list[str], baseline: str, says: str
) -> None:
    request = _request(ids, baseline)
    assert says in _refusal(lambda: check_design_request(request)).message
    # and the same refusal when a catalogue is at hand: the size is decided first
    facts: dict[str, CandidateFacts] = {}  # never looked at
    assert (
        says
        in _refusal(
            lambda: normalize_design(
                request, facts=facts, design_inputs_id=INPUTS, catalogue=CATALOGUE
            )
        ).message
    )


@pytest.mark.parametrize(
    ("candidate", "says"),
    [
        ("SPIRAL-Q", "is not a candidate of the catalogue"),
        ("SPIRAL-X", "the catalogue records it as INFEASIBLE (MIN_RADIUS)"),
        ("SPIRAL-Y", "the catalogue records it as NOT_VALIDATED"),
        ("SPIRAL-Z", "no satisfied clearance certification"),
    ],
)
def test_c02_a_candidate_the_catalogue_does_not_hold_as_designable_is_never_replaced(
    candidate: str, says: str
) -> None:
    for ids in (["SPIRAL-A", candidate], [candidate, "SPIRAL-A"]):
        err = _refusal(lambda ids=ids: _defined(ids, "SPIRAL-A"))
        assert says in err.message and err.details["candidateId"] == candidate
    # a candidate that is not ranked says so too
    assert "does not rank it" in "; ".join(eligibility_problems(FACTS["SPIRAL-X"]))
    assert eligibility_problems(FACTS["SPIRAL-A"]) == []


def test_c02_a_request_says_of_which_kind_it_is_and_a_what_if_body_is_what_it_was() -> None:
    what_if = {"kind": "WHAT_IF", "expectedScenarioRevision": "r", "cases": [{"factors": {}}]}
    assert isinstance(_request_of(what_if), ExperimentRequest)
    design = _request().model_dump(by_alias=True)
    assert isinstance(_request_of(design), DesignExperimentRequest)
    for body in (
        {**design, "kind": "WHAT_IF"},  # a design body is no what-if
        {**what_if, "kind": "LAYOUT_CANDIDATE"},  # and a what-if body no design
        {**design, "kind": "RANDOM"},
        {**design, "factors": {"miningRate": 1.2}},  # no factor rides on a candidate
        {k: v for k, v in design.items() if k != "expectedLayoutRevision"},
        {k: v for k, v in design.items() if k != "baselineCandidateId"},
    ):
        with pytest.raises(RequestValidationError):
            _request_of(body)
    # a design body that is refused is told by its own fields — no member of a
    # union stands in the path
    with pytest.raises(RequestValidationError) as refused:
        _request_of({k: v for k, v in design.items() if k != "baselineCandidateId"})
    assert [(e["type"], e["loc"]) for e in refused.value.errors()] == [
        ("missing", ("body", "baselineCandidateId"))
    ]


def test_c04_a_what_if_body_that_is_refused_is_answered_as_before_a_second_kind_existed() -> None:
    """The create route as PR #69 declared it (``request: ExperimentRequest``)
    beside the route as it is: a body that is no what-if request gets the
    SAME answer, to the byte — status, code, every error's type, path and
    message. (A union of the two kinds would name its member in every path
    and answer a missing or unknown ``kind`` in other words.)"""
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, validation_exception_handler)

    @app.post("/before/{scenario_id}/experiments")
    def before(scenario_id: str, request: ExperimentRequest) -> dict[str, str]:
        return {}

    @app.post("/parsed/{scenario_id}/experiments")
    def parsed(scenario_id: str, body: Annotated[Any, Body()]) -> dict[str, str]:
        _request_of(body)
        return {}

    app.include_router(scenario_router, prefix="/now")
    # validation comes before the service: a refused body never reaches it
    app.dependency_overrides[get_experiment_service] = lambda: None
    client = TestClient(app)
    route = next(r for r in scenario_router.routes if getattr(r, "methods", None) == {"POST"})
    now = "/now" + route.path.replace("{scenario_id}", "mine")  # type: ignore[attr-defined]
    bodies: list[Any] = [
        {"kind": "WHAT_IF", "cases": [{"factors": {}}]},  # no revision
        {"kind": "WHAT_IF", "expectedScenarioRevision": "r", "bogus": 1},
        {"expectedScenarioRevision": "r", "cases": [{"factors": {}}]},  # no kind
        {"kind": "GRID", "expectedScenarioRevision": "r"},  # a kind that is none
        {
            "kind": "WHAT_IF",
            "expectedScenarioRevision": "r",
            "cases": [{"factors": {"miningRate": "1.2"}}],
        },
        {"kind": "WHAT_IF", "expectedScenarioRevision": "r", "axes": [{"values": "x"}]},
        {"kind": "WHAT_IF", "expectedScenarioRevision": 7, "name": ["n"]},
        {},
        [],
        ["WHAT_IF"],
        "WHAT_IF",
        7,
        None,
    ]
    for body in bodies:
        was = client.post("/before/mine/experiments", json=body)
        through = client.post("/parsed/mine/experiments", json=body)
        answered = client.post(now, json=body)
        assert was.status_code == through.status_code == answered.status_code == 422, body
        assert was.json() == through.json() == answered.json(), body
        assert was.content == answered.content, body
    # a body that is no JSON, and no body at all
    for raw in (b"{", b"", b"\xff"):
        headers = {"content-type": "application/json"}
        was = client.post("/before/mine/experiments", content=raw, headers=headers)
        answered = client.post(now, content=raw, headers=headers)
        # (bytes that are no text are refused before any body is read: 400)
        assert was.status_code == answered.status_code and was.status_code in (400, 422), raw
        assert was.content == answered.content, raw


def test_the_request_digest_is_the_request_and_is_decided_without_a_mine() -> None:
    scope = "scenario:mine"
    base = design_request_digest(scope, _request())
    assert base == design_request_digest(scope, _request())
    others = [
        design_request_digest("scenario:other", _request()),
        design_request_digest(scope, _request(["SPIRAL-C", "SPIRAL-A"], "SPIRAL-A")),
        design_request_digest(scope, _request(baseline="SPIRAL-C")),
        design_request_digest(scope, _request(name="named")),
        design_request_digest(scope, _request(expectedLayoutRevision="ffff000011112222")),
        design_request_digest(scope, _request(expectedScenarioRevision="ffff000011112222")),
    ]
    assert len({base, *others}) == 7


# --------------------------------------------------------------------------- #
# a stored definition is verified again
# --------------------------------------------------------------------------- #
def _changed(definition: DesignDefinition, **cases: dict[str, Any]) -> DesignDefinition:
    raw = definition.model_dump(by_alias=True)
    for index, update in cases.items():
        raw["cases"][int(index.lstrip("c"))].update(update)
    return DesignDefinition.model_validate(raw)


def test_a_stored_design_definition_is_recomputed_not_believed() -> None:
    sound = _defined()
    assert verify_design(sound) == []
    other = design_case_id(INPUTS, CATALOGUE.sha256, "SPIRAL-B")
    cases: list[tuple[DesignDefinition, str]] = [
        (_changed(sound, c1={"candidateId": "SPIRAL-B"}), "its candidate on these inputs"),
        (_changed(sound, c1={"caseId": other}), "its candidate on these inputs"),
        (_changed(sound, c0={"ordinal": 2}, c1={"ordinal": 1}), "is recorded at position"),
        (_changed(sound, c1={"baseline": True}), "it marks 2 baselines"),
        (_changed(sound, c0={"baseline": False}), "it marks 0 baselines"),
        (
            _changed(sound, c0={"baseline": False}, c1={"baseline": True}),
            "it names another baseline",
        ),
        (sound.model_copy(update={"design_inputs_id": "2e" * 32}), "its candidate on these inputs"),
        (
            sound.model_copy(
                update={"catalogue": CATALOGUE.model_copy(update={"sha256": "cb" * 32})}
            ),
            "its candidate on these inputs",
        ),
        (sound.model_copy(update={"cases": sound.cases[:1]}), "it holds 1 candidates, not 2"),
        (
            sound.model_copy(
                update={
                    "cases": [
                        sound.cases[0],
                        sound.cases[0].model_copy(update={"ordinal": 2, "baseline": False}),
                    ]
                }
            ),
            "is the same candidate as case 1",
        ),
    ]
    for changed, says in cases:
        problems = verify_design(changed)
        assert any(says in p for p in problems), (says, problems)


# --------------------------------------------------------------------------- #
# records of a design experiment, without a file
# --------------------------------------------------------------------------- #
def _capture(**over: Any) -> DesignCaptureRecord:
    files = [
        ("SCENARIO", "scenario.json"),
        ("ARRAYS", "arrays.npz"),
        ("WORLD_RECORD", "derived/world.json"),
        ("CATALOGUE", "derived/layout_v2.json"),
        ("ECONOMICS", "economics.json"),
    ]
    return DesignCaptureRecord.model_validate(
        {
            "kind": "LAYOUT_CANDIDATE",
            "snapshotId": "5" * 16,
            "capturedAt": "2026-01-01T00:00:00.000Z",
            "scenarioId": "mine",
            "contentId": INPUTS,
            "totalBytes": 500,
            "scenario": ScenarioFacts(
                name="mine", seed=1, schema_version=2, mining_method="X", fill_cycle_mode=None
            ).model_dump(by_alias=True),
            "currencyCode": "USD",
            "catalogue": CATALOGUE.model_dump(by_alias=True),
            "files": [
                {
                    "name": name,
                    "kind": kind,
                    "present": True,
                    "revision": f"{n:016x}",
                    "mtimeNs": 1_700_000_000_000_000_000 + n,
                    "size": 100,
                    "sha256": f"{n:02x}" * 32,
                }
                for n, (kind, name) in enumerate(files, start=1)
            ],
            **over,
        }
    )


def _design_experiment(definition: DesignDefinition | None = None) -> ExperimentRecord:
    definition = definition or _defined()
    capture = _capture()
    return ExperimentRecord(
        experiment_id="e" * 16,
        scenario_id="mine",
        snapshot_id=capture.snapshot_id,
        snapshot_digest=snapshot_digest(capture),
        content_id=capture.content_id,
        created_at="2026-01-01T00:00:00.000Z",
        definition=definition,
        definition_digest=definition_digest(definition),
        units=Units(currency="USD"),
        limits=Limits(max_cases=2, case_count=2, input_bytes=500, estimated_run_bytes=0),
        contracts=CONTRACTS,
        request=RequestIdentity(key_digest=None, request_digest="d" * 64),
    )


def test_a_design_experiment_and_its_capture_are_one_experiment_or_they_are_not() -> None:
    experiment = _design_experiment()
    assert definition_problems(experiment) == []
    assert capture_problems(experiment, _capture()) == []
    assert procedure_problem(experiment.definition) is None
    # a what-if experiment is untouched by any of this
    what_if = experiment_record({"cases": [{"factors": {}}]})
    assert definition_problems(what_if) == [] and procedure_problem(what_if.definition) is None

    def wrong(capture: DesignCaptureRecord | None) -> str:
        return "; ".join(capture_problems(experiment, capture))

    assert "cannot be read" in wrong(None)
    assert "digest of the capture record differs" in wrong(
        _capture(capturedAt="2027-01-01T00:00:00.000Z")
    )
    other_inputs = wrong(_capture(contentId="2e" * 32))
    assert (
        "other design inputs" in other_inputs and "its content is not the content" in other_inputs
    )
    other_catalogue = CATALOGUE.model_copy(update={"sha256": "cb" * 32}).model_dump(by_alias=True)
    assert "another catalogue" in wrong(_capture(catalogue=other_catalogue))
    assert "scenario 'elsewhere'" in wrong(_capture(scenarioId="elsewhere"))
    # the capture of ANOTHER KIND of experiment is not this experiment's capture
    as_design = what_if.model_copy(update={"snapshot_digest": snapshot_digest(_capture())})
    assert "another kind of experiment than WHAT_IF" in "; ".join(
        capture_problems(as_design, _capture())
    )
    # a procedure this build does not run is read, and not run
    raw = experiment.definition.model_dump(by_alias=True)
    assert raw["procedure"] == "design-regeneration-v1"
    later = DesignDefinition.model_validate({**raw, "procedure": "design-regeneration-v9"})
    assert verify_design(later) == []  # it IS a definition
    assert "design-regeneration-v9" in str(procedure_problem(later))


def test_c05_a_scenario_id_in_a_kept_record_is_a_name_never_a_path() -> None:
    """The scenario id of a capture record becomes a directory below a private
    root. Rewritten CONSISTENTLY in the capture and in the experiment — with
    the digest recomputed, which needs no secret — it would name a place
    outside that root: the records are then no experiment, and the kept
    inputs no design inputs."""
    for name in ("mine", "e1-l-longhole", "fa5bacc7790c", "a.b_c", "mine 2"):
        assert is_directory_name(name), name
    for path in (
        "",
        ".",
        "..",
        "../mine",
        "../../../../scenarios/mine",
        "a/b",
        "/abs",
        "a\\b",
        "C:mine",
        "mine/",
        " mine",
        "mine\x00",
    ):
        assert not is_directory_name(path), path
        capture = _capture(scenarioId=path)
        experiment = _design_experiment().model_copy(
            update={"scenario_id": path, "snapshot_digest": snapshot_digest(capture)}
        )
        # everything an identifier or a digest can say, says "the same experiment"
        assert capture.scenario_id == experiment.scenario_id
        assert snapshot_digest(capture) == experiment.snapshot_digest
        assert "is not the name of a scenario" in "; ".join(capture_problems(experiment, capture))
        assert "is not the name of a scenario" in "; ".join(record_problems(capture))
    # the sound record is what it was
    assert capture_problems(_design_experiment(), _capture()) == []
    assert record_problems(_capture()) == []


def test_c03_a_work_directory_that_cannot_be_used_is_a_typed_refusal(tmp_path: Path) -> None:
    occupied = tmp_path / "experiments-work"
    occupied.write_text("a file where the work directory would be")
    workspace = DesignWorkspace(occupied)
    with pytest.raises(ExperimentStorageError) as refused:
        workspace.require_space(1)
    assert refused.value.code == "EXPERIMENT_STORAGE_FAILED" and refused.value.http_status == 500
    assert occupied.read_text() == "a file where the work directory would be"
    # a directory that can be used answers a number
    assert DesignWorkspace(tmp_path / "work").free_bytes() > 0


# --------------------------------------------------------------------------- #
# a design run, with a workshop in memory
# --------------------------------------------------------------------------- #
def _outcome(npv: float, days: float, first: float) -> WhatIfOutcome:
    real = evaluate_case(_snapshot(), WhatIfFactors())
    return real.model_copy(
        update={
            "planning_npv": npv,
            "mine_duration_days": days,
            "end_day": days,
            "first_production_day": first,
        }
    )


OUTCOMES = {
    "SPIRAL-A": (170961788.1424735, 1095.037728049466, 390.05956617096473),
    "SPIRAL-C": (158994462.51283512, 1272.2971162499052, 452.8078597252785),
}


def _provenance(**over: Any) -> CandidateProvenance:
    return CandidateProvenance.model_validate(
        {
            "designInputsId": INPUTS,
            "catalogueSha256": CATALOGUE.sha256,
            "procedure": DESIGN_PROCEDURE,
            "evaluationContentId": "ee" * 32,
            "timelineBuiltInDesign": True,
            "artifacts": [{"name": "derived/timeline.json", "size": 10, "sha256": "ab" * 32}],
            "workBytes": 510,
            "workRootRemoved": True,
            **over,
        }
    )


class Workshop:
    """A ``CandidateWorkshop`` in memory: every stage is told, ``stop`` is
    asked before each, and ``at`` runs something at one stage of one case."""

    def __init__(self) -> None:
        self.designed: list[str] = []
        self.stages: dict[str, list[Stage]] = {}
        self.fail: dict[str, tuple[Stage, str]] = {}
        self.raises: dict[str, BaseException] = {}
        self.budget: dict[str, int] = {}
        self.at: dict[tuple[str, Stage], Callable[[], None]] = {}

    def design(
        self,
        run_id: str,
        case: CandidateCaseDefinition,
        *,
        budget: EvaluationBudget,
        stop: Callable[[], bool],
        stage: Callable[[Stage], None],
    ) -> CandidateEvaluation:
        candidate = case.candidate_id
        self.designed.append(candidate)
        if candidate in self.raises:
            raise self.raises[candidate]
        done: list[StageRecord] = []
        told = self.stages.setdefault(candidate, [])
        for name in STAGES:
            if stop():
                return CandidateEvaluation(None, None, tuple(done), _provenance(), stopped=True)
            stage(name)
            told.append(name)
            self.at.get((candidate, name), lambda: None)()
            if self.fail.get(candidate, ("", ""))[0] == name:
                done.append(StageRecord(stage=name, status="FAILED", seconds=0.5))
                return CandidateEvaluation(
                    None,
                    CandidateError(code=self.fail[candidate][1], stage=name),
                    tuple(done),
                    _provenance(evaluationContentId=None, timelineBuiltInDesign=False),
                )
            if name == "EVALUATE" and candidate in self.budget:
                done.append(StageRecord(stage=name, status="FAILED", seconds=0.0))
                return CandidateEvaluation(
                    None,
                    CandidateError(
                        code="EVALUATION_BUDGET_EXCEEDED",
                        stage="BUDGET",
                        needed=self.budget[candidate],
                        limit=budget.limit,
                    ),
                    tuple(done),
                    _provenance(),
                )
            done.append(StageRecord(stage=name, status="COMPLETED", seconds=0.5))
        budget.charged = 37
        return CandidateEvaluation(_outcome(*OUTCOMES[candidate]), None, tuple(done), _provenance())


def _design_run(
    definition: DesignDefinition | None = None, **budget: int
) -> tuple[RunExecution, MemoryRunStore, Workshop]:
    store = MemoryRunStore()
    workshop = Workshop()
    run = run_record(_design_experiment(definition), **budget)
    return RunExecution(run, store, owner="test"), store, workshop  # type: ignore[arg-type]


def _view(
    execution: RunExecution, store: MemoryRunStore, damaged: dict[str, str] | None = None
) -> Any:
    damaged = damaged or {}
    results = {k: v for k, v in store.cases.items() if k not in damaged}
    return run_view(execution.run, None, store.final, results, damaged, [])


def test_c01_a_design_run_keeps_each_candidate_and_the_difference_follows_the_baseline() -> None:
    views = {}
    for name, ids, baseline in (
        ("forward", ["SPIRAL-A", "SPIRAL-C"], "SPIRAL-A"),
        ("reverse", ["SPIRAL-C", "SPIRAL-A"], "SPIRAL-A"),
        ("swapped", ["SPIRAL-A", "SPIRAL-C"], "SPIRAL-C"),
    ):
        execution, store, workshop = _design_run(_defined(ids, baseline))
        final = execution.execute(lambda workshop=workshop: workshop)
        assert final.status == "SUCCEEDED" and final.evaluations == 2 and final.work_units == 74
        assert workshop.designed == ids and all(v == list(STAGES) for v in workshop.stages.values())
        assert [call for call in store.calls if call[0] in ("case", "final")] == [
            ("case", 1),
            ("case", 2),
            ("final", "SUCCEEDED"),
        ]
        view = _view(execution, store)
        assert isinstance(view, DesignRunView) and view.kind == "LAYOUT_CANDIDATE"
        assert view.design.design_inputs_id == INPUTS and view.design.catalogue == CATALOGUE
        assert view.current is None and view.warnings == []
        views[name] = {c.candidate_id: c for c in view.cases}
        assert [c.candidate_id for c in view.cases] == ids
        assert [c.ordinal for c in view.cases] == [1, 2]
        for row in view.cases:
            assert isinstance(store.cases[row.case_id], CandidateCaseResult)
            assert result_problem(execution.run, store.cases[row.case_id]) is None
            assert row.stages is not None and [s.stage for s in row.stages] == list(STAGES)
            assert row.provenance is not None and row.provenance.timeline_built_in_design
    # the same candidate is the same case and the same outcome in every order
    for other in ("reverse", "swapped"):
        for candidate in ("SPIRAL-A", "SPIRAL-C"):
            assert views[other][candidate].case_id == views["forward"][candidate].case_id
            assert views[other][candidate].outcome == views["forward"][candidate].outcome
    forward, swapped = views["forward"], views["swapped"]
    assert forward["SPIRAL-A"].baseline and not forward["SPIRAL-C"].baseline
    a, c = OUTCOMES["SPIRAL-A"], OUTCOMES["SPIRAL-C"]
    against_a = forward["SPIRAL-C"].difference
    against_c = swapped["SPIRAL-A"].difference
    assert against_a is not None and against_c is not None
    assert (
        against_a.planning_npv == c[0] - a[0] < 0
        and against_a.first_production_day == c[2] - a[2] > 0
    )
    assert against_a.end_day == c[1] - a[1] > 0
    # the baseline exchanged: the same two numbers, the other way round
    assert against_c.planning_npv == -against_a.planning_npv  # type: ignore[operator]
    assert against_c.first_production_day == -against_a.first_production_day  # type: ignore[operator]
    assert against_c.end_day == -against_a.end_day  # type: ignore[operator]
    assert forward["SPIRAL-A"].difference is not None
    assert forward["SPIRAL-A"].difference.planning_npv == 0.0
    assert views["reverse"]["SPIRAL-C"].difference == against_a  # order alone changes nothing


def test_c03_one_candidate_fails_and_the_other_is_designed_as_if_alone() -> None:
    alone, alone_store, alone_shop = _design_run()
    alone.execute(lambda: alone_shop)
    execution, store, workshop = _design_run()
    workshop.fail["SPIRAL-A"] = ("LEVELS", "LEVELS_FAILED")
    final = execution.execute(lambda: workshop)
    assert final.status == "PARTIAL" and final.reason_code is None
    assert (final.counts.available, final.counts.execution_errors, final.counts.not_run) == (
        1,
        1,
        0,
    )
    assert workshop.designed == ["SPIRAL-A", "SPIRAL-C"]
    view = _view(execution, store)
    failed, sound = view.cases
    assert failed.execution == "ERROR" and failed.outcome is None
    assert failed.error == CandidateError(code="LEVELS_FAILED", stage="LEVELS")
    assert [(s.stage, s.status) for s in failed.stages] == [
        ("RESTORE", "COMPLETED"),
        ("ACTIVATE", "COMPLETED"),
        ("LEVELS", "FAILED"),
    ]
    # the other candidate is what it is in a run where nothing failed
    assert sound.execution == "COMPLETED"
    assert sound.outcome == _view(alone, alone_store).cases[1].outcome
    # ... and it has no difference: the baseline of THIS run has no result
    assert sound.difference is not None and sound.difference.planning_npv is None
    assert sound.difference.reason == "the baseline has no result in this run"
    assert final.evaluations == 1  # the candidate that failed was never evaluated
    # a defect of the workshop is recorded as that, and the next candidate still runs
    execution, store, workshop = _design_run()
    workshop.raises["SPIRAL-A"] = RuntimeError("/a/path/of/this/machine")
    final = execution.execute(lambda: workshop)
    assert final.status == "PARTIAL" and workshop.designed == ["SPIRAL-A", "SPIRAL-C"]
    broken = _view(execution, store).cases[0]
    assert broken.error == CandidateError(code="RuntimeError", stage="WORKSPACE")
    assert "/a/path" not in store.cases[broken.case_id].model_dump_json()


@pytest.mark.parametrize(
    ("candidate", "kept", "not_run"),
    [("SPIRAL-A", [], 2), ("SPIRAL-C", ["SPIRAL-A"], 1)],
)
def test_c03_a_cancellation_between_two_stages_leaves_no_result_of_that_candidate(
    candidate: str, kept: list[str], not_run: int
) -> None:
    execution, store, workshop = _design_run()
    seen: list[Any] = []

    def cancel() -> None:
        seen.append(execution.current())
        assert execution.request_cancel() is None  # accepted; the run is still to notice

    workshop.at[(candidate, "NETWORK")] = cancel
    final = execution.execute(lambda: workshop)
    assert final.status == "CANCELLED" and final.reason_code == "CANCELLED_BY_REQUEST"
    assert final.counts.not_run == not_run and final.counts.available == len(kept)
    ordinal = 1 if candidate == "SPIRAL-A" else 2
    assert seen == [(ordinal, "NETWORK")]  # the stage in hand, as the holder says it
    # the stage in hand was finished; the next one never started
    assert workshop.stages[candidate] == ["RESTORE", "ACTIVATE", "LEVELS", "NETWORK"]
    assert workshop.designed == [*kept, candidate]  # nothing after the stop
    view = _view(execution, store)
    assert [c.candidate_id for c in view.cases if c.execution == "COMPLETED"] == kept
    assert [c.execution for c in view.cases].count("NOT_RUN") == not_run
    assert all(
        c.outcome is None and c.stages is None for c in view.cases if c.execution == "NOT_RUN"
    )
    assert execution.current() == (None, None)
    # a server that stops is the same point of the run, and another end of it
    execution, store, workshop = _design_run()
    workshop.at[(candidate, "NETWORK")] = lambda: execution.request_stop() and None
    stopped = execution.execute(lambda: workshop)
    assert (stopped.status, stopped.reason_code) == ("FAILED", "SERVER_STOPPED")
    assert stopped.counts.not_run == not_run


def test_c03_damaged_inputs_stop_the_run_and_what_was_published_stays() -> None:
    execution, store, workshop = _design_run()
    workshop.raises["SPIRAL-C"] = ExperimentInputsDamagedError(
        "the kept bytes of arrays.npz are not the bytes that were kept"
    )
    final = execution.execute(lambda: workshop)
    assert (final.status, final.reason_code) == ("FAILED", "INPUTS_DAMAGED")
    assert final.reason == "the kept bytes of arrays.npz are not the bytes that were kept"
    assert (final.counts.available, final.counts.not_run) == (1, 1)
    assert [c.execution for c in _view(execution, store).cases] == ["COMPLETED", "NOT_RUN"]
    # damaged before the first candidate: nothing is designed at all

    def refuse() -> Workshop:
        raise ExperimentInputsDamagedError("the kept bytes of scenario.json are missing")

    execution, store, workshop = _design_run()
    final = execution.execute(refuse)
    assert (final.status, final.reason_code, final.evaluations) == ("FAILED", "INPUTS_DAMAGED", 0)
    assert workshop.designed == [] and final.counts.not_run == 2


def test_a_candidate_the_budget_refuses_is_an_error_and_the_run_goes_on() -> None:
    execution, store, workshop = _design_run(per_case=50, per_run=60)
    workshop.budget["SPIRAL-A"] = 51
    final = execution.execute(lambda: workshop)
    assert final.status == "PARTIAL" and final.work_units == 37 and final.evaluations == 2
    refused, sound = _view(execution, store).cases
    assert refused.error == CandidateError(
        code="EVALUATION_BUDGET_EXCEEDED", stage="BUDGET", needed=51, limit=50, scope="CASE"
    )
    assert refused.work_units == 0 and sound.execution == "COMPLETED"
    # what is left of the RUN's budget is what the second candidate may use
    execution, store, workshop = _design_run(per_case=50, per_run=60)
    workshop.budget["SPIRAL-C"] = 40
    execution.execute(lambda: workshop)
    late = _view(execution, store).cases[1]
    assert late.error == CandidateError(
        code="EVALUATION_BUDGET_EXCEEDED", stage="BUDGET", needed=40, limit=23, scope="RUN"
    )


def test_d02_the_stage_in_hand_is_told_by_the_holder_and_never_stored() -> None:
    execution, store, workshop = _design_run()
    reached = threading.Event()
    release = threading.Event()

    def hold() -> None:
        reached.set()
        assert release.wait(30.0)

    workshop.at[("SPIRAL-C", "PRODUCTION")] = hold
    worker = threading.Thread(target=lambda: execution.execute(lambda: workshop))
    worker.start()
    try:
        assert reached.wait(30.0)
        progress, final, results, _on_disk = execution.state()
        assert final is None and progress is not None and progress.completed == 1
        view = run_view(execution.run, progress, None, results, {}, [], execution.current())
        assert isinstance(view, DesignRunView) and view.status == "RUNNING"
        assert view.current is not None
        assert (view.current.ordinal, view.current.candidate_id, view.current.stage) == (
            2,
            "SPIRAL-C",
            "PRODUCTION",
        )
        assert [c.execution for c in view.cases] == ["COMPLETED", "PENDING"]
        # a reader that does not hold the run is told the case, and no stage
        elsewhere = run_view(execution.run, progress, None, results, {}, [])
        assert isinstance(elsewhere, DesignRunView) and elsewhere.current is not None
        assert (elsewhere.current.ordinal, elsewhere.current.stage) == (2, None)
        assert (
            "stage" not in json.dumps([p.model_dump(by_alias=True) for p in store.progress]).lower()
        )
    finally:
        release.set()
        worker.join(30.0)
    assert execution.final is not None and execution.final.status == "SUCCEEDED"


# --------------------------------------------------------------------------- #
# C05 — a stored result is held against the candidate case it names
# --------------------------------------------------------------------------- #
def test_c05_a_stored_result_is_the_result_of_its_candidate_or_it_is_not_shown() -> None:
    execution, store, workshop = _design_run()
    execution.execute(lambda: workshop)
    run = execution.run
    first, second = (store.cases[c.case_id] for c in run.definition.cases)
    assert isinstance(first, CandidateCaseResult) and isinstance(second, CandidateCaseResult)
    assert result_problem(run, first) is None and run_record_problems(run) == []

    def problem(**update: Any) -> str:
        return str(result_problem(run, first.model_copy(update=update)))

    assert "another candidate" in problem(candidate_id="SPIRAL-C")
    assert "another position" in problem(ordinal=2)
    assert "another position" in problem(baseline=False)
    assert "a case the run does not have" in problem(case_id="case_" + "0" * 16)
    assert "designed from other inputs" in problem(provenance=_provenance(designInputsId="2e" * 32))
    assert "designed from other inputs" in problem(
        provenance=_provenance(catalogueSha256="cb" * 32)
    )
    with_factor = first.outcome.model_copy(  # type: ignore[union-attr]
        update={"factors": WhatIfFactors.model_validate({"miningRate": 1.2})}
    )
    assert "a factor that is not 1" in problem(outcome=with_factor)
    # the result of a what-if case is no result of a design run, and the other way round
    what_if = run_record(experiment_record({"cases": [{"factors": {}}]}))
    assert "another kind of experiment" in str(result_problem(what_if, first))
    snapshot = _snapshot()
    plain_store = MemoryRunStore()
    RunExecution(what_if, plain_store, owner="test").execute(lambda: snapshot)
    plain = next(iter(plain_store.cases.values()))
    assert "another kind of experiment" in str(result_problem(run, plain))
    # a DAMAGED baseline shows no number of itself and no difference of anybody
    view = _view(execution, store, {first.case_id: "the stored result does not validate"})
    assert [c.execution for c in view.cases] == ["DAMAGED", "COMPLETED"]
    assert view.cases[0].outcome is None and view.cases[0].stages is None
    assert view.cases[1].difference is None
    assert any("baseline is damaged" in note for note in view.warnings)
    # a private root that could not be removed is said, and changes no number
    left = second.model_copy(update={"provenance": _provenance(workRootRemoved=False)})
    told = run_view(run, None, store.final, {first.case_id: first, second.case_id: left}, {}, [])
    assert any("could not be removed" in note for note in told.warnings)
    assert told.cases[1].outcome == second.outcome


# --------------------------------------------------------------------------- #
# D04 — an export is the stored run
# --------------------------------------------------------------------------- #
def _published(store: MemoryRunStore) -> dict[str, tuple[Any, PublishedFile]]:
    """The published cases as the store hands them to a reader."""
    return {
        case_id: (result, PublishedFile(f"cases/{result.ordinal:04d}-{case_id}.json", 1, "0" * 64))
        for case_id, result in store.cases.items()
    }


def test_c05_a_final_record_says_what_its_published_cases_say_or_it_is_not_the_run() -> None:
    """Everything a final record DERIVES — how each case ended, every
    difference, the counts, the work, how the run ended — is derived again
    from the published cases and held against it. Editing the final record
    alone (no case, no digest touched) is seen for every such field."""

    def ended(**workshop_state: Any) -> tuple[RunExecution, MemoryRunStore]:
        execution, store, workshop = _design_run()
        for key, value in workshop_state.items():
            getattr(workshop, key).update(value)
        execution.execute(lambda: workshop)
        return execution, store

    def problems(execution: RunExecution, store: MemoryRunStore, raw: dict[str, Any]) -> list[str]:
        final = type(store.final).model_validate(raw)  # type: ignore[union-attr]
        assert final_problems(execution.run, final) == []  # the old check sees none of it
        return final_content_problems(execution.run, final, _published(store), [])

    # -- every way a run ends is the end its cases say --------------------------- #
    succeeded = ended()
    partial = ended(fail={"SPIRAL-A": ("LEVELS", "LEVELS_FAILED")})
    failed = ended(
        fail={"SPIRAL-A": ("LEVELS", "LEVELS_FAILED"), "SPIRAL-C": ("TIMELINE", "TIMELINE_FAILED")}
    )
    statuses = []
    for execution, store in (succeeded, partial, failed):
        assert store.final is not None
        statuses.append(store.final.status)
        assert final_content_problems(execution.run, store.final, _published(store), []) == []
    assert statuses == ["SUCCEEDED", "PARTIAL", "FAILED"]
    # a cancelled run: the first candidate kept, the second never run
    execution, store, workshop = _design_run()
    workshop.at[("SPIRAL-C", "RESTORE")] = execution.request_cancel
    cancelled = execution.execute(lambda: workshop)
    assert cancelled.status == "CANCELLED" and cancelled.counts.not_run == 1
    assert final_content_problems(execution.run, cancelled, _published(store), []) == []
    # a run the server stopped: FAILED for a reason its cases do not say — stated, not derived
    execution, store, workshop = _design_run()
    workshop.at[("SPIRAL-C", "RESTORE")] = execution.request_stop
    stopped = execution.execute(lambda: workshop)
    assert (stopped.status, stopped.reason_code) == ("FAILED", "SERVER_STOPPED")
    assert final_content_problems(execution.run, stopped, _published(store), []) == []

    # -- the final record alone is edited ----------------------------------------- #
    execution, store = succeeded
    assert store.final is not None
    sound = store.final.model_dump(mode="json", by_alias=True)
    second = sound["cases"][1]
    assert second["difference"]["planningNpv"] < 0

    def edited(change: Callable[[dict[str, Any]], None]) -> str:
        raw = json.loads(json.dumps(sound))
        change(raw)
        return "; ".join(problems(execution, store, raw))

    assert edited(lambda raw: None) == ""
    assert "what the published result of that case says" in edited(
        lambda raw: raw["cases"][1]["difference"].update(planningNpv=123456789.0)
    )
    assert "what the published result of that case says" in edited(
        lambda raw: raw["cases"][1]["difference"].update(firstProductionDay=-999.0)
    )
    assert "what the published result of that case says" in edited(
        lambda raw: raw["cases"][1].update(evaluationStatus="NOT_AVAILABLE")
    )
    assert "counts other results" in edited(
        lambda raw: raw["counts"].update(available=1, executionErrors=1)
    )
    assert "another amount of work" in edited(lambda raw: raw.update(workUnits=1))
    said = edited(lambda raw: raw.update(status="PARTIAL"))
    assert "ended PARTIAL; its published cases say SUCCEEDED" in said

    # the reviewer's edit, whole: a difference, the status and the counts together
    def whole(raw: dict[str, Any]) -> None:
        raw["cases"][1]["difference"].update(planningNpv=123456789.0, mineDurationDays=-999.0)
        raw["status"] = "PARTIAL"
        raw["counts"].update(available=1, executionErrors=1)

    said = edited(whole)
    for part in ("of case 2", "counts other results", "ended PARTIAL"):
        assert part in said, said
    # an ending that is only STATED cannot be derived — but it cannot hide a case either
    assert "ended CANCELLED" in edited(
        lambda raw: raw.update(
            status="CANCELLED",
            reasonCode="CANCELLED_BY_REQUEST",
            reason="cancelled on request before every case was run",
            cancelRequestedAt=raw["finishedAt"],
        )
    )

    # -- a case that cannot be read: it is shown DAMAGED, the totals are not judged -- #
    first, other = (case.case_id for case in execution.run.definition.cases)
    readable = {k: v for k, v in _published(store).items() if k != other}
    assert final_content_problems(execution.run, store.final, readable, [other]) == []
    # … the case that still reads is still held to its own result
    raw = json.loads(json.dumps(sound))
    raw["cases"][0]["evaluationStatus"] = "FAILED"
    changed = type(store.final).model_validate(raw)
    assert final_content_problems(execution.run, changed, readable, [other]) != []
    # … and no difference is derived against a baseline that cannot be read
    without_baseline = {k: v for k, v in _published(store).items() if k != first}
    assert final_content_problems(execution.run, store.final, without_baseline, [first]) == []

    # -- a what-if run is held the same way --------------------------------------- #
    what_if = experiment_record(
        {"cases": [{"factors": {}}, {"factors": {"miningCost": 1.1}}, {"factors": {"x": 1}}][:2]}
    )
    run = run_record(what_if)
    memory = MemoryRunStore()
    RunExecution(run, memory, owner="test").execute(_snapshot)  # type: ignore[arg-type]
    assert memory.final is not None and memory.final.status == "SUCCEEDED"
    assert final_content_problems(run, memory.final, _published(memory), []) == []
    raw = memory.final.model_dump(mode="json", by_alias=True)
    raw["cases"][1]["difference"]["planningNpv"] = 0.0
    assert (
        final_content_problems(run, type(memory.final).model_validate(raw), _published(memory), [])
        != []
    )


def _parsed(text: str) -> list[dict[str, str]]:
    rows = list(csv.reader(io.StringIO(text, newline="")))
    assert rows[0] == list(COLUMNS)
    return [dict(zip(rows[0], row, strict=True)) for row in rows[1:]]


def test_d04_an_export_is_every_case_in_order_with_numbers_as_they_are_stored() -> None:
    execution, store, workshop = _design_run()
    workshop.fail["SPIRAL-C"] = ("TIMELINE", "TIMELINE_FAILED")
    execution.execute(lambda: workshop)
    view = _view(execution, store)
    document = export_document(
        execution.run,
        view,
        _capture(),
        experiment_name="L · 후보 1과 3",
        exported_at="2026-01-02T00:00:00.000Z",
    )
    assert document["exportFormat"] == EXPORT_FORMAT == "experiment-run-export-v1"
    assert document["experiment"]["kind"] == "LAYOUT_CANDIDATE"
    assert document["definition"] == execution.run.definition.model_dump(mode="json", by_alias=True)
    assert document["units"] == {
        "time": "d",
        "currency": "USD",
        "irr": "FRACTION_PER_YEAR",
        "factor": "MULTIPLIER",
    }
    assert document["inputs"]["catalogue"]["sha256"] == CATALOGUE.sha256
    assert [f["name"] for f in document["inputs"]["files"]][:2] == ["scenario.json", "arrays.npz"]
    assert document["observation"] == {"readAt": "2026-01-02T00:00:00.000Z", "warnings": []}
    assert [c["candidate"]["candidateId"] for c in document["cases"]] == ["SPIRAL-A", "SPIRAL-C"]
    assert document["cases"][0]["outcome"]["planningNpv"] == OUTCOMES["SPIRAL-A"][0]
    assert document["cases"][1]["outcome"] is None
    assert document["cases"][1]["error"] == {
        "code": "TIMELINE_FAILED",
        "stage": "TIMELINE",
        "needed": None,
        "limit": None,
        "scope": None,
    }
    text = json.dumps(document)
    for never in ("requestDigest", "keyDigest", "Traceback", "/tmp/", "mtimeNs"):
        assert never not in text
    rows = _parsed(export_csv(export_rows(document)))
    assert [r["ordinal"] for r in rows] == ["1", "2"]
    first, second = rows
    assert first["candidateId"] == "SPIRAL-A" and first["candidateRank"] == "1"
    assert first["baseline"] == "true" and first["baselineCaseId"] == first["caseId"]
    assert float(first["planningNpv"]) == OUTCOMES["SPIRAL-A"][0]  # every digit
    assert first["planningNpv"] == repr(OUTCOMES["SPIRAL-A"][0])
    assert float(first["mineDurationDays"]) == OUTCOMES["SPIRAL-A"][1]
    assert (first["currencyCode"], first["timeUnit"], first["irrUnit"]) == (
        "USD",
        "d",
        "FRACTION_PER_YEAR",
    )
    assert first["status"] == "AVAILABLE" and first["execution"] == "COMPLETED"
    assert [first[f"factor.{key}"] for key in FACTOR_KEYS] == ["1.0"] * 9
    assert (
        first["designProcedure"] == DESIGN_PROCEDURE and first["evaluationContentId"] == "ee" * 32
    )
    # the candidate that failed: no number, and why — never a zero
    assert second["execution"] == "ERROR" and second["status"] == ""
    assert (second["errorCode"], second["errorStage"]) == ("TIMELINE_FAILED", "TIMELINE")
    for column in ("planningNpv", "annualRate", "mineDurationDays", "firstProductionDay", "endDay"):
        assert second[column] == ""
    assert second["difference.planningNpv"] == "" and second["difference.reason"] == ""


def test_d04_each_ended_state_and_a_damaged_result_are_exported_as_what_they_are() -> None:
    """SUCCEEDED and FAILED beside the PARTIAL and CANCELLED runs of the two
    tests around this one: a run that has ended is a file whatever it ended
    as, a stored result that no longer reads is a row WITHOUT numbers and
    with what is wrong, and a run with no result says why of every case."""
    numbers = ("planningNpv", "annualRate", "mineDurationDays", "firstProductionDay", "endDay")

    def exported(execution: RunExecution, view: Any) -> list[dict[str, str]]:
        document = export_document(
            execution.run,
            view,
            _capture(),
            experiment_name="ended states",
            exported_at="2026-01-02T00:00:00.000Z",
        )
        return _parsed(export_csv(export_rows(document)))

    # SUCCEEDED — and one stored result that does not read as published
    execution, store, workshop = _design_run()
    final = execution.execute(lambda: workshop)
    assert final.status == "SUCCEEDED"
    damaged = execution.run.definition.cases[1].case_id
    problem = "the stored result is not the result of this case"
    rows = exported(execution, _view(execution, store, {damaged: problem}))
    assert [r["runStatus"] for r in rows] == ["SUCCEEDED", "SUCCEEDED"]
    assert rows[0]["execution"] == "COMPLETED" and rows[0]["planningNpv"] != ""
    assert rows[1]["execution"] == "DAMAGED" and rows[1]["problem"] == problem
    assert rows[1]["caseId"] == damaged and rows[1]["ordinal"] == "2"
    for column in numbers:
        assert rows[1][column] == "", column  # a damaged result is never rebuilt into a number
    assert rows[1]["difference.planningNpv"] == ""
    # … and when it is the BASELINE that does not read: the other row keeps its
    # numbers, has no difference — and says why beside the empty cells
    baseline = execution.run.definition.cases[0].case_id
    rows = exported(execution, _view(execution, store, {baseline: problem}))
    assert rows[0]["execution"] == "DAMAGED" and rows[0]["planningNpv"] == ""
    assert rows[1]["execution"] == "COMPLETED" and rows[1]["planningNpv"] != ""
    assert rows[1]["difference.planningNpv"] == rows[1]["difference.endDay"] == ""
    assert rows[1]["difference.reason"] == (
        "the stored result of the baseline is damaged; no difference is shown"
    )

    # FAILED — no candidate has a result; each row says where it stopped
    execution, store, workshop = _design_run()
    workshop.fail["SPIRAL-A"] = ("LEVELS", "LEVELS_FAILED")
    workshop.fail["SPIRAL-C"] = ("TIMELINE", "TIMELINE_FAILED")
    final = execution.execute(lambda: workshop)
    assert final.status == "FAILED" and final.reason_code == "NO_VALID_RESULT"
    rows = exported(execution, _view(execution, store))
    assert [(r["runStatus"], r["runReasonCode"]) for r in rows] == [
        ("FAILED", "NO_VALID_RESULT")
    ] * 2
    assert [(r["execution"], r["errorCode"], r["errorStage"]) for r in rows] == [
        ("ERROR", "LEVELS_FAILED", "LEVELS"),
        ("ERROR", "TIMELINE_FAILED", "TIMELINE"),
    ]
    assert all(r[column] == "" for r in rows for column in numbers)


def test_d04_a_what_if_export_keeps_its_factors_its_not_run_cases_and_no_cell_is_a_formula() -> (
    None
):
    labels = ["=SUM(A1:A9)", "+1", "-2", "@cmd", 'a "quoted", comma', "두 줄\n이름", "\tTAB"]
    body = {
        "name": "-이름, 한글",
        "cases": [
            {"label": "BASE", "factors": {}},
            *(
                {"label": label, "factors": {"developmentCost": 1.0 + n / 10}}
                for n, label in enumerate(labels, start=1)
            ),
        ],
    }
    snapshot = _snapshot()
    experiment = experiment_record(body)
    store = MemoryRunStore()
    execution = RunExecution(run_record(experiment), store, owner="test")
    holder: list[int] = []

    def cancel_after_six(name: str, ordinal: int | None) -> None:
        if name == "case_published" and ordinal == 6 and not holder:
            holder.append(1)
            execution.request_cancel()

    execution = RunExecution(
        run_record(experiment), store, owner="test", checkpoint=cancel_after_six
    )
    final = execution.execute(lambda: snapshot)
    assert final.status == "CANCELLED" and final.counts.not_run == 2
    view = run_view(execution.run, None, final, dict(store.cases), {}, ["a warning, now"])
    assert type(view) is RunView  # a what-if run answers exactly what it answered before
    document = export_document(
        execution.run,
        view,
        None,
        experiment_name=body["name"],
        exported_at="2026-01-02T00:00:00.000Z",
    )
    assert "candidate" not in document["cases"][0] and "stages" not in document["cases"][0]
    assert document["units"]["currency"] is None and document["inputs"] is None
    assert document["observation"]["warnings"] == ["a warning, now"]
    text = export_csv(export_rows(document))
    assert text.endswith("\r\n") and text.encode("utf-8").decode("utf-8") == text
    rows = _parsed(text)
    assert [int(r["ordinal"]) for r in rows] == list(range(1, 9))  # the two NOT_RUN ones too
    assert [r["execution"] for r in rows] == ["COMPLETED"] * 6 + ["NOT_RUN"] * 2
    # text that a spreadsheet would run is written behind an apostrophe — text only
    assert [r["label"] for r in rows] == [
        "BASE",
        "'=SUM(A1:A9)",
        "'+1",
        "'-2",
        "'@cmd",
        'a "quoted", comma',
        "두 줄\n이름",
        "'\tTAB",
    ]
    assert rows[1]["factor.developmentCost"] == "1.1" and rows[1]["candidateId"] == ""
    for row, case in zip(rows[:6], document["cases"][:6], strict=True):
        stored = case["outcome"]
        assert float(row["planningNpv"]) == stored["planningNpv"]
        assert row["planningNpv"] == repr(stored["planningNpv"])  # a negative number is a number
        if case["difference"]["planningNpv"] is not None:
            assert float(row["difference.planningNpv"]) == case["difference"]["planningNpv"]
        assert row["planningIrrStatus"] == stored["planningIrr"]["status"]
        expected = stored["planningIrr"]["annualRate"]
        assert row["annualRate"] == ("" if expected is None else repr(expected))  # never a zero
        assert row["irrReason"] == (stored["planningIrr"]["reason"] or "")
    assert any(float(r["difference.planningNpv"]) < 0 for r in rows[1:6])
    for row in rows[6:]:
        assert row["planningNpv"] == row["status"] == row["workUnits"] == ""
    # an exponent and a sign survive the text
    tiny = json.loads(json.dumps(document))
    tiny["cases"][0]["outcome"]["planningNpv"] = -1.5e-07
    assert _parsed(export_csv(export_rows(tiny)))[0]["planningNpv"] == "-1.5e-07"

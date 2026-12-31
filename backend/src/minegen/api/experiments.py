"""Phase 24 (rules 237 and 238): experiments — several cases on ONE
captured input set, kept, run asynchronously and opened again later. A
WHAT_IF experiment changes assumptions on fixed geometry; a LAYOUT_CANDIDATE
experiment designs two candidates of one catalogue again from the same
geology.

    POST /scenarios/{scenario_id}/experiments              define + capture      201
    GET  /scenarios/{scenario_id}/experiments/design-candidates   what a design
                                                           experiment could take
    GET  /experiments                                      list (paged)
    GET  /experiments/{experiment_id}                      definition, provenance, runs
    POST /experiments/{experiment_id}/runs                 register a run        202
    GET  /experiments/{experiment_id}/runs/{run_id}        state, progress, results
    POST /experiments/{experiment_id}/runs/{run_id}/cancel cooperative cancel
    GET  /experiments/{experiment_id}/runs/{run_id}/export a run that has ended, as a file
    GET  /experiments/{experiment_id}/runs/{run_id}/objectives   two objectives over a
                                                           run that has ended (rule 239)

Only the first two routes name a scenario: an experiment is read, run again and
cancelled from what the experiment store keeps, whether the scenario it was
captured from still exists or not. No route here writes to a scenario.

A create or run request may carry an ``Idempotency-Key`` header: the same key
with the same request answers the resource the first request made (200 instead
of 201 / 202 — nothing is captured or run a second time); the same key with
another request is 409 ``EXPERIMENT_REQUEST_KEY_CONFLICT``.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Final, Literal

from fastapi import (
    APIRouter,
    Body,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError

from minegen.api.deps import get_experiment_service
from minegen.api.errors import ROUTER_DESIGN, guard
from minegen.core.models import ErrorDetail
from minegen.experiments.definitions import ExperimentRequest
from minegen.experiments.design import DESIGN_KIND, DesignExperimentRequest
from minegen.experiments.errors import ExperimentError
from minegen.experiments.objectives import MetricKey, ObjectivesQuery, ObjectivesView
from minegen.experiments.records import (
    DesignCandidatesView,
    DesignRunView,
    ExperimentPage,
    ExperimentView,
    RunRequest,
    RunView,
)
from minegen.services.experiment_service import ExperimentService

scenario_router = APIRouter(prefix="/scenarios/{scenario_id}/experiments", tags=["experiments"])
router = APIRouter(prefix="/experiments", tags=["experiments"])

Service = Annotated[ExperimentService, Depends(get_experiment_service)]
RequestKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=200,
        description=(
            "Optional. Repeating a request with the same key and the same content returns "
            "what the first request made; the same key with other content is 409."
        ),
    ),
]


_WHAT_IF_REQUEST: TypeAdapter[ExperimentRequest] = TypeAdapter(ExperimentRequest)
_DESIGN_REQUEST: TypeAdapter[DesignExperimentRequest] = TypeAdapter(DesignExperimentRequest)


def _request_of(body: Any) -> ExperimentRequest | DesignExperimentRequest:
    """The request a create body is. ``kind: LAYOUT_CANDIDATE`` is a design
    request; EVERYTHING else is held against the what-if request exactly as it
    was before a second kind existed — the same model, validated the way a
    declared body is — so a body that is no what-if request is answered with
    the errors it always was. (A union of the two would name its member in
    every ``loc`` and answer a missing or unknown ``kind`` in other words.)"""
    design = isinstance(body, dict) and body.get("kind") == DESIGN_KIND
    try:
        if design:
            return _DESIGN_REQUEST.validate_python(body, from_attributes=True)
        return _WHAT_IF_REQUEST.validate_python(body, from_attributes=True)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**error, "loc": ("body", *error["loc"])} for error in exc.errors(include_url=False)],
            body=body,
        ) from exc


def _inlined(schema: dict[str, Any]) -> dict[str, Any]:
    """A JSON schema with its ``$defs`` written where they are used: an
    OpenAPI operation has no ``$defs`` of its own to point into."""
    defs: dict[str, Any] = schema.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                return walk(defs[ref.removeprefix("#/$defs/")])
            return {key: walk(value) for key, value in node.items() if key != "$defs"}
        if isinstance(node, list):
            return [walk(value) for value in node]
        return node

    inlined: dict[str, Any] = walk(schema)
    return inlined


#: what the create body is documented as: one of the two typed requests
_CREATE_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "oneOf": [
                        _inlined(ExperimentRequest.model_json_schema()),
                        _inlined(DesignExperimentRequest.model_json_schema()),
                    ]
                }
            }
        },
    }
}


def _fail(exc: Exception, scenario_id: str | None = None) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, ExperimentError):
        detail: dict[str, Any] = ErrorDetail(code=exc.code, message=exc.message).model_dump(
            by_alias=True
        )
        detail.update(exc.details)
        return HTTPException(status_code=exc.http_status, detail=detail)
    if scenario_id is not None:
        mapped = guard(scenario_id, exc, router=ROUTER_DESIGN)
        if mapped is not None:
            return mapped
    raise exc


@scenario_router.post("", status_code=status.HTTP_201_CREATED, openapi_extra=_CREATE_BODY)
def create_experiment(
    scenario_id: str,
    body: Annotated[Any, Body()],
    response: Response,
    svc: Service,
    key: RequestKey = None,
) -> ExperimentView:
    """Check the definition, capture the scenario ONCE at
    ``expectedScenarioRevision`` and keep what was captured. Nothing of the
    scenario is written, and nothing is evaluated yet.

    422 ``EXPERIMENT_DEFINITION_INVALID`` / ``EXPERIMENT_LIMIT_EXCEEDED`` (no
    baseline, a duplicate, an unknown factor, too many cases — decided before
    the mine is read); 409 ``READ_SNAPSHOT_CHANGED`` (another revision than the
    expected one, or the mine moved during the capture); 409
    ``SCENARIO_UPGRADE_REQUIRED`` (a document of an earlier schema version is
    never migrated here); 409 ``DEMO_READ_ONLY`` on a demo; 507
    ``EXPERIMENT_STORAGE_INSUFFICIENT``.

    ``kind: LAYOUT_CANDIDATE`` (rule 238) names two candidates of the
    mine's catalogue and which of them is the baseline, at
    ``expectedScenarioRevision`` AND ``expectedLayoutRevision``: the design
    inputs (document, world arrays and commit record, catalogue,
    assumptions) are captured once and kept; no candidate is designed yet.
    422 ``EXPERIMENT_DEFINITION_INVALID`` (not two candidates, one twice, a
    baseline that is not one of them, a candidate that is not in the
    catalogue or is not feasible, ranked and certified there — it is never
    replaced by another); 422 ``EXPERIMENT_DESIGN_UNSUPPORTED`` (the mine
    declares a shaft: ``reasons``); 409 ``LAYOUT_V2_NOT_GENERATED`` /
    ``WORLD_NOT_GENERATED`` and the artifact reader's refusals of a
    catalogue it does not serve."""
    request = _request_of(body)
    try:
        view, created = svc.create(scenario_id, request, key)
    except Exception as exc:
        raise _fail(exc, scenario_id) from exc
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@scenario_router.get("/design-candidates")
def design_candidates(scenario_id: str, svc: Service) -> DesignCandidatesView:
    """What a LAYOUT_CANDIDATE experiment could be defined on, for this mine
    as it is NOW: the two revisions a request has to name, whether a
    candidate of it can be designed again here (``supported``, with the
    reasons when not) and the candidates of its catalogue — each with the
    catalogue's own status and rank and the reason it is not eligible.
    ``selectedInSource`` marks the candidate selected in the mine: a fact
    about the mine, which an experiment neither needs nor changes. Reads
    only."""
    try:
        return svc.design_candidates(scenario_id)
    except Exception as exc:
        raise _fail(exc, scenario_id) from exc


@router.get("")
def list_experiments(
    svc: Service,
    scenario_id: Annotated[
        str | None, Query(alias="scenarioId", description="Only experiments of this scenario.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[
        str | None, Query(description="The ``nextCursor`` of the page before.", max_length=200)
    ] = None,
) -> ExperimentPage:
    """The kept experiments, newest first, a page at a time."""
    try:
        return svc.list(scenario_id=scenario_id, limit=limit, cursor=cursor)
    except Exception as exc:
        raise _fail(exc) from exc


@router.get("/{experiment_id}")
def get_experiment(experiment_id: str, svc: Service) -> ExperimentView:
    """The definition, the record of the capture, the run history, whether
    the kept inputs are still there and how the scenario compares NOW
    (``source.relation``: SAME / CHANGED / DELETED / UNKNOWN). Answers from the
    experiment store: it works when the scenario is gone.

    ``integrity`` says whether the records still belong together — the
    definition is the one that was recorded, the capture it names the one it
    was defined on. ``DAMAGED``: the record is shown as it is stored, nothing
    is derived from it (``source.relation`` and ``inputs.state`` are
    ``UNKNOWN`` when the capture is not its own) and no run is registered.
    ``newRuns`` says whether ``POST …/runs`` would register a run now, the
    refusal it would answer otherwise, and the budget a run gets."""
    try:
        return svc.get(experiment_id)
    except Exception as exc:
        raise _fail(exc) from exc


@router.post("/{experiment_id}/runs", status_code=status.HTTP_202_ACCEPTED)
def start_run(
    experiment_id: str,
    response: Response,
    svc: Service,
    request: RunRequest | None = None,
    key: RequestKey = None,
) -> RunView | DesignRunView:
    """Register a run of every case on the kept inputs and return at once
    (202); poll ``GET …/runs/{runId}``. ``retryOf`` names an ENDED run to be
    run again in full as a new run — the old one stays as it is.

    Refused BEFORE anything is registered or evaluated: 409
    ``EXPERIMENT_RECORD_DAMAGED`` (the experiment, its definition and the
    capture it names do not belong together any more — or the run a retry
    names is not a run of this experiment as it is recorded now; ``problems``
    says what), 409 ``EXPERIMENT_CONTRACT_UNSUPPORTED`` (the experiment, or the
    run a retry names, was recorded under an evaluation contract this build
    does not evaluate: it is read-only), 409 ``EXPERIMENT_INPUTS_DAMAGED`` (the
    kept inputs are not there any more: stored results stay readable), 409
    ``EXPERIMENT_RUN_NOT_FINISHED`` (a retry of a run that has not ended), 429
    ``EXPERIMENT_QUEUE_FULL``.

    A run computes within the budget it is registered with (``budget``, in
    cashflow buckets): a case that needs more is ``execution: ERROR`` with
    ``error.code: EVALUATION_BUDGET_EXCEEDED`` and the run goes on."""
    try:
        view, created = svc.start_run(experiment_id, request, key)
    except Exception as exc:
        raise _fail(exc) from exc
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.get("/{experiment_id}/runs/{run_id}")
def get_run(experiment_id: str, run_id: str, svc: Service) -> RunView | DesignRunView:
    """The state of a run of THIS experiment and every case with what is
    stored for it — from the run's own records: the factors beside a number
    are the factors it was computed with, and ``scenarioId`` / ``snapshotId`` /
    ``contentId`` are what the run was registered on. What the record of the
    experiment says today is a ``warnings`` entry, never mixed in. Looking at
    a run evaluates nothing."""
    try:
        return svc.get_run(experiment_id, run_id)
    except Exception as exc:
        raise _fail(exc) from exc


@router.post("/{experiment_id}/runs/{run_id}/cancel")
def cancel_run(experiment_id: str, run_id: str, svc: Service) -> RunView | DesignRunView:
    """Ask a run to stop: a waiting one ends at once without an evaluation, a
    running one before its next case; what is published stays. Safe to
    repeat, and a run that has ended is returned as it ended."""
    try:
        return svc.cancel_run(experiment_id, run_id)
    except Exception as exc:
        raise _fail(exc) from exc


@router.get("/{experiment_id}/runs/{run_id}/export")
def export_run(
    experiment_id: str,
    run_id: str,
    svc: Service,
    fmt: Annotated[
        Literal["json", "csv"],
        Query(alias="format", description="``json`` (the whole export) or ``csv`` (its rows)."),
    ] = "json",
) -> Response:
    """A run of THIS experiment that has ENDED (SUCCEEDED, PARTIAL, FAILED or
    CANCELLED), as one file made from the stored records alone: the
    definition the run was registered with, every case in its recorded order
    — the ones that were never run included — each outcome as it was stored,
    the differences against the run's baseline, the units and the currency,
    the contracts, and what the run was computed from. ``csv`` is the same
    export as rows (one per case, fixed columns). Nothing is evaluated and no
    mine is read.

    409 ``EXPERIMENT_RUN_NOT_FINISHED`` while the run has not ended; 409
    ``EXPERIMENT_RECORD_DAMAGED`` when the record of the run is not the record
    it was registered as."""
    try:
        exported = svc.export_run(experiment_id, run_id, fmt)
    except Exception as exc:
        raise _fail(exc) from exc
    return Response(
        content=exported.data,
        media_type=exported.media_type,
        headers={"Content-Disposition": f'attachment; filename="{exported.filename}"'},
    )


#: the parameters of the objectives question — every one of them, and no other
_OBJECTIVE_PARAMETERS: Final = ("x", "y", "minPlanningNpv", "maxFirstProductionDay")
#: a bound as it is written: a JSON number (no sign but a minus, no blank, no
#: separator) — what was applied is what was typed
_JSON_NUMBER: Final = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?")


def _vanishes(text: str) -> bool:
    """Written as a number that is not zero, and zero once it is a double
    (``1e-400``, ``-2e-324``). Such a bound would be applied as 0 — and a
    negative number of days would pass as day 0 — which is not what was
    written."""
    mantissa = re.split("[eE]", text, maxsplit=1)[0]
    return float(text) == 0.0 and any(digit in "123456789" for digit in mantissa)


def _query_problems(request: Request) -> list[dict[str, Any]]:
    """What the declared parameters cannot say of a query string: a
    parameter the question does not have (a list of cases, a weight, a
    target), a parameter given twice, a bound that is not written as one
    number, and a bound that is not 0 as written and is 0 as a number."""
    given = request.query_params.multi_items()
    names = [name for name, _value in given]
    problems: list[dict[str, Any]] = []
    for name in dict.fromkeys(names):
        if name not in _OBJECTIVE_PARAMETERS:
            problems.append(
                {
                    "type": "extra_forbidden",
                    "loc": ("query", name),
                    "msg": "not a parameter of this question: it takes "
                    + ", ".join(_OBJECTIVE_PARAMETERS)
                    + " and nothing else",
                }
            )
        elif names.count(name) > 1:
            problems.append(
                {
                    "type": "value_error",
                    "loc": ("query", name),
                    "msg": "given more than once: one value is one question",
                }
            )
    for name, value in given:
        bound = name in _OBJECTIVE_PARAMETERS[2:] and names.count(name) == 1
        if bound and _JSON_NUMBER.fullmatch(value) is None:
            problems.append(
                {
                    "type": "value_error",
                    "loc": ("query", name),
                    "msg": "a bound is one finite number written as a JSON number "
                    "(leave the parameter out for no condition)",
                }
            )
        elif bound and _vanishes(value):
            problems.append(
                {
                    "type": "value_error",
                    "loc": ("query", name),
                    "msg": "this bound is not 0 as it is written and is 0 as a number: "
                    "it is too small to be applied as written (0 is a bound of its own)",
                }
            )
    return problems


@router.get("/{experiment_id}/runs/{run_id}/objectives")
def get_run_objectives(
    experiment_id: str,
    run_id: str,
    request: Request,
    svc: Service,
    x: Annotated[
        MetricKey,
        Query(description="The objective on the X axis: a key of the response's ``metrics``."),
    ],
    y: Annotated[MetricKey, Query(description="The objective on the Y axis; another one than x.")],
    min_planning_npv: Annotated[
        float | None,
        Query(
            alias="minPlanningNpv",
            allow_inf_nan=False,
            description=(
                "Optional condition: a planning NPV of AT LEAST this amount, in the currency "
                "of the capture; the bound is included. A negative amount is a bound."
            ),
        ),
    ] = None,
    max_first_production_day: Annotated[
        float | None,
        Query(
            alias="maxFirstProductionDay",
            ge=0,
            allow_inf_nan=False,
            description=(
                "Optional condition: first production on day AT MOST this, in days; the "
                "bound is included."
            ),
        ),
    ] = None,
) -> ObjectivesView:
    """Two objectives over ONE run of THIS experiment that has ENDED
    (rule 239), from its stored records alone: which cases can be compared
    (``ELIGIBLE``), which have no number this question needs
    (``UNAVAILABLE``, with the stored state and reason), which are outside a
    condition that was set (``OUTSIDE``, with the bound and the value), and —
    when at least two can be compared (``state: READY``) — which are not
    dominated. A dominates B when it is at least as good in both objectives
    and strictly better in one, on the stored numbers as they are: no
    rounding, no tolerance, no weight, no score, no rank. With fewer than
    two comparable cases the state is ``INSUFFICIENT`` and nothing is judged.

    A non-dominated case is not a recommendation, an optimum or a statement
    about safety. Nothing is evaluated, no mine is read and nothing is
    written. Both conditions are optional (a parameter left out is no
    condition; ``0`` is a condition) and are applied whichever objectives
    are chosen; set together, both must hold.

    422 for a key that is not an objective, twice the same objective, a
    parameter this question does not have or one given twice, a bound that
    is empty, not a finite number, too small to be told from 0 as a number
    (``1e-400``), or a negative number of days. 404 for a
    run this experiment does not have. 409 ``EXPERIMENT_RUN_NOT_FINISHED``
    while the run has not ended; 409 ``EXPERIMENT_RECORD_DAMAGED`` when the
    record of the run is not the record it was registered as; 409
    ``EXPERIMENT_OBJECTIVES_UNAVAILABLE`` (``reasonCode``:
    ``CONTRACT_UNSUPPORTED`` / ``CURRENCY_NOT_ESTABLISHED``) when the run can
    be read and its objectives cannot be compared here, and (``reasonCode``:
    ``ECONOMICS_NOT_CONFIGURED``, with the names in ``amounts``) when the
    run was registered on inputs without economic assumptions and THIS
    question names an amount — an objective in the currency or the
    planning-NPV bound; the same run answers a question that names none.
    The run itself and its export answer as before."""
    problems = _query_problems(request)
    if not problems and x == y:
        problems.append(
            {
                "type": "value_error",
                "loc": ("query", "y"),
                "msg": "the two objectives are the same one: a comparison takes two",
            }
        )
    if problems:
        raise RequestValidationError(problems)
    query = ObjectivesQuery(
        x=x,
        y=y,
        # (a bound written ``-0`` is the bound 0)
        min_planning_npv=None if min_planning_npv is None else min_planning_npv + 0.0,
        max_first_production_day=(
            None if max_first_production_day is None else max_first_production_day + 0.0
        ),
    )
    try:
        return svc.objectives(experiment_id, run_id, query)
    except Exception as exc:
        raise _fail(exc) from exc

"""Phase 24 (rule 237): experiments — several what-if cases on ONE captured
input set, kept, run asynchronously and opened again later.

    POST /scenarios/{scenario_id}/experiments              define + capture      201
    GET  /experiments                                      list (paged)
    GET  /experiments/{experiment_id}                      definition, provenance, runs
    POST /experiments/{experiment_id}/runs                 register a run        202
    GET  /experiments/{experiment_id}/runs/{run_id}        state, progress, results
    POST /experiments/{experiment_id}/runs/{run_id}/cancel cooperative cancel

Only the first route names a scenario: an experiment is read, run again and
cancelled from what the experiment store keeps, whether the scenario it was
captured from still exists or not. No route here writes to a scenario.

A create or run request may carry an ``Idempotency-Key`` header: the same key
with the same request answers the resource the first request made (200 instead
of 201 / 202 — nothing is captured or run a second time); the same key with
another request is 409 ``EXPERIMENT_REQUEST_KEY_CONFLICT``.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from minegen.api.deps import get_experiment_service
from minegen.api.errors import ROUTER_DESIGN, guard
from minegen.core.models import ErrorDetail
from minegen.experiments.definitions import ExperimentRequest
from minegen.experiments.errors import ExperimentError
from minegen.experiments.records import (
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


@scenario_router.post("", status_code=status.HTTP_201_CREATED)
def create_experiment(
    scenario_id: str,
    request: ExperimentRequest,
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
    ``EXPERIMENT_STORAGE_INSUFFICIENT``."""
    try:
        view, created = svc.create(scenario_id, request, key)
    except Exception as exc:
        raise _fail(exc, scenario_id) from exc
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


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
) -> RunView:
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
def get_run(experiment_id: str, run_id: str, svc: Service) -> RunView:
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
def cancel_run(experiment_id: str, run_id: str, svc: Service) -> RunView:
    """Ask a run to stop: a waiting one ends at once without an evaluation, a
    running one before its next case; what is published stays. Safe to
    repeat, and a run that has ended is returned as it ended."""
    try:
        return svc.cancel_run(experiment_id, run_id)
    except Exception as exc:
        raise _fail(exc) from exc

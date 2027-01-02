"""Phase 22A/B: the read-only mine analysis and the planning-economics
assumption document."""

from __future__ import annotations

from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool

from minegen.analysis.capacity.models import (
    CapacityBaselinePayload,
    CapacityPayload,
    CapacityRequest,
)
from minegen.analysis.economics import EconomicsConfig, EconomicsConfigResponse
from minegen.analysis.fill_cycle_comparison import (
    FillCycleChoice,
    FillCycleComparisonInvalidError,
    FillCycleComparisonPayload,
)
from minegen.analysis.layout_comparison import LayoutComparisonPayload
from minegen.analysis.models import MineAnalysisPayload
from minegen.analysis.playback import PlaybackPayload
from minegen.analysis.schedule_facts import ScheduleFactsPayload
from minegen.analysis.sensitivity import SensitivityPayload, WhatIfFactors, WhatIfOutcome
from minegen.analysis.timeseries import TimeseriesPayload
from minegen.api.deps import get_analysis_service, get_world_service
from minegen.api.errors import ROUTER_DESIGN, error_response, guard
from minegen.services.analysis_service import AnalysisService
from minegen.services.shared_computation import (
    ComputationBusyError,
    ComputationCancelledError,
    Interest,
)
from minegen.services.world_service import WorldService

router = APIRouter(prefix="/scenarios/{scenario_id}/analysis", tags=["analysis"])

Service = Annotated[AnalysisService, Depends(get_analysis_service)]
Worlds = Annotated[WorldService, Depends(get_world_service)]


def _mapped(scenario_id: str, exc: Exception) -> HTTPException:
    mapped = guard(scenario_id, exc, router=ROUTER_DESIGN)
    if mapped is None:
        raise exc
    return mapped


@router.get("")
def get_mine_analysis(scenario_id: str, svc: Service) -> MineAnalysisPayload:
    """Synchronous READ-ONLY projection of the persisted mine state into
    development / production / schedule / ratio / economics sections. No
    job, no generation, no persistence; a missing source is a NOT_AVAILABLE
    section (200), a present but malformed or inconsistent source a typed
    409 (``ANALYSIS_SOURCE_INCONSISTENT`` / ``ARTIFACT_MALFORMED`` /
    ``READ_SNAPSHOT_CHANGED``)."""
    try:
        return svc.analyze(scenario_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.get("/timeseries")
def get_timeseries(
    scenario_id: str,
    svc: Service,
    bucket_days: Annotated[
        float | None,
        Query(
            alias="bucketDays",
            gt=0.0,
            le=36525.0,
            description="Bucket width in days; default = configured cashflowBucketDays, else 30.",
        ),
    ] = None,
) -> TimeseriesPayload:
    """Hardening PR-2 H3 §6: synchronous READ-ONLY bucketed time series of
    excavated development rock, planned mined tonnes, backfill and (when
    configured) cost / revenue / net / cumulative cashflow, from ONE bound
    snapshot. No persistence, no invalidation; a missing source is a
    NOT_AVAILABLE payload (200), a moving source 409 ``READ_SNAPSHOT_CHANGED``."""
    try:
        return svc.timeseries(scenario_id, bucket_days)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.get("/playback")
def get_playback(scenario_id: str, svc: Service) -> PlaybackPayload:
    """Acceptance C1: synchronous READ-ONLY point-in-time playback of the
    stored baseline schedule — every cumulative quantity (development,
    production, backfill and, when configured, cost / revenue / net cashflow)
    as a piecewise-linear function of the day, stored at its change points
    (``days`` / ``cumulative`` / ``ratePerDay``). The value at a day includes
    the events of that day; the last day equals the mine totals. ONE bound
    snapshot, the SAME ledger entries as the time series; no persistence. A
    missing source is a NOT_AVAILABLE payload (200), a moving source 409
    ``READ_SNAPSHOT_CHANGED``."""
    try:
        return svc.playback(scenario_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.get("/schedule-facts")
def get_schedule_facts(scenario_id: str, svc: Service) -> ScheduleFactsPayload:
    """Acceptance B1: synchronous READ-ONLY facts of the stored baseline
    schedule — milestones (first production; the last development, stoping,
    mucking, backfill and cure days; the end), the chain of tasks that ends
    the schedule with its days per task type, and for Cut & Fill the fill
    cycles. ONE bound snapshot; nothing is generated or stored."""
    try:
        return svc.schedule_facts(scenario_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


#: how often a comparison that is waiting or being computed asks whether the
#: client that asked for it is still connected, seconds
CLIENT_GONE_POLL_S = 0.25
#: the answer to a request whose own client went away before it was answered
#: (nobody reads it): the conventional "client closed request"
HTTP_CLIENT_CLOSED_REQUEST = 499


@router.post("/fill-cycle-comparison")
async def post_fill_cycle_comparison(
    scenario_id: str, choice: FillCycleChoice, request: Request, svc: Service, worlds: Worlds
) -> FillCycleComparisonPayload:
    """Acceptance B2: READ-ONLY comparison of the stored Cut & Fill schedule
    with the schedule of another fill cycle on the SAME mine — milestones,
    fill cycles, the chain that ends each schedule and, when configured, the
    planning economics of both. The other side is generated in memory by the
    product's own production and timeline engines and is dropped; nothing is
    persisted and the stored schedule stays the baseline of everything.
    ``PANEL_LIFT_V2`` needs both of its numbers stated. 422
    ``FILL_CYCLE_COMPARISON_INVALID`` for a mine that is not Cut & Fill or an
    alternative equal to the stored fill cycle; 409 ``READ_SNAPSHOT_CHANGED``
    when a source moved while it was waited for or computed.

    A LIMITED path (PR #73 follow-up R3): requests for the same alternative
    of the same files share one computation; different alternatives take
    turns — one comparison of a mine at a time, two in the process — and the
    request waits for its turn. 429 ``FILL_CYCLE_COMPARISON_BUSY`` when too
    many are waiting already (nothing was queued: ask again later). A request
    whose client goes away is taken off: its comparison gives its turn up, or
    stops at its next stage, unless another request still waits for it."""
    interest = Interest()

    async def watch_the_client() -> None:
        while not await request.is_disconnected():
            await anyio.sleep(CLIENT_GONE_POLL_S)
        interest.leave()

    answer: FillCycleComparisonPayload | None = None
    failure: Exception | None = None
    async with anyio.create_task_group() as watching:
        watching.start_soon(watch_the_client)
        try:
            answer = await run_in_threadpool(
                svc.fill_cycle_comparison, scenario_id, choice, worlds, interest
            )
        except Exception as exc:
            failure = exc
        watching.cancel_scope.cancel()
    if answer is not None:
        return answer
    assert failure is not None
    if isinstance(failure, HTTPException):
        raise failure
    if isinstance(failure, ComputationBusyError):
        raise error_response(
            429,
            "FILL_CYCLE_COMPARISON_BUSY",
            f"fill-cycle comparisons are busy: {failure}",
            running=failure.running,
            waiting=failure.waiting,
        ) from failure
    if isinstance(failure, ComputationCancelledError):
        raise error_response(
            HTTP_CLIENT_CLOSED_REQUEST,
            "FILL_CYCLE_COMPARISON_GIVEN_UP",
            "the request went away before its comparison was answered",
        ) from failure
    if isinstance(failure, FillCycleComparisonInvalidError):
        raise error_response(failure.http_status, failure.code, str(failure)) from failure
    raise _mapped(scenario_id, failure) from failure


@router.get("/sensitivity")
def get_sensitivity(
    scenario_id: str,
    svc: Service,
    perturbation_pct: Annotated[
        list[float] | None,
        Query(
            alias="perturbationPct",
            description="Percent perturbations (repeatable); default ±10, ±20, ±30.",
        ),
    ] = None,
) -> SensitivityPayload:
    """Hardening PR-2 H3 §8.3: READ-ONLY what-if grid — seven economic
    parameters (cashflow recomputed) and two schedule rates (the timeline
    builder rerun IN MEMORY) at the given perturbations. Every value is a
    WHAT-IF OVERRIDE, NOT A SCENARIO VALUE; nothing is persisted."""
    try:
        pct: tuple[float, ...] | None = None
        if perturbation_pct:
            for p in perturbation_pct:
                if p == 0.0 or not (-99.0 <= p <= 900.0):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "code": "VALIDATION_ERROR",
                            "message": "perturbationPct must be non-zero and within [-99, 900]",
                        },
                    )
            pct = tuple(dict.fromkeys(perturbation_pct))
        return svc.sensitivity(scenario_id, pct)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.post("/what-if")
def post_what_if(scenario_id: str, factors: WhatIfFactors, svc: Service) -> WhatIfOutcome:
    """Hardening PR-2 H3 §8.3: ONE explicit what-if override (multiplicative
    factors, 1.0 = the scenario / economics value). Read-only; the result is
    labelled WHAT-IF OVERRIDE — NOT SCENARIO VALUE and never persisted."""
    try:
        return svc.what_if(scenario_id, factors)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.get("/capacity")
def get_capacity_baseline(scenario_id: str, svc: Service) -> CapacityBaselinePayload:
    """E2 (rule 234): what a capacity limit would be applied to — the
    verified baseline schedule's method, fill-cycle mode, existing rates and
    how many preparation, stoping, mucking and backfill tasks it runs at
    once, with the range a limit may take. Read-only; no limit is involved."""
    try:
        return svc.capacity_baseline(scenario_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.post("/capacity")
def post_capacity(scenario_id: str, request: CapacityRequest, svc: Service) -> CapacityPayload:
    """E2 (rule 234): the production capacity comparison. The verified
    baseline schedule is re-timed under a declared limit on how many
    preparation, stoping, mucking and backfill tasks may run at once
    (``FIFO_NONPREEMPTIVE_V1``), and compared with the baseline — milestones,
    use of each limit, unfilled backlog, quantities per year and, when economics
    are configured, the Planning NPV. Read-only: nothing is persisted, and
    the timeline, the 4D view and the exports are unchanged. Every limit is a
    required strictly positive integer (422 otherwise); an inconsistent
    source is the analysis' own 409."""
    try:
        return svc.capacity(scenario_id, request)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.get("/economics-config")
def get_economics_config(scenario_id: str, svc: Service) -> EconomicsConfigResponse:
    """The user-authored planning economics assumptions of this scenario.
    Absent → ``{configured: false, revision: null, config: null}``."""
    try:
        return svc.economics_config(scenario_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.put("/economics-config")
def put_economics_config(
    scenario_id: str, config: EconomicsConfig, svc: Service
) -> EconomicsConfigResponse:
    """Validate → atomic write of ``economics.json`` → content revision.
    Never touches a mine artifact: no geometry, production or timeline
    invalidation follows an economics change."""
    try:
        return svc.put_economics_config(scenario_id, config)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc


@router.get("/layout-comparison")
def get_layout_comparison(scenario_id: str, svc: Service) -> LayoutComparisonPayload:
    """Phase 22C (rules 204–206): synchronous READ-ONLY comparable layout
    development cost per ranked layout-v2 candidate — persisted main-ramp
    length × ramp rate + persisted level-access length × level-access rate.
    No job, no generation, no persistence, no ranking change; no catalogue →
    NOT_AVAILABLE (200), no ``economics.json`` → NOT_CONFIGURED with the
    geometry facts (200); a malformed catalogue → 409 ``ARTIFACT_MALFORMED``,
    a moving source → 409 ``READ_SNAPSHOT_CHANGED``."""
    try:
        return svc.layout_comparison(scenario_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise _mapped(scenario_id, exc) from exc

"""E2 (rule 234) — validated sources + a declared set of limits → the
capacity comparison. Pure: the service takes the bound snapshot; nothing here
touches a file, and nothing it returns is a schedule artifact.

The sources go through the SAME verification as the analysis
(``analysis/builder._development / _production / _schedule`` — the baseline
must hold its own contracts, including rule 233, before a limit is applied to
it). The constrained days then live in types of this package only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from minegen.analysis.builder import (
    AnalysisInputs,
    _development,
    _production,
    _schedule,
    economics_ledger,
    economics_summary,
)
from minegen.analysis.capacity.detail import state_boundary_problem
from minegen.analysis.capacity.models import (
    BASELINE_LABEL,
    CAPACITY_LABEL,
    CAPACITY_LIMIT_MAX,
    POLICY_FIFO_V1,
    CapacityBacklog,
    CapacityBaselineGroup,
    CapacityBaselinePayload,
    CapacityBindingPath,
    CapacityDelta,
    CapacityEconomics,
    CapacityGroupUse,
    CapacityMilestones,
    CapacityPayload,
    CapacityQuantities,
    CapacityRates,
    CapacityRequest,
    CapacitySide,
    CapacityVerification,
    CapacityYear,
    CapacityYearQuantities,
)
from minegen.analysis.capacity.projection import CapacityProblem, Windows, project
from minegen.analysis.capacity.queue import (
    GROUP_OF_TASK_TYPE,
    GROUPS,
    Assigned,
    CapacityInputError,
    solve_fifo,
)
from minegen.analysis.capacity.statistics import (
    backlog,
    binding_path,
    group_use,
    max_concurrent,
    milestones,
    yearly_quantities,
)
from minegen.analysis.capacity.verify import baseline_problem, verify_assignment
from minegen.analysis.cashflow import build_buckets
from minegen.analysis.economics import production_rate
from minegen.analysis.integrity import AnalysisSourceInconsistentError, ProductionUnit
from minegen.analysis.models import AnalysisSources, EconomicsSummary
from minegen.core.enums import MiningMethodType, TaskType
from minegen.core.models import CutFillParameters
from minegen.mining.models import CutFillPayload, ProductionPayload
from minegen.network.models import NetworkPayload
from minegen.scheduling.integrity import same_day
from minegen.scheduling.models import TimelinePayload, TimelineTask

__all__ = ["CapacityEvaluation", "build_capacity", "build_capacity_baseline", "evaluate_capacity"]

NOT_MODELLED: Final = (
    "Equipment routes, travel, shifts, breakdowns and availability.",
    "Equipment shared or switched between operations: the four limits are independent.",
    "A fill plant's flow split between places, or several units sharing one rate.",
    "A threshold that stops mining when unfilled volume grows; the number of open places, "
    "spatial interference and stability are not limits here.",
    "The cost of added crews, rented or new equipment: an NPV difference is the effect of "
    "the changed days only, never an investment recommendation.",
)
_QUANTITY_KEYS: Final = (
    "development_cost",
    "production_mining_cost",
    "processing_cost",
    "backfill_cost",
    "initial_capital_cost",
    "total_revenue",
)


@dataclass(frozen=True)
class _ConstrainedWindows:
    """The constrained days of the verified tasks, for the ledger ONLY
    (``analysis.builder.TaskWindows``). Deliberately not a timeline: it has
    no states, no release days and no serialization."""

    by_task: Mapping[str, tuple[float, float]]
    start_day: float
    end_day: float

    def of(self, task: TimelineTask) -> tuple[float, float]:
        return self.by_task[task.id]


@dataclass(frozen=True)
class CapacityEvaluation:
    """The response plus the per-task result it was computed from (for the
    reproduction script and the tests; the API returns the summary only)."""

    payload: CapacityPayload
    problem: CapacityProblem | None = None
    assigned: Mapping[str, Assigned] | None = None


def build_capacity(inputs: AnalysisInputs, request: CapacityRequest) -> CapacityPayload:
    return evaluate_capacity(inputs, request).payload


def _unavailable(inputs: AnalysisInputs, request: CapacityRequest, reason: str) -> CapacityPayload:
    return CapacityPayload(
        status="NOT_AVAILABLE",
        reason=reason,
        label=CAPACITY_LABEL,
        policy=POLICY_FIFO_V1,
        limits=request.limits,
        sources=_sources(inputs),
        method=None,
        fill_cycle_mode=None,
        unit_kind=None,
        rates=None,
        task_count=None,
        production_task_count=None,
        quantities=None,
        baseline=None,
        constrained=None,
        delta=None,
        groups=[],
        binding_path=None,
        yearly=[],
        economics=None,
        verification=None,
        not_applicable={},
        not_modelled=list(NOT_MODELLED),
    )


def _sources(inputs: AnalysisInputs) -> AnalysisSources:
    return AnalysisSources(
        scenario_revision=inputs.scenario_revision,
        network_revision=inputs.network.revision if inputs.network else None,
        production_revision=inputs.production.revision if inputs.production else None,
        timeline_revision=inputs.timeline.revision if inputs.timeline else None,
        economics_revision=inputs.economics_revision,
    )


@dataclass(frozen=True)
class _Verified:
    """The sources after the analysis' own verification, restated for the
    queue (``project``)."""

    network: NetworkPayload
    payload: ProductionPayload
    units: list[ProductionUnit]
    timeline: TimelinePayload
    per_unit: dict[str, dict[TaskType, TimelineTask]]
    problem: CapacityProblem


def _verified(inputs: AnalysisInputs) -> _Verified | str:
    """The SAME source verification as the analysis (an inconsistent source
    raises its 409); a ``str`` is why the sources are not available."""
    development, network = _development(inputs)
    production, payload, units = _production(inputs)
    schedule, timeline, per_unit = _schedule(inputs, network, payload)
    missing = [
        f"{name} ({section.reason})" if section.reason else name
        for name, section in (
            ("development", development),
            ("production", production),
            ("schedule", schedule),
        )
        if section.availability != "AVAILABLE"
    ]
    if missing:
        return f"SOURCE_NOT_AVAILABLE: requires {'; '.join(missing)}"
    assert network is not None and payload is not None and timeline is not None
    problem = project(timeline, payload, units, per_unit)
    # a limit is applied to the precedence-only earliest-start baseline (rule
    # 82), and a state is re-derived from a task boundary: both must describe
    # what the verified baseline persisted, or nothing is re-timed
    unexplained = baseline_problem(problem.tasks) or state_boundary_problem(problem)
    if unexplained is not None:
        raise AnalysisSourceInconsistentError(f"timeline.json — {unexplained}")
    return _Verified(network, payload, units, timeline, per_unit, problem)


def _totals(problem: CapacityProblem) -> tuple[float, float]:
    stoped = math.fsum(
        problem.tonnes[u] for u, t in problem.unit_tasks.items() if TaskType.STOPING.value in t
    )
    mucked = math.fsum(
        problem.tonnes[u] for u, t in problem.unit_tasks.items() if TaskType.MUCKING.value in t
    )
    return stoped, mucked


def _quantities(problem: CapacityProblem) -> CapacityQuantities:
    stoped, mucked = _totals(problem)
    return CapacityQuantities(
        stoped_tonnes=stoped,
        mucked_tonnes=mucked,
        backfill_m3=math.fsum(problem.backfill_m3.values()) if problem.backfill_m3 else None,
    )


def build_capacity_baseline(inputs: AnalysisInputs) -> CapacityBaselinePayload:
    """What a limit would be applied to (``GET …/analysis/capacity``)."""
    empty = CapacityBaselinePayload(
        status="NOT_AVAILABLE",
        reason=None,
        label=BASELINE_LABEL,
        policies=[POLICY_FIFO_V1],
        limit_min=1,
        limit_max=CAPACITY_LIMIT_MAX,
        sources=_sources(inputs),
        method=None,
        fill_cycle_mode=None,
        unit_kind=None,
        rates=None,
        task_count=None,
        production_task_count=None,
        quantities=None,
        milestones=None,
        backlog=None,
        mucked_tonnes_per_year=None,
        groups=[],
        not_applicable={},
        not_modelled=list(NOT_MODELLED),
    )
    verified = _verified(inputs)
    if isinstance(verified, str):
        return empty.model_copy(update={"reason": verified})
    problem = verified.problem
    method = inputs.scenario.mining.method
    marks = milestones(problem, problem.baseline)
    log = backlog(problem, problem.baseline)
    _stoped, mucked = _totals(problem)
    end_day = float(marks["endDay"] or 0.0)
    unit_rate = _unit_rates(inputs)
    groups: list[CapacityBaselineGroup] = []
    for group in GROUPS:
        ids = [
            t.id
            for t in problem.tasks
            if not t.development and GROUP_OF_TASK_TYPE.get(t.task_type) == group
        ]
        rate, unit = unit_rate[group]
        groups.append(
            CapacityBaselineGroup(
                group=group,
                applicable=bool(ids),
                task_count=len(ids),
                unit_rate=rate,
                rate_unit=unit,
                baseline_max_concurrent=round(max_concurrent(problem.baseline[i] for i in ids)[0]),
            )
        )
    return empty.model_copy(
        update={
            "status": "AVAILABLE",
            "method": method,
            "fill_cycle_mode": _fill_cycle_mode(inputs, problem),
            "unit_kind": problem.unit_kind,
            "rates": _rates(inputs),
            "task_count": len(problem.tasks),
            "production_task_count": sum(1 for t in problem.tasks if not t.development),
            "quantities": _quantities(problem),
            "milestones": CapacityMilestones.model_validate(marks),
            "backlog": None if log is None else CapacityBacklog.model_validate(log),
            "mucked_tonnes_per_year": (mucked * 365.0 / end_day) if end_day > 0.0 else None,
            "groups": groups,
            "not_applicable": _not_applicable(method, problem, marks, log),
        }
    )


def evaluate_capacity(inputs: AnalysisInputs, request: CapacityRequest) -> CapacityEvaluation:
    verified = _verified(inputs)
    if isinstance(verified, str):
        return CapacityEvaluation(_unavailable(inputs, request, verified))
    network, payload, units = verified.network, verified.payload, verified.units
    timeline, per_unit, problem = verified.timeline, verified.per_unit, verified.problem
    scenario = inputs.scenario
    method = scenario.mining.method
    limits = request.limits.model_dump()
    try:
        assigned = solve_fifo(problem.tasks, limits, problem.blocks)
    except CapacityInputError as err:
        raise AnalysisSourceInconsistentError(f"timeline.json — {err}") from err
    constrained: Windows = {tid: (a.start_day, a.end_day) for tid, a in assigned.items()}
    # -- the independent check of the result ---------------------------------- #
    problems = verify_assignment(problem.tasks, limits, problem.blocks, assigned)
    checks = [
        "the baseline is the earliest start of its own dependencies",
        "the baseline's state boundaries follow from its task boundaries",
        "every task is assigned once, with its own duration",
        "no task starts before a predecessor ends or earlier than in the baseline",
        "no development task moved",
        "every window follows from its predecessors and its slot predecessor",
        "no slot holds two tasks at once and no group exceeds its limit",
        "a fill cycle's backfills hold one slot continuously",
    ]
    panel_limit = _panel_limit_problem(inputs, payload, problem, constrained)
    if isinstance(payload, CutFillPayload):
        checks.append("the Cut & Fill panel-concurrency bound still holds")
        if panel_limit is not None:
            problems.append(panel_limit)
    verification = CapacityVerification(holds=not problems, checks=checks, problems=problems)
    if problems:
        refused = _unavailable(
            inputs, request, f"CAPACITY_RESULT_INVALID: {problems[0]}"
        ).model_copy(update={"verification": verification})
        return CapacityEvaluation(refused, problem, assigned)
    # -- both schedules, computed the same way --------------------------------- #
    stats = {"baseline": problem.baseline, "constrained": constrained}
    marks = {side: milestones(problem, windows) for side, windows in stats.items()}
    logs = {side: backlog(problem, windows) for side, windows in stats.items()}
    _stoped, mucked = _totals(problem)
    ends = {side: float(marks[side]["endDay"] or 0.0) for side in stats}
    per_year = {side: (mucked * 365.0 / ends[side]) if ends[side] > 0.0 else None for side in stats}
    # -- economics: the existing ledger at two sets of days --------------------- #
    config = inputs.economics
    summaries: dict[str, EconomicsSummary | None] = {"baseline": None, "constrained": None}
    economics = CapacityEconomics(
        availability="NOT_CONFIGURED",
        reason="Planning economics is not configured.",
        currency_code=None,
        annual_discount_rate=None,
        cashflow_bucket_days=None,
        fixed_operating_cost_per_day=None,
        quantity_costs_identical=None,
        expected_fixed_cost_delta=None,
    )
    if config is not None:
        economics = economics.model_copy(
            update={
                "currency_code": config.currency_code,
                "annual_discount_rate": config.annual_discount_rate,
                "cashflow_bucket_days": config.cashflow_bucket_days,
                "fixed_operating_cost_per_day": config.fixed_operating_cost_per_day,
            }
        )
        if production_rate(config, method) is None:
            economics = economics.model_copy(
                update={
                    "availability": "NOT_AVAILABLE",
                    "reason": f"SOURCE_NOT_AVAILABLE: no production cost rate for {method.value}",
                }
            )
        else:
            ledgers = {
                "baseline": None,
                "constrained": _ConstrainedWindows(
                    constrained, 0.0, float(marks["constrained"]["endDay"] or 0.0)
                ),
            }
            for side, windows in ledgers.items():
                ledger, breakdown = economics_ledger(
                    config,
                    network,
                    payload,
                    units,
                    timeline,
                    per_unit,
                    config.cashflow_bucket_days,
                    windows,
                )
                summaries[side] = economics_summary(
                    breakdown, build_buckets(ledger, config.annual_discount_rate)
                )
            base, moved = summaries["baseline"], summaries["constrained"]
            assert base is not None and moved is not None
            economics = economics.model_copy(
                update={
                    "availability": "AVAILABLE",
                    "reason": None,
                    "quantity_costs_identical": all(
                        math.isclose(getattr(base, k), getattr(moved, k), rel_tol=1e-12, abs_tol=0)
                        for k in _QUANTITY_KEYS
                    ),
                    "expected_fixed_cost_delta": (
                        float(marks["constrained"]["endDay"] or 0.0)
                        - float(marks["baseline"]["endDay"] or 0.0)
                    )
                    * config.fixed_operating_cost_per_day,
                }
            )
    sides = {
        side: CapacitySide(
            milestones=CapacityMilestones.model_validate(marks[side]),
            backlog=None if logs[side] is None else CapacityBacklog.model_validate(logs[side]),
            mucked_tonnes_per_year=per_year[side],
            economics=summaries[side],
        )
        for side in stats
    }
    rates = {t.id: t.basis.rate for t in timeline.tasks}
    payload_out = CapacityPayload(
        status="AVAILABLE",
        reason=None,
        label=CAPACITY_LABEL,
        policy=POLICY_FIFO_V1,
        limits=request.limits,
        sources=_sources(inputs),
        method=method,
        fill_cycle_mode=_fill_cycle_mode(inputs, problem),
        unit_kind=problem.unit_kind,
        rates=_rates(inputs),
        task_count=len(problem.tasks),
        production_task_count=sum(1 for t in problem.tasks if not t.development),
        quantities=_quantities(problem),
        baseline=sides["baseline"],
        constrained=sides["constrained"],
        delta=_delta(sides["baseline"], sides["constrained"]),
        groups=_group_uses(inputs, problem, limits, assigned, rates),
        binding_path=CapacityBindingPath.model_validate(_path(problem, assigned)),
        yearly=_years(problem, marks, stats),
        economics=economics,
        verification=verification,
        not_applicable=_not_applicable(method, problem, marks["baseline"], logs["baseline"]),
        not_modelled=list(NOT_MODELLED),
    )
    return CapacityEvaluation(payload_out, problem, assigned)


def _path(problem: CapacityProblem, assigned: Mapping[str, Assigned]) -> dict[str, Any]:
    path = binding_path(problem, assigned)
    return {
        "targetTaskId": path.get("targetTaskId"),
        "endDay": path["endDay"],
        "taskCount": path["taskCount"],
        "daysByCategory": path["daysByCategory"],
        "unitLinks": path["unitLinks"],
        "reconciles": bool(path.get("reconciles", True)),
    }


def _fill_cycle_mode(inputs: AnalysisInputs, problem: CapacityProblem) -> Any:
    if inputs.scenario.mining.method is not MiningMethodType.CUT_AND_FILL:
        return None
    return "PANEL_LIFT_V2" if problem.cycles else "PER_CUT_V1"


def _rates(inputs: AnalysisInputs) -> CapacityRates:
    scenario = inputs.scenario
    schedule = scenario.schedule
    params = scenario.mining.method_parameters
    cycle = params.fill_cycle if isinstance(params, CutFillParameters) else None
    return CapacityRates(
        preparation_days=(
            schedule.stope_preparation_days if cycle is None else cycle.preparation_days_per_cycle
        ),
        preparation_basis="PER_UNIT" if cycle is None else "PER_FILL_CYCLE",
        stoping_tonnes_per_day=schedule.stoping_tonnes_per_day,
        mucking_tonnes_per_day=schedule.mucking_tonnes_per_day,
        backfill_m3_per_day=schedule.backfill_m3_per_day,
        max_concurrent_panels=(
            params.max_concurrent_panels if isinstance(params, CutFillParameters) else None
        ),
    )


def _unit_rates(inputs: AnalysisInputs) -> dict[str, tuple[float | None, Any]]:
    """What ONE unit of each group performs: the scenario's existing rate."""
    schedule = inputs.scenario.schedule
    return {
        "preparation": (None, None),
        "stoping": (schedule.stoping_tonnes_per_day, "t/day"),
        "mucking": (schedule.mucking_tonnes_per_day, "t/day"),
        "backfill": (schedule.backfill_m3_per_day, "m3/day"),
    }


def _group_uses(
    inputs: AnalysisInputs,
    problem: CapacityProblem,
    limits: Mapping[str, int],
    assigned: Mapping[str, Assigned],
    rates: Mapping[str, float],
) -> list[CapacityGroupUse]:
    unit_rate = _unit_rates(inputs)
    out: list[CapacityGroupUse] = []
    for use in group_use(problem, limits, assigned, rates):
        rate, unit = unit_rate[use.group]
        out.append(
            CapacityGroupUse(
                group=use.group,
                limit=limits[use.group],
                applicable=use.task_count > 0,
                task_count=use.task_count,
                unit_rate=rate,
                rate_unit=unit,
                baseline_max_concurrent=use.baseline_max_concurrent,
                constrained_max_concurrent=use.constrained_max_concurrent,
                constrained_max_rate=use.constrained_max_rate,
                busy_slot_days=use.busy_slot_days,
                slots_used=use.slots_used,
                waited_task_count=use.waited_task_count,
                direct_wait_days_total=use.direct_wait_days_total,
                direct_wait_days_max=use.direct_wait_days_max,
                longest_wait_task_id=use.longest_wait_task_id,
                occupancy=use.occupancy,
                occupancy_period_days=use.occupancy_period_days,
            )
        )
    assert [r.group for r in out] == list(GROUPS)
    return out


def _difference(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def _delta(base: CapacitySide, moved: CapacitySide) -> CapacityDelta:
    m0, m1 = base.milestones, moved.milestones
    b0, b1 = base.backlog, moved.backlog
    e0, e1 = base.economics, moved.economics
    return CapacityDelta(
        first_stoping_start=_difference(m1.first_stoping_start, m0.first_stoping_start),
        first_mucking_end=_difference(m1.first_mucking_end, m0.first_mucking_end),
        last_mucking_end=_difference(m1.last_mucking_end, m0.last_mucking_end),
        last_backfill_end=_difference(m1.last_backfill_end, m0.last_backfill_end),
        last_cure_end=_difference(m1.last_cure_end, m0.last_cure_end),
        end_day=m1.end_day - m0.end_day,
        days_after_last_mucking=_difference(m1.days_after_last_mucking, m0.days_after_last_mucking),
        max_unfilled_objects=(
            None if b0 is None or b1 is None else b1.max_unfilled_objects - b0.max_unfilled_objects
        ),
        max_unfilled_volume_m3=(
            None
            if b0 is None or b1 is None
            else b1.max_unfilled_volume_m3 - b0.max_unfilled_volume_m3
        ),
        mucked_tonnes_per_year=_difference(
            moved.mucked_tonnes_per_year, base.mucked_tonnes_per_year
        ),
        fixed_operating_cost=(
            None if e0 is None or e1 is None else e1.fixed_operating_cost - e0.fixed_operating_cost
        ),
        undiscounted_net_cashflow=(
            None
            if e0 is None or e1 is None
            else e1.undiscounted_net_cashflow - e0.undiscounted_net_cashflow
        ),
        npv=None if e0 is None or e1 is None else e1.npv - e0.npv,
    )


def _years(
    problem: CapacityProblem,
    marks: Mapping[str, Mapping[str, float | None]],
    stats: Mapping[str, Windows],
) -> list[CapacityYear]:
    tables = {
        side: yearly_quantities(problem, stats[side], float(marks[side]["endDay"] or 0.0))
        for side in stats
    }
    count = max(len(rows) for rows in tables.values())

    def cell(side: str, index: int) -> tuple[CapacityYearQuantities | None, bool | None]:
        rows = tables[side]
        if index >= len(rows):
            return None, None
        row = rows[index]
        return (
            CapacityYearQuantities(
                stoped_tonnes=row["stopedTonnes"],
                mucked_tonnes=row["muckedTonnes"],
                backfilled_m3=row["backfilledM3"],
            ),
            bool(row["partial"]),
        )

    years: list[CapacityYear] = []
    for index in range(count):
        base, base_partial = cell("baseline", index)
        moved, moved_partial = cell("constrained", index)
        years.append(
            CapacityYear(
                year=index + 1,
                start_day=index * 365.0,
                baseline=base,
                baseline_partial=base_partial,
                constrained=moved,
                constrained_partial=moved_partial,
            )
        )
    return years


def _not_applicable(
    method: MiningMethodType,
    problem: CapacityProblem,
    marks: Mapping[str, float | None],
    log: Mapping[str, Any] | None,
) -> dict[str, str]:
    out: dict[str, str] = {}
    name = method.value
    for key, task in (
        ("lastBackfillEnd", "BACKFILL"),
        ("lastCureEnd", "CURE_BACKFILL"),
        ("firstStopingStart", "STOPING"),
        ("lastMuckingEnd", "MUCKING"),
    ):
        if marks.get(key) is None:
            out[key] = f"{name} schedules no {task} task"
    if log is None:
        out["backlog"] = f"{name} schedules no BACKFILL task: no fill quantity is defined"
        out["groups.backfill"] = (
            f"{name} schedules no BACKFILL task: the backfill limit applies to nothing"
        )
    if not problem.cycles:
        out["backlog.maxUnfilledCycles"] = "fill cycles exist under PANEL_LIFT_V2 only"
    return out


def _panel_limit_problem(
    inputs: AnalysisInputs,
    payload: Any,
    problem: CapacityProblem,
    constrained: Windows,
) -> str | None:
    """Cut & Fill: panels open on ``[first PREP start, last CURE end)`` never
    exceed ``maxConcurrentPanels`` under the constrained days either (the
    panel slot is held by the ORIGINAL dependencies, which are kept)."""
    if not isinstance(payload, CutFillPayload):
        return None
    params = inputs.scenario.mining.method_parameters
    if not isinstance(params, CutFillParameters):
        return None
    panel_of = {c.id: c.panel_id for c in payload.cuts}
    spans: dict[str, tuple[float, float]] = {}
    prep, cure = TaskType.STOPE_PREPARATION.value, TaskType.CURE_BACKFILL.value
    for cut, by_type in problem.unit_tasks.items():
        panel = panel_of[cut]
        low, high = spans.get(panel, (math.inf, -math.inf))
        if prep in by_type:
            low = min(low, constrained[by_type[prep]][0])
        if cure in by_type:
            high = max(high, constrained[by_type[cure]][1])
        spans[panel] = (low, high)
    open_at_once, day = max_concurrent(s for s in spans.values() if s[1] > s[0])
    if open_at_once > params.max_concurrent_panels and not same_day(
        open_at_once, float(params.max_concurrent_panels)
    ):
        return (
            f"{round(open_at_once)} panels open at once on day {day!r} exceed "
            f"maxConcurrentPanels {params.max_concurrent_panels}"
        )
    return None

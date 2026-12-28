"""E2 (rule 234) — the request and the response of the production capacity
comparison (``POST …/analysis/capacity``). A response is a COMPARISON: it is
never a ``TimelinePayload``, is never persisted and never replaces the
baseline schedule, the 4D view or an export."""

from __future__ import annotations

from typing import Annotated, Final, Literal

from pydantic import Field

from minegen.analysis.models import AnalysisSources, EconomicsSummary
from minegen.core.enums import MiningMethodType
from minegen.core.models import ApiModel

__all__ = [
    "BASELINE_LABEL",
    "CAPACITY_LABEL",
    "CAPACITY_LIMIT_MAX",
    "POLICY_FIFO_V1",
    "CapacityBaselinePayload",
    "CapacityLimits",
    "CapacityPayload",
    "CapacityRequest",
]

POLICY_FIFO_V1: Final = "FIFO_NONPREEMPTIVE_V1"
#: the largest limit a request may carry (the SAME bound in the UI). A limit
#: above the number of tasks behaves like the number of tasks: slots are
#: created only when used, so nothing is allocated for the excess.
CAPACITY_LIMIT_MAX: Final = 1_000_000
CAPACITY_LABEL: Final = "CAPACITY COMPARISON — NOT THE BASELINE SCHEDULE"
BASELINE_LABEL: Final = "BASELINE SCHEDULE — PRECEDENCE ONLY, NO LIMIT APPLIED"

#: a strictly positive integer: a boolean, a string, a fraction, zero and a
#: negative number are all a 422
Limit = Annotated[int, Field(strict=True, ge=1, le=CAPACITY_LIMIT_MAX)]
OperationGroup = Literal["preparation", "stoping", "mucking", "backfill"]


class CapacityLimits(ApiModel):
    """How many tasks of each operation may run at once, over the WHOLE
    schedule. One unit is an independent crew / equipment set that performs
    one task at the task's existing effective rate — not a machine count, and
    two units assume twice the supply."""

    preparation: Limit
    stoping: Limit
    mucking: Limit
    backfill: Limit


class CapacityRequest(ApiModel):
    """Every field is required; there is no default and no "unlimited"."""

    policy: Literal["FIFO_NONPREEMPTIVE_V1"]
    limits: CapacityLimits


class CapacityRates(ApiModel):
    """The scenario's existing effective rates — what one unit performs."""

    #: the per-cut / per-unit value, or the per-cycle value under PANEL_LIFT_V2
    preparation_days: float
    preparation_basis: Literal["PER_UNIT", "PER_FILL_CYCLE"]
    stoping_tonnes_per_day: float
    mucking_tonnes_per_day: float
    backfill_m3_per_day: float = Field(alias="backfillM3PerDay")
    #: Cut & Fill only: the method's own bound on panels open at once (kept
    #: by the original dependencies; not one of the four limits)
    max_concurrent_panels: int | None


class CapacityMilestones(ApiModel):
    """``null`` = the schedule has no such task (see ``notApplicable``)."""

    first_stoping_start: float | None
    first_mucking_end: float | None
    last_mucking_end: float | None
    last_backfill_end: float | None
    last_cure_end: float | None
    end_day: float
    #: schedule end − last MUCKING end
    days_after_last_mucking: float | None


class CapacityBacklog(ApiModel):
    """Planned unfilled backlog (an estimate of the plan, never a limit):
    objects on ``[MUCKING.endDay, BACKFILL.endDay)`` and m³ added at the
    MUCKING end and drawn down over the BACKFILL."""

    object_count: int
    max_unfilled_objects: int
    max_unfilled_objects_day: float | None
    max_wait_before_fill_days: float
    max_wait_before_fill_object_id: str
    max_unfilled_volume_m3: float = Field(alias="maxUnfilledVolumeM3")
    max_unfilled_volume_day: float | None
    total_volume_m3: float = Field(alias="totalVolumeM3")
    residual_volume_m3: float = Field(alias="residualVolumeM3")
    #: PANEL_LIFT_V2 only: fill cycles with an unfilled cut at once
    max_unfilled_cycles: int | None
    max_unfilled_cycles_day: float | None


class CapacitySide(ApiModel):
    """One of the two schedules compared: the baseline or the constrained."""

    milestones: CapacityMilestones
    backlog: CapacityBacklog | None
    #: total mucked tonnes × 365 ÷ the whole schedule's days
    mucked_tonnes_per_year: float | None
    economics: EconomicsSummary | None


class CapacityDelta(ApiModel):
    """Constrained − baseline, always. ``null`` where either side is."""

    first_stoping_start: float | None
    first_mucking_end: float | None
    last_mucking_end: float | None
    last_backfill_end: float | None
    last_cure_end: float | None
    end_day: float
    days_after_last_mucking: float | None
    max_unfilled_objects: int | None
    max_unfilled_volume_m3: float | None = Field(alias="maxUnfilledVolumeM3")
    mucked_tonnes_per_year: float | None
    fixed_operating_cost: float | None
    undiscounted_net_cashflow: float | None
    npv: float | None


class CapacityGroupUse(ApiModel):
    group: OperationGroup
    limit: int
    #: ``False``: the method schedules no task of this group (Room & Pillar
    #: has no BACKFILL) — the limit was accepted and applied to nothing
    applicable: bool
    task_count: int
    #: the existing effective rate of ONE unit (``null`` for preparation)
    unit_rate: float | None
    rate_unit: Literal["t/day", "m3/day"] | None
    baseline_max_concurrent: int
    constrained_max_concurrent: int
    constrained_max_rate: float | None
    busy_slot_days: float
    slots_used: int
    waited_task_count: int
    #: summed over tasks that may wait in parallel — NOT the schedule delay
    direct_wait_days_total: float
    direct_wait_days_max: float
    longest_wait_task_id: str | None
    #: busy slot-days ÷ (limit × occupancyPeriodDays) — an occupancy of the
    #: declared limit, never a machine utilization
    occupancy: float | None
    #: first production PREP start … schedule end (constrained)
    occupancy_period_days: float | None


class CapacityBindingPath(ApiModel):
    """The chain that ends the constrained schedule (original dependencies
    and slot predecessors); its durations add up to the end day."""

    target_task_id: str | None
    end_day: float
    task_count: int
    days_by_category: dict[str, float]
    #: how often the chain passes from a task to the task that held its slot
    unit_links: dict[str, int]
    reconciles: bool


class CapacityYearQuantities(ApiModel):
    stoped_tonnes: float
    mucked_tonnes: float
    backfilled_m3: float = Field(alias="backfilledM3")


class CapacityYear(ApiModel):
    """A 365-day year from day 0 (the discounting year stays 365.25 days)."""

    year: int
    start_day: float
    baseline: CapacityYearQuantities | None
    baseline_partial: bool | None
    constrained: CapacityYearQuantities | None
    constrained_partial: bool | None


class CapacityQuantities(ApiModel):
    """Identical under both schedules — a limit moves tasks, never tonnes."""

    stoped_tonnes: float
    mucked_tonnes: float
    backfill_m3: float | None = Field(alias="backfillM3")


class CapacityEconomics(ApiModel):
    availability: Literal["AVAILABLE", "NOT_CONFIGURED", "NOT_AVAILABLE"]
    reason: str | None
    currency_code: str | None
    annual_discount_rate: float | None
    cashflow_bucket_days: float | None
    fixed_operating_cost_per_day: float | None
    #: revenue, quantity-driven costs, development and capital are the same
    #: under both schedules
    quantity_costs_identical: bool | None
    #: (constrained − baseline days) × the fixed cost per day
    expected_fixed_cost_delta: float | None


class CapacityVerification(ApiModel):
    """The independent check of the constrained result (``verify.py``)."""

    holds: bool
    checks: list[str]
    problems: list[str]


class CapacityBaselineGroup(ApiModel):
    group: OperationGroup
    applicable: bool
    task_count: int
    unit_rate: float | None
    rate_unit: Literal["t/day", "m3/day"] | None
    #: how many tasks of the group the baseline runs at once
    baseline_max_concurrent: int


class CapacityBaselinePayload(ApiModel):
    """``GET …/analysis/capacity`` — what a limit would be applied to: the
    verified baseline schedule's method, rates and concurrency. No limit is
    involved and nothing is compared; the inputs of the comparison start
    empty."""

    status: Literal["AVAILABLE", "NOT_AVAILABLE"]
    reason: str | None
    label: str
    #: the policies a comparison request may name
    policies: list[str]
    #: the inclusive range of every limit of a request
    limit_min: int
    limit_max: int
    sources: AnalysisSources
    method: MiningMethodType | None
    fill_cycle_mode: Literal["PER_CUT_V1", "PANEL_LIFT_V2"] | None
    unit_kind: str | None
    rates: CapacityRates | None
    task_count: int | None
    production_task_count: int | None
    quantities: CapacityQuantities | None
    milestones: CapacityMilestones | None
    backlog: CapacityBacklog | None
    mucked_tonnes_per_year: float | None
    groups: list[CapacityBaselineGroup]
    not_applicable: dict[str, str]
    not_modelled: list[str]


class CapacityPayload(ApiModel):
    status: Literal["AVAILABLE", "NOT_AVAILABLE"]
    reason: str | None
    label: str
    policy: Literal["FIFO_NONPREEMPTIVE_V1"]
    limits: CapacityLimits
    sources: AnalysisSources
    method: MiningMethodType | None
    #: PER_CUT_V1 / PANEL_LIFT_V2 for Cut & Fill, ``null`` otherwise
    fill_cycle_mode: Literal["PER_CUT_V1", "PANEL_LIFT_V2"] | None
    #: STOPE / CUT / ROOM_EXTRACTION
    unit_kind: str | None
    rates: CapacityRates | None
    task_count: int | None
    production_task_count: int | None
    quantities: CapacityQuantities | None
    baseline: CapacitySide | None
    constrained: CapacitySide | None
    delta: CapacityDelta | None
    groups: list[CapacityGroupUse]
    binding_path: CapacityBindingPath | None
    yearly: list[CapacityYear]
    economics: CapacityEconomics | None
    verification: CapacityVerification | None
    #: what a value that is ``null`` or not applicable means, by key
    not_applicable: dict[str, str]
    #: what this comparison does not model — shown with every result
    not_modelled: list[str]

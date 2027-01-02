"""Fill-cycle comparison on ONE mine (acceptance B2):

    POST …/analysis/fill-cycle-comparison   {mode, preparationDaysPerCycle?, maxCycleStrikeM?}

A Cut & Fill mine is scheduled under one of two fill cycles (E1, rule 232):
``PER_CUT_V1`` — every cut is prepared, filled and cured on its own — or
``PANEL_LIFT_V2`` — the cuts of a panel lift share one preparation and one
cure. Which of the two a stored mine would end sooner under could only be
found out by building the other mine. This module answers it on the SAME
mine: the stored schedule on one side, the other fill cycle on the other.

How the other side is produced. Nothing is edited and no file of another
revision is laid over the mine. The scenario the mine was generated from is
taken as it is stored, ONLY its fill cycle is replaced, and the production
plan and the timeline are generated IN MEMORY through the product's own
engines — ``plan_for(CUT_AND_FILL).generate_production`` and
``MineTimelineBuilder`` — from the stored world, levels, network, ramp and
accesses. The result is validated by the analysis's own consistency checks
(``build_analysis``: production ↔ declared fill cycle ↔ timeline) before a
number of it is reported, and then it is dropped.

Two guards make the comparison a comparison:

* THE BASELINE IS THE STORED SCHEDULE. The same in-memory path is first run
  with the stored fill cycle; it must reproduce the stored production plan
  and the stored timeline document for document. If it does not — the files
  were generated from other inputs than the scenario now says — nothing is
  compared (``baselineReproduced = false``), because the "other side" would
  not differ from the stored one by its fill cycle alone.
* THE TWO SIDES ARE THE SAME MINE. Cut ids, cut geometry, each cut's tonnes,
  each backfill's volume and cemented flag, the panels and lifts, and the
  window of every development task are compared one by one; equal totals over
  other cuts are not equality. A difference withholds the comparison
  (``sameMine.equivalent = false``, no other side, no differences) and names
  what differs. The economics of both sides are priced with the one stored
  economics document.

An alternative that cannot be generated (a declared ``maxCycleStrikeM`` the
panels exceed) is a FAILED side with the generator's own reason; the stored
side is reported regardless.

PURE: no store, no file, no service. E2's constrained schedule, a what-if and
an experiment never enter here, and nothing here becomes the baseline of
anything: applying the other fill cycle is the method card's ordinary change
(scenario PUT → regeneration), a separate decision of the user.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, ClassVar, Literal

from pydantic import Field, field_validator, model_validator

from minegen.analysis.builder import AnalysisInputs, SourceRead, build_analysis
from minegen.analysis.cashflow import discount_factor
from minegen.analysis.models import AnalysisSources, Availability
from minegen.analysis.playback import source_identity
from minegen.analysis.sensitivity import SensitivityInputs, verified_base
from minegen.core.enums import MiningMethodType, TaskType
from minegen.core.models import (
    PANEL_LIFT_V2,
    PER_CUT_V1,
    ApiModel,
    CutFillFillCycle,
    CutFillParameters,
    FillCycleMode,
    Scenario,
)
from minegen.design.constraints import DesignContext
from minegen.design.cost_field import DesignCostEvaluator
from minegen.mining.methods.registry import plan_for
from minegen.mining.models import CutFillPayload
from minegen.scheduling.builder import MineTimelineBuilder
from minegen.scheduling.facts import ScheduleFacts, schedule_facts
from minegen.scheduling.models import TimelinePayload
from minegen.world.synthetic_world import SyntheticWorld

__all__ = [
    "FillCycleChoice",
    "FillCycleComparisonInvalidError",
    "FillCycleComparisonPayload",
    "FillCycleDifferences",
    "FillCycleEconomics",
    "FillCycleSide",
    "SameMineCheck",
    "compare_fill_cycles",
]

#: the revision an in-memory document carries instead of a file revision
IN_MEMORY = "IN_MEMORY"


class FillCycleChoice(ApiModel):
    """The fill cycle of one side. ``PANEL_LIFT_V2`` needs BOTH of its numbers,
    stated by the user — nothing is defaulted; ``PER_CUT_V1`` has none.

    A number is a finite positive JSON NUMBER, whole or fractional. Nothing is
    converted into one (PR #73 review R4): ``true`` is not one day — it used
    to be taken for ``1.0``, generated and answered — and the text ``"5"`` is
    not five. What is not a number is refused where the request is read,
    before anything is generated."""

    mode: FillCycleMode
    preparation_days_per_cycle: float | None = Field(default=None, gt=0.0)
    max_cycle_strike_m: float | None = Field(default=None, gt=0.0, alias="maxCycleStrikeM")

    @field_validator("preparation_days_per_cycle", "max_cycle_strike_m", mode="before")
    @classmethod
    def _a_json_number_as_it_was_written(cls, value: Any) -> Any:
        # ``bool`` is a subclass of ``int``: it is asked about first
        if value is None or (isinstance(value, int | float) and not isinstance(value, bool)):
            return value
        raise ValueError(
            f"a JSON number is required, whole or fractional; {type(value).__name__} is "
            "never converted into one"
        )

    def key(self) -> tuple[str, float | None, float | None]:
        """What makes two requests the SAME alternative: the mode and the two
        numbers as numbers (``5`` and ``5.0`` are one)."""
        return (self.mode, self.preparation_days_per_cycle, self.max_cycle_strike_m)

    @model_validator(mode="after")
    def _numbers_belong_to_v2(self) -> FillCycleChoice:
        numbers = (self.preparation_days_per_cycle, self.max_cycle_strike_m)
        if self.mode == PANEL_LIFT_V2 and any(n is None for n in numbers):
            raise ValueError(
                "PANEL_LIFT_V2 needs preparationDaysPerCycle and maxCycleStrikeM, both stated "
                "explicitly: neither has a default"
            )
        if self.mode == PER_CUT_V1 and any(n is not None for n in numbers):
            raise ValueError(
                "PER_CUT_V1 has no preparationDaysPerCycle or maxCycleStrikeM: it prepares "
                "and cures every cut on its own"
            )
        return self

    def as_fill_cycle(self) -> CutFillFillCycle | None:
        if self.mode == PER_CUT_V1:
            return None
        assert self.preparation_days_per_cycle is not None and self.max_cycle_strike_m is not None
        return CutFillFillCycle(
            mode="PANEL_LIFT_V2",
            preparation_days_per_cycle=self.preparation_days_per_cycle,
            max_cycle_strike_m=self.max_cycle_strike_m,
        )

    @classmethod
    def of(cls, parameters: CutFillParameters) -> FillCycleChoice:
        cycle = parameters.fill_cycle
        if cycle is None:
            return cls(mode=PER_CUT_V1)
        return cls(
            mode=PANEL_LIFT_V2,
            preparation_days_per_cycle=cycle.preparation_days_per_cycle,
            max_cycle_strike_m=cycle.max_cycle_strike_m,
        )


class FillCycleEconomics(ApiModel):
    availability: Availability
    reason: str | None
    currency_code: str | None
    #: Baseline Planning NPV of this side's cashflow (mid-bucket convention)
    planning_npv: float | None
    undiscounted_net_cashflow: float | None
    fixed_operating_cost: float | None
    #: the fixed operating cost as the Planning NPV discounts it (bucket by
    #: bucket, the cashflow's own mid-bucket factor)
    discounted_fixed_operating_cost: float | None
    total_cost: float | None
    total_revenue: float | None


class FillCycleSide(ApiModel):
    #: STORED: the mine's own files. IN_MEMORY: generated for this answer only
    origin: Literal["STORED", "IN_MEMORY"]
    fill_cycle: FillCycleChoice
    status: Literal["SUCCESS", "FAILED"]
    #: the generator's own reason when this side could not be produced
    failure_reason: str | None
    facts: ScheduleFacts | None
    production_tonnes: float | None
    backfill_m3: float | None = Field(alias="backfillM3")
    cemented_backfill_m3: float | None = Field(alias="cementedBackfillM3")
    economics: FillCycleEconomics | None


class SameMineCheck(ApiModel):
    """What must be the same on both sides for the difference to be the fill
    cycle's. Every entry is compared item by item, never as a total."""

    equivalent: bool
    cut_ids: bool
    cut_geometry: bool
    cut_tonnes: bool
    backfill_volumes: bool
    backfill_cemented: bool
    panels_and_lifts: bool
    development_tasks: bool
    #: what differs, in words; empty when ``equivalent``
    differences: list[str]


class FillCycleDifferences(ApiModel):
    """Alternative minus stored, in the units of the facts."""

    end_day: float
    first_production_day: float | None
    last_development_day: float | None
    fill_cycle_count: int
    #: days on the chain that ends each schedule, per task type
    critical_path_days: dict[str, float]
    preparation_days: float
    cure_days: float
    planning_npv: float | None
    undiscounted_net_cashflow: float | None
    fixed_operating_cost: float | None
    #: the Planning NPV difference in two parts that add up to it. The fixed
    #: operating cost is paid per day of schedule, so a shorter schedule pays
    #: less of it: ``−Δ discounted fixed operating cost`` …
    planning_npv_from_fixed_cost: float | None
    #: … and the rest — the SAME tonnes and the same other costs falling on
    #: other days (when revenue is recognised), which only discounting sees
    planning_npv_from_timing: float | None


class FillCycleComparisonPayload(ApiModel):
    status: Literal["SUCCESS"] = "SUCCESS"
    sources: AnalysisSources
    #: ONE value over every source revision the answer was computed from
    identity: str
    availability: Availability
    reason: str | None
    #: the stored fill cycle reproduced the stored production and timeline
    baseline_reproduced: bool | None
    baseline: FillCycleSide | None
    alternative: FillCycleSide | None
    same_mine: SameMineCheck | None
    differences: FillCycleDifferences | None
    #: nothing of this answer is stored, and it is the baseline of nothing
    persisted: Literal[False] = False


def _with_fill_cycle(scenario: Scenario, cycle: CutFillFillCycle | None) -> Scenario:
    parameters = scenario.mining.method_parameters
    assert isinstance(parameters, CutFillParameters)
    mining = scenario.mining.model_copy(
        update={"method_parameters": parameters.model_copy(update={"fill_cycle": cycle})}
    )
    return scenario.model_copy(update={"mining": mining})


def _no_checkpoint() -> None:
    return None


def _generate(
    scenario: Scenario,
    world: SyntheticWorld,
    inputs: SensitivityInputs,
    checkpoint: Callable[[], None] = _no_checkpoint,
) -> tuple[CutFillPayload | None, TimelinePayload | None, str | None]:
    """The production plan and the timeline of ``scenario`` on the stored
    world and development — the engines the design service runs, in memory.
    ``checkpoint`` is called before each of the two engines (see
    :func:`compare_fill_cycles`)."""
    assert inputs.levels_payload is not None and inputs.analysis.network is not None
    assert inputs.ramp_payload is not None
    checkpoint()
    hard = DesignCostEvaluator(world, scenario.design, DesignContext.crosscut(scenario.design))
    production = plan_for(scenario.mining.method).generate_production(
        scenario, world, inputs.levels_payload, hard, IN_MEMORY
    )
    if not isinstance(production, CutFillPayload) or production.status != "SUCCESS":
        return None, None, production.failure_reason or "production generation failed"
    checkpoint()
    timeline = MineTimelineBuilder(scenario).build(
        inputs.analysis.network.raw,
        production.model_dump(mode="json", by_alias=True),
        inputs.ramp_payload,
        inputs.levels_payload,
        IN_MEMORY,
        accesses_payload=inputs.accesses_payload,
        shafts_payload=inputs.shafts_payload,
    )
    if timeline.status != "SUCCESS":
        return production, None, timeline.failure_reason or "timeline generation failed"
    return production, timeline, None


def _without_revision(document: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in document.items() if k != "sourceRevision"}


def _economics(inputs: AnalysisInputs) -> FillCycleEconomics:
    section = build_analysis(inputs).economics
    summary = section.summary
    rate = section.annual_discount_rate
    discounted_fixed = (
        None
        if summary is None or rate is None
        else math.fsum(
            b.fixed_operating_cost / discount_factor(b.start_day, b.end_day, rate)
            for b in section.cashflow
        )
    )
    return FillCycleEconomics(
        availability=section.availability,
        reason=section.reason,
        currency_code=section.currency_code,
        planning_npv=None if summary is None else summary.npv,
        undiscounted_net_cashflow=None if summary is None else summary.undiscounted_net_cashflow,
        fixed_operating_cost=None if summary is None else summary.fixed_operating_cost,
        discounted_fixed_operating_cost=discounted_fixed,
        total_cost=None if summary is None else summary.total_cost,
        total_revenue=None if summary is None else summary.total_revenue,
    )


def _side(
    origin: Literal["STORED", "IN_MEMORY"],
    choice: FillCycleChoice,
    production: CutFillPayload,
    timeline: TimelinePayload,
    analysis_inputs: AnalysisInputs,
) -> FillCycleSide:
    return FillCycleSide(
        origin=origin,
        fill_cycle=choice,
        status="SUCCESS",
        failure_reason=None,
        facts=schedule_facts(timeline, production),
        production_tonnes=math.fsum(c.tonnes for c in production.cuts),
        backfill_m3=math.fsum(b.volume_m3 for b in production.backfills),
        cemented_backfill_m3=math.fsum(b.volume_m3 for b in production.backfills if b.cemented),
        economics=_economics(analysis_inputs),
    )


def _same_mine(
    stored: CutFillPayload,
    other: CutFillPayload,
    stored_timeline: TimelinePayload,
    other_timeline: TimelinePayload,
) -> SameMineCheck:
    differences: list[str] = []

    def check(same: bool, what: str) -> bool:
        if not same:
            differences.append(what)
        return same

    ids = check(
        [c.id for c in stored.cuts] == [c.id for c in other.cuts], "the cut ids or their order"
    )
    geometry = check(
        [(c.id, c.local_bounds, c.geometry) for c in stored.cuts]
        == [(c.id, c.local_bounds, c.geometry) for c in other.cuts],
        "the geometry of a cut",
    )
    tonnes = check(
        [(c.id, c.tonnes, c.geometric_volume_m3) for c in stored.cuts]
        == [(c.id, c.tonnes, c.geometric_volume_m3) for c in other.cuts],
        "the tonnes or the volume of a cut",
    )
    volumes = check(
        [(b.source_cut_id, b.volume_m3) for b in stored.backfills]
        == [(b.source_cut_id, b.volume_m3) for b in other.backfills],
        "the backfill volume of a cut",
    )
    cemented = check(
        [(b.source_cut_id, b.cemented) for b in stored.backfills]
        == [(b.source_cut_id, b.cemented) for b in other.backfills],
        "which backfills are cemented",
    )
    structure = check(
        (stored.blocks, stored.panels, stored.lifts, stored.rib_pillars, stored.sequencing)
        == (other.blocks, other.panels, other.lifts, other.rib_pillars, other.sequencing),
        "the blocks, panels, lifts, rib pillars or the sequencing they were generated under",
    )

    def development(timeline: TimelinePayload) -> list[tuple[str, float, float]]:
        return [
            (t.id, t.start_day, t.end_day) for t in timeline.tasks if t.target_kind == "DEVELOPMENT"
        ]

    tasks = check(
        development(stored_timeline) == development(other_timeline),
        "the window of a development task",
    )
    return SameMineCheck(
        equivalent=not differences,
        cut_ids=ids,
        cut_geometry=geometry,
        cut_tonnes=tonnes,
        backfill_volumes=volumes,
        backfill_cemented=cemented,
        panels_and_lifts=structure,
        development_tasks=tasks,
        differences=differences,
    )


def _delta(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else b - a


def _differences(stored: FillCycleSide, other: FillCycleSide) -> FillCycleDifferences:
    a, b = stored.facts, other.facts
    assert a is not None and b is not None
    keys = sorted(set(a.critical_path.days_by_task_type) | set(b.critical_path.days_by_task_type))
    path = {
        k: b.critical_path.days_by_task_type.get(k, 0.0)
        - a.critical_path.days_by_task_type.get(k, 0.0)
        for k in keys
    }
    assert a.fill_cycles is not None and b.fill_cycles is not None
    ea, eb = stored.economics, other.economics
    assert ea is not None and eb is not None
    npv = _delta(ea.planning_npv, eb.planning_npv)
    discounted_fixed = _delta(
        ea.discounted_fixed_operating_cost, eb.discounted_fixed_operating_cost
    )
    from_fixed = None if discounted_fixed is None else -discounted_fixed
    return FillCycleDifferences(
        end_day=b.milestones.end_day - a.milestones.end_day,
        first_production_day=_delta(
            a.milestones.first_production_day, b.milestones.first_production_day
        ),
        last_development_day=_delta(
            a.milestones.last_development_day, b.milestones.last_development_day
        ),
        fill_cycle_count=b.fill_cycles.fill_cycle_count - a.fill_cycles.fill_cycle_count,
        critical_path_days=path,
        preparation_days=path.get(TaskType.STOPE_PREPARATION.value, 0.0),
        cure_days=path.get(TaskType.CURE_BACKFILL.value, 0.0),
        planning_npv=npv,
        undiscounted_net_cashflow=_delta(
            ea.undiscounted_net_cashflow, eb.undiscounted_net_cashflow
        ),
        fixed_operating_cost=_delta(ea.fixed_operating_cost, eb.fixed_operating_cost),
        planning_npv_from_fixed_cost=from_fixed,
        planning_npv_from_timing=None if npv is None or from_fixed is None else npv - from_fixed,
    )


def _in_memory(
    inputs: AnalysisInputs,
    scenario: Scenario,
    production: CutFillPayload,
    timeline: TimelinePayload,
) -> AnalysisInputs:
    """The analysis inputs of an in-memory side: the stored network and
    economics with this side's scenario, production and timeline."""
    return AnalysisInputs(
        scenario=scenario,
        scenario_revision=inputs.scenario_revision,
        world_generated=inputs.world_generated,
        network=inputs.network,
        production=SourceRead(
            model=production,
            raw=production.model_dump(mode="json", by_alias=True),
            revision=IN_MEMORY,
        ),
        timeline=SourceRead(
            model=timeline, raw=timeline.model_dump(mode="json", by_alias=True), revision=IN_MEMORY
        ),
        economics=inputs.economics,
        economics_revision=inputs.economics_revision,
    )


class FillCycleComparisonInvalidError(ValueError):
    """The request is not a comparison: the mine is not Cut & Fill, or the
    alternative is the fill cycle the mine is stored with."""

    code: ClassVar[str] = "FILL_CYCLE_COMPARISON_INVALID"
    http_status: ClassVar[int] = 422


def compare_fill_cycles(
    inputs: SensitivityInputs,
    load_world: Callable[[], SyntheticWorld],
    choice: FillCycleChoice,
    checkpoint: Callable[[], None] = _no_checkpoint,
) -> FillCycleComparisonPayload:
    """The stored schedule beside the schedule of ``choice`` on the same mine.
    ``load_world`` hands over the stored world when — and only when — something
    has to be generated. Raises :class:`FillCycleComparisonInvalidError` for a
    request that is not a comparison, and whatever the analysis's consistency
    checks raise for sources that contradict each other.

    ``checkpoint`` is called before the world is loaded and before each of the
    four engine runs (two production plans, two timelines) — the places
    between the stages that take seconds. It returns, or raises to give the
    comparison up (PR #73 follow-up R3: a comparison nobody waits for any
    more stops there instead of running to its end). It changes no number: a
    comparison that is not given up computes exactly what it computed."""
    analysis = inputs.analysis
    scenario = analysis.scenario
    sources = AnalysisSources(
        scenario_revision=analysis.scenario_revision,
        network_revision=analysis.network.revision if analysis.network else None,
        production_revision=analysis.production.revision if analysis.production else None,
        timeline_revision=analysis.timeline.revision if analysis.timeline else None,
        economics_revision=analysis.economics_revision,
    )
    identity = source_identity(sources)
    parameters = scenario.mining.method_parameters
    if scenario.mining.method is not MiningMethodType.CUT_AND_FILL or not isinstance(
        parameters, CutFillParameters
    ):
        raise FillCycleComparisonInvalidError(
            "a fill-cycle comparison needs a Cut & Fill mine; this mine's method is "
            f"{scenario.mining.method.value}"
        )
    current = FillCycleChoice.of(parameters)
    if choice == current:
        raise FillCycleComparisonInvalidError(
            "the alternative is the fill cycle the mine is stored with: choose the other mode, "
            "or other PANEL_LIFT_V2 numbers"
        )

    def unavailable(reason: str) -> FillCycleComparisonPayload:
        return FillCycleComparisonPayload(
            sources=sources,
            identity=identity,
            availability="NOT_AVAILABLE",
            reason=reason,
            baseline_reproduced=None,
            baseline=None,
            alternative=None,
            same_mine=None,
            differences=None,
        )

    base = verified_base(inputs)
    if base.missing:
        return unavailable(f"SOURCE_NOT_AVAILABLE: requires {', '.join(base.missing)}")
    if inputs.levels_payload is None or inputs.ramp_payload is None:
        return unavailable("SOURCE_NOT_AVAILABLE: requires the level development and the ramp")
    stored_production, stored_timeline = base.payload, base.timeline
    assert isinstance(stored_production, CutFillPayload) and stored_timeline is not None
    assert analysis.production is not None and analysis.timeline is not None
    baseline = _side("STORED", current, stored_production, stored_timeline, analysis)

    checkpoint()
    world = load_world()
    # guard 1 — the stored fill cycle, through the same path, IS the stored mine
    again_production, again_timeline, failure = _generate(scenario, world, inputs, checkpoint)
    reproduced = (
        failure is None
        and again_production is not None
        and again_timeline is not None
        and _without_revision(again_production.model_dump(mode="json", by_alias=True))
        == _without_revision(analysis.production.raw)
        and _without_revision(again_timeline.model_dump(mode="json", by_alias=True))
        == _without_revision(analysis.timeline.raw)
    )
    if not reproduced:
        return FillCycleComparisonPayload(
            sources=sources,
            identity=identity,
            availability="NOT_AVAILABLE",
            reason=(
                "the stored production plan and timeline are not what the stored scenario "
                "generates on the stored world and levels"
                + (f" ({failure})" if failure else "")
                + ": regenerate Production and Schedule before comparing fill cycles"
            ),
            baseline_reproduced=False,
            baseline=baseline,
            alternative=None,
            same_mine=None,
            differences=None,
        )

    other_scenario = _with_fill_cycle(scenario, choice.as_fill_cycle())
    production, timeline, failure = _generate(other_scenario, world, inputs, checkpoint)
    if failure is not None or production is None or timeline is None:
        failed = FillCycleSide(
            origin="IN_MEMORY",
            fill_cycle=choice,
            status="FAILED",
            failure_reason=failure,
            facts=None,
            production_tonnes=None,
            backfill_m3=None,
            cemented_backfill_m3=None,
            economics=None,
        )
        return FillCycleComparisonPayload(
            sources=sources,
            identity=identity,
            availability="AVAILABLE",
            reason=None,
            baseline_reproduced=True,
            baseline=baseline,
            alternative=failed,
            same_mine=None,
            differences=None,
        )
    # guard 2 — the two sides are the same mine, item by item. It is decided
    # BEFORE a number of the other side is priced or reported: a side that is
    # another mine has no place beside the stored one
    same = _same_mine(stored_production, production, stored_timeline, timeline)
    if not same.equivalent:
        return FillCycleComparisonPayload(
            sources=sources,
            identity=identity,
            availability="AVAILABLE",
            reason=None,
            baseline_reproduced=True,
            baseline=baseline,
            alternative=None,
            same_mine=same,
            differences=None,
        )
    alternative = _side(
        "IN_MEMORY",
        choice,
        production,
        timeline,
        _in_memory(analysis, other_scenario, production, timeline),
    )
    return FillCycleComparisonPayload(
        sources=sources,
        identity=identity,
        availability="AVAILABLE",
        reason=None,
        baseline_reproduced=True,
        baseline=baseline,
        alternative=alternative,
        same_mine=same,
        differences=_differences(baseline, alternative),
    )

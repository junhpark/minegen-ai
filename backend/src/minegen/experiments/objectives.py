"""Two objectives over ONE run that has ended (Phase 24E, rule 239): which of
its cases can be compared, which are outside the conditions a reader set,
and which are not dominated.

The question is asked of what is STORED. A case is a row of the run as its
records answer it (``views.run_view``); a value is the number an evaluation
stored — never a rounded one, a difference against the baseline, a normalized
one or a weighted one. Nothing is evaluated, nothing of a mine is read and
nothing is written because the question is asked.

A row is decided in this order, and the first that applies is what it is:

1. UNAVAILABLE — its result cannot be compared: the case did not complete,
   its outcome is not ``AVAILABLE``, or a number this question needs (an
   objective, or the quantity of a condition that is set) is not there. Every
   reason is kept, as it was stored (an IRR that is ``NOT_DEFINED`` says
   ``NO_SIGN_CHANGE`` or ``MULTIPLE_SIGN_CHANGES``). A value is a real,
   finite number or it is absent: nothing is converted into one.
2. OUTSIDE — it can be compared and is outside a condition the reader set
   (``minPlanningNpv``: at least; ``maxFirstProductionDay``: at most; both
   bounds included; both set: both must hold). Every condition it fails is
   said with the value it has. This is a reader's condition, not a statement
   that the design is impossible.
3. ELIGIBLE.

``total = unavailable + outside + eligible``, always.

Fewer than two eligible rows: INSUFFICIENT — nothing is dominated and nothing
is called non-dominated; one row alone is not made the better one. Two or
more: READY, and among the ELIGIBLE rows A dominates B when A is at least as
good in both objectives and strictly better in one (``MIN``: smaller is
better; ``MAX``: larger). Two rows with the same two values do not dominate
each other and both stay. A dominated row names EVERY row that dominates it,
in the order of the run.

A non-dominated row is not a recommendation, not an optimum and not a
statement about safety: it says that in THIS run, for THESE two objectives
and THESE conditions, no other compared row is as good in one and better in
the other.

Pure: a run record and its view in, a document out.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal, get_args

from minegen.core.models import ApiModel
from minegen.experiments.definitions import FACTOR_KEYS
from minegen.experiments.design import DesignDefinition
from minegen.experiments.records import (
    TERMINAL_STATUSES,
    CandidateCaseView,
    CaseView,
    Contracts,
    DesignRunFacts,
    FinalStatus,
    ReasonCode,
    RunRecord,
    RunView,
)

__all__ = [
    "CURRENCY_METRICS",
    "METRICS",
    "OBJECTIVES_FORMAT",
    "UNSUPPORTED_METRICS",
    "MetricKey",
    "ObjectiveCase",
    "ObjectivesQuery",
    "ObjectivesView",
    "cases_of",
    "decide",
    "dominates",
    "objectives_view",
    "stores_an_amount",
]

OBJECTIVES_FORMAT: Final = "experiment-objectives-v1"

MetricKey = Literal[
    "firstProductionDay",
    "planningNpv",
    "undiscountedNetCashflow",
    "planningIrr",
    "mineDurationDays",
]
Direction = Literal["MIN", "MAX"]
UnitKind = Literal["DAYS", "CURRENCY", "FRACTION_PER_YEAR"]
Eligibility = Literal["ELIGIBLE", "OUTSIDE", "UNAVAILABLE"]
Dominance = Literal["NON_DOMINATED", "DOMINATED"]
State = Literal["READY", "INSUFFICIENT"]
ReasonKind = Literal[
    "EXECUTION_NOT_COMPLETED",
    "OUTCOME_NOT_AVAILABLE",
    "METRIC_UNAVAILABLE",
    "BELOW_MIN_PLANNING_NPV",
    "ABOVE_MAX_FIRST_PRODUCTION_DAY",
]


@dataclass(frozen=True)
class _Metric:
    key: MetricKey
    #: the stored outcome field the value is read from
    outcome_field: str
    direction: Direction
    unit_kind: UnitKind


#: the objectives a stored outcome can answer, in the order they are offered
METRICS: Final[tuple[_Metric, ...]] = (
    _Metric("firstProductionDay", "outcome.firstProductionDay", "MIN", "DAYS"),
    _Metric("planningNpv", "outcome.planningNpv", "MAX", "CURRENCY"),
    _Metric("undiscountedNetCashflow", "outcome.undiscountedNetCashflow", "MAX", "CURRENCY"),
    _Metric("planningIrr", "outcome.planningIrr.annualRate", "MAX", "FRACTION_PER_YEAR"),
    _Metric("mineDurationDays", "outcome.mineDurationDays", "MIN", "DAYS"),
)
_BY_KEY: Final[dict[str, _Metric]] = {m.key: m for m in METRICS}
assert tuple(_BY_KEY) == get_args(MetricKey)

#: the metrics whose unit is the currency of the capture
CURRENCY_METRICS: Final[frozenset[str]] = frozenset(
    m.key for m in METRICS if m.unit_kind == "CURRENCY"
)

#: what a reader may look for and a run does not answer: no stored result of
#: a run is a comparable value of these, and none is estimated from another
#: (a gradient or a duration is not a tonnage, a recovery or a risk)
UNSUPPORTED_METRICS: Final[tuple[str, ...]] = (
    "minedTonnes",
    "grade",
    "recovery",
    "dilution",
    "unitProductionCost",
    "ventilation",
    "energy",
    "carbon",
    "safety",
    "groundStability",
    "equipmentUtilisation",
)
NOT_IN_A_RUN: Final = "NO_COMPARABLE_RESULT_IN_RUN"

#: the two conditions a reader may set, and the metric each is a bound of
MIN_PLANNING_NPV: Final = "minPlanningNpv"
MAX_FIRST_PRODUCTION_DAY: Final = "maxFirstProductionDay"


# --------------------------------------------------------------------------- #
# the question
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ObjectivesQuery:
    """Two different objectives, and the conditions that are set (``None``:
    not set — ``0`` is a condition)."""

    x: MetricKey
    y: MetricKey
    min_planning_npv: float | None = None
    max_first_production_day: float | None = None

    def __post_init__(self) -> None:
        for key in (self.x, self.y):
            if key not in _BY_KEY:
                raise ValueError(f"{key!r} is not an objective a run answers")
        if self.x == self.y:
            raise ValueError("the two objectives are the same one")
        for name, value in (
            (MIN_PLANNING_NPV, self.min_planning_npv),
            (MAX_FIRST_PRODUCTION_DAY, self.max_first_production_day),
        ):
            if value is not None and _number(value) is None:
                raise ValueError(f"{name} is not a finite number")
        if self.max_first_production_day is not None and self.max_first_production_day < 0:
            raise ValueError(f"{MAX_FIRST_PRODUCTION_DAY} is a number of days: not negative")

    def required(self) -> tuple[MetricKey, ...]:
        """The metrics a row must have a number of: the two objectives and
        the quantity of every condition that is set — once each, objectives
        first."""
        needed: list[MetricKey] = [self.x, self.y]
        if self.min_planning_npv is not None and "planningNpv" not in needed:
            needed.append("planningNpv")
        if self.max_first_production_day is not None and "firstProductionDay" not in needed:
            needed.append("firstProductionDay")
        return tuple(needed)

    def amounts(self) -> tuple[str, ...]:
        """What in the question is an AMOUNT, by the name it has in a
        request: an objective whose unit is the currency of the capture and
        the planning-NPV bound when it is set — objectives first. Empty: the
        question names no amount and is answered without a currency. (A rate
        of return is a fraction per year, not an amount.)"""
        named: list[str] = [key for key in (self.x, self.y) if key in CURRENCY_METRICS]
        if self.min_planning_npv is not None:
            named.append(MIN_PLANNING_NPV)
        return tuple(named)


# --------------------------------------------------------------------------- #
# a row as it is decided
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ObjectiveCase:
    """One case of a run, as its stored records answer it — all a decision
    needs of it. ``values`` holds what is stored under each metric, AS it is
    stored: a value that is no real finite number is absent, never converted."""

    case_id: str
    ordinal: int
    #: COMPLETED, ERROR, NOT_RUN, DAMAGED (PENDING only while a run goes)
    execution: str
    #: the stored outcome's ``status`` (``None``: there is no outcome)
    outcome_status: str | None = None
    outcome_reason: str | None = None
    #: why the RUN produced no outcome: the error's code and stage
    error_code: str | None = None
    error_stage: str | None = None
    values: Mapping[str, object] = field(default_factory=dict)
    #: the stored IRR's status and reason (``NOT_DEFINED`` / ``NO_SIGN_CHANGE`` …)
    irr_status: str | None = None
    irr_reason: str | None = None


class ObjectiveReason(ApiModel):
    """Why a row is UNAVAILABLE or OUTSIDE — one entry per cause, each with
    what was stored."""

    code: ReasonKind
    #: the metric that has no number, or the one a condition bounds
    metric: MetricKey | None = None
    #: the condition the row is outside of
    constraint: Literal["minPlanningNpv", "maxFirstProductionDay"] | None = None
    #: the stored state: the execution, the outcome's status, the IRR's status
    status: str | None = None
    #: the stored reason: an error code, an outcome reason, an IRR reason —
    #: or, for a value that is stored and is no number, what it is instead
    reason: str | None = None
    #: the stage an error was raised at
    stage: str | None = None
    #: OUTSIDE: the bound that was set and the value the row has
    limit: float | None = None
    actual: float | None = None


@dataclass(frozen=True)
class Decided:
    """What a row is, and — when the run is READY — who dominates it."""

    eligibility: Eligibility
    reasons: tuple[ObjectiveReason, ...]
    dominance: Dominance | None = None
    dominated_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    state: State
    rows: Mapping[str, Decided]
    #: the non-dominated rows, in the order of the run (empty unless READY)
    front: tuple[str, ...]


def _finite(value: float | int) -> bool:
    """A number an answer can state: a finite double, or a whole number a
    finite double holds (``math.isfinite`` raises on a whole number beyond
    every double — a decision does not)."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _number(value: object) -> float | int | None:
    """``value`` when it is a real, finite number — and nothing otherwise. A
    boolean is not a number here, a text is not parsed, NaN, an infinity and
    a whole number no double holds are not values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if _finite(value) else None


def _what_it_is(value: object) -> str:
    if value is None:
        return "NO_VALUE"
    if isinstance(value, (int, float)) and not isinstance(value, bool) and not _finite(value):
        return "NOT_FINITE"
    return "NOT_A_NUMBER"


def _value(case: ObjectiveCase, key: str) -> float | int | None:
    """The number a comparable case has of a metric. An IRR is a number only
    while it is DEFINED: a rate beside ``NOT_DEFINED`` is not one."""
    if key == "planningIrr" and case.irr_status != "DEFINED":
        return None
    return _number(case.values.get(key))


def _missing(case: ObjectiveCase, key: MetricKey) -> ObjectiveReason:
    if key == "planningIrr" and case.irr_status != "DEFINED":
        return ObjectiveReason(
            code="METRIC_UNAVAILABLE", metric=key, status=case.irr_status, reason=case.irr_reason
        )
    return ObjectiveReason(
        code="METRIC_UNAVAILABLE", metric=key, reason=_what_it_is(case.values.get(key))
    )


def _row(case: ObjectiveCase, query: ObjectivesQuery) -> Decided:
    if case.execution != "COMPLETED":
        return Decided(
            "UNAVAILABLE",
            (
                ObjectiveReason(
                    code="EXECUTION_NOT_COMPLETED",
                    status=case.execution,
                    reason=case.error_code,
                    stage=case.error_stage,
                ),
            ),
        )
    if case.outcome_status != "AVAILABLE":
        return Decided(
            "UNAVAILABLE",
            (
                ObjectiveReason(
                    code="OUTCOME_NOT_AVAILABLE",
                    status=case.outcome_status,
                    reason=case.outcome_reason,
                ),
            ),
        )
    missing = tuple(_missing(case, key) for key in query.required() if _value(case, key) is None)
    if missing:
        return Decided("UNAVAILABLE", missing)
    outside: list[ObjectiveReason] = []
    npv, day = _value(case, "planningNpv"), _value(case, "firstProductionDay")
    if query.min_planning_npv is not None:
        assert npv is not None
        if npv < query.min_planning_npv:
            outside.append(
                ObjectiveReason(
                    code="BELOW_MIN_PLANNING_NPV",
                    metric="planningNpv",
                    constraint="minPlanningNpv",
                    limit=query.min_planning_npv,
                    actual=npv,
                )
            )
    if query.max_first_production_day is not None:
        assert day is not None
        if day > query.max_first_production_day:
            outside.append(
                ObjectiveReason(
                    code="ABOVE_MAX_FIRST_PRODUCTION_DAY",
                    metric="firstProductionDay",
                    constraint="maxFirstProductionDay",
                    limit=query.max_first_production_day,
                    actual=day,
                )
            )
    return Decided("OUTSIDE", tuple(outside)) if outside else Decided("ELIGIBLE", ())


def _at_least_as_good(a: float | int, b: float | int, direction: Direction) -> bool:
    return a <= b if direction == "MIN" else a >= b


def dominates(
    a: tuple[float | int, float | int],
    b: tuple[float | int, float | int],
    directions: tuple[Direction, Direction],
) -> bool:
    """A dominates B: at least as good in both objectives, strictly better in
    one. The stored numbers are compared as they are — no tolerance: two
    values a display rounds to the same text are still two values."""
    if not all(_at_least_as_good(a[i], b[i], directions[i]) for i in (0, 1)):
        return False
    return a != b


def decide(cases: Sequence[ObjectiveCase], query: ObjectivesQuery) -> Decision:
    """Every case of a run decided, in the order given (the order of the
    run). The population of the comparison is the ELIGIBLE cases — all of
    them, whatever a screen sorts, searches or hides."""
    seen: set[str] = set()
    for case in cases:
        if case.case_id in seen:
            raise ValueError(f"case {case.case_id!r} is in the run twice")
        seen.add(case.case_id)
    rows = {case.case_id: _row(case, query) for case in cases}
    eligible = [case for case in cases if rows[case.case_id].eligibility == "ELIGIBLE"]
    if len(eligible) < 2:
        return Decision("INSUFFICIENT", rows, ())
    directions = (_BY_KEY[query.x].direction, _BY_KEY[query.y].direction)
    points: dict[str, tuple[float | int, float | int]] = {}
    for case in eligible:
        x, y = _value(case, query.x), _value(case, query.y)
        assert x is not None and y is not None
        points[case.case_id] = (x, y)
    front: list[str] = []
    for case in eligible:
        mine = points[case.case_id]
        by = tuple(
            other.case_id
            for other in eligible
            if other.case_id != case.case_id and dominates(points[other.case_id], mine, directions)
        )
        rows[case.case_id] = Decided(
            "ELIGIBLE", (), "DOMINATED" if by else "NON_DOMINATED", dominated_by=by
        )
        if not by:
            front.append(case.case_id)
    return Decision("READY", rows, tuple(front))


# --------------------------------------------------------------------------- #
# what a request answers
# --------------------------------------------------------------------------- #
class MetricSpec(ApiModel):
    """One entry of the dictionary: an objective a run answers — where its
    value is stored, which way is better and in what unit — or one it does
    not, with the reason."""

    key: str
    supported: bool
    outcome_field: str | None
    direction: Direction | None
    unit_kind: UnitKind | None
    #: ``d``, the currency of the capture (``None``: no assumptions were
    #: captured, so no amount is stored) or ``FRACTION_PER_YEAR``
    unit: str | None
    #: why it is not an objective of a run
    reason_code: str | None


class ObjectiveAxis(ApiModel):
    key: MetricKey
    outcome_field: str
    direction: Direction
    unit_kind: UnitKind
    unit: str | None
    #: every ELIGIBLE row has the same value of it (``None``: none is eligible)
    constant: bool | None


class ObjectiveConstraint(ApiModel):
    #: the metric it bounds, how, and the bound — included
    metric: MetricKey
    bound: Literal["AT_LEAST", "AT_MOST"]
    value: float
    unit: str | None


class ObjectiveConstraints(ApiModel):
    """The conditions that are SET (``None``: not set)."""

    min_planning_npv: ObjectiveConstraint | None
    max_first_production_day: ObjectiveConstraint | None


class ObjectiveCandidate(ApiModel):
    """A design case: the candidate, with the rank, family and gradient the
    catalogue had when the run was registered — kept as they were."""

    candidate_id: str
    rank: int | None
    family: str | None
    target_gradient: float | None


class ObjectiveRow(ApiModel):
    case_id: str
    ordinal: int
    label: str | None
    baseline: bool
    #: a design case's candidate (``None``: a what-if case)
    candidate: ObjectiveCandidate | None
    #: a what-if case's nine multipliers (``None``: a design case — a
    #: candidate is evaluated at every factor 1)
    factors: dict[str, float] | None
    execution: Literal["COMPLETED", "ERROR", "NOT_RUN", "PENDING", "DAMAGED"]
    #: the stored outcome's status (``None``: there is no outcome to read)
    outcome_status: str | None
    #: the stored number of every objective a run answers (``None``: none is
    #: stored, or it cannot be read as one). Raw: nothing is rounded
    values: dict[str, float | None]
    #: the day everything ends — beside the objectives, never one of them
    end_day: float | None
    eligibility: Eligibility
    reasons: list[ObjectiveReason]
    #: ``None``: the row is not ELIGIBLE, or the run is INSUFFICIENT
    dominance: Dominance | None
    #: every row that dominates this one, in the order of the run
    dominated_by_case_ids: list[str]
    #: whether its planning NPV is below zero (``None``: no NPV is stored)
    negative_planning_npv: bool | None


class ObjectiveCoverage(ApiModel):
    """How much of the run the comparison is of. ``total = unavailable +
    outside + eligible``; a row left out by a reader's condition and a row
    without data are counted apart."""

    total: int
    unavailable: int
    outside: int
    eligible: int
    #: ``None`` while the run is INSUFFICIENT: nothing is judged
    non_dominated: int | None
    dominated: int | None
    #: the run did not end SUCCEEDED: what is compared is part of what was asked
    partial_run: bool
    #: every case of the run has data for this question
    complete: bool


class PlanningNpvSummary(ApiModel):
    """The planning NPV of the ELIGIBLE rows, whichever objectives are
    chosen: how many have one and how many of those are below zero."""

    eligible: int
    known: int
    negative: int
    #: every eligible row has an NPV and every one is below zero
    all_negative: bool


class FactorVariation(ApiModel):
    """A what-if input that is not the same in every case of the run."""

    key: str
    minimum: float
    maximum: float
    values: list[float]


class ObjectivesSource(ApiModel):
    """The ONE run the answer is of, as that run's own records say."""

    experiment_id: str
    experiment_name: str | None
    run_id: str
    parent_run_id: str | None
    scenario_id: str
    snapshot_id: str
    content_id: str
    kind: Literal["WHAT_IF", "LAYOUT_CANDIDATE"]
    baseline_case_id: str
    run_status: FinalStatus
    run_reason_code: ReasonCode | None
    run_reason: str | None
    contracts: Contracts
    #: the currency of the capture the run was registered on (``None``: no
    #: assumptions were captured)
    currency_code: str | None
    #: a design run: the kept inputs, the catalogue and the procedure
    design: DesignRunFacts | None


class ObjectivesView(ApiModel):
    format: Literal["experiment-objectives-v1"] = OBJECTIVES_FORMAT
    source: ObjectivesSource
    #: the dictionary: every objective a run answers, and the ones it does not
    metrics: list[MetricSpec]
    x: ObjectiveAxis
    y: ObjectiveAxis
    constraints: ObjectiveConstraints
    state: State
    coverage: ObjectiveCoverage
    planning_npv: PlanningNpvSummary
    #: the non-dominated rows, in the order of the run (empty unless READY)
    front_case_ids: list[str]
    #: every case of the run, in its order
    rows: list[ObjectiveRow]
    #: a what-if run: the inputs that vary over its cases (``None``: a design run)
    varying_factors: list[FactorVariation] | None
    #: what a reader of the run has to know first — as the run answers it
    warnings: list[str]


def cases_of(view: RunView) -> list[ObjectiveCase]:
    """The rows of a run view as a decision takes them. A DAMAGED row has no
    outcome in a view: none of its numbers gets here."""
    cases: list[ObjectiveCase] = []
    for row in view.cases:
        outcome, error = row.outcome, row.error
        values: dict[str, object] = {}
        if outcome is not None:
            values = {
                "firstProductionDay": outcome.first_production_day,
                "planningNpv": outcome.planning_npv,
                "undiscountedNetCashflow": outcome.undiscounted_net_cashflow,
                "planningIrr": outcome.planning_irr.annual_rate,
                "mineDurationDays": outcome.mine_duration_days,
            }
        cases.append(
            ObjectiveCase(
                case_id=row.case_id,
                ordinal=row.ordinal,
                execution=row.execution,
                outcome_status=None if outcome is None else outcome.status,
                outcome_reason=None if outcome is None else outcome.reason,
                error_code=None if error is None else error.code,
                error_stage=None if error is None else error.stage,
                values=values,
                irr_status=None if outcome is None else outcome.planning_irr.status,
                irr_reason=None if outcome is None else outcome.planning_irr.reason,
            )
        )
    return cases


def stores_an_amount(cases: Sequence[ObjectiveCase]) -> bool:
    """Whether a case of the run holds a number of a metric whose unit is
    the currency of its capture. A run registered on a capture without
    economic assumptions stores none; one that does, on a capture that names
    no currency, has amounts whose currency nothing establishes."""
    return any(
        _number(case.values.get(key)) is not None for case in cases for key in CURRENCY_METRICS
    )


def _unit(kind: UnitKind, currency: str | None) -> str | None:
    if kind == "DAYS":
        return "d"
    return currency if kind == "CURRENCY" else "FRACTION_PER_YEAR"


def _dictionary(currency: str | None) -> list[MetricSpec]:
    supported = [
        MetricSpec(
            key=m.key,
            supported=True,
            outcome_field=m.outcome_field,
            direction=m.direction,
            unit_kind=m.unit_kind,
            unit=_unit(m.unit_kind, currency),
            reason_code=None,
        )
        for m in METRICS
    ]
    unsupported = [
        MetricSpec(
            key=key,
            supported=False,
            outcome_field=None,
            direction=None,
            unit_kind=None,
            unit=None,
            reason_code=NOT_IN_A_RUN,
        )
        for key in UNSUPPORTED_METRICS
    ]
    return [*supported, *unsupported]


def _varying(view: RunView) -> list[FactorVariation]:
    out: list[FactorVariation] = []
    for key in FACTOR_KEYS:
        values = sorted({row.factors[key] for row in view.cases if key in row.factors})
        if len(values) > 1:
            out.append(
                FactorVariation(key=key, minimum=values[0], maximum=values[-1], values=values)
            )
    return out


def objectives_view(
    run: RunRecord, view: RunView, *, currency: str | None, query: ObjectivesQuery
) -> ObjectivesView:
    """The answer for ONE ended run. ``run`` is its record (the definition
    is the copy the run was registered with), ``view`` what its stored
    records answer, ``currency`` the currency of the capture the run was
    registered on (``None``: no assumptions were captured). The caller has
    established that the records are the run's own, that the run has ended,
    that its contracts are ones this build reads — and, when there is no
    currency, that the run stores no amount and the question names none
    (``ObjectivesQuery.amounts``, ``stores_an_amount``): an answer never
    states an amount, or a bound on one, without its currency."""
    if view.status not in TERMINAL_STATUSES:
        raise ValueError("the objectives of a run are compared once it has ended")
    cases = cases_of(view)
    if currency is None and (query.amounts() or stores_an_amount(cases)):
        raise ValueError(
            "an amount, or a bound on one, is not answered without the currency of the capture"
        )
    decision = decide(cases, query)
    design = isinstance(run.definition, DesignDefinition)
    by_id = {case.case_id: case for case in cases}
    rows: list[ObjectiveRow] = []
    # (a design run's view holds candidate rows under the same name)
    shown_rows: Sequence[CaseView | CandidateCaseView] = view.cases
    for shown in shown_rows:
        case, decided = by_id[shown.case_id], decision.rows[shown.case_id]
        readable = shown.outcome is not None
        npv = _value(case, "planningNpv") if readable else None
        rows.append(
            ObjectiveRow(
                case_id=shown.case_id,
                ordinal=shown.ordinal,
                label=shown.label,
                baseline=shown.baseline,
                candidate=(
                    ObjectiveCandidate(
                        candidate_id=shown.candidate_id,
                        rank=shown.rank,
                        family=shown.family,
                        target_gradient=shown.target_gradient,
                    )
                    if isinstance(shown, CandidateCaseView)
                    else None
                ),
                factors=None if isinstance(shown, CandidateCaseView) else dict(shown.factors),
                execution=shown.execution,
                outcome_status=case.outcome_status,
                values={m.key: _value(case, m.key) for m in METRICS},
                end_day=None if shown.outcome is None else _number(shown.outcome.end_day),
                eligibility=decided.eligibility,
                reasons=list(decided.reasons),
                dominance=decided.dominance,
                dominated_by_case_ids=list(decided.dominated_by),
                negative_planning_npv=None if npv is None else npv < 0,
            )
        )
    eligible = [row for row in rows if row.eligibility == "ELIGIBLE"]
    known = [row for row in eligible if row.negative_planning_npv is not None]
    negative = sum(1 for row in known if row.negative_planning_npv)
    ready = decision.state == "READY"
    unavailable = sum(1 for row in rows if row.eligibility == "UNAVAILABLE")
    outside = sum(1 for row in rows if row.eligibility == "OUTSIDE")

    def axis(key: MetricKey) -> ObjectiveAxis:
        metric = _BY_KEY[key]
        values = {row.values[key] for row in eligible}
        return ObjectiveAxis(
            key=key,
            outcome_field=metric.outcome_field,
            direction=metric.direction,
            unit_kind=metric.unit_kind,
            unit=_unit(metric.unit_kind, currency),
            constant=None if not eligible else len(values) == 1,
        )

    assert view.status != "QUEUED" and view.status != "RUNNING"
    return ObjectivesView(
        source=ObjectivesSource(
            experiment_id=run.experiment_id,
            experiment_name=run.definition.name,
            run_id=run.run_id,
            parent_run_id=run.parent_run_id,
            scenario_id=run.scenario_id,
            snapshot_id=run.snapshot_id,
            content_id=run.content_id,
            kind=run.definition.kind,
            baseline_case_id=run.definition.baseline_case_id,
            run_status=view.status,
            run_reason_code=view.reason_code,
            run_reason=view.reason,
            contracts=run.contracts,
            currency_code=currency,
            design=(
                DesignRunFacts(
                    design_inputs_id=run.definition.design_inputs_id,
                    catalogue=run.definition.catalogue,
                    procedure=run.definition.procedure,
                )
                if isinstance(run.definition, DesignDefinition)
                else None
            ),
        ),
        metrics=_dictionary(currency),
        x=axis(query.x),
        y=axis(query.y),
        constraints=ObjectiveConstraints(
            min_planning_npv=(
                None
                if query.min_planning_npv is None
                else ObjectiveConstraint(
                    metric="planningNpv",
                    bound="AT_LEAST",
                    value=query.min_planning_npv,
                    unit=currency,
                )
            ),
            max_first_production_day=(
                None
                if query.max_first_production_day is None
                else ObjectiveConstraint(
                    metric="firstProductionDay",
                    bound="AT_MOST",
                    value=query.max_first_production_day,
                    unit="d",
                )
            ),
        ),
        state=decision.state,
        coverage=ObjectiveCoverage(
            total=len(rows),
            unavailable=unavailable,
            outside=outside,
            eligible=len(eligible),
            non_dominated=len(decision.front) if ready else None,
            dominated=len(eligible) - len(decision.front) if ready else None,
            partial_run=view.status != "SUCCEEDED",
            complete=view.status == "SUCCEEDED" and unavailable == 0,
        ),
        planning_npv=PlanningNpvSummary(
            eligible=len(eligible),
            known=len(known),
            negative=negative,
            all_negative=bool(eligible) and len(known) == len(eligible) == negative,
        ),
        front_case_ids=list(decision.front),
        rows=rows,
        varying_factors=None if design else _varying(view),
        warnings=list(view.warnings),
    )

"""Phase 24E (rule 239) — two objectives over ONE ended run, in the FAST tier:
the decision itself (``experiments/objectives.py``), without a mine, a store
or a request.

E01  the directive's five cases A(10,100) B(10,100) C(11,99) D(9,90)
     E(12,110): A, B, D and E are not dominated, C is dominated by A and by B
E02  the two conditions together (NPV at least 100, first production at most
     day 10): only A and B are compared, C is outside BOTH and says so
E03  the stored numbers decide — a difference a display rounds away, the same
     NPV on another day, one objective fixed, everything equal — and the sets
     of case ids are the same whichever objective is X, in whatever order the
     cases come and whichever case is the baseline
E04  a negative NPV and an NPV of 0, a rate of 0, a rate that is not defined
     or not configured, a number only a CONDITION needs, and 0, 1 or 2 cases
     that can be compared

A second, independently written decision (``_oracle``) is held against the
module on seeded populations of up to 100 cases. The same on stored runs
through the service and the route: ``test_experiment_objectives_api.py``.
"""

from __future__ import annotations

import itertools
import json
import math
import random
from typing import Any

import pytest

from minegen.analysis.models import PlanningIrr
from minegen.analysis.sensitivity import WhatIfFactors, WhatIfOutcome
from minegen.experiments.design import DesignDefinition
from minegen.experiments.objectives import (
    CURRENCY_METRICS,
    METRICS,
    OBJECTIVES_FORMAT,
    UNSUPPORTED_METRICS,
    ObjectiveCase,
    ObjectivesQuery,
    ObjectivesView,
    cases_of,
    decide,
    dominates,
    objectives_view,
    stores_an_amount,
)
from minegen.experiments.records import CaseError, CaseResult, RunRecord, RunView
from minegen.experiments.runner import RunExecution, build_final
from minegen.experiments.views import run_view
from tests.experiment_support import GRID, experiment_record, run_record
from tests.test_experiment_design import OUTCOMES, Workshop, _defined, _design_run
from tests.test_experiment_runner import _file

DAY, NPV = "firstProductionDay", "planningNpv"
EARLY_VALUE = ObjectivesQuery(DAY, NPV)


def _case(case_id: str, ordinal: int, day: Any, npv: Any, **over: Any) -> ObjectiveCase:
    """A completed case with an available outcome and the two numbers the
    default question needs."""
    values = {DAY: day, NPV: npv, **over.pop("values", {})}
    return ObjectiveCase(
        case_id=case_id,
        ordinal=ordinal,
        execution=over.pop("execution", "COMPLETED"),
        outcome_status=over.pop("outcome_status", "AVAILABLE"),
        values=values,
        irr_status=over.pop("irr_status", "NOT_DEFINED"),
        irr_reason=over.pop("irr_reason", "MULTIPLE_SIGN_CHANGES"),
        **over,
    )


def _five() -> list[ObjectiveCase]:
    table = {"A": (10, 100), "B": (10, 100), "C": (11, 99), "D": (9, 90), "E": (12, 110)}
    return [_case(name, i, *point) for i, (name, point) in enumerate(table.items(), 1)]


def _sets(cases: list[ObjectiveCase], query: ObjectivesQuery) -> dict[str, Any]:
    """What a decision says, as sets of case ids — what must not depend on an
    order, an axis or a baseline."""
    decision = decide(cases, query)
    rows = decision.rows
    return {
        "state": decision.state,
        "eligible": {c for c, r in rows.items() if r.eligibility == "ELIGIBLE"},
        "outside": {c for c, r in rows.items() if r.eligibility == "OUTSIDE"},
        "unavailable": {c for c, r in rows.items() if r.eligibility == "UNAVAILABLE"},
        "front": set(decision.front),
        "dominatedBy": {c: set(r.dominated_by) for c, r in rows.items() if r.dominated_by},
    }


# --------------------------------------------------------------------------- #
# E01 — the five cases
# --------------------------------------------------------------------------- #
def test_e01_four_of_the_five_are_not_dominated_and_c_names_both_that_dominate_it() -> None:
    cases = _five()
    decision = decide(cases, EARLY_VALUE)
    assert decision.state == "READY"
    assert decision.front == ("A", "B", "D", "E")  # in the order of the run
    assert {c: r.eligibility for c, r in decision.rows.items()} == dict.fromkeys(
        "ABCDE", "ELIGIBLE"
    )
    assert {c: r.dominance for c, r in decision.rows.items()} == {
        "A": "NON_DOMINATED",
        "B": "NON_DOMINATED",
        "C": "DOMINATED",
        "D": "NON_DOMINATED",
        "E": "NON_DOMINATED",
    }
    # EVERY case that dominates, not the first one found
    assert decision.rows["C"].dominated_by == ("A", "B")
    assert all(not decision.rows[c].dominated_by for c in "ABDE")
    assert all(not r.reasons for r in decision.rows.values())


def test_e01_two_cases_with_the_same_two_values_do_not_dominate_each_other() -> None:
    a, b = (10, 100), (10, 100)
    directions: tuple[Any, Any] = ("MIN", "MAX")
    assert not dominates(a, b, directions) and not dominates(b, a, directions)
    # at least as good in both and better in one — each way round
    assert dominates((10, 100), (11, 100), directions)  # earlier, the same value
    assert dominates((10, 101), (10, 100), directions)  # the same day, more value
    assert not dominates((9, 90), (10, 100), directions)  # earlier and less: neither
    assert not dominates((10, 100), (9, 90), directions)
    # the direction is the metric's: with both to be made small the answer turns
    assert dominates((9, 90), (10, 100), ("MIN", "MIN"))
    assert dominates((10, 100), (9, 90), ("MAX", "MAX"))


# --------------------------------------------------------------------------- #
# E02 — the two conditions
# --------------------------------------------------------------------------- #
def test_e02_both_conditions_leave_a_and_b_and_c_says_both_it_is_outside_of() -> None:
    query = ObjectivesQuery(DAY, NPV, min_planning_npv=100, max_first_production_day=10)
    decision = decide(_five(), query)
    rows = decision.rows
    assert decision.state == "READY" and decision.front == ("A", "B")
    assert [rows[c].eligibility for c in "ABCDE"] == [
        "ELIGIBLE",  # exactly ON both bounds: a bound is included
        "ELIGIBLE",
        "OUTSIDE",
        "OUTSIDE",
        "OUTSIDE",
    ]
    assert not any(r.eligibility == "UNAVAILABLE" for r in rows.values())
    assert [(r.code, r.constraint, r.metric, r.limit, r.actual) for r in rows["C"].reasons] == [
        ("BELOW_MIN_PLANNING_NPV", "minPlanningNpv", NPV, 100.0, 99.0),
        ("ABOVE_MAX_FIRST_PRODUCTION_DAY", "maxFirstProductionDay", DAY, 10.0, 11.0),
    ]
    assert [(r.code, r.actual) for r in rows["D"].reasons] == [("BELOW_MIN_PLANNING_NPV", 90.0)]
    assert [(r.code, r.actual) for r in rows["E"].reasons] == [
        ("ABOVE_MAX_FIRST_PRODUCTION_DAY", 12.0)
    ]
    # a row outside a condition is judged by nobody and judges nobody
    assert all(rows[c].dominance is None and not rows[c].dominated_by for c in "CDE")
    assert rows["A"].dominance == rows["B"].dominance == "NON_DOMINATED"


def test_e02_one_condition_alone_and_a_condition_of_zero() -> None:
    only_value = _sets(_five(), ObjectivesQuery(DAY, NPV, min_planning_npv=100))
    assert only_value["eligible"] == {"A", "B", "E"} and only_value["outside"] == {"C", "D"}
    assert only_value["front"] == {"A", "B", "E"}
    only_day = _sets(_five(), ObjectivesQuery(DAY, NPV, max_first_production_day=10))
    assert only_day["eligible"] == {"A", "B", "D"} and only_day["outside"] == {"C", "E"}
    # 0 is a condition, not "no condition"
    cases = [_case("zero", 1, 0, 0), _case("below", 2, 0, -1e-9), _case("later", 3, 1e-9, 5)]
    zero = _sets(cases, ObjectivesQuery(DAY, NPV, min_planning_npv=0, max_first_production_day=0))
    assert zero["eligible"] == {"zero"} and zero["outside"] == {"below", "later"}
    assert zero["state"] == "INSUFFICIENT"
    # a bound below zero is one a reader may set
    negative = _sets(cases, ObjectivesQuery(DAY, NPV, min_planning_npv=-1.0))
    assert negative["outside"] == set() and negative["state"] == "READY"


# --------------------------------------------------------------------------- #
# E03 — the stored numbers decide, whatever the order, the axis, the baseline
# --------------------------------------------------------------------------- #
def test_e03_a_difference_a_display_rounds_away_is_a_difference() -> None:
    cases = [_case("lower", 1, 10, 100.001), _case("higher", 2, 10, 100.002)]
    decision = decide(cases, EARLY_VALUE)
    assert decision.front == ("higher",)
    assert decision.rows["lower"].dominated_by == ("higher",)
    # one unit in the last place of a stored number is still another number
    just_above = math.nextafter(170961788.1424735, math.inf)
    close = [_case("stored", 1, 390.0, 170961788.1424735), _case("above", 2, 390.0, just_above)]
    assert decide(close, EARLY_VALUE).front == ("above",)


def test_e03_the_same_value_on_another_day_and_one_objective_fixed() -> None:
    same_value = [_case("late", 1, 11, 100), _case("early", 2, 10, 100)]
    decision = decide(same_value, EARLY_VALUE)
    assert decision.front == ("early",) and decision.rows["late"].dominated_by == ("early",)
    # every case on the same day: the largest value is alone — and a tie in
    # it leaves both
    fixed = [_case("a", 1, 10, 1), _case("b", 2, 10, 3), _case("c", 3, 10, 2), _case("d", 4, 10, 3)]
    decision = decide(fixed, EARLY_VALUE)
    assert decision.front == ("b", "d")
    assert decision.rows["a"].dominated_by == ("b", "c", "d")
    assert decision.rows["c"].dominated_by == ("b", "d")


def test_e03_cases_that_are_all_equal_are_all_kept() -> None:
    cases = [_case(f"c{i}", i, 10, 100) for i in range(1, 6)]
    decision = decide(cases, EARLY_VALUE)
    assert decision.state == "READY" and decision.front == tuple(c.case_id for c in cases)
    assert all(not r.dominated_by for r in decision.rows.values())


def test_e03_the_sets_are_the_same_whichever_objective_is_x() -> None:
    for bounds in ({}, {"min_planning_npv": 100.0}, {"max_first_production_day": 10.0}):
        assert _sets(_five(), ObjectivesQuery(DAY, NPV, **bounds)) == _sets(
            _five(), ObjectivesQuery(NPV, DAY, **bounds)
        )


def test_e03_the_sets_are_the_same_in_every_order_and_the_lists_follow_the_order() -> None:
    expected = _sets(_five(), EARLY_VALUE)
    for order in itertools.permutations(_five()):
        cases = list(order)
        assert _sets(cases, EARLY_VALUE) == expected
        decision = decide(cases, EARLY_VALUE)
        position = {case.case_id: i for i, case in enumerate(cases)}
        assert list(decision.front) == sorted(decision.front, key=position.__getitem__)
        by = decision.rows["C"].dominated_by
        assert list(by) == sorted(by, key=position.__getitem__) and set(by) == {"A", "B"}


def _oracle(points: dict[str, tuple[float, float]], better: tuple[int, int]) -> dict[str, set[str]]:
    """Who dominates whom, written another way: both objectives turned so
    that larger is better, then a dominator is a DIFFERENT point that is
    nowhere smaller."""
    turned = {c: (p[0] * better[0], p[1] * better[1]) for c, p in points.items()}
    out: dict[str, set[str]] = {}
    for mine, p in turned.items():
        out[mine] = {
            other
            for other, q in turned.items()
            if other != mine and q[0] >= p[0] and q[1] >= p[1] and (q[0] > p[0] or q[1] > p[1])
        }
    return out


@pytest.mark.parametrize("seed", [1, 2, 3, 24])
@pytest.mark.parametrize("count", [2, 9, 100])
def test_e03_the_decision_agrees_with_one_written_another_way(seed: int, count: int) -> None:
    rng = random.Random(seed * 1000 + count)
    # few distinct values: ties and repeated points are the rule, not the exception
    points = {
        f"case_{i:03d}": (float(rng.randint(380, 395)), float(rng.randint(-3, 3)) * 1e6)
        for i in range(count)
    }
    cases = [_case(c, i, *p) for i, (c, p) in enumerate(points.items(), 1)]
    decision = decide(cases, EARLY_VALUE)
    want = _oracle(points, (-1, 1))
    assert {c: set(r.dominated_by) for c, r in decision.rows.items()} == want
    assert set(decision.front) == {c for c, by in want.items() if not by}
    # the pairs of the largest run a request can ask about: 100 × 99
    assert count * (count - 1) <= 9_900


# --------------------------------------------------------------------------- #
# E04 — the values at the edges, and the numbers that are not there
# --------------------------------------------------------------------------- #
def test_e04_a_negative_value_and_a_value_of_zero_are_values() -> None:
    cases = [_case("loss", 1, 10, -5.0), _case("zero", 2, 11, 0.0), _case("worse", 3, 12, -6.0)]
    decision = decide(cases, EARLY_VALUE)
    assert decision.state == "READY" and decision.front == ("loss", "zero")
    assert decision.rows["worse"].dominated_by == ("loss", "zero")
    # at least 0: the zero is inside, the losses are a reader's condition
    at_least_zero = _sets(cases, ObjectivesQuery(DAY, NPV, min_planning_npv=0))
    assert at_least_zero["eligible"] == {"zero"} and at_least_zero["outside"] == {"loss", "worse"}
    # day 0 is a day
    assert decide([_case("now", 1, 0, 1), _case("later", 2, 1, 1)], EARLY_VALUE).front == ("now",)


def test_e04_a_rate_is_a_number_only_while_it_is_defined() -> None:
    by_rate = ObjectivesQuery("planningIrr", NPV)
    defined: dict[str, Any] = {"irr_status": "DEFINED", "irr_reason": None}
    cases = [
        _case("zero", 1, 10, 100, values={"planningIrr": 0.0}, **defined),
        _case("some", 2, 10, 90, values={"planningIrr": 0.25}, **defined),
        _case("none", 3, 10, 80, irr_status="NOT_DEFINED", irr_reason="NO_SIGN_CHANGE"),
        _case("many", 4, 10, 70, irr_status="NOT_DEFINED", irr_reason="MULTIPLE_SIGN_CHANGES"),
        _case("unset", 5, 10, 60, irr_status="NOT_CONFIGURED", irr_reason=None),
        # a number beside NOT_DEFINED is not a rate
        _case(
            "stale", 6, 10, 50, values={"planningIrr": 0.4}, irr_status="NOT_DEFINED",
            irr_reason="NO_SIGN_CHANGE",
        ),
    ]  # fmt: skip
    decision = decide(cases, by_rate)
    rows = decision.rows
    assert decision.state == "READY" and decision.front == ("zero", "some")  # 0 is a rate
    told = {
        c: [(r.code, r.metric, r.status, r.reason) for r in rows[c].reasons]
        for c in ("none", "many", "unset", "stale")
    }
    assert told == {
        "none": [("METRIC_UNAVAILABLE", "planningIrr", "NOT_DEFINED", "NO_SIGN_CHANGE")],
        "many": [("METRIC_UNAVAILABLE", "planningIrr", "NOT_DEFINED", "MULTIPLE_SIGN_CHANGES")],
        "unset": [("METRIC_UNAVAILABLE", "planningIrr", "NOT_CONFIGURED", None)],
        "stale": [("METRIC_UNAVAILABLE", "planningIrr", "NOT_DEFINED", "NO_SIGN_CHANGE")],
    }
    assert all(rows[c].eligibility == "UNAVAILABLE" for c in told)
    # a question that does not ask for the rate is not touched by its absence
    assert _sets(cases, EARLY_VALUE)["unavailable"] == set()
    assert _sets(cases, EARLY_VALUE)["eligible"] == {c.case_id for c in cases}


def test_e04_a_number_only_a_condition_needs() -> None:
    by_life = ObjectivesQuery("mineDurationDays", NPV)
    cases = [
        _case("whole", 1, 10, 100, values={"mineDurationDays": 900.0}),
        _case("no day", 2, None, 90, values={"mineDurationDays": 800.0}),
    ]
    assert _sets(cases, by_life)["eligible"] == {"whole", "no day"}
    bounded = ObjectivesQuery("mineDurationDays", NPV, max_first_production_day=400)
    decision = decide(cases, bounded)
    row = decision.rows["no day"]
    assert row.eligibility == "UNAVAILABLE"  # without data — not outside the condition
    assert [(r.code, r.metric, r.reason) for r in row.reasons] == [
        ("METRIC_UNAVAILABLE", DAY, "NO_VALUE")
    ]
    assert decision.state == "INSUFFICIENT" and decision.rows["whole"].eligibility == "ELIGIBLE"
    assert bounded.required() == ("mineDurationDays", NPV, DAY)
    assert ObjectivesQuery(DAY, NPV, 0, 0).required() == (DAY, NPV)  # once each


@pytest.mark.parametrize("comparable", [0, 1, 2])
def test_e04_fewer_than_two_comparable_cases_are_not_judged(comparable: int) -> None:
    cases = [_case(f"ok{i}", i, 10 + i, 100 - i) for i in range(1, comparable + 1)]
    cases.append(_case("gone", 9, 1, 999, execution="NOT_RUN"))
    decision = decide(cases, EARLY_VALUE)
    if comparable < 2:
        assert decision.state == "INSUFFICIENT" and decision.front == ()
        # one case alone is not made the better one
        assert all(r.dominance is None and not r.dominated_by for r in decision.rows.values())
    else:
        assert decision.state == "READY" and decision.front == ("ok1",)
        assert decision.rows["ok2"].dominated_by == ("ok1",)
    assert sum(1 for r in decision.rows.values() if r.eligibility == "ELIGIBLE") == comparable
    assert decision.rows["gone"].eligibility == "UNAVAILABLE"
    assert decision.rows["gone"].dominance is None


@pytest.mark.parametrize(
    ("stored", "said"),
    [
        (None, "NO_VALUE"),
        (True, "NOT_A_NUMBER"),
        (False, "NOT_A_NUMBER"),
        ("100", "NOT_A_NUMBER"),
        ("", "NOT_A_NUMBER"),
        (float("nan"), "NOT_FINITE"),
        (float("inf"), "NOT_FINITE"),
        (float("-inf"), "NOT_FINITE"),
        ([100], "NOT_A_NUMBER"),
    ],
)
def test_e04_nothing_is_made_into_a_number(stored: Any, said: str) -> None:
    cases = [_case("odd", 1, 10, stored), _case("a", 2, 11, 5), _case("b", 3, 12, 6)]
    decision = decide(cases, EARLY_VALUE)
    row = decision.rows["odd"]
    assert row.eligibility == "UNAVAILABLE"
    assert [(r.code, r.metric, r.reason) for r in row.reasons] == [
        ("METRIC_UNAVAILABLE", NPV, said)
    ]
    # ... and it takes no part: it would dominate both as the number it looks like
    assert decision.front == ("a", "b")


def test_e04_every_missing_number_is_said_and_a_case_without_a_result_says_why() -> None:
    query = ObjectivesQuery("planningIrr", "undiscountedNetCashflow", 0, 400)
    cases = [
        _case("bare", 1, None, None, irr_status="NOT_DEFINED", irr_reason="NO_SIGN_CHANGE"),
        _case("error", 2, 10, 100, execution="ERROR", outcome_status=None,
              error_code="EVALUATION_BUDGET_EXCEEDED", error_stage="BUDGET"),
        _case("not run", 3, 10, 100, execution="NOT_RUN", outcome_status=None),
        _case("damaged", 4, 10, 100, execution="DAMAGED", outcome_status=None),
        _case("refused", 5, 10, 100, outcome_status="NOT_AVAILABLE",
              outcome_reason="TIMELINE_NOT_AVAILABLE"),
        _case("failed", 6, 10, 100, outcome_status="FAILED", outcome_reason="SCHEDULE_FAILED"),
    ]  # fmt: skip
    rows = decide(cases, query).rows
    assert all(r.eligibility == "UNAVAILABLE" for r in rows.values())
    # objectives first, then the quantity of each condition that is set
    assert [(r.metric, r.status, r.reason) for r in rows["bare"].reasons] == [
        ("planningIrr", "NOT_DEFINED", "NO_SIGN_CHANGE"),
        ("undiscountedNetCashflow", None, "NO_VALUE"),
        (NPV, None, "NO_VALUE"),
        (DAY, None, "NO_VALUE"),
    ]
    told = {c: [(r.code, r.status, r.reason, r.stage) for r in rows[c].reasons] for c in rows}
    assert told["error"] == [
        ("EXECUTION_NOT_COMPLETED", "ERROR", "EVALUATION_BUDGET_EXCEEDED", "BUDGET")
    ]
    assert told["not run"] == [("EXECUTION_NOT_COMPLETED", "NOT_RUN", None, None)]
    assert told["damaged"] == [("EXECUTION_NOT_COMPLETED", "DAMAGED", None, None)]
    assert told["refused"] == [
        ("OUTCOME_NOT_AVAILABLE", "NOT_AVAILABLE", "TIMELINE_NOT_AVAILABLE", None)
    ]
    assert told["failed"] == [("OUTCOME_NOT_AVAILABLE", "FAILED", "SCHEDULE_FAILED", None)]


# --------------------------------------------------------------------------- #
# the question itself
# --------------------------------------------------------------------------- #
def test_the_dictionary_is_the_five_stored_results_and_names_what_a_run_does_not_answer() -> None:
    assert [(m.key, m.direction, m.unit_kind) for m in METRICS] == [
        ("firstProductionDay", "MIN", "DAYS"),
        ("planningNpv", "MAX", "CURRENCY"),
        ("undiscountedNetCashflow", "MAX", "CURRENCY"),
        ("planningIrr", "MAX", "FRACTION_PER_YEAR"),
        ("mineDurationDays", "MIN", "DAYS"),
    ]
    assert {"planningNpv", "undiscountedNetCashflow"} == CURRENCY_METRICS
    assert len(UNSUPPORTED_METRICS) == 11 and not set(UNSUPPORTED_METRICS) & {
        m.key for m in METRICS
    }
    assert "endDay" not in {m.key for m in METRICS}  # a detail of a case, never an objective


@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        (("endDay", NPV), "is not an objective a run answers"),
        ((DAY, "minedTonnes"), "is not an objective a run answers"),
        ((NPV, NPV), "the two objectives are the same one"),
        ((DAY, NPV, float("nan")), "minPlanningNpv is not a finite number"),
        ((DAY, NPV, float("inf")), "minPlanningNpv is not a finite number"),
        ((DAY, NPV, None, float("-inf")), "maxFirstProductionDay is not a finite number"),
        ((DAY, NPV, True), "minPlanningNpv is not a finite number"),
        ((DAY, NPV, None, -1), "maxFirstProductionDay is a number of days: not negative"),
        ((DAY, NPV, None, -1e-12), "maxFirstProductionDay is a number of days: not negative"),
    ],
)
def test_a_question_that_is_not_one_is_refused(arguments: tuple[Any, ...], said: str) -> None:
    with pytest.raises(ValueError, match=said):
        ObjectivesQuery(*arguments)


def test_e04_a_whole_number_too_large_for_a_double_is_no_value_and_no_crash() -> None:
    """Independent review (24E) B6: ``math.isfinite(10**400)`` raises. A whole
    number that no finite double holds is not a value an answer can state —
    said like an infinity, never an exception out of a pure decision."""
    huge = 10**400
    cases = [_case("odd", 1, 10, huge), _case("a", 2, 11, 5), _case("b", 3, 12, 6)]
    decision = decide(cases, EARLY_VALUE)
    assert decision.rows["odd"].eligibility == "UNAVAILABLE"
    assert [(r.code, r.metric, r.reason) for r in decision.rows["odd"].reasons] == [
        ("METRIC_UNAVAILABLE", NPV, "NOT_FINITE")
    ]
    assert decision.front == ("a", "b")
    with pytest.raises(ValueError, match="minPlanningNpv is not a finite number"):
        ObjectivesQuery(DAY, NPV, min_planning_npv=huge)
    # a whole number a double holds is a value, compared exactly
    exact = [_case("a", 1, 10, 2**53 + 1), _case("b", 2, 10, 2**53)]
    assert decide(exact, EARLY_VALUE).front == ("a",)


def test_a_case_that_is_in_a_run_twice_is_not_decided() -> None:
    with pytest.raises(ValueError, match="is in the run twice"):
        decide([_case("same", 1, 10, 100), _case("same", 2, 11, 99)], EARLY_VALUE)


# --------------------------------------------------------------------------- #
# a stored run → the document a request answers
# --------------------------------------------------------------------------- #
IRR_MANY = PlanningIrr(status="NOT_DEFINED", annual_rate=None, reason="MULTIPLE_SIGN_CHANGES")


def _outcome(
    factors: dict[str, float], npv: float | None, day: float | None, **over: Any
) -> WhatIfOutcome:
    return WhatIfOutcome(
        status=over.pop("status", "AVAILABLE"),
        reason=over.pop("reason", None),
        factors=WhatIfFactors.model_validate(factors),
        schedule_rebuilt=True,
        planning_npv=npv,
        planning_irr=over.pop("irr", IRR_MANY),
        mine_duration_days=over.pop("life", 1000.0),
        first_production_day=day,
        end_day=over.pop("end", 1000.0),
        undiscounted_net_cashflow=over.pop("cash", None if npv is None else npv * 1.2),
    )  # fmt: skip


#: the 3 × 3 of the directive in a shape close to a real one (C1): three
#: non-dominated cases, every planning NPV below zero
C1_LIKE = [
    (486.3, -9.0e6), (486.3, -8.5e6), (486.3, -8.0e6),
    (390.1, -9.5e6), (390.1, -9.0e6), (390.1, -8.2e6),
    (325.9, -9.9e6), (325.9, -9.4e6), (325.9, -8.6e6),
]  # fmt: skip


def _what_if(
    points: list[tuple[float | None, float | None]] | None = None,
    *,
    errors: dict[int, CaseError] | None = None,
    not_run: set[int] | None = None,
    damaged: dict[int, str] | None = None,
    warnings: list[str] | None = None,
    outcomes: dict[int, WhatIfOutcome] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[RunRecord, RunView]:
    """A run of the 3 × 3 grid (or of ``body``) and what its stored records
    answer — ``points`` is (first production day, planning NPV) per case, in
    the order of the run; positions are from 1."""
    points = C1_LIKE if points is None else points
    errors, not_run, damaged = errors or {}, not_run or set(), damaged or {}
    run = run_record(experiment_record(body or {"axes": GRID, "name": "three by three"}))
    results: dict[str, CaseResult] = {}
    for case, (day, npv) in zip(run.definition.cases, points, strict=True):
        if case.ordinal in not_run:
            continue
        error = errors.get(case.ordinal)
        outcome = (outcomes or {}).get(case.ordinal) or _outcome(case.factors, npv, day)
        results[case.case_id] = CaseResult(
            experiment_id=run.experiment_id,
            run_id=run.run_id,
            case_id=case.case_id,
            ordinal=case.ordinal,
            label=case.label,
            factors=case.factors,
            baseline=case.baseline,
            execution="ERROR" if error else "COMPLETED",
            outcome=None if error else outcome,
            error=error,
            work_units=10,
            started_at="2026-01-01T00:00:02.000Z",
            finished_at="2026-01-01T00:00:03.000Z",
            seconds=1.0,
        )
    final = build_final(
        run,
        {case_id: (result, _file(result)) for case_id, result in results.items()},
        started_at="2026-01-01T00:00:02.000Z",
        finished_at="2026-01-01T00:00:09.000Z",
        cancel_requested_at="2026-01-01T00:00:04.000Z" if not_run else None,
        interruption=None,
        evaluations=len(results),
    )
    ids = {case.ordinal: case.case_id for case in run.definition.cases}
    unreadable = {ids[ordinal]: problem for ordinal, problem in damaged.items()}
    readable = {c: r for c, r in results.items() if c not in unreadable}
    return run, run_view(run, None, final, readable, unreadable, list(warnings or []))


def _document(view: ObjectivesView) -> dict[str, Any]:
    """The document as a request answers it: JSON with the names of the API."""
    text = view.model_dump_json(by_alias=True)
    document = json.loads(text, parse_constant=lambda name: pytest.fail(f"{name} in a document"))
    assert isinstance(document, dict)
    return document


def test_a_run_of_nine_cases_as_the_document_a_request_answers() -> None:
    run, shown = _what_if(warnings=["the experiment record changed since this run"])
    view = objectives_view(run, shown, currency="USD", query=EARLY_VALUE)
    document = _document(view)
    assert document["format"] == OBJECTIVES_FORMAT == "experiment-objectives-v1"
    ids = [case.case_id for case in run.definition.cases]
    # the ONE run it is of, as that run's own record says
    assert document["source"] == {
        "experimentId": run.experiment_id,
        "experimentName": "three by three",
        "runId": run.run_id,
        "parentRunId": None,
        "scenarioId": "mine",
        "snapshotId": run.snapshot_id,
        "contentId": run.content_id,
        "kind": "WHAT_IF",
        "baselineCaseId": run.definition.baseline_case_id,
        "runStatus": "SUCCEEDED",
        "runReasonCode": None,
        "runReason": None,
        "contracts": run.contracts.model_dump(by_alias=True),
        "currencyCode": "USD",
        "design": None,
    }
    assert document["warnings"] == ["the experiment record changed since this run"]
    # the dictionary: five answered — with where, which way and in what — and eleven not
    answered = [m for m in document["metrics"] if m["supported"]]
    assert [(m["key"], m["outcomeField"], m["direction"], m["unit"]) for m in answered] == [
        ("firstProductionDay", "outcome.firstProductionDay", "MIN", "d"),
        ("planningNpv", "outcome.planningNpv", "MAX", "USD"),
        ("undiscountedNetCashflow", "outcome.undiscountedNetCashflow", "MAX", "USD"),
        ("planningIrr", "outcome.planningIrr.annualRate", "MAX", "FRACTION_PER_YEAR"),
        ("mineDurationDays", "outcome.mineDurationDays", "MIN", "d"),
    ]
    refused = [m for m in document["metrics"] if not m["supported"]]
    assert [m["key"] for m in refused] == list(UNSUPPORTED_METRICS)
    assert all(
        m["reasonCode"] == "NO_COMPARABLE_RESULT_IN_RUN" and m["direction"] is None for m in refused
    )
    assert document["x"] == {
        "key": DAY,
        "outcomeField": "outcome.firstProductionDay",
        "direction": "MIN",
        "unitKind": "DAYS",
        "unit": "d",
        "constant": False,
    }
    assert (document["y"]["key"], document["y"]["direction"], document["y"]["unit"]) == (
        NPV,
        "MAX",
        "USD",
    )
    assert document["constraints"] == {"minPlanningNpv": None, "maxFirstProductionDay": None}
    assert document["state"] == "READY"
    assert document["coverage"] == {
        "total": 9,
        "unavailable": 0,
        "outside": 0,
        "eligible": 9,
        "nonDominated": 3,
        "dominated": 6,
        "partialRun": False,
        "complete": True,
    }
    # the last of each row of the grid: the fastest mining rate at each development rate
    assert document["frontCaseIds"] == [ids[2], ids[5], ids[8]]
    assert document["planningNpv"] == {
        "eligible": 9,
        "known": 9,
        "negative": 9,
        "allNegative": True,
    }
    assert document["varyingFactors"] == [
        {"key": "developmentRate", "minimum": 0.8, "maximum": 1.2, "values": [0.8, 1.0, 1.2]},
        {"key": "miningRate", "minimum": 0.8, "maximum": 1.2, "values": [0.8, 1.0, 1.2]},
    ]
    # every case of the run, in its order, with the numbers as they are stored
    rows = document["rows"]
    assert [row["caseId"] for row in rows] == ids and [row["ordinal"] for row in rows] == list(
        range(1, 10)
    )
    assert [row["baseline"] for row in rows] == [i == 4 for i in range(9)]
    for row, (day, npv), case in zip(rows, C1_LIKE, run.definition.cases, strict=True):
        assert row["values"] == {
            "firstProductionDay": day,
            "planningNpv": npv,
            "undiscountedNetCashflow": npv * 1.2,
            "planningIrr": None,
            "mineDurationDays": 1000.0,
        }
        assert row["factors"] == case.factors and row["candidate"] is None
        assert row["endDay"] == 1000.0 and row["negativePlanningNpv"] is True
        assert row["execution"] == "COMPLETED" and row["outcomeStatus"] == "AVAILABLE"
        assert row["eligibility"] == "ELIGIBLE" and row["reasons"] == []
    assert rows[0]["dominance"] == "DOMINATED"
    # EVERY case that is as early and worth as much, in the order of the run
    assert rows[0]["dominatedByCaseIds"] == [ids[1], ids[2], ids[4], ids[5], ids[8]]
    assert rows[3]["dominatedByCaseIds"] == [ids[4], ids[5], ids[7], ids[8]]
    assert all(rows[i]["dominatedByCaseIds"] == [] for i in (2, 5, 8))
    # the same question asked again is the same document, byte for byte
    again = objectives_view(run, shown, currency="USD", query=EARLY_VALUE)
    assert again.model_dump_json(by_alias=True) == view.model_dump_json(by_alias=True)


def test_the_conditions_of_the_directive_on_a_run_whose_values_are_all_negative() -> None:
    run, shown = _what_if()
    ids = [case.case_id for case in run.definition.cases]
    at_least_zero = objectives_view(
        run, shown, currency="USD", query=ObjectivesQuery(DAY, NPV, min_planning_npv=0)
    )
    document = _document(at_least_zero)
    assert document["state"] == "INSUFFICIENT" and document["frontCaseIds"] == []
    assert document["coverage"] == {
        "total": 9,
        "unavailable": 0,
        "outside": 9,
        "eligible": 0,
        "nonDominated": None,  # nothing is judged — not "none is non-dominated"
        "dominated": None,
        "partialRun": False,
        "complete": True,
    }
    assert document["constraints"]["minPlanningNpv"] == {
        "metric": NPV,
        "bound": "AT_LEAST",
        "value": 0.0,
        "unit": "USD",
    }
    assert document["planningNpv"] == {
        "eligible": 0,
        "known": 0,
        "negative": 0,
        "allNegative": False,
    }
    assert document["x"]["constant"] is None
    first = document["rows"][0]
    assert first["eligibility"] == "OUTSIDE" and first["dominance"] is None
    assert first["reasons"] == [
        {
            "code": "BELOW_MIN_PLANNING_NPV",
            "metric": NPV,
            "constraint": "minPlanningNpv",
            "status": None,
            "reason": None,
            "stage": None,
            "limit": 0.0,
            "actual": -9.0e6,
        }
    ]
    assert first["values"][NPV] == -9.0e6  # a row outside a condition keeps its numbers
    by_400 = objectives_view(
        run, shown, currency="USD", query=ObjectivesQuery(DAY, NPV, max_first_production_day=400)
    )
    document = _document(by_400)
    assert document["state"] == "READY" and document["frontCaseIds"] == [ids[5], ids[8]]
    assert (document["coverage"]["outside"], document["coverage"]["eligible"]) == (3, 6)
    assert document["constraints"]["maxFirstProductionDay"] == {
        "metric": DAY,
        "bound": "AT_MOST",
        "value": 400.0,
        "unit": "d",
    }


def test_another_objective_over_the_same_run_is_another_answer() -> None:
    """The directive's second flow: with the cashflow that is not discounted
    ONE case is the earliest and worth the most."""
    run, _shown = _what_if()
    ids = [case.case_id for case in run.definition.cases]
    outcomes = {
        case.ordinal: _outcome(case.factors, npv, day, cash=1e6 - day * 1000 + case.ordinal)
        for case, (day, npv) in zip(run.definition.cases, C1_LIKE, strict=True)
    }
    run, shown = _what_if(outcomes=outcomes)
    by_cash = ObjectivesQuery(DAY, "undiscountedNetCashflow")
    view = objectives_view(run, shown, currency="USD", query=by_cash)
    assert view.front_case_ids == [ids[8]] and view.coverage.dominated == 8
    assert all(row.dominated_by_case_ids[-1] == ids[8] for row in view.rows[:8])
    assert view.y.key == "undiscountedNetCashflow" and view.y.unit == "USD"
    # the planning NPV is still said, whichever objectives are chosen
    assert view.planning_npv.all_negative and all(r.negative_planning_npv for r in view.rows)
    # ... and the first question over the same records is what it was
    assert objectives_view(run, shown, currency="USD", query=EARLY_VALUE).front_case_ids == [
        ids[2],
        ids[5],
        ids[8],
    ]


def test_an_objective_that_is_the_same_in_every_compared_case_is_kept_and_said() -> None:
    run, shown = _what_if([(400.0, float(i)) for i in range(9)])
    view = objectives_view(run, shown, currency="USD", query=EARLY_VALUE)
    assert view.x.constant is True and view.y.constant is False
    assert view.state == "READY" and len(view.front_case_ids) == 1
    assert view.planning_npv.all_negative is False and view.planning_npv.negative == 0
    assert view.rows[0].negative_planning_npv is False  # 0 is not below zero


def test_a_run_that_did_not_end_whole_shows_what_it_has_and_says_what_it_lacks() -> None:
    budget = CaseError(
        code="EVALUATION_BUDGET_EXCEEDED", stage="BUDGET", needed=9, limit=1, scope="CASE"
    )
    run, shown = _what_if(errors={2: budget}, not_run={8, 9}, damaged={3: "the file changed"})
    assert shown.status == "CANCELLED"
    view = objectives_view(run, shown, currency="USD", query=EARLY_VALUE)
    document = _document(view)
    assert document["source"]["runStatus"] == "CANCELLED"
    assert document["source"]["runReasonCode"] == "CANCELLED_BY_REQUEST"
    assert document["coverage"] == {
        "total": 9,
        "unavailable": 4,
        "outside": 0,
        "eligible": 5,
        "nonDominated": 2,
        "dominated": 3,
        "partialRun": True,
        "complete": False,
    }
    rows = {row["ordinal"]: row for row in document["rows"]}
    assert [r["code"] for r in rows[2]["reasons"]] == ["EXECUTION_NOT_COMPLETED"]
    assert (rows[2]["reasons"][0]["status"], rows[2]["reasons"][0]["reason"]) == (
        "ERROR",
        "EVALUATION_BUDGET_EXCEEDED",
    )
    assert rows[2]["reasons"][0]["stage"] == "BUDGET"
    assert rows[8]["reasons"][0]["status"] == rows[9]["reasons"][0]["status"] == "NOT_RUN"
    # a damaged result: the row is there, no number of it is
    damaged = rows[3]
    assert damaged["execution"] == "DAMAGED" and damaged["reasons"][0]["status"] == "DAMAGED"
    assert set(damaged["values"].values()) == {None} and damaged["endDay"] is None
    assert damaged["negativePlanningNpv"] is None and damaged["outcomeStatus"] is None
    assert "the file changed" not in json.dumps(document)
    # the damaged case would have been non-dominated: it judges nobody
    assert all(damaged["caseId"] not in row["dominatedByCaseIds"] for row in document["rows"])
    # the warnings of the run are the run's, as it gave them
    assert document["warnings"] == shown.warnings and len(shown.warnings) == 1


def test_an_outcome_that_is_not_available_keeps_its_own_reason() -> None:
    run, _shown = _what_if()
    case = run.definition.cases[0]
    refused = _outcome(
        case.factors, None, None, status="NOT_AVAILABLE", reason="TIMELINE_NOT_AVAILABLE"
    )
    defined = _outcome(
        run.definition.cases[1].factors, -8.5e6, 486.3,
        irr=PlanningIrr(status="DEFINED", annual_rate=0.0, reason=None),
    )  # fmt: skip
    run, shown = _what_if(outcomes={1: refused, 2: defined})
    assert shown.status == "PARTIAL"
    view = objectives_view(run, shown, currency="USD", query=EARLY_VALUE)
    first = view.rows[0]
    assert first.execution == "COMPLETED" and first.outcome_status == "NOT_AVAILABLE"
    assert [(r.code, r.status, r.reason) for r in first.reasons] == [
        ("OUTCOME_NOT_AVAILABLE", "NOT_AVAILABLE", "TIMELINE_NOT_AVAILABLE")
    ]
    assert view.coverage.partial_run and not view.coverage.complete
    # by the rate: ONE case has one (0 is a rate) — nothing is judged
    by_rate = objectives_view(run, shown, currency="USD", query=ObjectivesQuery("planningIrr", NPV))
    assert by_rate.state == "INSUFFICIENT" and by_rate.coverage.eligible == 1
    assert by_rate.rows[1].values["planningIrr"] == 0.0
    assert by_rate.rows[1].eligibility == "ELIGIBLE" and by_rate.rows[1].dominance is None
    assert [(r.metric, r.status, r.reason) for r in by_rate.rows[2].reasons] == [
        ("planningIrr", "NOT_DEFINED", "MULTIPLE_SIGN_CHANGES")
    ]
    assert by_rate.x.unit == "FRACTION_PER_YEAR" and by_rate.x.constant is True


def test_a_run_without_assumptions_has_no_value_of_money_and_still_answers_days() -> None:
    run, shown = _what_if([(day, None) for day, _npv in C1_LIKE])
    by_days = ObjectivesQuery(DAY, "mineDurationDays")
    view = objectives_view(run, shown, currency=None, query=by_days)
    assert view.state == "READY" and view.source.currency_code is None
    assert view.planning_npv.model_dump() == {
        "eligible": 9,
        "known": 0,
        "negative": 0,
        "all_negative": False,
    }
    assert all(row.negative_planning_npv is None for row in view.rows)
    money = [m for m in view.metrics if m.unit_kind == "CURRENCY"]
    assert len(money) == 2 and all(m.unit is None for m in money)
    assert view.x.unit == view.y.unit == "d" and view.constraints.min_planning_npv is None
    # a bound in days and a rate are no amounts: answered — the rate row by
    # row, as it was stored
    by_day = objectives_view(
        run, shown, currency=None, query=ObjectivesQuery(DAY, "mineDurationDays", None, 400)
    )
    assert by_day.constraints.max_first_production_day is not None
    assert by_day.constraints.max_first_production_day.unit == "d"
    by_rate = objectives_view(run, shown, currency=None, query=ObjectivesQuery(DAY, "planningIrr"))
    assert by_rate.state == "INSUFFICIENT" and by_rate.coverage.unavailable == 9
    assert by_rate.rows[0].reasons[0].status == "NOT_DEFINED"


AMOUNT_QUESTIONS = [
    (ObjectivesQuery(DAY, NPV), (NPV,)),
    (ObjectivesQuery(NPV, DAY), (NPV,)),
    (ObjectivesQuery("undiscountedNetCashflow", "mineDurationDays"), ("undiscountedNetCashflow",)),
    (ObjectivesQuery(NPV, "undiscountedNetCashflow"), (NPV, "undiscountedNetCashflow")),
    (ObjectivesQuery("undiscountedNetCashflow", NPV), ("undiscountedNetCashflow", NPV)),
    (ObjectivesQuery("planningIrr", NPV), (NPV,)),
    (ObjectivesQuery(DAY, "mineDurationDays", 0.0), ("minPlanningNpv",)),
    (ObjectivesQuery(DAY, "mineDurationDays", -0.0), ("minPlanningNpv",)),
    (ObjectivesQuery(DAY, "planningIrr", -25.5, 400), ("minPlanningNpv",)),
    (ObjectivesQuery(DAY, NPV, 0), (NPV, "minPlanningNpv")),
]
NO_AMOUNT_QUESTIONS = [
    ObjectivesQuery(DAY, "mineDurationDays"),
    ObjectivesQuery("mineDurationDays", DAY),
    ObjectivesQuery(DAY, "mineDurationDays", None, 0),
    ObjectivesQuery(DAY, "planningIrr"),
    ObjectivesQuery("planningIrr", "mineDurationDays", None, 400),
]


def test_71_02_what_in_a_question_is_an_amount() -> None:
    """Independent review 71-02: the unit of an amount is the currency of the
    capture. A question names an amount by an objective in that currency or
    by the planning-NPV bound (``0`` is a bound); days and a rate are none."""
    for query, names in AMOUNT_QUESTIONS:
        assert query.amounts() == names, query
    for query in NO_AMOUNT_QUESTIONS:
        assert query.amounts() == (), query


def test_71_02_without_a_currency_no_amount_and_no_bound_on_one_is_answered() -> None:
    """The stored reason of such a run is that its economics are not
    configured. Answering its money question as nine cases that merely lack
    a value — under a bound without a unit — hid that: it is not an answer."""
    run, shown = _what_if([(day, None) for day, _npv in C1_LIKE])
    assert not stores_an_amount(cases_of(shown))
    for query, _names in AMOUNT_QUESTIONS:
        with pytest.raises(ValueError, match="not answered without the currency"):
            objectives_view(run, shown, currency=None, query=query)
    for query in NO_AMOUNT_QUESTIONS:
        view = objectives_view(run, shown, currency=None, query=query)
        assert view.source.currency_code is None and view.constraints.min_planning_npv is None
        assert all(
            row.values[NPV] is None and row.values["undiscountedNetCashflow"] is None
            for row in view.rows
        )
    # WITH the currency every one of them is a question — 0 and a bound below
    # zero included — and each amount has its unit
    priced, priced_shown = _what_if()
    for query, _names in AMOUNT_QUESTIONS:
        view = objectives_view(priced, priced_shown, currency="USD", query=query)
        for axis in (view.x, view.y):
            assert axis.unit == ("USD" if axis.key in CURRENCY_METRICS else axis.unit)
            assert axis.unit is not None
        bound = view.constraints.min_planning_npv
        assert (bound is None) == (query.min_planning_npv is None)
        if bound is not None:
            assert (bound.value, bound.unit) == (query.min_planning_npv, "USD")


def test_71_02_amounts_whose_currency_nothing_establishes_are_not_stated() -> None:
    """Results that hold amounts while the capture names no currency: not a
    state the product makes, and not one an answer papers over — a question
    about days states every case's amounts too."""
    run, shown = _what_if()
    assert stores_an_amount(cases_of(shown))
    for query in (*NO_AMOUNT_QUESTIONS, *(q for q, _names in AMOUNT_QUESTIONS)):
        with pytest.raises(ValueError, match="not answered without the currency"):
            objectives_view(run, shown, currency=None, query=query)
    # one amount in one case is enough; what is stored and is no number is none
    only_cash = [_case("a", 1, 10, None, values={"undiscountedNetCashflow": 5.0})]
    assert stores_an_amount(only_cash)
    for stored in (None, "5", True, float("nan"), float("inf"), 10**400):
        assert not stores_an_amount([_case("a", 1, 10, stored)]), stored
    assert stores_an_amount([_case("a", 1, 10, 0)]) and stores_an_amount([_case("a", 1, 10, -3.5)])
    assert not stores_an_amount([])


def test_a_run_that_has_not_ended_is_not_answered() -> None:
    run = run_record(experiment_record({"axes": GRID}))
    going = run_view(run, None, None, {}, {}, [])
    assert going.status in ("QUEUED", "RUNNING")
    with pytest.raises(ValueError, match="once it has ended"):
        objectives_view(run, going, currency="USD", query=EARLY_VALUE)


def test_the_cases_of_a_view_are_the_stored_values_and_nothing_else() -> None:
    _run, shown = _what_if(damaged={1: "unreadable"})
    cases = cases_of(shown)
    assert [c.ordinal for c in cases] == list(range(1, 10))
    assert cases[0].execution == "DAMAGED" and cases[0].values == {}
    assert cases[1].values == {
        "firstProductionDay": 486.3,
        "planningNpv": -8.5e6,
        "undiscountedNetCashflow": -8.5e6 * 1.2,
        "planningIrr": None,
        "mineDurationDays": 1000.0,
    }
    assert (cases[1].irr_status, cases[1].irr_reason) == ("NOT_DEFINED", "MULTIPLE_SIGN_CHANGES")


# --------------------------------------------------------------------------- #
# a design run: two candidates
# --------------------------------------------------------------------------- #
def _design(ids: list[str], baseline: str) -> tuple[RunExecution, RunView]:
    execution, store, workshop = _design_run(_defined(ids, baseline))
    final = execution.execute(lambda: workshop)
    assert final.status == "SUCCEEDED" and isinstance(workshop, Workshop)
    return execution, run_view(execution.run, None, store.final, dict(store.cases), {}, [])


def test_e03_two_candidates_whichever_is_the_baseline_and_whichever_comes_first() -> None:
    answers = {}
    for name, ids, baseline in (
        ("forward", ["SPIRAL-A", "SPIRAL-C"], "SPIRAL-A"),
        ("reverse", ["SPIRAL-C", "SPIRAL-A"], "SPIRAL-A"),
        ("swapped", ["SPIRAL-A", "SPIRAL-C"], "SPIRAL-C"),
    ):
        execution, shown = _design(ids, baseline)
        run = execution.run
        assert isinstance(run.definition, DesignDefinition)
        view = objectives_view(run, shown, currency="USD", query=EARLY_VALUE)
        document = _document(view)
        by_candidate = {row["candidate"]["candidateId"]: row for row in document["rows"]}
        assert [row["candidate"]["candidateId"] for row in document["rows"]] == ids
        assert document["source"]["kind"] == "LAYOUT_CANDIDATE"
        assert document["source"]["baselineCaseId"] == by_candidate[baseline]["caseId"]
        assert document["source"]["design"] == {
            "designInputsId": run.definition.design_inputs_id,
            "catalogue": run.definition.catalogue.model_dump(by_alias=True),
            "procedure": run.definition.procedure,
        }
        assert document["varyingFactors"] is None  # a candidate is evaluated at every factor 1
        assert all(row["factors"] is None for row in document["rows"])
        assert {c: row["baseline"] for c, row in by_candidate.items()} == {
            "SPIRAL-A": baseline == "SPIRAL-A",
            "SPIRAL-C": baseline == "SPIRAL-C",
        }
        a, c = by_candidate["SPIRAL-A"], by_candidate["SPIRAL-C"]
        assert set(a["candidate"]) == {"candidateId", "rank", "family", "targetGradient"}
        assert (a["values"][NPV], a["values"][DAY]) == (
            OUTCOMES["SPIRAL-A"][0],
            OUTCOMES["SPIRAL-A"][2],
        )
        assert a["values"]["mineDurationDays"] == OUTCOMES["SPIRAL-A"][1]
        answers[name] = {
            "state": document["state"],
            "front": [by_id["candidate"]["candidateId"] for by_id in document["rows"]
                      if by_id["caseId"] in document["frontCaseIds"]],
            "dominatedBy": c["dominatedByCaseIds"] == [a["caseId"]],
            "ids": (a["caseId"], c["caseId"]),
        }  # fmt: skip
    # earlier AND worth more: the same answer — and the same case ids — each time
    assert answers["forward"] == answers["reverse"] == answers["swapped"]
    assert answers["forward"]["state"] == "READY" and answers["forward"]["front"] == ["SPIRAL-A"]
    assert answers["forward"]["dominatedBy"] is True


def test_two_candidates_and_a_condition_that_leaves_one_are_not_judged() -> None:
    execution, shown = _design(["SPIRAL-A", "SPIRAL-C"], "SPIRAL-C")
    query = ObjectivesQuery(DAY, NPV, max_first_production_day=400)
    view = objectives_view(execution.run, shown, currency="USD", query=query)
    assert view.state == "INSUFFICIENT" and view.front_case_ids == []
    assert (view.coverage.eligible, view.coverage.outside, view.coverage.non_dominated) == (
        1,
        1,
        None,
    )
    kept, left = view.rows
    assert kept.eligibility == "ELIGIBLE" and kept.dominance is None  # alone: not "the better one"
    assert left.baseline and left.eligibility == "OUTSIDE"  # the baseline is not chosen again
    assert [(r.code, r.limit, r.actual) for r in left.reasons] == [
        ("ABOVE_MAX_FIRST_PRODUCTION_DAY", 400.0, OUTCOMES["SPIRAL-C"][2])
    ]
    assert view.source.baseline_case_id == left.case_id

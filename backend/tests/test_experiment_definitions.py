"""Phase 24 (rule 237) — what an experiment asks: the request and its
normalization, without a mine (FAST tier).

B02 (the request half): a duplicate, a missing baseline, a wrong axis, a
value that is not a JSON number in (0, 10] and more cases than the limit are
refused HERE — before a mine is read and before anything is stored — and the
limit is decided from the sizes of the axes.
"""

from __future__ import annotations

import itertools
import json
import time
from typing import Any

import pytest
from pydantic import ValidationError

import minegen.experiments.definitions as definitions_module
from minegen.analysis.evaluation import WhatIfFactors
from minegen.experiments.definitions import (
    FACTOR_KEYS,
    ExperimentRequest,
    case_id,
    normalize,
    request_digest,
)
from minegen.experiments.errors import ExperimentDefinitionError, ExperimentLimitExceededError
from tests.experiment_support import GRID, definition

BASE_AND_D120 = [
    {"label": "BASE", "factors": {}},
    {"label": "D120", "factors": {"developmentRate": 1.2}},
]


def _request(**body: Any) -> ExperimentRequest:
    return ExperimentRequest.model_validate(
        {"kind": "WHAT_IF", "expectedScenarioRevision": "rev", **body}
    )


def _refused(**body: Any) -> str:
    with pytest.raises(ExperimentDefinitionError) as refused:
        normalize(_request(**body), max_cases=100)
    assert refused.value.http_status == 422
    assert refused.value.code == "EXPERIMENT_DEFINITION_INVALID"
    return refused.value.message


# --------------------------------------------------------------------------- #
# what a definition is
# --------------------------------------------------------------------------- #
def test_the_nine_factors_are_the_factors_of_a_what_if_in_their_order() -> None:
    assert FACTOR_KEYS == (
        "grossRevenuePerMinedTonne",
        "developmentCost",
        "miningCost",
        "processingCost",
        "backfillCost",
        "initialCapital",
        "discountRate",
        "developmentRate",
        "miningRate",
    )
    # every key is one the evaluation itself accepts, and there is no tenth
    assert WhatIfFactors.model_validate(dict.fromkeys(FACTOR_KEYS, 1.0)).is_base()


def test_an_explicit_list_keeps_its_order_and_fills_every_factor() -> None:
    defined = definition({"cases": BASE_AND_D120, "name": "two cases"})
    assert defined.kind == "WHAT_IF" and defined.name == "two cases" and defined.axes is None
    assert [(c.ordinal, c.label, c.baseline) for c in defined.cases] == [
        (1, "BASE", True),
        (2, "D120", False),
    ]
    assert defined.cases[0].factors == dict.fromkeys(FACTOR_KEYS, 1.0)
    assert defined.cases[1].factors == {**dict.fromkeys(FACTOR_KEYS, 1.0), "developmentRate": 1.2}
    assert list(defined.cases[1].factors) == list(FACTOR_KEYS)
    assert defined.baseline_case_id == defined.cases[0].case_id


def test_the_right_axis_changes_fastest_base_is_fifth_and_d120_eighth() -> None:
    defined = definition({"axes": GRID})
    pairs = [(c.factors["developmentRate"], c.factors["miningRate"]) for c in defined.cases]
    assert pairs == list(itertools.product([0.8, 1.0, 1.2], [0.8, 1.0, 1.2]))
    assert [c.ordinal for c in defined.cases] == list(range(1, 10))
    assert [c.ordinal for c in defined.cases if c.baseline] == [5]
    assert defined.baseline_case_id == defined.cases[4].case_id
    assert pairs[7] == (1.2, 1.0)  # D120
    assert defined.cases[7].label == "developmentRate=1.2, miningRate=1"
    assert [(a.key, a.values, a.unit) for a in defined.axes or []] == [
        ("developmentRate", [0.8, 1.0, 1.2], "FACTOR"),
        ("miningRate", [0.8, 1.0, 1.2], "FACTOR"),
    ]


def test_a_case_id_is_the_kind_and_the_nine_numbers_and_nothing_else() -> None:
    grid = definition({"axes": GRID})
    again = definition({"axes": GRID, "name": "another name"})
    assert [c.case_id for c in grid.cases] == [c.case_id for c in again.cases]
    # the same nine numbers under another label, at another position, written
    # as an integer or with the ones spelled out: the same case
    listed = definition(
        {
            "cases": [
                {"label": "fast", "factors": {"developmentRate": 1.2, "miningRate": 1}},
                {"label": "reference", "factors": {"discountRate": 1.0}},
            ]
        }
    )
    assert listed.cases[0].case_id == grid.cases[7].case_id
    assert listed.cases[1].case_id == grid.cases[4].case_id == grid.baseline_case_id
    assert len({c.case_id for c in grid.cases}) == 9
    assert all(c.case_id.startswith("case_") and len(c.case_id) == 21 for c in grid.cases)
    # one number moved is another case
    moved = {**grid.cases[7].factors, "discountRate": 1.2}
    assert case_id("WHAT_IF", moved) != grid.cases[7].case_id


def test_every_one_of_the_nine_factors_is_part_of_the_identity_and_the_identity_is_kept() -> None:
    """A factor left out of the identity would make two different cases one
    (and refuse the second as a duplicate). And an identity is STORED: the
    two below are the baseline and D120 of every experiment that exists, so
    the function that makes them may not drift."""
    base = dict.fromkeys(FACTOR_KEYS, 1.0)
    assert len(FACTOR_KEYS) == 9
    identities = {case_id("WHAT_IF", base)}
    for key in FACTOR_KEYS:
        identities.add(case_id("WHAT_IF", {**base, key: 1.2}))
        # … and each factor is told apart from every other one
        identities.add(case_id("WHAT_IF", {**base, key: 0.8}))
    assert len(identities) == 1 + 2 * 9
    assert case_id("WHAT_IF", base) == "case_0c6608cf40a01c99"
    assert case_id("WHAT_IF", {**base, "developmentRate": 1.2}) == "case_9a6e53fb46de150e"
    # the kind is part of it too: the same numbers of another kind are another case
    assert case_id("DESIGN_CANDIDATE", base) != case_id("WHAT_IF", base)


def test_the_request_digest_is_the_scope_the_expectation_and_the_definition() -> None:
    def digest(scope: str = "scenario:m", **body: Any) -> str:
        request = _request(**{"axes": GRID, **body})
        return request_digest(scope, request, normalize(request, max_cases=100))

    same = digest()
    assert same == digest() and len(same) == 64
    different = {
        "another scenario": digest(scope="scenario:n"),
        "another expected revision": digest(expectedScenarioRevision="other"),
        "a wider expectation": digest(expectedSources={"timelineRevision": "t"}),
        "an expectation of absence": digest(expectedSources={"timelineRevision": None}),
        "another label": digest(name="named"),
        "another axis order": digest(axes=list(reversed(GRID))),
        "another value": digest(axes=[GRID[0], {"key": "miningRate", "values": [0.8, 1.0, 1.1]}]),
    }
    assert len({same, *different.values()}) == len(different) + 1, different
    # an expectation that names nothing is no expectation
    assert digest(expectedSources={}) == same


# --------------------------------------------------------------------------- #
# B02 — what is refused, and that it is refused before anything else happens
# --------------------------------------------------------------------------- #
def test_b02_cases_and_axes_one_of_them() -> None:
    assert "EITHER 'cases'" in _refused()
    assert "not both" in _refused(cases=BASE_AND_D120, axes=GRID)
    assert "'cases' is empty" in _refused(cases=[])
    assert "'axes' is empty" in _refused(axes=[])
    assert "has no value" in _refused(axes=[{"key": "developmentRate", "values": []}])


def test_b02_exactly_one_baseline_and_none_is_added() -> None:
    reason = _refused(cases=[{"factors": {"developmentRate": 1.2}}])
    assert "holds no baseline" in reason and "not added for you" in reason
    # axes without the value 1 on one of them have no baseline either
    assert "holds no baseline" in _refused(
        axes=[{"key": "developmentRate", "values": [0.8, 1.2]}, GRID[1]]
    )
    # two cases that are both the baseline are one case twice
    twice = _refused(cases=[{"label": "a", "factors": {}}, {"label": "b", "factors": {}}])
    assert "case 2 is the same nine factors as case 1" in twice


def test_b02_duplicates_of_every_kind() -> None:
    assert "'developmentRate' is given more than once" in _refused(
        axes=[GRID[0], {"key": "developmentRate", "values": [1.0]}]
    )
    assert "holds the value 1.2 more than once" in _refused(
        axes=[{"key": "developmentRate", "values": [1.0, 1.2, 1.2]}]
    )
    # 1 and 1.0 are one value; a factor spelled out as 1 is the factor left out
    assert "more than once" in _refused(axes=[{"key": "miningRate", "values": [1, 1.0]}])
    same = _refused(
        cases=[
            {"factors": {}},
            {"label": "x", "factors": {"miningRate": 1.2}},
            {"label": "y", "factors": {"miningRate": 1.2, "developmentRate": 1.0}},
        ]
    )
    assert "case 3 is the same nine factors as case 2" in same


@pytest.mark.parametrize(
    ("key", "why"),
    [
        ("rampGradient", "a design variable"),
        ("levelSpacing", "a design variable"),
        ("stopingConcurrency", "a capacity limit"),
        ("development_rate", "the snake-case name is not the request's"),
        ("", "an empty key"),
    ],
)
def test_b02_only_the_nine_factors_are_axes(key: str, why: str) -> None:
    for body in (
        {"axes": [{"key": key, "values": [1.0, 1.2]}]},
        {"cases": [{"factors": {}}, {"factors": {key: 1.2}}]},
    ):
        reason = _refused(**body)
        assert "is not a factor of a what-if" in reason and "developmentRate" in reason, why


@pytest.mark.parametrize("value", [0, 0.0, -1, -0.5, 10.000001, 11, 1e9])
def test_b02_a_factor_is_inside_zero_and_ten(value: float) -> None:
    for body in (
        {"axes": [{"key": "miningRate", "values": [1.0, value]}]},
        {"cases": [{"factors": {}}, {"factors": {"miningRate": value}}]},
    ):
        assert "is outside (0, 10]" in _refused(**body)
    # the ends that are inside
    ok = definition({"axes": [{"key": "miningRate", "values": [1.0, 10, 1e-9]}]})
    assert [c.factors["miningRate"] for c in ok.cases] == [1.0, 10.0, 1e-9]


@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        "1.2",
        "",
        None,
        [1.2],
        {"value": 1.2},
        float("nan"),
        float("inf"),
        -float("inf"),
    ],
)
def test_b02_a_value_is_a_json_number_as_it_was_written(value: Any) -> None:
    """``true`` is not 1 and ``"1.2"`` is not 1.2: the request model refuses
    them (the route's 422) before the normalization is reached."""
    for body in (
        {"axes": [{"key": "miningRate", "values": [1.0, value]}]},
        {"cases": [{"factors": {}}, {"factors": {"miningRate": value}}]},
    ):
        with pytest.raises(ValidationError):
            _request(**body)
    # what the lenient factor model of a single what-if would have made of it
    if value is True or value == "1.2":
        assert WhatIfFactors.model_validate({"miningRate": value}).mining_rate in (1.0, 1.2)


def test_b02_the_non_finite_tokens_of_a_json_body_are_refused_too() -> None:
    for token in ("NaN", "Infinity", "-Infinity", "1e999"):
        body = json.loads(
            '{"kind":"WHAT_IF","expectedScenarioRevision":"r",'
            f'"axes":[{{"key":"miningRate","values":[1.0,{token}]}}]}}'
        )
        with pytest.raises(ValidationError):
            ExperimentRequest.model_validate(body)


def test_b02_a_unit_other_than_a_factor_a_kind_other_than_what_if_and_stray_fields() -> None:
    for body in (
        {"axes": [{"key": "miningRate", "values": [1.0], "unit": "PERCENT"}]},
        {"axes": [{"key": "miningRate", "values": [1.0], "unit": "t/d"}]},
        {"kind": "LAYOUT_CANDIDATE", "axes": GRID},
        {"kind": "SENSITIVITY", "axes": GRID},
        {"axes": GRID, "candidates": ["A"]},
        {"axes": GRID, "limits": {"stoping": 2}},
        {"cases": [{"factors": {}, "candidateId": "A"}]},
        {"axes": GRID, "expectedScenarioRevision": ""},
        {"axes": GRID, "expectedScenarioRevision": None},
        {"axes": GRID, "expectedSources": {"arraysRevision": "x"}},
    ):
        with pytest.raises(ValidationError):
            _request(**body)
    with pytest.raises(ValidationError):  # the expected revision is not optional
        ExperimentRequest.model_validate({"kind": "WHAT_IF", "axes": GRID})
    assert definition({"axes": [{**GRID[0], "unit": "FACTOR"}]}).axes is not None


def test_b02_the_limit_is_decided_from_the_sizes_before_one_case_is_made(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A million cases are refused without a million cases being generated:
    the product of the axes is never taken, and no case id is computed."""
    values = [round(0.001 * i, 3) for i in range(1, 1001)]  # 1000 values, 1.0 among them
    made: list[int] = []
    monkeypatch.setattr(definitions_module.itertools, "product", lambda *a: made.append(1))
    monkeypatch.setattr(definitions_module, "case_id", lambda *a: made.append(1))
    request = _request(
        axes=[{"key": "developmentRate", "values": values}, {"key": "miningRate", "values": values}]
    )
    started = time.perf_counter()
    with pytest.raises(ExperimentLimitExceededError) as refused:
        normalize(request, max_cases=100)
    assert time.perf_counter() - started < 1.0 and made == []
    assert refused.value.http_status == 422 and refused.value.code == "EXPERIMENT_LIMIT_EXCEEDED"
    assert refused.value.details == {"requested": 1_000_000, "limit": 100}
    assert "1000000 cases; the limit is 100" in refused.value.message
    monkeypatch.undo()
    # the limit itself is inside; one more is not — for axes and for a list
    ten = [round(0.1 * i, 1) for i in range(1, 11)]
    assert (
        len(definition({"axes": [{"key": "miningRate", "values": ten}, GRID[0]]}, 30).cases) == 30
    )
    with pytest.raises(ExperimentLimitExceededError):
        definition({"axes": [{"key": "miningRate", "values": ten}, GRID[0]]}, 29)
    listed = [{"factors": {}}, *({"factors": {"miningRate": v}} for v in ten if v != 1.0)]
    assert len(definition({"cases": listed}, 10).cases) == 10
    with pytest.raises(ExperimentLimitExceededError) as too_many:
        definition({"cases": listed}, 9)
    assert too_many.value.details == {"requested": 10, "limit": 9}


def test_b02_a_request_is_refused_for_its_size_before_one_value_is_looked_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review finding 6: the SIZES are judged first. An axis of 50,000 values
    and a request of 20,000 axes are refused without a factor being checked
    and without the duplicate search growing with the request."""
    checked: list[str] = []
    real = definitions_module._factor

    def counting(key: str, value: float, where: str) -> float:
        checked.append(key)
        return real(key, value, where)

    monkeypatch.setattr(definitions_module, "_factor", counting)
    values = [1.0 + i * 1e-6 for i in range(50_000)]
    long_axis = _request(axes=[{"key": "developmentRate", "values": values}])
    started = time.perf_counter()
    with pytest.raises(ExperimentLimitExceededError) as too_long:
        normalize(long_axis, max_cases=100)
    assert too_long.value.details == {"requested": 50_000, "limit": 100}
    assert checked == [] and time.perf_counter() - started < 0.5
    # more axes than there are factors: one of them is a duplicate or unknown
    many = _request(axes=[{"key": f"axis{i}", "values": [1.0]} for i in range(20_000)])
    started = time.perf_counter()
    with pytest.raises(ExperimentDefinitionError, match="20000 axes are given"):
        normalize(many, max_cases=100)
    assert checked == [] and time.perf_counter() - started < 0.5
    # nine axes — every factor once — are a definition; a tenth cannot be
    nine = [{"key": key, "values": [1.0]} for key in FACTOR_KEYS]
    assert len(definition({"axes": nine}).cases) == 1
    with pytest.raises(ExperimentDefinitionError, match="10 axes are given"):
        definition({"axes": [*nine, {"key": "miningRate", "values": [1.2]}]})
    # … and what was refused before is refused as before, the limit first
    with pytest.raises(ExperimentDefinitionError, match="'miningRate' is given more than once"):
        definition({"axes": [GRID[1], GRID[1]]})
    with pytest.raises(ExperimentDefinitionError, match=r"holds the value 1\.2 more than once"):
        definition({"axes": [{"key": "miningRate", "values": [1.0, 1.2, 1.2]}]})
    with pytest.raises(ExperimentLimitExceededError):  # the size, before the unknown key
        definition({"axes": [{"key": "stopingCrews", "values": [1.0, 2.0, 3.0]}]}, 2)


def test_b02_a_refusal_names_the_case_it_is_about() -> None:
    reason = _refused(
        cases=[{"factors": {}}, {"label": "too fast", "factors": {"developmentRate": 11}}]
    )
    assert reason.startswith("case 2 ('too fast'): developmentRate = 11.0 is outside (0, 10]")
    assert "axis 'miningRate'" in _refused(axes=[{"key": "miningRate", "values": [1.0, 0]}])

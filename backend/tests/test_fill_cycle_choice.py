"""PR #73 review R4 — the fill cycle a comparison is asked for
(``FillCycleChoice``), without a mine.

``PANEL_LIFT_V2`` has two numbers and both are the caller's to state: a
finite positive JSON number each — whole or fractional. Nothing is converted
into one: ``true`` is not one day and the text ``"5"`` is not five. A request
that does not state them is refused where it is read, before anything is
generated. ``PER_CUT_V1`` has no number, as before.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from minegen.analysis.fill_cycle_comparison import FillCycleChoice

V2: dict[str, Any] = {
    "mode": "PANEL_LIFT_V2",
    "preparationDaysPerCycle": 5.0,
    "maxCycleStrikeM": 60.0,
}
FIELDS = ("preparationDaysPerCycle", "maxCycleStrikeM")
NOT_A_POSITIVE_NUMBER = (True, False, None, 0, 0.0, -1, -0.5, "5", "5.0", "", [5], {"days": 5})


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("value", NOT_A_POSITIVE_NUMBER, ids=repr)
def test_a_v2_number_that_is_not_a_positive_json_number_is_refused(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        FillCycleChoice.model_validate({**V2, field: value})


@pytest.mark.parametrize("field", FIELDS)
def test_a_v2_number_that_is_left_out_is_refused(field: str) -> None:
    body = {key: number for key, number in V2.items() if key != field}
    with pytest.raises(ValidationError):
        FillCycleChoice.model_validate(body)


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_a_v2_number_that_is_not_finite_is_refused(field: str, text: str) -> None:
    other = "maxCycleStrikeM" if field == "preparationDaysPerCycle" else "preparationDaysPerCycle"
    body = f'{{"mode": "PANEL_LIFT_V2", "{field}": {text}, "{other}": 60}}'
    with pytest.raises(ValidationError):
        FillCycleChoice.model_validate_json(body)


def test_whole_and_fractional_numbers_are_the_numbers_that_were_stated() -> None:
    whole = FillCycleChoice.model_validate(
        {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 5, "maxCycleStrikeM": 60}
    )
    assert (whole.preparation_days_per_cycle, whole.max_cycle_strike_m) == (5.0, 60.0)
    assert isinstance(whole.preparation_days_per_cycle, float)
    # 5 and 5.0 are one alternative
    assert whole == FillCycleChoice.model_validate(V2)
    fractional = FillCycleChoice.model_validate(
        {"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 2.5, "maxCycleStrikeM": 60.25}
    )
    assert (fractional.preparation_days_per_cycle, fractional.max_cycle_strike_m) == (2.5, 60.25)
    cycle = fractional.as_fill_cycle()
    assert cycle is not None
    assert (cycle.preparation_days_per_cycle, cycle.max_cycle_strike_m) == (2.5, 60.25)
    # from JSON text as well
    read = FillCycleChoice.model_validate_json(
        '{"mode": "PANEL_LIFT_V2", "preparationDaysPerCycle": 5, "maxCycleStrikeM": 6e1}'
    )
    assert read == whole


def test_per_cut_v1_has_no_number_as_before() -> None:
    v1 = FillCycleChoice.model_validate({"mode": "PER_CUT_V1"})
    assert v1.as_fill_cycle() is None
    assert v1 == FillCycleChoice.model_validate(
        {"mode": "PER_CUT_V1", "preparationDaysPerCycle": None, "maxCycleStrikeM": None}
    )
    for field in FIELDS:
        for value in (5, 5.0, True, "5"):
            with pytest.raises(ValidationError):
                FillCycleChoice.model_validate({"mode": "PER_CUT_V1", field: value})
    with pytest.raises(ValidationError):
        FillCycleChoice.model_validate({"mode": "PER_PANEL"})

"""What an experiment asks (Phase 24, rule 237): the request, and the ordered
list of cases it normalizes to.

A WHAT_IF experiment changes ASSUMPTIONS on one fixed mine: each case is a set
of the nine multiplicative factors of ``WhatIfFactors`` (1 = the value of the
scenario / the economics assumptions). Nothing else is a case — not a design
variable, not a unit other than a factor, not a capacity limit.

A request gives either the cases one by one or axes whose product is the list
(the RIGHT-most axis changes fastest), never both. The normalization below
decides everything that can be decided without a mine, BEFORE anything is
captured or stored:

* only the nine factor keys; every value a finite JSON number in (0, 10] —
  not a boolean, not a string that looks like a number;
* no empty list, no axis named twice, no value twice on one axis, no two
  cases that are the same nine numbers;
* the number of cases against the limit, from the sizes of the axes — the
  product is not generated to find out that it is too large;
* EXACTLY ONE baseline (every factor 1). A request without one is refused
  with the reason; a baseline is never added for the caller.

``case_id`` is a function of the kind and the nine numbers alone, so it is the
same in a retry, after a restart and under another label or position.

A definition that is READ BACK from a record is not taken at its word
(:func:`verify`, PR #69 review 69-03): the identifiers are recomputed from the
numbers and the same rules are held against what is stored — a record whose
factors were changed under an unchanged ``caseId`` is not a definition.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Final, Literal

from pydantic import BeforeValidator, Field

from minegen.analysis.evaluation import WhatIfFactors
from minegen.core.models import ApiModel
from minegen.experiments.errors import ExperimentDefinitionError, ExperimentLimitExceededError

__all__ = [
    "DEFINITION_VERSION",
    "FACTOR_KEYS",
    "AxisDefinition",
    "AxisRequest",
    "CaseDefinition",
    "CaseRequest",
    "ExpectedSources",
    "ExperimentDefinition",
    "ExperimentRequest",
    "case_id",
    "normalize",
    "request_digest",
    "verify",
]

DEFINITION_VERSION: Final = "experiment-definition-v1"

#: the nine factors in their declared order, as a request spells them
FACTOR_KEYS: Final[tuple[str, ...]] = tuple(WhatIfFactors().model_dump(by_alias=True))
#: a factor is a multiplier in (0, FACTOR_MAX] — the range of ``WhatIfFactors``
FACTOR_MAX: Final = 10.0


def _number(value: object) -> float:
    """A JSON NUMBER, as it was written: ``true`` is not 1 and ``"1.2"`` is
    not 1.2 here, whatever a lenient parser would make of them."""
    if type(value) not in (int, float):
        raise ValueError("must be a JSON number (not a boolean, not a string)")
    try:
        number = float(value)  # type: ignore[arg-type]
    except OverflowError as err:
        raise ValueError("must be a finite number") from err
    if not math.isfinite(number):
        raise ValueError("must be a finite number")
    return number


Number = Annotated[float, BeforeValidator(_number)]


class CaseRequest(ApiModel):
    #: for people and for comparing with something outside; never an identity
    label: str | None = Field(default=None, min_length=1, max_length=120)
    #: the factors that are not 1; a factor left out is 1
    factors: dict[str, Number] = Field(default_factory=dict)


class AxisRequest(ApiModel):
    key: str
    values: list[Number]
    #: the one unit an axis has: a multiplier of the scenario's value
    unit: Literal["FACTOR"] = "FACTOR"


class ExpectedSources(ApiModel):
    """The revisions of the analysis sources the caller is looking at (the
    ``sources`` of a response). Each one that is GIVEN is held against the
    capture — ``null`` says "there is none"; one left out is not compared."""

    network_revision: str | None = None
    production_revision: str | None = None
    timeline_revision: str | None = None
    economics_revision: str | None = None


class ExperimentRequest(ApiModel):
    kind: Literal["WHAT_IF"]
    #: the ``scenario.json`` revision the caller means; another one on disk is
    #: a 409 and nothing is captured
    expected_scenario_revision: str = Field(min_length=1, max_length=64)
    expected_sources: ExpectedSources | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    cases: list[CaseRequest] | None = None
    axes: list[AxisRequest] | None = None


class AxisDefinition(ApiModel):
    key: str
    values: list[float]
    unit: Literal["FACTOR"] = "FACTOR"


class CaseDefinition(ApiModel):
    case_id: str
    #: position in the definition, from 1 — the order of every result list
    ordinal: int
    label: str | None
    #: all nine factors, 1 included
    factors: dict[str, float]
    baseline: bool


class ExperimentDefinition(ApiModel):
    definition_version: Literal["experiment-definition-v1"] = DEFINITION_VERSION
    kind: Literal["WHAT_IF"]
    name: str | None
    #: the axes as they were given (``None`` for an explicit case list)
    axes: list[AxisDefinition] | None
    cases: list[CaseDefinition]
    baseline_case_id: str


def case_id(kind: str, factors: Mapping[str, float]) -> str:
    """The identity of a case: the kind and the nine numbers, nothing else."""
    text = json.dumps(
        {"kind": kind, "factors": {key: float(factors[key]) for key in FACTOR_KEYS}},
        sort_keys=True,
        separators=(",", ":"),
    )
    return "case_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _refuse(reason: str, **details: Any) -> ExperimentDefinitionError:
    return ExperimentDefinitionError(reason, **details)


def _factor(key: str, value: float, where: str) -> float:
    if key not in FACTOR_KEYS:
        raise _refuse(
            f"{where}: {key!r} is not a factor of a what-if. The nine factors are "
            f"{', '.join(FACTOR_KEYS)}; a design variable or a capacity limit is not one",
            key=key,
        )
    if not (0.0 < value <= FACTOR_MAX):
        raise _refuse(
            f"{where}: {key} = {value!r} is outside (0, {FACTOR_MAX:g}] — a factor multiplies "
            "the scenario's value, 1 leaves it as it is",
            key=key,
        )
    return float(value)


def _repeated(items: Sequence[Any]) -> set[Any]:
    """The items that occur more than once — in one pass."""
    seen: set[Any] = set()
    twice: set[Any] = set()
    for item in items:
        (twice if item in seen else seen).add(item)
    return twice


def _nine(factors: Mapping[str, float]) -> dict[str, float]:
    return {key: float(factors.get(key, 1.0)) for key in FACTOR_KEYS}


def _axis_label(keys: list[str], values: tuple[float, ...]) -> str:
    return ", ".join(f"{key}={value:g}" for key, value in zip(keys, values, strict=True))


def normalize(request: ExperimentRequest, *, max_cases: int) -> ExperimentDefinition:
    """The request as an ordered list of cases, or the reason it is not an
    experiment (:class:`ExperimentDefinitionError`,
    :class:`ExperimentLimitExceededError`). Pure: no mine is involved."""
    if (request.cases is None) == (request.axes is None):
        raise _refuse(
            "give EITHER 'cases' (an explicit list) OR 'axes' (their product), "
            + ("not both" if request.cases is not None else "one of them")
        )
    labelled: list[tuple[str | None, dict[str, float]]] = []
    axes: list[AxisDefinition] | None = None
    if request.axes is not None:
        if not request.axes:
            raise _refuse("'axes' is empty: an experiment has at least one axis")
        # The SIZES first, before anything is done per value: a request is
        # refused for what it asks for in time that does not grow with it.
        if len(request.axes) > len(FACTOR_KEYS):
            raise _refuse(
                f"{len(request.axes)} axes are given; a what-if has {len(FACTOR_KEYS)} "
                "factors, so at least one axis is given twice or is not a factor"
            )
        keys = [axis.key for axis in request.axes]
        repeated = sorted(_repeated(keys))
        if repeated:
            raise _refuse(f"axis {repeated[0]!r} is given more than once", key=repeated[0])
        count = 1
        for axis in request.axes:
            if not axis.values:
                raise _refuse(f"axis {axis.key!r} has no value", key=axis.key)
            count *= len(axis.values)
        # decided from the sizes: the product is not generated to be refused,
        # and no value of an axis is looked at before this
        if count > max_cases:
            raise ExperimentLimitExceededError(
                f"the axes ask for {count} cases; the limit is {max_cases}",
                requested=count,
                limit=max_cases,
            )
        for axis in request.axes:
            values = [_factor(axis.key, value, f"axis {axis.key!r}") for value in axis.values]
            twice = sorted(_repeated(values))
            if twice:
                raise _refuse(
                    f"axis {axis.key!r} holds the value {twice[0]!r} more than once", key=axis.key
                )
        axes = [
            AxisDefinition(key=a.key, values=[float(v) for v in a.values]) for a in request.axes
        ]
        for combination in itertools.product(*(axis.values for axis in axes)):
            factors = _nine(dict(zip(keys, combination, strict=True)))
            labelled.append((_axis_label(keys, combination), factors))
    else:
        assert request.cases is not None
        if not request.cases:
            raise _refuse("'cases' is empty: an experiment has at least one case")
        if len(request.cases) > max_cases:
            raise ExperimentLimitExceededError(
                f"{len(request.cases)} cases are given; the limit is {max_cases}",
                requested=len(request.cases),
                limit=max_cases,
            )
        for position, case in enumerate(request.cases, start=1):
            where = f"case {position}" + (f" ({case.label!r})" if case.label else "")
            given = {key: _factor(key, value, where) for key, value in case.factors.items()}
            labelled.append((case.label, _nine(given)))

    cases: list[CaseDefinition] = []
    seen: dict[str, int] = {}
    for ordinal, (label, factors) in enumerate(labelled, start=1):
        identity = case_id(request.kind, factors)
        if identity in seen:
            raise _refuse(
                f"case {ordinal} is the same nine factors as case {seen[identity]} "
                "(a factor that is left out is 1)",
                first=seen[identity],
                second=ordinal,
            )
        seen[identity] = ordinal
        cases.append(
            CaseDefinition(
                case_id=identity,
                ordinal=ordinal,
                label=label,
                factors=factors,
                baseline=all(value == 1.0 for value in factors.values()),
            )
        )
    baselines = [case for case in cases if case.baseline]
    if not baselines:
        raise _refuse(
            "the definition holds no baseline — a case with every factor 1 (on axes: the "
            "value 1 on each axis). One is not added for you: every difference of an "
            "experiment is taken against the baseline it was run with"
        )
    return ExperimentDefinition(
        kind=request.kind,
        name=request.name,
        axes=axes,
        cases=cases,
        baseline_case_id=baselines[0].case_id,
    )


def verify(definition: ExperimentDefinition) -> list[str]:
    """What is wrong with a STORED definition — empty when it is one that
    :func:`normalize` could have produced. Pure, and it trusts no identifier:

    * every case holds exactly the nine factors, each in (0, 10];
    * ``caseId`` is recomputed from the kind and the nine numbers;
    * the positions are 1, 2, 3 … in the stored order, no two cases are the
      same nine numbers, and ``baseline`` is set exactly on the case whose
      factors are all 1 — of which there is exactly one, the one
      ``baselineCaseId`` names;
    * with axes: the cases are the product of the axes, in order (the size is
      compared before the product is generated).

    A reader of a record calls this before it believes what the record says a
    case IS: a schema says the fields are there, not that they agree."""
    problems: list[str] = []
    cases = definition.cases
    if not cases:
        return ["it holds no case"]
    seen: dict[str, int] = {}
    baselines: list[str] = []
    sound = True
    for position, case in enumerate(cases, start=1):
        where = f"case {position}"
        if case.ordinal != position:
            problems.append(f"{where} is recorded at position {case.ordinal}")
        if set(case.factors) != set(FACTOR_KEYS):
            problems.append(f"{where} does not hold exactly the nine factors")
            sound = False
            continue
        outside = [key for key in FACTOR_KEYS if not (0.0 < case.factors[key] <= FACTOR_MAX)]
        if outside:
            problems.append(f"{where}: {outside[0]} is outside (0, {FACTOR_MAX:g}]")
        identity = case_id(definition.kind, case.factors)
        if identity != case.case_id:
            problems.append(
                f"{where} is recorded as {case.case_id}; its nine factors make {identity}"
            )
        if identity in seen:
            problems.append(f"{where} is the same nine factors as case {seen[identity]}")
        else:
            seen[identity] = position
        is_baseline = all(value == 1.0 for value in case.factors.values())
        if case.baseline != is_baseline:
            problems.append(
                f"{where} is {'' if case.baseline else 'not '}marked as the baseline and its "
                f"factors are {'not ' if case.baseline else ''}all 1"
            )
        if is_baseline:
            baselines.append(identity)
    if sound and len(baselines) != 1:
        problems.append(
            f"it holds {len(baselines)} baselines (a case with every factor 1), not one"
        )
    elif sound and baselines[0] != definition.baseline_case_id:
        problems.append("it names another baseline than the case whose factors are all 1")
    if definition.axes is not None and sound:
        problems.extend(_axes_problems(definition.axes, cases))
    return problems


def _axes_problems(axes: Sequence[AxisDefinition], cases: Sequence[CaseDefinition]) -> list[str]:
    keys = [axis.key for axis in axes]
    if not axes or _repeated(keys) or any(key not in FACTOR_KEYS for key in keys):
        return ["its axes are not distinct factors"]
    count = 1
    for axis in axes:
        if not axis.values or _repeated(axis.values):
            return [f"axis {axis.key!r} holds no value, or one more than once"]
        count *= len(axis.values)
    if count != len(cases):  # decided from the sizes: nothing is generated to find out
        return [f"its axes make {count} cases; it holds {len(cases)}"]
    for case, combination in zip(
        cases, itertools.product(*(axis.values for axis in axes)), strict=True
    ):
        if dict(case.factors) != _nine(dict(zip(keys, combination, strict=True))):
            return [f"case {case.ordinal} is not the case its axes make at that position"]
    return []


def request_digest(scope: str, request: ExperimentRequest, definition: ExperimentDefinition) -> str:
    """What a create request IS, as one value: the scope (the scenario), the
    revisions the caller expects and the normalized definition with its
    labels. Two requests with this digest ask for the same experiment."""
    expected: dict[str, Any] = {}
    if request.expected_sources is not None:
        given = request.expected_sources.model_dump(by_alias=True)
        expected = {
            key: given[key]
            for key in sorted(given)
            if key in {_alias(name) for name in request.expected_sources.model_fields_set}
        }
    text = json.dumps(
        {
            "scope": scope,
            "expectedScenarioRevision": request.expected_scenario_revision,
            "expectedSources": expected,
            "definition": definition.model_dump(mode="json", by_alias=True),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _alias(field: str) -> str:
    head, *rest = field.split("_")
    return head + "".join(part.capitalize() for part in rest)

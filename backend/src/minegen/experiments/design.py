"""What a DESIGN experiment asks (Phase 24C, rule 238): the same geology, two
layout candidates of ONE validated catalogue, each designed again from the
kept inputs — never a what-if on the mine as it is.

A what-if experiment (``definitions.py``) changes assumptions on fixed
geometry; a design experiment changes the GEOMETRY and keeps every assumption
at the value of the scenario. They are two kinds with two definitions, and
neither is the other with a field left empty: a what-if record is exactly the
record PR #69 wrote, byte for byte, and this module adds nothing to it.

A case of a design experiment is a CANDIDATE. Its identity is

    kind · the kept design inputs · the catalogue · the candidate id

— not its rank, not its position in the request, not a label, not the time
and not which of the two is the baseline. The same two candidates in the
other order, or with the other one as the baseline, are the same two cases:
only ``ordinal`` and ``baseline`` differ, and those are recorded with the
definition a run was registered with.

Three versions are kept apart from the three of a what-if (rule 237 k): how
the kept design inputs are recorded (``DESIGN_INPUTS_FORMAT``), the procedure
a candidate is designed again by (``DESIGN_PROCEDURE`` — the stages below, in
this order) and the definition itself (``DESIGN_DEFINITION_VERSION``). The
evaluation of the regenerated candidate is the SAME evaluation as a what-if
at every factor 1, under the same evaluation contract.

Pure: no file, no store, no service and nothing of an engine.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Final, Literal

from pydantic import Field

from minegen.core.models import ApiModel
from minegen.experiments.errors import ExperimentDefinitionError

__all__ = [
    "CANDIDATE_COUNT",
    "DESIGN_DEFINITION_VERSION",
    "DESIGN_INPUTS_FORMAT",
    "DESIGN_KIND",
    "DESIGN_PROCEDURE",
    "STAGES",
    "SUPPORTED_DESIGN_PROCEDURES",
    "CandidateCaseDefinition",
    "CandidateFacts",
    "CatalogueIdentity",
    "DesignDefinition",
    "DesignExperimentRequest",
    "Stage",
    "check_design_request",
    "design_case_id",
    "design_request_digest",
    "eligibility_problems",
    "is_directory_name",
    "normalize_design",
    "verify_design",
]

DESIGN_KIND: Final = "LAYOUT_CANDIDATE"
DESIGN_DEFINITION_VERSION: Final = "design-definition-v1"
#: how the kept design inputs are recorded (the five files, each with the
#: stat identity it had in the mine)
DESIGN_INPUTS_FORMAT: Final = "design-inputs-v1"
#: the procedure a candidate is designed again by: the stages below, in order
DESIGN_PROCEDURE: Final = "design-regeneration-v1"
#: the procedures whose records this build may run AGAIN
SUPPORTED_DESIGN_PROCEDURES: frozenset[str] = frozenset({DESIGN_PROCEDURE})
#: the first supported scope: two distinct candidates, one of them the baseline
CANDIDATE_COUNT: Final = 2


def is_directory_name(value: str) -> bool:
    """``value`` is ONE name a directory can have below another: not empty,
    not ``.`` or ``..``, and without a separator of any kind, a drive or a
    NUL. The scenario id a capture record holds names the directory a
    candidate is designed in below its private root — an id that is anything
    else would name a place outside that root."""
    return (
        value not in ("", ".", "..")
        and value == value.strip()
        and not any(c in value for c in ("/", "\\", ":", "\x00"))
    )


Stage = Literal[
    "RESTORE",
    "ACTIVATE",
    "LEVELS",
    "NETWORK",
    "CAPABILITY",
    "PRODUCTION",
    "TIMELINE",
    "CAPTURE",
    "EVALUATE",
]
#: one candidate, start to end. RESTORE installs the kept inputs in a private
#: root; ACTIVATE … TIMELINE are the existing design operations there, in the
#: order their dependency graph requires; CAPTURE and EVALUATE are the fixed-
#: input evaluation (rule 236) of the mine that was just designed, at every
#: factor 1.
STAGES: Final[tuple[Stage, ...]] = (
    "RESTORE",
    "ACTIVATE",
    "LEVELS",
    "NETWORK",
    "CAPABILITY",
    "PRODUCTION",
    "TIMELINE",
    "CAPTURE",
    "EVALUATE",
)


class DesignExperimentRequest(ApiModel):
    kind: Literal["LAYOUT_CANDIDATE"]
    #: the ``scenario.json`` revision the caller means
    expected_scenario_revision: str = Field(min_length=1, max_length=64)
    #: the ``layout_v2.json`` revision the candidates were chosen from — a
    #: name or a rank is not a version of a catalogue
    expected_layout_revision: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    #: the candidates, in the order their results are listed
    candidate_ids: list[str]
    baseline_candidate_id: str = Field(min_length=1, max_length=200)


class CandidateFacts(ApiModel):
    """What the kept catalogue says about one candidate — read once, when the
    experiment is defined, and recorded with the case."""

    candidate_id: str
    status: str
    #: position in the catalogue's own ranking, from 1 (``None``: not ranked)
    rank: int | None
    family: str | None
    #: the gradient the candidate was generated for, as a fraction
    target_gradient: float | None
    #: the catalogue carries the clearance certification of this candidate,
    #: and it is satisfied
    certified: bool
    #: why the catalogue itself says it is not feasible
    failure_reasons: list[str] = Field(default_factory=list)


class CatalogueIdentity(ApiModel):
    """WHICH catalogue: its revision in the mine when it was captured (where
    it came from) and the SHA-256 of the kept bytes (what it is)."""

    layout_revision: str
    sha256: str
    size: int
    candidate_count: int
    feasible_count: int
    winner_id: str | None


class CandidateCaseDefinition(ApiModel):
    case_id: str
    #: position in the definition, from 1 — the order of every result list
    ordinal: int
    #: for people; never an identity (``None``: none was given)
    label: str | None
    candidate_id: str
    rank: int | None
    family: str | None
    target_gradient: float | None
    baseline: bool


class DesignDefinition(ApiModel):
    definition_version: Literal["design-definition-v1"] = DESIGN_DEFINITION_VERSION
    kind: Literal["LAYOUT_CANDIDATE"]
    name: str | None
    #: the procedure its candidates are designed again by. A record of a
    #: procedure this build does not run is READ, and not run
    #: (``integrity.procedure_problem``) — so it is a name here, not a list
    procedure: str = DESIGN_PROCEDURE
    #: the kept design inputs as ONE value (their names, sizes and SHA-256)
    design_inputs_id: str
    catalogue: CatalogueIdentity
    cases: list[CandidateCaseDefinition]
    baseline_case_id: str


def design_case_id(design_inputs_id: str, catalogue_sha256: str, candidate_id: str) -> str:
    """The identity of a design case: the kind, the kept design inputs, the
    catalogue and the candidate — nothing else."""
    text = json.dumps(
        {
            "kind": DESIGN_KIND,
            "designInputsId": design_inputs_id,
            "catalogue": catalogue_sha256,
            "candidateId": candidate_id,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return "case_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _refuse(reason: str, **details: object) -> ExperimentDefinitionError:
    return ExperimentDefinitionError(reason, **details)


def check_design_request(request: DesignExperimentRequest) -> None:
    """Everything of a request that is decided WITHOUT a mine — its size
    first: the number of candidates, each id a plain string, no candidate
    twice, and the baseline one of them. Refused before anything is read."""
    ids = request.candidate_ids
    if len(ids) != CANDIDATE_COUNT:
        raise _refuse(
            f"a design comparison takes exactly {CANDIDATE_COUNT} candidates of one catalogue; "
            f"{len(ids)} were given",
            given=len(ids),
            expected=CANDIDATE_COUNT,
        )
    for position, candidate in enumerate(ids, start=1):
        if not candidate or len(candidate) > 200 or candidate != candidate.strip():
            raise _refuse(f"candidate {position} is not a candidate id")
    if len(set(ids)) != len(ids):
        raise _refuse(f"candidate {ids[0]!r} is given more than once", candidateId=ids[0])
    if request.baseline_candidate_id not in ids:
        raise _refuse(
            f"the baseline {request.baseline_candidate_id!r} is not one of the candidates of "
            "this experiment. One is not chosen for you: every difference of an experiment is "
            "taken against the baseline it was run with",
            baselineCandidateId=request.baseline_candidate_id,
        )


def eligibility_problems(facts: CandidateFacts) -> list[str]:
    """Why a candidate of the catalogue cannot be designed again — empty when
    it can. The catalogue's own verdict, never a second opinion."""
    problems: list[str] = []
    if facts.status != "FEASIBLE":
        detail = f" ({', '.join(facts.failure_reasons)})" if facts.failure_reasons else ""
        problems.append(f"the catalogue records it as {facts.status}{detail}")
    if facts.rank is None:
        problems.append("the catalogue does not rank it")
    if not facts.certified:
        problems.append("the catalogue carries no satisfied clearance certification for it")
    return problems


def normalize_design(
    request: DesignExperimentRequest,
    *,
    facts: Mapping[str, CandidateFacts],
    design_inputs_id: str,
    catalogue: CatalogueIdentity,
) -> DesignDefinition:
    """The request as an ordered list of candidate cases on ONE captured
    catalogue, or the reason it is not an experiment. ``facts`` are the
    candidates of that catalogue. Pure. A candidate that is not there, or
    that the catalogue does not hold as feasible, ranked and certified, is
    refused with the reason — it is never replaced by another one."""
    check_design_request(request)
    cases: list[CandidateCaseDefinition] = []
    for ordinal, candidate_id in enumerate(request.candidate_ids, start=1):
        found = facts.get(candidate_id)
        if found is None:
            raise _refuse(
                f"{candidate_id!r} is not a candidate of the catalogue this experiment was "
                "defined on (another mine's list, or a catalogue that was generated again?)",
                candidateId=candidate_id,
            )
        problems = eligibility_problems(found)
        if problems:
            raise _refuse(
                f"candidate {candidate_id!r} cannot be designed again: " + "; ".join(problems),
                candidateId=candidate_id,
                reasons=problems,
            )
        cases.append(
            CandidateCaseDefinition(
                case_id=design_case_id(design_inputs_id, catalogue.sha256, candidate_id),
                ordinal=ordinal,
                label=None,
                candidate_id=candidate_id,
                rank=found.rank,
                family=found.family,
                target_gradient=found.target_gradient,
                baseline=candidate_id == request.baseline_candidate_id,
            )
        )
    baseline = next(case for case in cases if case.baseline)
    return DesignDefinition(
        kind=request.kind,
        name=request.name,
        design_inputs_id=design_inputs_id,
        catalogue=catalogue,
        cases=cases,
        baseline_case_id=baseline.case_id,
    )


def verify_design(definition: DesignDefinition) -> list[str]:
    """What is wrong with a STORED design definition — empty when it is one
    :func:`normalize_design` could have produced. It trusts no identifier:
    every ``caseId`` is recomputed from the kept inputs, the catalogue and the
    candidate, and the count, the positions, the duplicates and the one
    baseline are held against what is stored."""
    problems: list[str] = []
    cases: Sequence[CandidateCaseDefinition] = definition.cases
    if len(cases) != CANDIDATE_COUNT:
        problems.append(f"it holds {len(cases)} candidates, not {CANDIDATE_COUNT}")
    seen: dict[str, int] = {}
    baselines: list[str] = []
    for position, case in enumerate(cases, start=1):
        where = f"case {position}"
        if case.ordinal != position:
            problems.append(f"{where} is recorded at position {case.ordinal}")
        identity = design_case_id(
            definition.design_inputs_id, definition.catalogue.sha256, case.candidate_id
        )
        if identity != case.case_id:
            problems.append(
                f"{where} is recorded as {case.case_id}; its candidate on these inputs and "
                f"this catalogue makes {identity}"
            )
        if case.candidate_id in seen:
            problems.append(f"{where} is the same candidate as case {seen[case.candidate_id]}")
        else:
            seen[case.candidate_id] = position
        if case.baseline:
            baselines.append(case.case_id)
    if len(baselines) != 1:
        problems.append(f"it marks {len(baselines)} baselines, not one")
    elif baselines[0] != definition.baseline_case_id:
        problems.append("it names another baseline than the case that is marked as one")
    return problems


def design_request_digest(scope: str, request: DesignExperimentRequest) -> str:
    """What a create request IS, as one value — decided WITHOUT a mine, so a
    repeated request is recognized before anything is captured: the scope
    (the scenario), the two revisions the caller expects (they name the
    document and the catalogue), the candidates in their order, the baseline
    and the name."""
    text = json.dumps(
        {
            "scope": scope,
            "kind": request.kind,
            "expectedScenarioRevision": request.expected_scenario_revision,
            "expectedLayoutRevision": request.expected_layout_revision,
            "candidateIds": list(request.candidate_ids),
            "baselineCandidateId": request.baseline_candidate_id,
            "name": request.name,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

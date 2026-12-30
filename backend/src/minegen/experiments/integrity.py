"""Which records belong together (Phase 24, rule 237 — PR #69 review 69-02,
69-03, 69-04). ONE place decides it, from the records alone.

Every record of the store is published whole and read back checked — its
format, its schema, the identifier in its path. That says a record IS a
record; it does not say it is the record ANOTHER record means. An experiment
names the capture it was defined on, a run names the experiment and the
definition it was registered with, a result names its case: each of those is
a reference, and a reference that points at a perfectly sound record of
something else is as wrong as a damaged file — an experiment of one mine
evaluated on the capture of another, or yesterday's results shown beside a
definition that has changed since.

So a reference is never an identifier alone:

* an experiment carries the DIGEST of the capture record it was defined on
  (any other capture — of another mine, or of the same mine at another
  revision — differs) and of its own definition, beside the scenario, the
  content identifier, the currency and the size of what was kept;
* a stored definition is verified again when it is read: every ``caseId`` is
  recomputed from the nine factors, and the order, the duplicates, the one
  baseline and (for axes) the product are held against it;
* a run keeps a COPY of the definition it was registered with, so what a run
  computed is read from the run — never from a definition that may have
  changed — and every stored result is held against that copy: the case, its
  position, its factors, the baseline flag, and the factors the outcome
  itself says it was computed with;
* a run is a run of an experiment only while both name the same capture, the
  same content and the same definition;
* what a run record says is held against the records IT names (PR #70 review
  70-01, 70-02): the request it was registered by (its experiment and the
  run it retries, as one digest), the inputs it was registered on (the
  capture, the scenario and the content of its experiment — or, when the
  experiment's own record does not hold, of the capture the run names), and
  the run it retries (a run of the same experiment on the same capture and
  definition — never itself, never a run the experiment does not have);
* an experiment recorded under an evaluation contract this build does not
  evaluate is read, and not run.

A broken reference is never repaired and never worked around: what does not
belong together is not shown as one thing and is not evaluated. Records that
ARE sound — a run with its own copy and its results — stay readable.

Which record is the broken one decides what is refused. A run whose
EXPERIMENT changed since (another definition; a capture reference that no
longer holds) is still the run it was: it is shown from its own records,
with that said. A run whose OWN record no longer says what the records it
names say is not the record that was registered: it is not shown, not
exported and not retried.

Pure: records in, a list of what is wrong out. No file, no store, no mine.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping

from minegen.analysis.evaluation import EVALUATION_CONTRACT
from minegen.core.models import ApiModel
from minegen.experiments.definitions import ExperimentDefinition, case_id, verify
from minegen.experiments.design import (
    SUPPORTED_DESIGN_PROCEDURES,
    DesignDefinition,
    design_case_id,
    is_directory_name,
    verify_design,
)
from minegen.experiments.ports import PublishedFile
from minegen.experiments.records import (
    STORE_FORMAT,
    AnyCaseResult,
    CandidateCaseResult,
    Capture,
    Contracts,
    DesignCaptureRecord,
    ExperimentRecord,
    ReasonCode,
    RunFinal,
    RunRecord,
    SnapshotRecord,
)
from minegen.experiments.runner import build_final

__all__ = [
    "SUPPORTED_EVALUATION_CONTRACTS",
    "capture_problems",
    "contract_problem",
    "definition_digest",
    "definition_problems",
    "digest_of",
    "experiment_problems",
    "final_content_problems",
    "final_problems",
    "procedure_problem",
    "result_problem",
    "run_inputs_problems",
    "run_parent_problems",
    "run_problems",
    "run_record_problems",
    "run_request_digest",
    "snapshot_digest",
]

#: the evaluation contracts whose records this build may evaluate AGAIN. A
#: record of any other contract is readable and is never run: its numbers
#: were computed under a meaning this build does not have.
SUPPORTED_EVALUATION_CONTRACTS: frozenset[str] = frozenset({EVALUATION_CONTRACT})


def digest_of(record: ApiModel) -> str:
    """A record as ONE value: SHA-256 of its canonical document (aliases,
    sorted keys, compact). Equal exactly when every field is equal."""
    text = json.dumps(
        record.model_dump(mode="json", by_alias=True), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def definition_digest(definition: ExperimentDefinition | DesignDefinition) -> str:
    return digest_of(definition)


def snapshot_digest(snapshot: Capture) -> str:
    return digest_of(snapshot)


def run_request_digest(experiment_id: str, retry_of: str | None) -> str:
    """The request a run is registered by, as ONE value: the experiment and
    the run it retries (``None``: none). A run record carries it — so the
    parent a record names is the parent that was asked for, or the digest
    says otherwise. (The value every record since PR #69 holds.)"""
    text = json.dumps(
        {"experimentId": experiment_id, "retryOf": retry_of}, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _verify(definition: ExperimentDefinition | DesignDefinition) -> list[str]:
    """The stored definition held against the rules of ITS kind."""
    if isinstance(definition, DesignDefinition):
        return verify_design(definition)
    return verify(definition)


def procedure_problem(definition: ExperimentDefinition | DesignDefinition) -> str | None:
    """Why this build does not design the candidates of ``definition``
    again (``None``: it does, or the definition is no design). A record of
    a regeneration procedure this build does not have is read, and not run:
    its numbers came out of other stages than the ones this build runs."""
    if not isinstance(definition, DesignDefinition):
        return None
    if definition.procedure not in SUPPORTED_DESIGN_PROCEDURES:
        return (
            f"its candidates were designed by procedure {definition.procedure!r}; this "
            f"build runs {', '.join(sorted(SUPPORTED_DESIGN_PROCEDURES))}"
        )
    return None


def contract_problem(contracts: Contracts) -> str | None:
    """Why a record with these contracts cannot be evaluated again by this
    build (``None``: it can). The commit of the code is NOT part of it: the
    same contract computed by another commit is the same evaluation, and a
    new run records the commit that computed it."""
    if contracts.store_format != STORE_FORMAT:
        return (
            f"it was recorded in store format {contracts.store_format!r}; "
            f"this build writes {STORE_FORMAT!r}"
        )
    if contracts.evaluation_contract not in SUPPORTED_EVALUATION_CONTRACTS:
        return (
            f"it was recorded under evaluation contract {contracts.evaluation_contract!r}; "
            f"this build evaluates {', '.join(sorted(SUPPORTED_EVALUATION_CONTRACTS))}"
        )
    return None


def experiment_problems(experiment: ExperimentRecord, snapshot: Capture | None) -> list[str]:
    """What is wrong between an experiment record, its definition and the
    record of its capture (``snapshot`` is ``None`` when that record could not
    be read). Empty: they are one experiment."""
    return [*definition_problems(experiment), *capture_problems(experiment, snapshot)]


def definition_problems(experiment: ExperimentRecord) -> list[str]:
    """Why the definition an experiment record holds is not the definition
    the experiment was recorded with."""
    problems = [f"definition: {p}" for p in _verify(experiment.definition)]
    if definition_digest(experiment.definition) != experiment.definition_digest:
        problems.append(
            "definition: it is not the definition this experiment was recorded with "
            "(its digest differs)"
        )
    if experiment.limits.case_count != len(experiment.definition.cases):
        problems.append(
            f"definition: {len(experiment.definition.cases)} cases, "
            f"{experiment.limits.case_count} recorded"
        )
    return problems


def capture_problems(experiment: ExperimentRecord, snapshot: Capture | None) -> list[str]:
    """Why the capture record an experiment names is not the capture the
    experiment was defined on (``snapshot`` is ``None`` when it cannot be
    read)."""
    problems: list[str] = []
    if snapshot is None:
        return ["capture: the record of the capture cannot be read"]
    if snapshot.snapshot_id != experiment.snapshot_id:
        problems.append(
            f"capture: the record names capture {snapshot.snapshot_id!r}, "
            f"the experiment {experiment.snapshot_id!r}"
        )
    if snapshot_digest(snapshot) != experiment.snapshot_digest:
        problems.append(
            "capture: it is not the capture this experiment was defined on (the digest of "
            "the capture record differs — another mine's, or this mine's at another revision)"
        )
    if snapshot.scenario_id != experiment.scenario_id:
        problems.append(
            f"capture: it was taken from scenario {snapshot.scenario_id!r}, the experiment is "
            f"of scenario {experiment.scenario_id!r}"
        )
    definition = experiment.definition
    if isinstance(snapshot, DesignCaptureRecord) != isinstance(definition, DesignDefinition):
        problems.append(
            f"capture: it is the capture of another kind of experiment than {definition.kind}"
        )
    if isinstance(snapshot, SnapshotRecord):
        if snapshot.provenance.scenario_id != snapshot.scenario_id:
            problems.append(
                f"capture: its provenance names scenario {snapshot.provenance.scenario_id!r}, "
                f"the record {snapshot.scenario_id!r}"
            )
    elif isinstance(definition, DesignDefinition):
        # a design run makes a directory of this name below its private root
        if not is_directory_name(snapshot.scenario_id):
            problems.append(
                f"capture: its scenario id {snapshot.scenario_id!r} is not the name of a "
                "scenario — a candidate cannot be designed in a directory of that name"
            )
        if definition.design_inputs_id != snapshot.content_id:
            problems.append(
                "capture: the definition was made on other design inputs than this capture keeps"
            )
        if definition.catalogue != snapshot.catalogue:
            problems.append(
                "capture: the definition was made on another catalogue than this capture keeps"
            )
    if snapshot.content_id != experiment.content_id:
        problems.append("capture: its content is not the content this experiment was defined on")
    if snapshot.currency_code != experiment.units.currency:
        problems.append(
            f"units: the capture is in {snapshot.currency_code!r}, the experiment in "
            f"{experiment.units.currency!r}"
        )
    if snapshot.total_bytes != experiment.limits.input_bytes:
        problems.append(
            f"capture: it keeps {snapshot.total_bytes} bytes, the experiment recorded "
            f"{experiment.limits.input_bytes}"
        )
    return problems


def run_record_problems(run: RunRecord) -> list[str]:
    """What is wrong with a run record by itself: the copy of the definition
    it was registered with must be a definition, and the one it says; the
    request it was registered by must be the request for ITS experiment and
    ITS parent; a run does not retry itself; and a design run is registered
    on the inputs its own definition was made on."""
    problems = [f"definition of the run: {p}" for p in _verify(run.definition)]
    if definition_digest(run.definition) != run.definition_digest:
        problems.append(
            "definition of the run: it is not the definition the run was registered with "
            "(its digest differs)"
        )
    if run.case_count != len(run.definition.cases):
        problems.append(
            f"definition of the run: {len(run.definition.cases)} cases, {run.case_count} recorded"
        )
    if run_request_digest(run.experiment_id, run.parent_run_id) != run.request.request_digest:
        retried = "no run" if run.parent_run_id is None else f"run {run.parent_run_id!r}"
        problems.append(
            f"request of the run: the record says it retries {retried} of experiment "
            f"{run.experiment_id!r}; the request it was registered by was another (its digest "
            "differs)"
        )
    if run.parent_run_id == run.run_id:
        problems.append("parent of the run: a run does not retry itself")
    if (
        isinstance(run.definition, DesignDefinition)
        and run.definition.design_inputs_id != run.content_id
    ):
        problems.append(
            "inputs of the run: it names other content than the design inputs its own "
            "definition was made on"
        )
    return problems


def run_inputs_problems(
    run: RunRecord,
    capture: Capture | None,
    experiment: ExperimentRecord | None,
    *,
    experiment_capture_holds: bool,
) -> list[str]:
    """Why what a run record says of its INPUTS — the capture, the scenario,
    the content — is not what the records it names say (PR #70 review 70-01).

    ``capture`` is the record stored under the identifier the run names
    (``None``: it cannot be read); ``experiment`` the record of its experiment
    (``None``: it cannot be read), and ``experiment_capture_holds`` whether
    THAT record and the capture it names are still one (``capture_problems``
    is empty).

    A run is registered on the inputs of its experiment — the same capture,
    scenario and content, copied. So, in this order:

    * the experiment and its capture are still one: they say what the inputs
      of every run of that experiment are, and a run record that names others
      is not the record that was registered;
    * they are not (the experiment's record changed, or cannot be read): the
      capture the RUN names decides, when it is the one the run was
      registered on (its digest is the one the run holds) — the scenario and
      the content of the run are that capture's;
    * that capture is missing or changed too, and the experiment still names
      the same one: the two records must say the same of it;
    * nothing readable says otherwise: nothing is charged to the run. It is
      shown from its own records, with what is wrong with the others said.

    What the DEFINITION of the experiment is today plays no part: a run keeps
    its own copy (``run_problems`` tells the two apart)."""
    named = f"capture {run.snapshot_id}"
    problems: list[str] = []
    if experiment is not None and experiment_capture_holds:
        if (run.snapshot_id, run.snapshot_digest) != (
            experiment.snapshot_id,
            experiment.snapshot_digest,
        ):
            problems.append(
                f"inputs of the run: the record names {named} (digest "
                f"{run.snapshot_digest[:12]}…); its experiment, whose own capture is intact, is "
                f"of capture {experiment.snapshot_id} (digest {experiment.snapshot_digest[:12]}…)"
            )
        if run.scenario_id != experiment.scenario_id:
            problems.append(
                f"inputs of the run: the record says scenario {run.scenario_id!r}; its "
                f"experiment and the capture that names say {experiment.scenario_id!r}"
            )
        if run.content_id != experiment.content_id:
            problems.append(
                "inputs of the run: the record names other content than its experiment and "
                "the capture that names keep"
            )
        if problems:
            return problems
    if capture is not None and snapshot_digest(capture) == run.snapshot_digest:
        if capture.scenario_id != run.scenario_id:
            problems.append(
                f"inputs of the run: the record says scenario {run.scenario_id!r}; {named}, "
                f"which it was registered on, is of scenario {capture.scenario_id!r}"
            )
        if capture.content_id != run.content_id:
            problems.append(
                f"inputs of the run: the record names other content than {named}, which it "
                "was registered on, keeps"
            )
        definition = run.definition
        if isinstance(capture, DesignCaptureRecord) != isinstance(definition, DesignDefinition):
            problems.append(
                f"inputs of the run: {named} is the capture of another kind of experiment "
                f"than {definition.kind}"
            )
        elif isinstance(capture, DesignCaptureRecord) and isinstance(definition, DesignDefinition):
            if definition.design_inputs_id != capture.content_id:
                problems.append(
                    f"inputs of the run: its definition was made on other design inputs than "
                    f"{named} keeps"
                )
            if definition.catalogue != capture.catalogue:
                problems.append(
                    f"inputs of the run: its definition was made on another catalogue than "
                    f"{named} keeps"
                )
        return problems
    if experiment is not None and (experiment.snapshot_id, experiment.snapshot_digest) == (
        run.snapshot_id,
        run.snapshot_digest,
    ):
        if experiment.scenario_id != run.scenario_id:
            problems.append(
                f"inputs of the run: the record says scenario {run.scenario_id!r}, its "
                f"experiment says {experiment.scenario_id!r} of the same capture — and the "
                "record of that capture cannot settle it"
            )
        if experiment.content_id != run.content_id:
            problems.append(
                "inputs of the run: the record and its experiment name different content of "
                "the same capture — and the record of that capture cannot settle it"
            )
    return problems


def run_parent_problems(run: RunRecord, parent: RunRecord | None) -> list[str]:
    """Why the run a retry names is not a run it can be the retry of (PR #70
    review 70-02). ``parent`` is the record stored under ``parentRunId`` IN
    THE RUN'S OWN EXPERIMENT (``None``: that experiment has no such run).

    A retry is registered as a new run of every case on the SAME kept inputs
    and definition as the run it names — so the two records name one capture,
    one content, one scenario and one definition. Empty for a run that
    retries nothing."""
    if run.parent_run_id is None:
        return []
    if run.parent_run_id == run.run_id:
        return ["parent of the run: a run does not retry itself"]
    if parent is None:
        return [
            f"parent of the run: the record says it retries run {run.parent_run_id!r}; "
            f"experiment {run.experiment_id!r} has no such run"
        ]
    problems: list[str] = []
    if parent.experiment_id != run.experiment_id:
        problems.append(
            f"parent of the run: run {parent.run_id!r} is a run of experiment "
            f"{parent.experiment_id!r}"
        )
    if (parent.snapshot_id, parent.snapshot_digest, parent.content_id, parent.scenario_id) != (
        run.snapshot_id,
        run.snapshot_digest,
        run.content_id,
        run.scenario_id,
    ):
        problems.append(
            f"parent of the run: run {parent.run_id!r} was registered on other kept inputs — "
            "a retry is a new run on the same ones"
        )
    if parent.definition_digest != run.definition_digest:
        problems.append(
            f"parent of the run: run {parent.run_id!r} was registered with another definition "
            "— a retry is a new run of the same cases"
        )
    return problems


def run_problems(experiment: ExperimentRecord, run: RunRecord) -> list[str]:
    """Why ``run`` is not a run of ``experiment`` AS THAT IS RECORDED NOW —
    another experiment, another capture, other content or another definition.
    Empty: a new run of the experiment would compute what this run computed."""
    problems: list[str] = []
    if run.experiment_id != experiment.experiment_id:
        problems.append(f"the run is of experiment {run.experiment_id!r}")
    if run.scenario_id != experiment.scenario_id:
        problems.append(
            f"the run was registered for scenario {run.scenario_id!r}, the experiment is of "
            f"{experiment.scenario_id!r}"
        )
    if (
        run.snapshot_id != experiment.snapshot_id
        or run.snapshot_digest != experiment.snapshot_digest
    ):
        problems.append("the run was registered on another capture than the experiment names")
    if run.content_id != experiment.content_id:
        problems.append("the run was registered on other content than the experiment names")
    if run.definition_digest != experiment.definition_digest:
        problems.append(
            "the run was registered with another definition than the experiment holds now"
        )
    return problems


def result_problem(run: RunRecord, result: AnyCaseResult) -> str | None:
    """Why a stored result is not the result of a case of ``run`` (``None``:
    it is). The case is found in the run's OWN copy of the definition."""
    definition = run.definition
    if isinstance(definition, DesignDefinition):
        return _candidate_result_problem(definition, result)
    if isinstance(result, CandidateCaseResult):
        return "the stored result is of another kind of experiment than the run"
    cases = {case.case_id: case for case in definition.cases}
    case = cases.get(result.case_id)
    if case is None:
        return "the stored result is of a case the run does not have"
    if result.ordinal != case.ordinal or result.baseline != case.baseline:
        return "the stored result is at another position than its case"
    if dict(result.factors) != dict(case.factors):
        return "the stored result was computed with other factors than its case has"
    if case_id(definition.kind, result.factors) != result.case_id:
        return "the stored result names a case its factors do not make"
    if result.outcome is not None:
        computed = result.outcome.factors.model_dump(by_alias=True)
        if computed != dict(case.factors):
            return "the stored outcome says it was computed with other factors than its case has"
    return None


def _candidate_result_problem(definition: DesignDefinition, result: AnyCaseResult) -> str | None:
    """A stored result held against the candidate case it names: the
    candidate, its position, the kept inputs and catalogue it says it was
    designed from, and the factors its outcome was evaluated with (all 1)."""
    if not isinstance(result, CandidateCaseResult):
        return "the stored result is of another kind of experiment than the run"
    cases = {case.case_id: case for case in definition.cases}
    case = cases.get(result.case_id)
    if case is None:
        return "the stored result is of a case the run does not have"
    if result.ordinal != case.ordinal or result.baseline != case.baseline:
        return "the stored result is at another position than its case"
    if result.candidate_id != case.candidate_id:
        return "the stored result is of another candidate than its case"
    made = design_case_id(
        definition.design_inputs_id, definition.catalogue.sha256, result.candidate_id
    )
    if made != result.case_id:
        return "the stored result names a case its candidate does not make"
    provenance = result.provenance
    if (
        provenance.design_inputs_id != definition.design_inputs_id
        or provenance.catalogue_sha256 != definition.catalogue.sha256
    ):
        return "the stored result was designed from other inputs than the run was registered on"
    if result.outcome is not None and any(
        value != 1.0 for value in result.outcome.factors.model_dump().values()
    ):
        return "the stored outcome was evaluated with a factor that is not 1"
    return None


def final_problems(run: RunRecord, final: RunFinal) -> list[str]:
    """Why a final record is not the end of ``run``: it lists other cases."""
    problems: list[str] = []
    listed = [(c.case_id, c.ordinal) for c in final.cases]
    if listed != [(c.case_id, c.ordinal) for c in run.definition.cases]:
        problems.append("the final record lists other cases than the run has")
    if final.baseline_case_id != run.definition.baseline_case_id:
        problems.append("the final record names another baseline than the run has")
    if final.counts.total != len(run.definition.cases):
        problems.append("the final record counts another number of cases than the run has")
    return problems


#: why a run ended FAILED for a reason its published cases do not say: the
#: process, the server, the store, the kept inputs or the runner itself
_INTERRUPTIONS: frozenset[str] = frozenset(
    {"INPUTS_DAMAGED", "PROCESS_INTERRUPTED", "SERVER_STOPPED", "STORAGE_FAILED", "INTERNAL_ERROR"}
)


def final_content_problems(
    run: RunRecord,
    final: RunFinal,
    published: Mapping[str, tuple[AnyCaseResult, PublishedFile]],
    damaged: Collection[str],
) -> list[str]:
    """Why a final record does not say what the published cases of its run
    say.

    Everything a final record DERIVES — how each case ended, each difference
    from the baseline, the counts, the work, and with them how the run ended —
    is derived AGAIN from the results that read as published, by the function
    that wrote the record (``build_final``), and held against the record.
    What a final record only STATES is taken from it: when, why the run was
    interrupted, how often the evaluation was called.

    ``damaged``: the cases whose stored result cannot be read as published.
    They are shown as DAMAGED where the run is shown; the totals of a run
    that has one cannot be derived again and are not judged, nor is a
    difference whose baseline is one of them."""
    interruption: ReasonCode | None = (
        final.reason_code
        if final.status == "FAILED" and final.reason_code in _INTERRUPTIONS
        else None
    )
    derived = build_final(
        run,
        published,
        started_at=final.started_at,
        finished_at=final.finished_at,
        cancel_requested_at=final.cancel_requested_at,
        interruption=interruption,
        interruption_reason=final.reason if interruption is not None else None,
        evaluations=final.evaluations,
    )
    problems: list[str] = []
    recorded = {case.case_id: case for case in final.cases}
    baseline_read = run.definition.baseline_case_id not in damaged
    for entry in derived.cases:
        stored = recorded.get(entry.case_id)
        if stored is None or entry.case_id in damaged:
            continue  # another case list is ``final_problems``; a damaged case is shown as one
        if not baseline_read:
            # no difference can be derived against a baseline that cannot be read
            entry = entry.model_copy(update={"difference": stored.difference})
        if entry != stored:
            problems.append(
                f"the final record does not say of case {entry.ordinal} what the published "
                "result of that case says (how it ended, or its difference from the baseline)"
            )
    if not damaged:
        if derived.counts != final.counts:
            problems.append("the final record counts other results than the run published")
        if derived.work_units != final.work_units:
            problems.append("the final record sums another amount of work than the cases did")
        if (derived.status, derived.reason_code, derived.reason) != (
            final.status,
            final.reason_code,
            final.reason,
        ):
            problems.append(
                f"the final record says the run ended {final.status}; its published cases "
                f"say {derived.status}"
            )
    return problems

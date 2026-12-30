"""Phase 24 (rule 237) — the PR #69 review on real mines, through the API.

69-02  the capture of another mine, of the same mine at another revision, or
       a second capture of the same content under an experiment: never shown
       as SAME / OK, never evaluated; the old runs stay readable as their own
69-03  a stored definition that changed: no number beside factors it was not
       computed with, no run; the sound record back, the run is what it was
69-04  an evaluation contract this build does not evaluate: read-only; a
       retry of a run recorded under one: refused; another commit of the same
       contract: allowed, and said
70-01  (PR #70 review) a RUN record that names another mine, other content
       or another capture than its experiment: not shown, not exported, not
       retried — the other mine's name is never put beside this mine's numbers
70-02  a run that says it retries itself, a run of another experiment or one
       of its own retries: refused the same way; a sound chain of retries is
       what it was
budget a schedule-rate factor keeps its range; a run computes within its
       budget, records the reason on excess and goes on; the live what-if is
       what it always was

Every edit below is one the store's own checks accept: the record still
parses, validates and names the identifier of its path. What decides is
whether the records BELONG TOGETHER (``experiments/integrity.py``).

The mutations are the ones of the reviewer's reproduction script, and more;
the single-service half (69-01) is ``test_experiment_integrity.py`` and
``test_experiment_process.py``. Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import minegen.analysis.sensitivity as sensitivity_module
import minegen.experiments.runner as runner_module
from minegen.experiments.definitions import ExperimentDefinition, case_id
from minegen.experiments.integrity import definition_digest, run_request_digest
from tests.evaluation_support import Mines, copy_of
from tests.experiment_support import ExperimentStack
from tests.test_evaluation_snapshot import _config_b, _counted, _refusal
from tests.test_experiments_api import (
    BASE_AND_D120,
    D120,
    ECONOMICS,
    _live,
    _outcomes,
    _two_mines,
)

DAMAGED = (409, "EXPERIMENT_RECORD_DAMAGED")
UNSUPPORTED = (409, "EXPERIMENT_CONTRACT_UNSUPPORTED")
NOT_ITS_CAPTURE = (
    "capture: it is not the capture this experiment was defined on (the digest of the "
    "capture record differs — another mine's, or this mine's at another revision)"
)


def _experiment_file(stack: ExperimentStack, eid: str) -> Path:
    return stack.root / "experiments" / eid / "experiment.json"


def _run_dir(stack: ExperimentStack, eid: str, rid: str) -> Path:
    return stack.root / "experiments" / eid / "runs" / rid


def _rewrite(path: Path, change: Callable[[dict[str, Any]], Any]) -> None:
    """Change ONE record as an editor would: the file is valid JSON of the
    right shape afterwards, at the same place."""
    document = json.loads(path.read_bytes())
    change(document)
    path.write_text(json.dumps(document), encoding="utf-8")


@contextmanager
def _refusing(stack: ExperimentStack) -> Iterator[list[Any]]:
    """Requests that must be refused BEFORE anything exists: while the block
    runs no case is evaluated and no file of the store appears or changes."""
    before = stack.files()
    with _counted(runner_module, "evaluate_case") as evaluations:
        yield evaluations
        assert evaluations == [], "a case was evaluated on records that do not belong together"
    assert stack.files() == before, "a refused request left something in the store"


def _own(row: dict[str, Any]) -> bool:
    """A row that shows a number shows it beside the factors it was computed
    with (the reviewer's check, on every row)."""
    return row["outcome"] is None or row["factors"] == row["outcome"]["factors"]


def _summary(stack: ExperimentStack, eid: str) -> dict[str, Any]:
    page = stack.client.get("/api/v1/experiments", params={"limit": 100}).json()
    found: dict[str, Any] = next(i for i in page["items"] if i["experimentId"] == eid)
    return found


# --------------------------------------------------------------------------- #
# 69-02 — an experiment and the capture it names
# --------------------------------------------------------------------------- #
def test_69_02_the_capture_of_another_mine_under_an_experiment_is_never_evaluated(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """The reviewer's first reproduction: ``snapshotId`` of the Longhole
    experiment set to the (sound) capture of the Cut & Fill mine. Before the
    fix the experiment read SAME / OK and a retry SUCCEEDED with the other
    mine's numbers under this experiment."""
    mine, other_sid = _two_mines(evaluation_mines, tmp_path / "both")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    longhole = stack.created(mine.sid, cases=BASE_AND_D120)
    cut_fill = stack.created(other_sid, cases=BASE_AND_D120)
    eid, other_eid = longhole["experimentId"], cut_fill["experimentId"]
    first = stack.finished(eid)
    theirs = stack.finished(other_eid)
    assert first["status"] == theirs["status"] == "SUCCEEDED"
    assert _outcomes(first) != _outcomes(theirs)
    assert longhole["integrity"] == {"state": "OK", "problems": []}
    assert longhole["source"]["relation"] == "SAME" and longhole["inputs"]["state"] == "OK"
    assert longhole["newRuns"]["allowed"] is True and longhole["newRuns"]["code"] is None
    path = _experiment_file(stack, eid)
    pristine = path.read_bytes()

    _rewrite(path, lambda d: d.update(snapshotId=cut_fill["snapshot"]["snapshotId"]))
    with _refusing(stack):
        shown = stack.experiment(eid)
        assert shown.status_code == 200
        view = shown.json()
        # the record as it is stored: of this mine, naming the other mine's capture …
        assert view["scenarioId"] == mine.sid and view["snapshot"]["scenarioId"] == other_sid
        # … and said to be exactly that. Nothing is derived from it.
        problems = view["integrity"]["problems"]
        assert view["integrity"]["state"] == "DAMAGED" and problems[0] == NOT_ITS_CAPTURE
        assert (
            f"capture: it was taken from scenario '{other_sid}', the experiment is of "
            f"scenario '{mine.sid}'" in problems
        )
        assert "capture: its content is not the content this experiment was defined on" in problems
        assert view["source"]["relation"] == "UNKNOWN" and view["source"]["differences"] == []
        assert view["source"]["reason"].startswith("not compared: the capture this experiment")
        assert view["inputs"]["state"] == "UNKNOWN"
        assert view["newRuns"]["allowed"] is False
        assert view["newRuns"]["code"] == "EXPERIMENT_RECORD_DAMAGED"
        assert view["newRuns"]["reasons"] == problems
        assert _summary(stack, eid)["integrity"] == "DAMAGED"
        assert _summary(stack, other_eid)["integrity"] == "OK"

        # a new run and a retry: refused, with what is wrong
        for body in (None, {"retryOf": first["runId"]}):
            answer = stack.start(eid, body)
            assert _refusal(answer) == DAMAGED, answer.text
            assert answer.json()["detail"]["problems"] == problems
        assert [r["runId"] for r in stack.experiment(eid).json()["runs"]] == [first["runId"]]

        # the old run: its own results, with ITS provenance, and a warning
        old = stack.run(eid, first["runId"]).json()
        assert {**old, "warnings": []} == first and len(old["warnings"]) == 1
        assert old["warnings"][0].startswith(
            "the records of this experiment do not belong together any more (capture: "
        )
        assert (old["scenarioId"], old["snapshotId"], old["contentId"]) == (
            mine.sid,
            longhole["snapshot"]["snapshotId"],
            longhole["snapshot"]["contentId"],
        )
        assert all(_own(row) for row in old["cases"])
        # the other experiment is what it was
        assert stack.run(other_eid, theirs["runId"]).json() == theirs
        assert stack.experiment(other_eid).json()["integrity"]["state"] == "OK"

    # ---- the identifier, the content and the scenario rewritten together —
    # and still not the record this experiment was defined on
    def all_three(d: dict[str, Any]) -> None:
        d.update(
            snapshotId=cut_fill["snapshot"]["snapshotId"],
            contentId=cut_fill["snapshot"]["contentId"],
            scenarioId=other_sid,
        )

    path.write_bytes(pristine)
    _rewrite(path, all_three)
    with _refusing(stack):
        assert _refusal(stack.start(eid)) == DAMAGED
        assert stack.experiment(eid).json()["integrity"]["problems"][0] == NOT_ITS_CAPTURE

    # ---- the sound record back: the same experiment, the same numbers
    path.write_bytes(pristine)
    again = stack.experiment(eid).json()
    assert again["integrity"]["state"] == "OK" and again["source"]["relation"] == "SAME"
    with _counted(runner_module, "evaluate_case") as evaluations:
        retried = stack.finished(eid, {"retryOf": first["runId"]})
        assert len(evaluations) == 2
    assert retried["status"] == "SUCCEEDED" and retried["runId"] != first["runId"]
    assert _outcomes(retried) == _outcomes(first) and retried["warnings"] == []
    stack.close()
    mine.close()


def test_69_02_the_same_mine_at_another_revision_and_a_second_capture_of_equal_content(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    one = stack.created(mine.sid, cases=BASE_AND_D120)
    eid = one["experimentId"]
    first = stack.finished(eid)

    # ---- equal content is kept ONCE and observed twice: two captures, both whole
    blobs = {k: v for k, v in stack.files().items() if k.startswith("blobs/")}
    two = stack.created(mine.sid, cases=BASE_AND_D120)
    assert two["snapshot"]["contentId"] == one["snapshot"]["contentId"]
    assert two["snapshot"]["inputsDigest"] == one["snapshot"]["inputsDigest"]
    assert two["snapshot"]["snapshotId"] != one["snapshot"]["snapshotId"]
    assert {k: v for k, v in stack.files().items() if k.startswith("blobs/")} == blobs
    assert two["integrity"]["state"] == "OK" == stack.experiment(eid).json()["integrity"]["state"]
    second = stack.finished(two["experimentId"])
    assert second["status"] == "SUCCEEDED" and _outcomes(second) == _outcomes(first)

    path = _experiment_file(stack, eid)
    pristine = path.read_bytes()
    # … and one experiment under the capture of the other is still not its own
    _rewrite(path, lambda d: d.update(snapshotId=two["snapshot"]["snapshotId"]))
    with _refusing(stack):
        assert _refusal(stack.start(eid)) == DAMAGED
        assert stack.experiment(eid).json()["integrity"]["problems"] == [NOT_ITS_CAPTURE]

    # ---- the same mine after its assumptions changed: another revision
    path.write_bytes(pristine)
    assert mine.client.put(mine.url(ECONOMICS), json=_config_b()).status_code == 200
    later = stack.created(mine.sid, cases=BASE_AND_D120)
    assert later["scenarioId"] == one["scenarioId"]
    assert later["snapshot"]["contentId"] != one["snapshot"]["contentId"]
    _rewrite(path, lambda d: d.update(snapshotId=later["snapshot"]["snapshotId"]))
    with _refusing(stack):
        answer = stack.start(eid, {"retryOf": first["runId"]})
        assert _refusal(answer) == DAMAGED
        problems = answer.json()["detail"]["problems"]
        assert problems[:2] == [
            NOT_ITS_CAPTURE,
            "capture: its content is not the content this experiment was defined on",
        ]
        # (other assumptions are other bytes: the size that was recorded differs too)
        assert all(p.startswith("capture: it keeps ") for p in problems[2:])
        assert stack.experiment(eid).json()["source"]["relation"] == "UNKNOWN"
        assert {**stack.run(eid, first["runId"]).json(), "warnings": []} == first

    # ---- whole again: the experiment is of the mine as it was captured, and
    # says how that mine has moved since
    path.write_bytes(pristine)
    whole = stack.experiment(eid).json()
    assert whole["integrity"]["state"] == "OK" and whole["source"]["relation"] == "CHANGED"
    assert _outcomes(stack.finished(eid)) == _outcomes(first)
    stack.close()
    mine.close()


# --------------------------------------------------------------------------- #
# 69-03 — a definition that is not what it was
# --------------------------------------------------------------------------- #
def _recomputed(document: dict[str, Any]) -> None:
    """Make an edited definition CONSISTENT: every identifier and the digest
    recomputed — which makes it another definition, not the old one."""
    definition = document["definition"]
    for case in definition["cases"]:
        case["caseId"] = case_id(definition["kind"], case["factors"])
        if case["baseline"]:
            definition["baselineCaseId"] = case["caseId"]
    document["definitionDigest"] = definition_digest(
        ExperimentDefinition.model_validate(definition)
    )


def test_69_03_a_changed_definition_is_never_shown_beside_old_numbers_and_never_run(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """The reviewer's second reproduction: one factor of the stored
    definition 1.2 → 1.4 under an unchanged ``caseId``. Before the fix the old
    run showed 1.4 beside an outcome computed with 1.2, and a retry ran 1.4."""
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = stack.created(mine.sid, cases=BASE_AND_D120)
    eid = experiment["experimentId"]
    first = stack.finished(eid)
    assert first["status"] == "SUCCEEDED" and all(_own(row) for row in first["cases"])
    path = _experiment_file(stack, eid)
    pristine = path.read_bytes()

    def faster(d: dict[str, Any]) -> None:
        d["definition"]["cases"][1]["factors"]["developmentRate"] = 1.4

    _rewrite(path, faster)
    with _refusing(stack):
        view = stack.experiment(eid).json()
        problems = view["integrity"]["problems"]
        assert view["integrity"]["state"] == "DAMAGED" and len(problems) == 2
        assert problems[0].startswith("definition: case 2 is recorded as case_")
        assert problems[1] == (
            "definition: it is not the definition this experiment was recorded with "
            "(its digest differs)"
        )
        # the capture is still its own: what is known about it is still said
        assert view["source"]["relation"] == "SAME" and view["inputs"]["state"] == "OK"
        assert view["newRuns"]["code"] == "EXPERIMENT_RECORD_DAMAGED"
        # the old run: the factors it was computed with — from its own record
        old = stack.run(eid, first["runId"]).json()
        assert [row["factors"]["developmentRate"] for row in old["cases"]] == [1.0, 1.2]
        assert all(_own(row) for row in old["cases"])
        assert {**old, "warnings": []} == first and len(old["warnings"]) == 1
        assert "(definition: case 2 is recorded as case_" in old["warnings"][0]
        for body in (None, {"retryOf": first["runId"]}):
            answer = stack.start(eid, body)
            assert _refusal(answer) == DAMAGED and answer.json()["detail"]["problems"] == problems

    # ---- the identifier recomputed to match the new factors: the digest still says no
    def faster_and_renamed(d: dict[str, Any]) -> None:
        faster(d)
        case = d["definition"]["cases"][1]
        case["caseId"] = case_id("WHAT_IF", case["factors"])

    path.write_bytes(pristine)
    _rewrite(path, faster_and_renamed)
    with _refusing(stack):
        assert _refusal(stack.start(eid)) == DAMAGED
        assert stack.experiment(eid).json()["integrity"]["problems"] == [problems[1]]

    # ---- everything recomputed: ANOTHER definition under this experiment.
    # It is one, so it runs — as itself. The old run is told apart from it,
    # is not retried, and its numbers stay beside their own factors.
    def another_definition(d: dict[str, Any]) -> None:
        faster(d)
        _recomputed(d)

    path.write_bytes(pristine)
    _rewrite(path, another_definition)
    assert stack.experiment(eid).json()["integrity"]["state"] == "OK"
    old = stack.run(eid, first["runId"]).json()
    assert {**old, "warnings": []} == first
    assert old["warnings"] == [
        "this run is not a run of the experiment as it is recorded now (the run was "
        "registered with another definition than the experiment holds now): the results "
        "below are this run's own (the definition it was registered with, capture "
        f"{experiment['snapshot']['snapshotId']} of scenario '{mine.sid}')"
    ]
    with _refusing(stack):
        answer = stack.start(eid, {"retryOf": first["runId"]})
        assert _refusal(answer) == DAMAGED
        assert "is not a run of this experiment as it is recorded now" in answer.text
    other = stack.finished(eid)
    assert other["status"] == "SUCCEEDED" and other["warnings"] == []
    assert [row["factors"]["developmentRate"] for row in other["cases"]] == [1.0, 1.4]
    assert all(_own(row) for row in other["cases"])
    assert _outcomes(other) == [_live(mine, {}), _live(mine, {"developmentRate": 1.4})]
    assert _outcomes(stack.run(eid, first["runId"]).json()) == _outcomes(first)

    # ---- the sound record back: a run identical to the original
    path.write_bytes(pristine)
    assert stack.experiment(eid).json()["integrity"] == {"state": "OK", "problems": []}
    with _counted(runner_module, "evaluate_case") as evaluations:
        again = stack.finished(eid, {"retryOf": first["runId"]})
        assert len(evaluations) == 2
    assert again["status"] == "SUCCEEDED" and _outcomes(again) == _outcomes(first)
    assert [row["factors"] for row in again["cases"]] == [row["factors"] for row in first["cases"]]
    # … and the run of the OTHER definition is now the one that is told apart
    assert len(stack.run(eid, other["runId"]).json()["warnings"]) == 1
    stack.close()
    mine.close()


def _publish_as_final_says(run_dir: Path, name: str) -> None:
    """Make the final record name the bytes a case file holds NOW — an edit
    of a result that also covers its tracks in the final record."""
    data = (run_dir / "cases" / name).read_bytes()

    def fix(final: dict[str, Any]) -> None:
        for case in final["cases"]:
            if case["file"] == f"cases/{name}":
                case.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())

    _rewrite(run_dir / "final.json", fix)


def test_69_03_a_run_record_and_a_stored_result_are_held_against_what_was_registered(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    experiment = stack.created(mine.sid, cases=BASE_AND_D120)
    eid = experiment["experimentId"]
    first = stack.finished(eid)
    run_dir = _run_dir(stack, eid, first["runId"])
    sound = {p: p.read_bytes() for p in sorted(run_dir.rglob("*.json"))}
    d120 = next(run_dir.glob("cases/0002-*.json"))

    def restore() -> None:
        for path, data in sound.items():
            path.write_bytes(data)
        assert stack.run(eid, first["runId"]).json() == first

    # ---- a result with other factors than its case, the final record made to agree
    _rewrite(d120, lambda d: d["factors"].update(developmentRate=1.4))
    _publish_as_final_says(run_dir, d120.name)
    shown = stack.run(eid, first["runId"]).json()
    case = shown["cases"][1]
    assert case["execution"] == "DAMAGED" and case["outcome"] is None and case["difference"] is None
    assert case["problem"] == "the stored result was computed with other factors than its case has"
    assert case["factors"]["developmentRate"] == 1.2  # the run's own case, not the edit
    assert shown["cases"][0] == first["cases"][0]
    restore()

    # ---- an outcome that says it was computed with other factors
    _rewrite(d120, lambda d: d["outcome"]["factors"].update(developmentRate=1.4))
    _publish_as_final_says(run_dir, d120.name)
    case = stack.run(eid, first["runId"]).json()["cases"][1]
    assert case["execution"] == "DAMAGED" and case["outcome"] is None
    assert case["problem"] == (
        "the stored outcome says it was computed with other factors than its case has"
    )
    restore()

    # ---- the outcome of the baseline stored under the D120 case
    base = json.loads(next(run_dir.glob("cases/0001-*.json")).read_bytes())
    _rewrite(d120, lambda d: d.update(outcome=base["outcome"]))
    _publish_as_final_says(run_dir, d120.name)
    case = stack.run(eid, first["runId"]).json()["cases"][1]
    assert case["execution"] == "DAMAGED" and case["outcome"] is None
    restore()

    # ---- the copy of the definition in the run record: the run is not served
    _rewrite(
        run_dir / "run.json",
        lambda d: d["definition"]["cases"][1]["factors"].update(developmentRate=1.4),
    )
    with _refusing(stack):
        answer = stack.run(eid, first["runId"])
        assert _refusal(answer) == DAMAGED
        assert "is not the record the run was registered with" in answer.text
        assert _refusal(stack.start(eid, {"retryOf": first["runId"]})) == DAMAGED
    restore()

    # ---- a final record that lists other cases than the run has
    _rewrite(run_dir / "final.json", lambda d: d.update(cases=d["cases"][:1]))
    answer = stack.run(eid, first["runId"])
    assert _refusal(answer) == DAMAGED and "is not the end of that run" in answer.text
    restore()
    # the experiment itself was never touched: a new run is the first one again
    assert _outcomes(stack.finished(eid)) == _outcomes(first)
    stack.close()


# --------------------------------------------------------------------------- #
# 69-04 — the evaluation contract
# --------------------------------------------------------------------------- #
def test_69_04_an_evaluation_contract_this_build_does_not_evaluate_is_read_only(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """The reviewer's third reproduction: ``contracts.evaluationContract`` of
    the stored experiment is ``evaluation-v0``. Before the fix a retry
    computed under v1 and succeeded."""
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments", engine_sha="a" * 40)
    experiment = stack.created(mine.sid, cases=BASE_AND_D120)
    eid = experiment["experimentId"]
    first = stack.finished(eid)
    assert first["contracts"]["evaluationContract"] == "evaluation-v1"
    path = _experiment_file(stack, eid)
    pristine = path.read_bytes()
    said = (
        "it was recorded under evaluation contract 'evaluation-v0'; this build evaluates "
        "evaluation-v1"
    )

    _rewrite(path, lambda d: d["contracts"].update(evaluationContract="evaluation-v0"))
    with _refusing(stack):
        shown = stack.experiment(eid)
        assert shown.status_code == 200  # readable
        view = shown.json()
        assert view["contracts"]["evaluationContract"] == "evaluation-v0"
        assert view["integrity"]["state"] == "OK" and view["source"]["relation"] == "SAME"
        assert view["newRuns"]["allowed"] is False
        assert view["newRuns"]["code"] == "EXPERIMENT_CONTRACT_UNSUPPORTED"
        assert view["newRuns"]["reasons"] == [said]
        old = stack.run(eid, first["runId"])
        assert old.status_code == 200
        assert {**old.json(), "warnings": []} == first
        assert old.json()["warnings"] == [
            f"this experiment is read-only here: {said}. The results below are what was "
            "stored; a new run or a retry is refused"
        ]
        for body in (None, {"retryOf": first["runId"]}):
            answer = stack.start(eid, body)
            assert _refusal(answer) == UNSUPPORTED, answer.text
            assert answer.json()["detail"]["evaluationContract"] == "evaluation-v0"
        assert [r["runId"] for r in stack.experiment(eid).json()["runs"]] == [first["runId"]]

    # ---- a store format this build does not write
    path.write_bytes(pristine)
    _rewrite(path, lambda d: d["contracts"].update(storeFormat="experiment-store-v0"))
    with _refusing(stack):
        assert _refusal(stack.start(eid)) == UNSUPPORTED
        assert stack.experiment(eid).json()["newRuns"]["code"] == "EXPERIMENT_CONTRACT_UNSUPPORTED"
    path.write_bytes(pristine)

    # ---- the RUN a retry names was recorded under another contract
    run_file = _run_dir(stack, eid, first["runId"]) / "run.json"
    sound = run_file.read_bytes()
    _rewrite(run_file, lambda d: d["contracts"].update(evaluationContract="evaluation-v0"))
    with _refusing(stack):
        answer = stack.start(eid, {"retryOf": first["runId"]})
        assert _refusal(answer) == UNSUPPORTED
        assert f"run {first['runId']} is not retried here: {said}" in answer.text
        old = stack.run(eid, first["runId"]).json()
        assert _outcomes(old) == _outcomes(first)
        assert old["warnings"] == [
            f"this run: {said}. Its numbers are shown as they were stored and are not "
            "numbers of this build's evaluation"
        ]
    # the experiment itself is sound: a run that is not a retry of that one is taken
    plain = stack.finished(eid)
    assert plain["status"] == "SUCCEEDED" and _outcomes(plain) == _outcomes(first)
    run_file.write_bytes(sound)

    # ---- another COMMIT of the code under the same contract: allowed, and said
    later = stack.restart(engine_sha="b" * 40)
    view = later.experiment(eid).json()
    assert view["contracts"]["engineSha"] == "a" * 40 and view["newRuns"]["allowed"] is True
    retried = later.finished(eid, {"retryOf": first["runId"]})
    assert retried["status"] == "SUCCEEDED" and _outcomes(retried) == _outcomes(first)
    assert retried["contracts"] == {
        "storeFormat": "experiment-store-v1",
        "evaluationContract": "evaluation-v1",
        "engineSha": "b" * 40,
    }
    assert retried["warnings"] == [
        f"this run retries run {first['runId']}, which was computed by engine commit "
        f"{'a' * 40}; this one by {'b' * 40} — the same evaluation contract, another commit "
        "of the code"
    ]
    assert later.finished(eid)["warnings"] == []  # a run that retries nothing has nothing to say
    assert later.run(eid, first["runId"]).json() == first
    later.close()


# --------------------------------------------------------------------------- #
# budget — on a real schedule
# --------------------------------------------------------------------------- #
SLOW = {"miningRate": 0.01}
CASES = [
    {"label": "BASE", "factors": {}},
    {"label": "M001", "factors": SLOW},
    {"label": "D120", "factors": D120},
]


def test_budget_a_schedule_rate_factor_keeps_its_range_and_a_run_keeps_its_budget(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """A mining rate of 1 % stretches the life of the mine, and the cashflow
    ledger with it. The what-if contract — a factor in (0, 10] — is what it
    was: the definition is accepted, and the live route answers it. An
    experiment RUN computes within its budget: the case that needs more is
    recorded with the reason, and the run goes on."""
    mine = evaluation_mines["longhole"]
    # ---- what the three cases need, from a run that is allowed everything
    free = ExperimentStack(mine.store, tmp_path / "free")
    defined = free.created(mine.sid, cases=CASES)
    assert defined["newRuns"]["budget"] == {
        "unit": "CASHFLOW_BUCKETS",
        "perCase": 20_000,
        "perRun": 500_000,
    }
    whole = free.finished(defined["experimentId"])
    assert whole["status"] == "SUCCEEDED" and whole["budget"] == defined["newRuns"]["budget"]
    base, slow, fast = (row["workUnits"] for row in whole["cases"])
    assert slow > 3 * base > 0 and fast > 0, (base, slow, fast)
    assert whole["workUnits"] == base + slow + fast
    # the live what-if answers the slow case, and it is the case of the run
    live = _live(mine, SLOW)
    assert live["status"] == "AVAILABLE" and whole["cases"][1]["outcome"] == live
    free.close()

    # ---- one bucket less than the slow case needs, per case
    stack = ExperimentStack(mine.store, tmp_path / "experiments", case_budget=slow - 1)
    experiment = stack.created(mine.sid, cases=CASES)  # the definition is accepted as before
    eid = experiment["experimentId"]
    assert experiment["newRuns"]["allowed"] is True
    assert experiment["newRuns"]["budget"]["perCase"] == slow - 1
    with _counted(sensitivity_module, "economics_ledger") as ledgers:
        run = stack.finished(eid)
        assert len(ledgers) == 2  # the refused case built none
    assert run["status"] == "PARTIAL" and run["reasonCode"] is None and run["evaluations"] == 3
    assert run["counts"] == {
        "total": 3,
        "available": 2,
        "notAvailable": 0,
        "evaluationFailed": 0,
        "executionErrors": 1,
        "notRun": 0,
    }
    refused = run["cases"][1]
    assert refused["execution"] == "ERROR" and refused["outcome"] is None
    assert refused["difference"] is None and refused["workUnits"] == 0
    assert refused["error"] == {
        "code": "EVALUATION_BUDGET_EXCEEDED",
        "stage": "BUDGET",
        "needed": slow,
        "limit": slow - 1,
        "scope": "CASE",
    }
    # the cases before AND after it are the existing single evaluations
    assert [run["cases"][0]["outcome"], run["cases"][2]["outcome"]] == [
        _live(mine, {}),
        _live(mine, D120),
    ]
    assert run["cases"][2]["difference"]["endDay"] < 0
    assert run["workUnits"] == base + fast and run["budget"]["perCase"] == slow - 1
    # the live route is not an experiment run: it has no budget, here either
    assert _live(mine, SLOW) == live
    # the worker came back: the next run starts and ends, and a waiting run is cancelled
    assert stack.finished(eid)["status"] == "PARTIAL"
    stored = json.loads((_run_dir(stack, eid, run["runId"]) / "run.json").read_bytes())
    assert stored["budget"] == {
        "unit": "CASHFLOW_BUCKETS",
        "perCase": slow - 1,
        "perRun": 500_000,
    }

    # ---- a budget for the run as a whole: one bucket short for the slow case
    shared = stack.restart(case_budget=10 * slow, run_budget=base + slow - 1)
    again = shared.finished(eid)
    assert again["status"] == "PARTIAL"
    assert again["cases"][1]["error"] == {
        "code": "EVALUATION_BUDGET_EXCEEDED",
        "stage": "BUDGET",
        "needed": slow,
        "limit": slow - 1,  # what the baseline left of the run's budget
        "scope": "RUN",
    }
    assert again["cases"][2]["execution"] == "COMPLETED"  # the fast case still fits
    assert again["workUnits"] == base + fast <= base + slow - 1
    # a run keeps the budget it was registered with, whatever the server is set to now
    assert shared.run(eid, run["runId"]).json() == run
    shared.close()


# --------------------------------------------------------------------------- #
# PR #70 review 70-01 / 70-02 — a RUN record that does not say what the
# records it names say (both kinds without a mine: test_experiment_run_records.py)
# --------------------------------------------------------------------------- #
def test_70_a_run_record_edited_to_name_another_mine_or_another_parent_is_refused(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """Two real mines in one store, a run on each, and a chain of retries on
    the first. The reviewer's edits of ``run.json`` — the scenario, the
    content, the parent — and the same made consistent. Before the fix both
    exports answered 200 with the other mine's name beside this mine's
    numbers, and the retry of a run that "retried itself" was registered and
    SUCCEEDED."""
    mine, other_sid = _two_mines(evaluation_mines, tmp_path / "both")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    longhole = stack.created(mine.sid, cases=BASE_AND_D120)
    cut_fill = stack.created(other_sid, cases=BASE_AND_D120)
    eid, other_eid = longhole["experimentId"], cut_fill["experimentId"]
    first = stack.finished(eid)
    theirs = stack.finished(other_eid)
    second = stack.finished(eid, {"retryOf": first["runId"]})
    third = stack.finished(eid, {"retryOf": second["runId"]})
    chain = [first, second, third]
    assert [run["parentRunId"] for run in chain] == [None, first["runId"], second["runId"]]
    assert _outcomes(first) == _outcomes(second) == _outcomes(third) != _outcomes(theirs)
    other_record = json.loads(_experiment_file(stack, other_eid).read_bytes())

    def export(rid: str, fmt: str) -> Any:
        return stack.client.get(
            f"/api/v1/experiments/{eid}/runs/{rid}/export", params={"format": fmt}
        )

    def not_as_registered(rid: str, says: str) -> None:
        """Looked at, exported as JSON and as CSV, retried: one damaged
        record, with what is wrong — and its experiment, which is sound and
        still answers, does not list it."""
        with _refusing(stack):
            answers = [
                stack.run(eid, rid),
                export(rid, "json"),
                export(rid, "csv"),
                stack.start(eid, {"retryOf": rid}),
            ]
            listed = stack.experiment(eid).json()
        for answer in answers:
            assert _refusal(answer) == DAMAGED, answer.text
            message = answer.json()["detail"]["message"]
            assert "is not the record the run was registered with" in message, message
            assert says in message, message
        assert listed["integrity"] == {"state": "OK", "problems": []}
        assert rid not in [run["runId"] for run in listed["runs"]]

    def edited(change: Callable[[dict[str, Any]], Any], says: str, run: dict[str, Any]) -> None:
        path = _run_dir(stack, eid, run["runId"]) / "run.json"
        sound = path.read_bytes()
        _rewrite(path, change)
        not_as_registered(run["runId"], says)
        path.write_bytes(sound)
        assert stack.run(eid, run["runId"]).json() == run

    def parent(rid: str | None, *, recomputed: bool) -> Callable[[dict[str, Any]], None]:
        def change(d: dict[str, Any]) -> None:
            d["parentRunId"] = rid
            if recomputed:
                d["request"]["requestDigest"] = run_request_digest(d["experimentId"], rid)

        return change

    # ---- 70-01: the inputs. One field, as the reviewer changed it …
    edited(
        lambda d: d.update(scenarioId=other_sid),
        f"the record says scenario '{other_sid}'; its experiment and the capture that names "
        f"say '{mine.sid}'",
        first,
    )
    edited(
        lambda d: d.update(contentId=other_record["contentId"]),
        "names other content than its experiment",
        first,
    )
    # … and every field a run holds of its inputs, consistently the other mine's
    its_experiment = "its experiment, whose own capture is intact, is of capture"
    edited(
        lambda d: d.update(
            scenarioId=other_sid,
            snapshotId=other_record["snapshotId"],
            snapshotDigest=other_record["snapshotDigest"],
            contentId=other_record["contentId"],
        ),
        its_experiment,
        first,
    )
    edited(lambda d: d.update(snapshotDigest="0" * 64), its_experiment, first)

    # ---- 70-02: the parent. The reviewer's two edits …
    another_request = "the request it was registered by was another"
    edited(parent(first["runId"], recomputed=False), another_request, first)
    edited(parent(theirs["runId"], recomputed=False), another_request, first)
    # … made to agree with the digest of the request
    edited(parent(first["runId"], recomputed=True), "a run does not retry itself", first)
    edited(parent(theirs["runId"], recomputed=True), f"experiment '{eid}' has no such run", first)
    # … on a run that IS a retry: it retries nothing, or its own retry
    edited(parent(None, recomputed=False), another_request, second)
    edited(parent(third["runId"], recomputed=False), another_request, second)
    # … and the first run made a retry of the last: no run is its own ancestor
    path = _run_dir(stack, eid, first["runId"]) / "run.json"
    sound = path.read_bytes()
    _rewrite(path, parent(third["runId"], recomputed=True))
    for run in chain:
        not_as_registered(run["runId"], "the runs it retries lead back to one another")
    path.write_bytes(sound)

    # ---- the records as they were: the chain is what it was, and goes on
    for run in chain:
        assert stack.run(eid, run["runId"]).json() == run
        rows = list(csv.DictReader(io.StringIO(export(run["runId"], "csv").text)))
        assert {row["parentRunId"] for row in rows} == {run["parentRunId"] or ""}
        assert {row["scenarioId"] for row in rows} == {mine.sid}
    fourth = stack.finished(eid, {"retryOf": third["runId"]})
    assert fourth["parentRunId"] == third["runId"] and _outcomes(fourth) == _outcomes(first)
    assert stack.run(other_eid, theirs["runId"]).json() == theirs
    stack.close()
    mine.close()

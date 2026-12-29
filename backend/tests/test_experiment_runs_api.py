"""Phase 24B (rule 237) on real mines, through the API: batches, the control
of a run and what survives a failure — acceptance B01 … B06 of the directive.

B01  a 3 × 3 grid and an economics-only control on four mines are the
     existing single evaluations, case for case — and nothing else is run
B02  refused definitions, the limit, request keys — one experiment and one
     run per request, however often and however concurrently it is sent
B03  cancel: a waiting run, a running one, twice, after the end
B04  the status of a run, of an evaluation and of a case that failed
B05  runs a dead process left behind (real processes: ``test_experiment_process``)
B06  no space, a record that cannot be published, shared inputs, and what
     the ORIGINAL mine notices of a run (nothing)

Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import errno
import json
import math
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import minegen.experiments.runner as runner_module
import minegen.services.experiment_store as store_module
from minegen.analysis.evaluation import (
    EvaluationSnapshot,
    WhatIfFactors,
    WhatIfOutcome,
    evaluate_case,
)
from minegen.scheduling.builder import MineTimelineBuilder
from minegen.services.experiment_store import ExperimentStore
from minegen.services.job_service import JobService
from minegen.services.scenario_service import ScenarioStore
from tests.evaluation_support import Mine, Mines, copy_of, state
from tests.experiment_support import GRID, ExperimentStack, Gate
from tests.test_evaluation_snapshot import _counted, _refusal
from tests.test_experiments_api import (
    BASE_AND_D120,
    D120,
    ECONOMICS,
    _live,
    _outcomes,
    _stored,
    generators_counted,
)

METHODS = ("longhole", "cut_fill_v1", "cut_fill_v2", "room_pillar")
GRID_FACTORS: list[dict[str, float]] = [
    {k: v for k, v in (("developmentRate", d), ("miningRate", m)) if v != 1.0}
    for d in (0.8, 1.0, 1.2)
    for m in (0.8, 1.0, 1.2)
]
CONTROL = {"developmentCost": 1.2}
#: the 40 single evaluations of the four session mines, collected through the
#: EXISTING what-if route at the base commit (before this change existed)
REFERENCE = Path(__file__).parent / "fixtures" / "phase24" / "session_reference.json"
REL_TOL, ABS_TOL = 1e-9, 1e-6


def _close(found: Any, expected: Any, where: str) -> list[str]:
    """Value for value: numbers within the tolerance the existing H3 tests
    use across machines, everything else — status, reason, null, flag, the
    order and the set of keys — exactly."""
    if isinstance(expected, dict) and isinstance(found, dict):
        if sorted(found) != sorted(expected):
            return [f"{where}: keys {sorted(found)} != {sorted(expected)}"]
        return [m for k in expected for m in _close(found[k], expected[k], f"{where}.{k}")]
    if isinstance(expected, list) and isinstance(found, list):
        if len(found) != len(expected):
            return [f"{where}: {len(found)} items != {len(expected)}"]
        return [m for i, e in enumerate(expected) for m in _close(found[i], e, f"{where}[{i}]")]
    number = (int, float)
    if (
        isinstance(expected, number)
        and isinstance(found, number)
        and not isinstance(expected, bool)
        and not isinstance(found, bool)
    ):
        ok = math.isclose(found, expected, rel_tol=REL_TOL, abs_tol=ABS_TOL)
        return [] if ok else [f"{where}: {found!r} != {expected!r}"]
    return (
        []
        if found == expected and type(found) is type(expected)
        else [f"{where}: {found!r} != {expected!r}"]
    )


# --------------------------------------------------------------------------- #
# B01 — the grid and the control are the existing single evaluations
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", METHODS)
def test_b01_a_grid_and_an_economics_control_are_the_existing_single_evaluations(
    evaluation_mines: Mines, tmp_path: Path, name: str
) -> None:
    mine = evaluation_mines[name]
    before = state(mine)
    reference = json.loads(REFERENCE.read_text(encoding="utf-8"))["rows"][name]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    grid = stack.created(mine.sid, axes=GRID)
    control = stack.created(
        mine.sid, cases=[{"label": "BASE", "factors": {}}, {"label": "DC120", "factors": CONTROL}]
    )
    assert [
        {k: v for k, v in c["factors"].items() if v != 1.0} for c in grid["definition"]["cases"]
    ] == GRID_FACTORS
    with generators_counted() as generated, _counted(MineTimelineBuilder, "build") as builds:
        run = stack.finished(grid["experimentId"])
        # nine cases, eight of them with a schedule of their own
        assert len(builds) == 8
        builds.clear()
        checked = stack.finished(control["experimentId"])
        assert len(builds) == 0  # a cost factor reschedules nothing
    # no world, no design step, no geometry and no mesh — for any of the 11
    assert generated == {}
    assert run["status"] == "SUCCEEDED" and run["counts"]["available"] == 9
    assert run["evaluations"] == 9 and checked["evaluations"] == 2
    assert [c["outcome"]["scheduleRebuilt"] for c in run["cases"]] == [True] * 4 + [False] + [
        True
    ] * 4
    assert [c["baseline"] for c in run["cases"]] == [False] * 4 + [True] + [False] * 4
    assert [c["outcome"]["scheduleRebuilt"] for c in checked["cases"]] == [False, False]

    # (1) the existing single route, on the same mine, now: exactly
    for case, factors in zip(run["cases"], GRID_FACTORS, strict=True):
        assert case["outcome"] == _live(mine, factors), (name, factors)
    assert _outcomes(checked) == [_live(mine, {}), _live(mine, CONTROL)]
    # (2) the same 10 evaluations as they were BEFORE this change existed
    problems = []
    for case, expected in zip(run["cases"], reference["cases"], strict=True):
        assert {k: v for k, v in case["factors"].items() if v != 1.0} == expected["request"]
        problems += _close(case["outcome"], expected["expected"], f"{name} {expected['request']}")
    problems += _close(
        checked["cases"][1]["outcome"], reference["economicControl"]["expected"], f"{name} control"
    )
    assert problems == []
    # the control changes money and no date
    base, dearer = (c["outcome"] for c in checked["cases"])
    assert dearer["endDay"] == base["endDay"] and dearer["planningNpv"] < base["planningNpv"]
    assert checked["cases"][1]["difference"]["endDay"] == 0.0
    assert checked["cases"][1]["difference"]["planningNpv"] == (
        dearer["planningNpv"] - base["planningNpv"]
    )
    # every difference of the grid is taken against ITS fifth case
    fifth = run["cases"][4]["outcome"]
    for case in run["cases"]:
        assert case["difference"]["baselineCaseId"] == run["cases"][4]["caseId"]
        assert case["difference"]["endDay"] == case["outcome"]["endDay"] - fifth["endDay"]
        # the outcome's own deltas are the single evaluation's: none
        assert case["outcome"]["npvDelta"] is None
    assert state(mine) == before
    stack.close()


def test_b01_the_comparison_notices_a_changed_value_a_missing_one_and_another_order() -> None:
    """The control of the comparison above: it is only worth something if it
    fails on what it is there to catch."""
    row = json.loads(REFERENCE.read_text(encoding="utf-8"))["rows"]["longhole"]
    expected = [case["expected"] for case in row["cases"]]
    assert _close(json.loads(json.dumps(expected)), expected, "same") == []
    for what, change in {
        "a value in the ninth digit": lambda o: o[7].update(endDay=o[7]["endDay"] * (1 + 1e-8)),
        "a value by a cent": lambda o: o[4].update(planningNpv=o[4]["planningNpv"] + 0.01),
        "a status": lambda o: o[0].update(status="FAILED"),
        "a null that became a number": lambda o: o[0].update(npvDelta=0.0),
        "a number that became null": lambda o: o[3].update(planningNpv=None),
        "a flag": lambda o: o[4].update(scheduleRebuilt=True),
        "an IRR status": lambda o: o[1]["planningIrr"].update(
            status="DEFINED" if o[1]["planningIrr"]["status"] != "DEFINED" else "NOT_DEFINED"
        ),
        "a key missing": lambda o: o[2].pop("endDay"),
        "a case missing": lambda o: o.pop(),
        "two cases swapped": lambda o: o.insert(0, o.pop(1)),
        "the wrong factors": lambda o: o[7]["factors"].update(developmentRate=1.0),
        "an integer for a flag": lambda o: o[4].update(scheduleRebuilt=0),
    }.items():
        changed = json.loads(json.dumps(expected))
        change(changed)
        assert _close(changed, expected, "x") != [], what
    # … and it does not fail on what a different machine may differ in
    close = json.loads(json.dumps(expected))
    close[7]["endDay"] *= 1 + 1e-12
    assert _close(close, expected, "x") == []


# --------------------------------------------------------------------------- #
# B02 — refusals leave nothing; a request key makes one experiment and one run
# --------------------------------------------------------------------------- #
def test_b02_a_refused_definition_reads_no_mine_and_keeps_nothing(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments", max_cases=9)
    revision = stack.revision(mine.sid)
    head = {"kind": "WHAT_IF", "expectedScenarioRevision": revision}
    invalid: list[tuple[dict[str, Any], str]] = [
        ({**head}, "EXPERIMENT_DEFINITION_INVALID"),
        ({**head, "cases": BASE_AND_D120, "axes": GRID}, "EXPERIMENT_DEFINITION_INVALID"),
        ({**head, "cases": [{"factors": D120}]}, "EXPERIMENT_DEFINITION_INVALID"),  # no baseline
        ({**head, "axes": [GRID[0], GRID[0]]}, "EXPERIMENT_DEFINITION_INVALID"),
        (
            {**head, "axes": [{"key": "developmentRate", "values": [1.0, 1.0]}]},
            "EXPERIMENT_DEFINITION_INVALID",
        ),
        (
            {**head, "axes": [{"key": "rampGradient", "values": [1.0, 1.2]}]},
            "EXPERIMENT_DEFINITION_INVALID",
        ),
        (
            {**head, "cases": [{"factors": {}}, {"factors": {"miningRate": 11}}]},
            "EXPERIMENT_DEFINITION_INVALID",
        ),
        (
            {**head, "cases": [{"factors": {}}, {"factors": {"miningRate": True}}]},
            "VALIDATION_ERROR",
        ),
        (
            {**head, "cases": [{"factors": {}}, {"factors": {"miningRate": "1.2"}}]},
            "VALIDATION_ERROR",
        ),
        ({**head, "axes": [{**GRID[0], "unit": "PERCENT"}]}, "VALIDATION_ERROR"),
        ({"kind": "WHAT_IF", "cases": BASE_AND_D120}, "VALIDATION_ERROR"),  # no expected revision
        ({**head, "kind": "LAYOUT_CANDIDATE", "cases": BASE_AND_D120}, "VALIDATION_ERROR"),
        # ten cases against a limit of nine
        (
            {**head, "axes": [GRID[0], GRID[1], {"key": "discountRate", "values": [1.0, 1.2]}]},
            "EXPERIMENT_LIMIT_EXCEEDED",
        ),
    ]
    with _counted(ScenarioStore, "read_bound") as captures:
        for body, code in invalid:
            r = stack.post_experiment(mine.sid, body, key="one-key")
            assert _refusal(r) == (422, code), (body, r.text[:200])
        # NaN and Infinity are not JSON numbers of a factor either
        raw = json.dumps({**head, "axes": [{"key": "miningRate", "values": [1.0, 2.0]}]})
        for token in ("NaN", "Infinity", "-Infinity"):
            r = stack.client.post(
                f"/api/v1/scenarios/{mine.sid}/experiments",
                content=raw.replace("2.0", token),
                headers={"content-type": "application/json"},
            )
            assert _refusal(r) == (422, "VALIDATION_ERROR"), token
        assert len(captures) == 0
    assert not stack.root.exists()  # not even the directory of the store
    limit = stack.post_experiment(
        mine.sid,
        {**head, "axes": [GRID[0], GRID[1], {"key": "discountRate", "values": [1.0, 1.2]}]},
    ).json()["detail"]
    assert (limit["requested"], limit["limit"]) == (18, 9)
    # the key of a refused request is not used up
    assert stack.post_experiment(mine.sid, {**head, "axes": GRID}, key="one-key").status_code == 201
    stack.close()


def test_b02_one_request_key_is_one_experiment_and_one_run(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    body = stack.body(mine.sid, cases=BASE_AND_D120)
    with (
        _counted(ScenarioStore, "read_bound") as captures,
        _counted(runner_module, "evaluate_case") as evaluations,
    ):
        first = stack.post_experiment(mine.sid, body, key="create-1")
        assert first.status_code == 201
        eid = first.json()["experimentId"]
        kept = stack.files()
        # the response was lost, the request is sent again: the same
        # experiment, 200, and nothing is captured or written
        again = stack.post_experiment(mine.sid, body, key="create-1")
        assert again.status_code == 200 and again.json()["experimentId"] == eid
        assert again.json()["snapshot"] == first.json()["snapshot"]
        assert len(captures) == 1 and stack.files() == kept
        # the same key for ANOTHER request: refused, nothing made
        for other in (
            {**body, "cases": [*BASE_AND_D120, {"factors": {"miningRate": 1.2}}]},
            {**body, "name": "another name"},
            {**body, "expectedScenarioRevision": "0" * 16},
            {**body, "expectedSources": {"timelineRevision": "x"}},
        ):
            assert _refusal(stack.post_experiment(mine.sid, other, key="create-1")) == (
                409,
                "EXPERIMENT_REQUEST_KEY_CONFLICT",
            )
        assert len(captures) == 1 and stack.files() == kept
        # without a key, and under another key, the same request is a new experiment
        assert stack.post_experiment(mine.sid, body).json()["experimentId"] != eid
        assert stack.post_experiment(mine.sid, body, key="create-2").json()["experimentId"] != eid
        assert len(captures) == 3

        # ---- runs
        run = stack.start(eid, key="run-1")
        assert run.status_code == 202
        rid = run.json()["runId"]
        repeated = stack.start(eid, key="run-1")  # while it runs or after: the same run
        assert repeated.status_code == 200 and repeated.json()["runId"] == rid
        done = stack.wait(eid, rid)
        assert done["status"] == "SUCCEEDED" and len(evaluations) == 2
        # after the run has ended, the same key does NOT run it again
        after = stack.start(eid, key="run-1")
        assert after.status_code == 200 and after.json() == done
        assert len(evaluations) == 2
        assert [r["runId"] for r in stack.experiment(eid).json()["runs"]] == [rid]
        # the key of a plain run is not the key of a retry of it
        assert _refusal(stack.start(eid, {"retryOf": rid}, key="run-1")) == (
            409,
            "EXPERIMENT_REQUEST_KEY_CONFLICT",
        )
        retry = stack.start(eid, {"retryOf": rid}, key="retry-1")
        assert retry.status_code == 202 and retry.json()["parentRunId"] == rid
        assert (
            stack.start(eid, {"retryOf": rid}, key="retry-1").json()["runId"]
            == (retry.json()["runId"])
        )
        stack.wait(eid, retry.json()["runId"])
        assert len(evaluations) == 4

        # ---- a restart forgets no key
        restarted = stack.restart()
        assert (
            restarted.post_experiment(mine.sid, body, key="create-1").json()["experimentId"] == eid
        )
        assert restarted.start(eid, key="run-1").json() == done
        assert restarted.start(eid, {"retryOf": rid}, key="retry-1").status_code == 200
        assert len(captures) == 3 and len(evaluations) == 4
        assert len(restarted.experiment(eid).json()["runs"]) == 2
        restarted.close()


def test_b02_the_same_request_sent_eight_times_at_once(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    body = stack.body(mine.sid, cases=BASE_AND_D120)

    def at_once(send: Any) -> list[Any]:
        barrier = threading.Barrier(8)
        seen: list[Any] = []

        def one() -> None:
            barrier.wait()
            seen.append(send())

        threads = [threading.Thread(target=one) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(120.0)
        assert len(seen) == 8
        return seen

    with (
        _counted(ScenarioStore, "read_bound") as captures,
        _counted(runner_module, "evaluate_case") as evaluations,
    ):
        created = at_once(lambda: stack.post_experiment(mine.sid, body, key="same"))
        assert sorted(r.status_code for r in created) == [200] * 7 + [201]
        assert len({r.json()["experimentId"] for r in created}) == 1 and len(captures) == 1
        eid = created[0].json()["experimentId"]
        assert sorted(stack.store.list_experiment_ids()) == [eid]
        assert len(list((stack.root / "snapshots").iterdir())) == 1

        runs = at_once(lambda: stack.start(eid, key="same-run"))
        assert sorted(r.status_code for r in runs) == [200] * 7 + [202]
        assert len({r.json()["runId"] for r in runs}) == 1
        rid = runs[0].json()["runId"]
        assert stack.wait(eid, rid)["status"] == "SUCCEEDED"
        assert stack.store.list_run_ids(eid) == [rid] and len(evaluations) == 2
    stack.close()


def test_b02_runs_and_experiments_that_do_not_exist_and_the_pages_of_the_list(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    client = stack.client
    assert client.get("/api/v1/experiments").json() == {"items": [], "nextCursor": None}
    made = [
        stack.created(mine.sid, name=f"n{i}", cases=BASE_AND_D120)["experimentId"] for i in range(5)
    ]
    other = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]
    run = stack.finished(made[0])
    rid = run["runId"]
    # a run belongs to ITS experiment
    for response in (
        stack.run(other, rid),
        stack.cancel(other, rid),
        stack.start(other, {"retryOf": rid}),
        stack.run(made[0], "0" * 16),
        stack.cancel(made[0], "0" * 16),
        stack.run(made[0], "not-a-run-id"),
        stack.run(made[0], rid.upper() if rid.upper() != rid else "A" * 16),
    ):
        assert _refusal(response) == (404, "EXPERIMENT_RUN_NOT_FOUND")
    for response in (
        stack.experiment("0" * 16),
        stack.experiment("not-an-id"),
        stack.start("0" * 16),
        stack.run("0" * 16, rid),
        stack.cancel("0" * 16, rid),
    ):
        assert _refusal(response) == (404, "EXPERIMENT_NOT_FOUND")
    assert stack.files() == stack.files()  # none of them wrote anything
    # newest first, two at a time, and every experiment exactly once
    seen: list[str] = []
    cursor: str | None = None
    pages = 0
    while True:
        params: dict[str, Any] = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/v1/experiments", params=params).json()
        seen += [item["experimentId"] for item in page["items"]]
        pages += 1
        cursor = page["nextCursor"]
        if cursor is None:
            break
    assert pages == 3 and sorted(seen) == sorted([*made, other]) and len(set(seen)) == 6
    # a cursor is a POSITION: what comes after it is listed although the
    # record it was taken from cannot be read any more (review finding 10)
    first = client.get("/api/v1/experiments", params={"limit": 2}).json()
    assert [item["experimentId"] for item in first["items"]] == seen[:2]
    record = stack.root / "experiments" / seen[1] / "experiment.json"
    whole = record.read_bytes()
    record.write_text("{", encoding="utf-8")
    rest = client.get(
        "/api/v1/experiments", params={"limit": 100, "cursor": first["nextCursor"]}
    ).json()
    assert [item["experimentId"] for item in rest["items"]] == seen[2:]
    assert rest["nextCursor"] is None
    record.write_bytes(whole)
    listed = client.get("/api/v1/experiments", params={"limit": 100}).json()["items"]
    assert [item["createdAt"] for item in listed] == sorted(
        (item["createdAt"] for item in listed), reverse=True
    )
    by_id = {item["experimentId"]: item for item in listed}
    assert by_id[made[0]]["latestRun"]["runId"] == rid and by_id[other]["latestRun"] is None
    assert by_id[made[3]]["name"] == "n3" and by_id[made[3]]["caseCount"] == 2
    assert client.get("/api/v1/experiments", params={"scenarioId": "nobody"}).json()["items"] == []
    assert client.get("/api/v1/experiments", params={"cursor": "unknown"}).json()["items"] == []
    for bad in ({"limit": 0}, {"limit": 101}, {"limit": "x"}):
        assert client.get("/api/v1/experiments", params=bad).status_code == 422
    stack.close()


# --------------------------------------------------------------------------- #
# B03 — cancel
# --------------------------------------------------------------------------- #
def test_b03_a_waiting_run_a_running_one_twice_and_after_the_end(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    gate = Gate("case_published", 3)
    stack = ExperimentStack(mine.store, tmp_path / "experiments", checkpoint=gate)
    eid = stack.created(mine.sid, axes=GRID)["experimentId"]
    with _counted(runner_module, "evaluate_case") as evaluations:
        running = stack.start(eid).json()
        gate.wait()  # three results are published; the worker is held before the fourth
        waiting = stack.start(eid).json()
        assert waiting["status"] == "QUEUED" and waiting["counts"]["notRun"] == 9
        assert [c["execution"] for c in waiting["cases"]] == ["PENDING"] * 9

        # ---- the waiting run: over at once, without an evaluation
        cancelled = stack.cancel(eid, waiting["runId"])
        assert cancelled.status_code == 200
        queued = cancelled.json()
        assert (queued["status"], queued["reasonCode"]) == ("CANCELLED", "CANCELLED_BY_REQUEST")
        assert queued["evaluations"] == 0 and queued["startedAt"] is None
        assert queued["counts"]["notRun"] == 9 and queued["cancelRequested"]
        assert [c["execution"] for c in queued["cases"]] == ["NOT_RUN"] * 9
        assert len(evaluations) == 3

        # ---- the running one: accepted, and still running
        live = stack.run(eid, running["runId"]).json()
        assert live["status"] == "RUNNING" and not live["cancelRequested"]
        assert [c["execution"] for c in live["cases"]] == ["COMPLETED"] * 3 + ["PENDING"] * 6
        assert live["counts"]["available"] == 3 and live["counts"]["notRun"] == 6
        accepted = stack.cancel(eid, running["runId"]).json()
        assert accepted["status"] == "RUNNING" and accepted["cancelRequested"]
        assert accepted["cancelRequestedAt"] is not None
        twice = stack.cancel(eid, running["runId"]).json()
        assert twice["cancelRequestedAt"] == accepted["cancelRequestedAt"]
        gate.open()
        ended = stack.wait(eid, running["runId"])
        assert (ended["status"], ended["reasonCode"]) == ("CANCELLED", "CANCELLED_BY_REQUEST")
        assert ended["reason"] == "cancelled on request before every case was run"
        # three kept, six never run — and not one more evaluation
        assert ended["counts"] == {
            "total": 9,
            "available": 3,
            "notAvailable": 0,
            "evaluationFailed": 0,
            "executionErrors": 0,
            "notRun": 6,
        }
        assert ended["evaluations"] == 3 and len(evaluations) == 3
        assert [c["execution"] for c in ended["cases"]] == ["COMPLETED"] * 3 + ["NOT_RUN"] * 6
        assert _outcomes(ended)[:3] == [_live(mine, f) for f in GRID_FACTORS[:3]]
        assert _outcomes(ended)[3:] == [None] * 6
        # the baseline is the fifth: it was never run, and the differences say so
        assert all(
            c["difference"]["reason"] == "the baseline has no result in this run"
            and c["difference"]["endDay"] is None
            for c in ended["cases"][:3]
        )
        assert ended["cancelRequestedAt"] == accepted["cancelRequestedAt"]

        # ---- after the end: the same record, and not a byte of the store moves
        kept = stack.files()
        for _ in range(3):
            assert stack.cancel(eid, running["runId"]).json() == ended
            assert stack.cancel(eid, waiting["runId"]).json() == queued
        assert stack.files() == kept
        # a retry of the cancelled run is a complete new run
        retried = stack.finished(eid, {"retryOf": running["runId"]})
        assert retried["status"] == "SUCCEEDED" and retried["counts"]["available"] == 9
        assert _outcomes(retried)[:3] == _outcomes(ended)[:3]
        assert stack.run(eid, running["runId"]).json() == ended
        # a finished run cancelled: unchanged
        assert stack.cancel(eid, retried["runId"]).json() == retried
        assert [r["status"] for r in stack.experiment(eid).json()["runs"]] == [
            "CANCELLED",
            "CANCELLED",
            "SUCCEEDED",
        ]
        # a retry names a run that has ENDED
        again = Gate("before_case", 1)
        stack.service._checkpoint = again
        held = stack.start(eid).json()
        again.wait()
        assert _refusal(stack.start(eid, {"retryOf": held["runId"]})) == (
            409,
            "EXPERIMENT_RUN_NOT_FINISHED",
        )
        again.open()
        stack.wait(eid, held["runId"])
    stack.close()


def test_b03_a_cancellation_at_the_last_result_and_the_run_ends_as_its_results_say(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    gate = Gate("case_published", 2)  # the LAST case of two
    stack = ExperimentStack(mine.store, tmp_path / "experiments", checkpoint=gate)
    eid = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]
    run = stack.start(eid).json()
    gate.wait()
    accepted = stack.cancel(eid, run["runId"]).json()
    assert accepted["status"] == "RUNNING" and accepted["cancelRequested"]
    gate.open()
    ended = stack.wait(eid, run["runId"])
    # nothing was left to skip: complete, and the record keeps the request
    assert (ended["status"], ended["reasonCode"]) == ("SUCCEEDED", None)
    assert ended["counts"]["notRun"] == 0 and ended["cancelRequested"]
    assert _outcomes(ended) == [_live(mine, {}), _live(mine, D120)]
    assert stack.cancel(eid, run["runId"]).json() == ended
    stack.close()


# --------------------------------------------------------------------------- #
# B04 — three kinds of status
# --------------------------------------------------------------------------- #
def test_b04_a_mine_without_a_schedule_and_a_case_that_fails(
    evaluation_mines: Mines, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = copy_of(evaluation_mines["longhole"], tmp_path / "copy")
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    sound = stack.created(mine.sid, axes=GRID)["experimentId"]
    (mine.derived / "timeline.json").unlink()
    without = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]

    # ---- no schedule: every evaluation answers NOT_AVAILABLE, the run FAILED
    run = stack.finished(without)
    assert (run["status"], run["reasonCode"]) == ("FAILED", "NO_VALID_RESULT")
    assert run["reason"] == "no case produced an AVAILABLE result"
    assert run["counts"] == {
        "total": 2,
        "available": 0,
        "notAvailable": 2,
        "evaluationFailed": 0,
        "executionErrors": 0,
        "notRun": 0,
    }
    assert _outcomes(run) == [_live(mine, {}), _live(mine, D120)]
    for case in run["cases"]:
        assert case["execution"] == "COMPLETED" and case["error"] is None
        assert case["outcome"]["status"] == "NOT_AVAILABLE"
        assert case["outcome"]["reason"] == "SOURCE_NOT_AVAILABLE: requires schedule"
        assert case["difference"]["reason"] == "the baseline is NOT_AVAILABLE"
        assert case["difference"]["planningNpv"] is None
    # an IRR that is not defined does not make a result invalid
    whole = stack.finished(sound)
    assert whole["status"] == "SUCCEEDED"
    statuses = [c["outcome"]["planningIrr"]["status"] for c in whole["cases"]]
    assert "NOT_DEFINED" in statuses and whole["counts"]["available"] == 9
    assert all(
        c["outcome"]["planningIrr"]["annualRate"] is None
        for c in whole["cases"]
        if c["outcome"]["planningIrr"]["status"] == "NOT_DEFINED"
    )

    # ---- the run cannot evaluate one case, the evaluation refuses another
    real = evaluate_case
    calls: list[int] = []

    def evaluating(
        snapshot: EvaluationSnapshot, factors: WhatIfFactors, *, budget: Any = None
    ) -> WhatIfOutcome:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError(f"{mine.root} must never reach a record")
        outcome = real(snapshot, factors, budget=budget)
        if len(calls) == 6:
            return outcome.model_copy(
                update={
                    "status": "FAILED",
                    "reason": "RESCHEDULE_FAILED: forced",
                    "planning_npv": None,
                }
            )
        return outcome

    monkeypatch.setattr(runner_module, "evaluate_case", evaluating)
    mixed = stack.finished(sound)
    assert mixed["status"] == "PARTIAL" and mixed["reasonCode"] is None and len(calls) == 9
    assert mixed["counts"] == {
        "total": 9,
        "available": 7,
        "notAvailable": 0,
        "evaluationFailed": 1,
        "executionErrors": 1,
        "notRun": 0,
    }
    assert [c["execution"] for c in mixed["cases"]] == ["COMPLETED", "ERROR"] + ["COMPLETED"] * 7
    failed = mixed["cases"][1]
    assert failed["outcome"] is None and failed["difference"] is None
    assert failed["error"] == {
        "code": "RuntimeError",
        "stage": "EVALUATION",
        "needed": None,
        "limit": None,
        "scope": None,
    }
    assert str(mine.root) not in json.dumps(mixed)
    run_dir = stack.root / "experiments" / sound / "runs" / mixed["runId"]
    assert all(str(mine.root).encode() not in p.read_bytes() for p in run_dir.rglob("*.json"))
    assert mixed["cases"][5]["outcome"]["status"] == "FAILED"
    assert mixed["cases"][5]["difference"]["reason"] == "this case is FAILED"
    # the cases around them are what they always are
    assert _outcomes(mixed)[0] == _outcomes(whole)[0] and _outcomes(mixed)[8] == _outcomes(whole)[8]
    stack.close()
    mine.close()


# --------------------------------------------------------------------------- #
# B05 — what a dead process left (in one process: a worker that dies)
# --------------------------------------------------------------------------- #
class _Died(BaseException):
    """The worker thread ends here, as a killed process would: nothing after
    this point is run, and nothing is cleaned up."""


def test_b05_a_run_whose_worker_died_is_ended_as_interrupted_when_the_store_is_taken_again(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]

    def die(name: str, ordinal: int | None) -> None:
        if (name, ordinal) == ("case_published", 3):
            raise _Died

    stack = ExperimentStack(mine.store, tmp_path / "experiments", checkpoint=die)
    eid = stack.created(mine.sid, axes=GRID)["experimentId"]
    finished = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]
    dead = stack.start(eid).json()["runId"]
    stack.service._pool.shutdown(wait=True)  # type: ignore[union-attr]  # the worker is gone
    left = stack.run(eid, dead).json()
    assert left["status"] == "RUNNING" and left["counts"]["available"] == 3
    assert not (stack.root / "experiments" / eid / "runs" / dead / "final.json").exists()

    with _counted(runner_module, "evaluate_case") as evaluations:
        # a process that does NOT own the store reads and ends nothing
        other = ExperimentStack(mine.store, tmp_path / "experiments")
        assert not other.service.start() and not other.store.owned
        seen = other.run(eid, dead).json()
        assert seen["status"] == "RUNNING" and len(seen["warnings"]) == 1
        assert seen["warnings"][0].startswith("this run is not held by this server process")
        for response in (
            other.create(mine.sid, cases=BASE_AND_D120),
            other.start(eid),
            other.cancel(eid, dead),
        ):
            assert _refusal(response) == (503, "EXPERIMENT_STORE_UNAVAILABLE")
        assert not (stack.root / "experiments" / eid / "runs" / dead / "final.json").exists()
        other.close()

        # ---- the next start of the server
        again = stack.restart()
        ended = again.run(eid, dead).json()
        assert (ended["status"], ended["reasonCode"]) == ("FAILED", "PROCESS_INTERRUPTED")
        assert ended["reason"] == "the server process that held the run ended before the run did"
        assert ended["evaluations"] is None  # the process that knew is gone
        assert ended["counts"] == {
            "total": 9,
            "available": 3,
            "notAvailable": 0,
            "evaluationFailed": 0,
            "executionErrors": 0,
            "notRun": 6,
        }
        assert [c["execution"] for c in ended["cases"]] == ["COMPLETED"] * 3 + ["NOT_RUN"] * 6
        assert _outcomes(ended)[:3] == _outcomes(left)[:3]
        assert ended["startedAt"] == left["startedAt"] and ended["warnings"] == []
        # nothing was evaluated to find that out, nothing is run again by itself
        assert len(evaluations) == 0
        kept = again.files()
        again = again.restart()  # a second start changes nothing
        assert again.files() == kept
        assert again.run(eid, dead).json() == ended and len(evaluations) == 0
        # the explicit retry: a new run, the interrupted one stays in the history
        retried = again.finished(eid, {"retryOf": dead})
        assert retried["status"] == "SUCCEEDED" and retried["parentRunId"] == dead
        assert _outcomes(retried)[:3] == _outcomes(ended)[:3] and len(evaluations) == 9
        history = again.experiment(eid).json()["runs"]
        assert [(r["runId"], r["status"]) for r in history] == [
            (dead, "FAILED"),
            (retried["runId"], "SUCCEEDED"),
        ]
        # an experiment that was never run is untouched by the recovery
        assert again.experiment(finished).json()["runs"] == []
        again.close()


def test_b05_a_store_that_cannot_be_taken_stops_neither_the_application_nor_the_next_request(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """Review findings 3 and 11. A lock file that cannot be opened is the
    experiments' problem alone: the application starts and serves every other
    route, an experiment request that changes something answers with what is
    wrong, and the NEXT one works once the cause is gone — no restart. And an
    application does not close a service it did not make."""
    mine = evaluation_mines["longhole"]
    root = tmp_path / "experiments"
    (root / ".owner.lock").mkdir(parents=True)
    stack = ExperimentStack(mine.store, root)
    create = f"/api/v1/scenarios/{mine.sid}/experiments"
    with TestClient(stack.client.app) as live:  # the lifespan runs: start-up, then shut-down
        assert live.get("/api/v1/health").status_code == 200
        assert (
            live.post(f"/api/v1/scenarios/{mine.sid}/analysis/what-if", json=D120).json()["status"]
            == "AVAILABLE"
        )
        assert live.get("/api/v1/experiments").json() == {"items": [], "nextCursor": None}
        body = stack.body(mine.sid, cases=BASE_AND_D120)
        assert _refusal(live.post(create, json=body)) == (500, "EXPERIMENT_STORAGE_FAILED")
        assert _refusal(live.post(create, json=body)) == (500, "EXPERIMENT_STORAGE_FAILED")
        (root / ".owner.lock").rmdir()  # the cause is removed
        made = live.post(create, json=body)
        assert made.status_code == 201
        eid = made.json()["experimentId"]
    assert stack.store.owned  # the application that ended did not close the service
    with TestClient(stack.client.app) as second:  # a second life of the application
        assert second.post(create, json=stack.body(mine.sid, axes=GRID)).status_code == 201
        run = second.post(f"/api/v1/experiments/{eid}/runs")
        assert run.status_code == 202
    assert stack.wait(eid, run.json()["runId"])["status"] == "SUCCEEDED"
    stack.close()
    # a service that was closed stays closed: it does not take the store back
    assert not stack.service.start() and not stack.store.owned
    assert _refusal(stack.create(mine.sid, cases=BASE_AND_D120)) == (
        503,
        "EXPERIMENT_STORE_UNAVAILABLE",
    )
    assert ExperimentStore(root).acquire_ownership()  # … and nothing of it is left held


def test_b05_a_dead_run_is_ended_whatever_its_progress_record_says_and_after_an_error(
    evaluation_mines: Mines, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review findings 8 and 3. Recovery reads two optional time stamps from
    ``progress.json``: a record that cannot be read does not keep a dead run
    from being ended. And a file-system error in the middle of the recovery
    is not the end of it — the next start goes on."""
    mine = evaluation_mines["longhole"]

    def die(name: str, ordinal: int | None) -> None:
        if (name, ordinal) == ("case_published", 3):
            raise _Died

    stack = ExperimentStack(mine.store, tmp_path / "experiments", checkpoint=die)
    eid = stack.created(mine.sid, axes=GRID)["experimentId"]
    dead = stack.start(eid).json()["runId"]
    stack.service._pool.shutdown(wait=True)  # type: ignore[union-attr]
    run_dir = stack.root / "experiments" / eid / "runs" / dead
    (run_dir / "progress.json").write_text("{ not a record", encoding="utf-8")
    stack.close()

    real = store_module.ExperimentStore.read_final
    left = {"errors": 1}

    def flaky(self: Any, experiment_id: str, run_id: str) -> Any:
        if left["errors"]:
            left["errors"] -= 1
            raise OSError(errno.EIO, "Input/output error")
        return real(self, experiment_id, run_id)

    monkeypatch.setattr(store_module.ExperimentStore, "read_final", flaky)
    again = ExperimentStack(mine.store, tmp_path / "experiments")
    assert again.service.start()  # the store is taken; the error did not stop the start
    assert not (run_dir / "final.json").exists()  # … and that run is still to be ended
    assert again.service.start()  # the next start — any request that changes something
    ended = again.run(eid, dead).json()
    assert (ended["status"], ended["reasonCode"]) == ("FAILED", "PROCESS_INTERRUPTED")
    assert ended["counts"]["available"] == 3 and ended["counts"]["notRun"] == 6
    assert ended["startedAt"] is None  # the record that knew could not be read
    kept = again.files()
    assert again.service.start() and again.files() == kept  # nothing left to do
    again.close()


def test_b05_a_server_that_is_stopping_registers_nothing_more(
    evaluation_mines: Mines, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review finding 5: a stop that falls between "this process owns the
    store" and the registration. Nothing is registered by a process that is
    giving the store up — no run, no request key, no half-made experiment."""
    mine = evaluation_mines["longhole"]
    root = tmp_path / "experiments"
    stack = ExperimentStack(mine.store, root)
    eid = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]
    read_snapshot = stack.store.read_snapshot

    def stopping(snapshot_id: str) -> Any:
        record = read_snapshot(snapshot_id)
        stack.service.close()
        return record

    monkeypatch.setattr(stack.store, "read_snapshot", stopping)
    kept = stack.files()
    assert _refusal(stack.start(eid, key="late")) == (503, "EXPERIMENT_STORE_UNAVAILABLE")
    assert stack.files() == kept and stack.store.list_run_ids(eid) == []
    assert not stack.store.owned
    monkeypatch.undo()

    other = ExperimentStack(mine.store, root)
    settle = other.service._settle
    monkeypatch.setattr(other.service, "_settle", lambda: (settle(), other.service.close())[0])
    assert _refusal(other.create(mine.sid, key="late", cases=BASE_AND_D120)) == (
        503,
        "EXPERIMENT_STORE_UNAVAILABLE",
    )
    assert other.files() == kept and not other.store.owned
    monkeypatch.undo()
    # the next server finds nothing half-made, and both keys are free
    third = ExperimentStack(mine.store, root)
    assert third.finished(eid, key="late")["status"] == "SUCCEEDED"
    assert third.create(mine.sid, key="late", cases=BASE_AND_D120).status_code == 201
    third.close()


def test_b03_a_run_that_has_ended_is_never_shown_as_waiting(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """Review finding 1, on the running service: many short runs, looked at
    from several threads while they end. No look shows a run as QUEUED once
    it has started, and no look goes back from an ended run to a running one.
    (The lock that guarantees it is pinned in ``test_experiment_runner``;
    this is the same thing seen from outside.)"""
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    eid = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]
    order = {"QUEUED": 0, "RUNNING": 1, "SUCCEEDED": 2}
    wrong: list[str] = []
    runs: list[str] = []
    done = threading.Event()

    def watch() -> None:
        last: dict[str, int] = {}
        while not done.is_set():
            for run_id in list(runs):
                view = stack.service.get_run(eid, run_id)
                rank = order[view.status]
                if view.status == "QUEUED" and view.started_at is not None:
                    wrong.append(f"{run_id}: QUEUED after it started")
                if view.status != "SUCCEEDED" and view.finished_at is not None:
                    wrong.append(f"{run_id}: {view.status} with an end time")
                if rank < last.get(run_id, 0):
                    wrong.append(f"{run_id}: went back to {view.status}")
                last[run_id] = rank

    watchers = [threading.Thread(target=watch) for _ in range(4)]
    for watcher in watchers:
        watcher.start()
    try:
        for _ in range(20):
            run_id = stack.start(eid).json()["runId"]
            runs.append(run_id)
            assert stack.wait(eid, run_id)["status"] == "SUCCEEDED"
    finally:
        done.set()
        for watcher in watchers:
            watcher.join(30)
    assert wrong == []
    stack.close()


def test_b05_a_run_that_ended_and_a_run_that_is_alive_are_not_recovered(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    gate = Gate("before_case", 2)
    stack = ExperimentStack(mine.store, tmp_path / "experiments", checkpoint=gate)
    eid = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]
    alive = stack.start(eid).json()["runId"]
    gate.wait()
    # another service comes up on the same store while the owner is alive
    other = ExperimentStack(mine.store, tmp_path / "experiments")
    assert not other.service.start()
    other.close()
    assert stack.run(eid, alive).json()["status"] == "RUNNING"
    gate.open()
    done = stack.wait(eid, alive)
    assert done["status"] == "SUCCEEDED"  # nobody ended it for the owner
    # a finished run is restored as it ended, by any number of starts
    kept = stack.files()
    again = stack.restart().restart()
    assert again.run(eid, alive).json() == done and again.files() == kept
    again.close()


def test_b05_a_server_that_is_stopped_ends_its_runs_itself(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    gate = Gate("case_published", 2)
    stack = ExperimentStack(mine.store, tmp_path / "experiments", checkpoint=gate)
    eid = stack.created(mine.sid, axes=GRID)["experimentId"]
    running = stack.start(eid).json()["runId"]
    gate.wait()
    waiting = stack.start(eid).json()["runId"]
    closer = threading.Thread(target=stack.close)
    closer.start()  # the stop is asked for while the worker is held …
    while not stack.service._closed:
        pass
    gate.open()  # … and the worker goes on to notice it
    closer.join(60.0)
    assert not closer.is_alive() and not stack.store.owned
    again = ExperimentStack(mine.store, tmp_path / "experiments")
    first, second = again.run(eid, running).json(), again.run(eid, waiting).json()
    assert (first["status"], first["reasonCode"]) == ("FAILED", "SERVER_STOPPED")
    assert first["counts"]["available"] == 2 and first["counts"]["notRun"] == 7
    assert first["evaluations"] == 2
    assert (second["status"], second["reasonCode"]) == ("FAILED", "SERVER_STOPPED")
    assert second["evaluations"] == 0 and second["counts"]["notRun"] == 9
    # they ARE ended on disk: the next start has nothing to recover
    kept = again.files()
    again.service.start()
    assert {k: v for k, v in again.files().items() if k != ".owner.lock"} == {
        k: v for k, v in kept.items() if k != ".owner.lock"
    }
    again.close()


# --------------------------------------------------------------------------- #
# B06 — no space, a record that cannot be published, shared inputs, the mine
# --------------------------------------------------------------------------- #
def test_b06_a_request_that_would_leave_too_little_space_is_refused_with_the_numbers(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    before = state(mine)
    stack = ExperimentStack(mine.store, tmp_path / "experiments", min_free_bytes=10**18)
    r = stack.create(mine.sid, key="k", cases=BASE_AND_D120)
    assert _refusal(r) == (507, "EXPERIMENT_STORAGE_INSUFFICIENT")
    detail = r.json()["detail"]
    assert detail["reserveBytes"] == 10**18 and detail["freeBytes"] > 0
    assert detail["neededBytes"] > sum(
        p.stat().st_size for p in mine.derived.glob("*.json") if p.name == "timeline.json"
    )
    assert f"{detail['freeBytes']} bytes free" in detail["message"]
    # not a kept byte, not a record, not a claimed key
    assert _stored(stack) == [] and state(mine) == before
    stack.close()
    # with room, the experiment exists; a RUN that has no room is refused too
    roomy = ExperimentStack(mine.store, tmp_path / "experiments")
    eid = roomy.created(mine.sid, key="k", cases=BASE_AND_D120)["experimentId"]
    tight = roomy.restart(min_free_bytes=10**18)
    kept = tight.files()
    assert _refusal(tight.start(eid, key="r")) == (507, "EXPERIMENT_STORAGE_INSUFFICIENT")
    assert tight.files() == kept and tight.experiment(eid).json()["runs"] == []
    tight.close()


def test_b06_a_result_that_cannot_be_published_and_a_store_that_takes_nothing_more(
    evaluation_mines: Mines, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    eid = stack.created(mine.sid, axes=GRID)["experimentId"]
    sound = stack.finished(eid)
    real = store_module.publish_bytes
    refuse: dict[str, Any] = {"cases_after": 2, "everything": False, "cases": 0}

    def publishing(path: Path, data: bytes) -> str:
        is_case = path.parent.name == "cases"
        if is_case:
            refuse["cases"] += 1
        if refuse["everything"] or (is_case and refuse["cases"] > refuse["cases_after"]):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, data)

    monkeypatch.setattr(store_module, "publish_bytes", publishing)
    # ---- the third result cannot be published: FAILED, two results kept
    run = stack.finished(eid)
    assert (run["status"], run["reasonCode"]) == ("FAILED", "STORAGE_FAILED")
    assert run["reason"] == "a record of the run could not be published"
    assert run["counts"]["available"] == 2 and run["counts"]["notRun"] == 7
    assert run["evaluations"] == 3 and run["warnings"] == []
    assert _outcomes(run)[:2] == _outcomes(sound)[:2] and _outcomes(run)[2:] == [None] * 7
    run_dir = stack.root / "experiments" / eid / "runs" / run["runId"]
    assert sorted(p.name[:4] for p in (run_dir / "cases").iterdir()) == ["0001", "0002"]
    assert (run_dir / "final.json").is_file()
    assert stack.run(eid, sound["runId"]).json() == sound  # the earlier run is as it was

    # ---- nothing at all can be written after two results: the run is over
    # for this process, and it says that its end is not on disk
    refuse.update(cases=0)

    def after_two(name: str, ordinal: int | None) -> None:
        if (name, ordinal) == ("case_published", 2):
            refuse["everything"] = True

    stack.service._checkpoint = after_two
    r = stack.start(eid)
    assert r.status_code == 202
    stuck = stack.wait(eid, r.json()["runId"])
    assert (stuck["status"], stuck["reasonCode"]) == ("FAILED", "STORAGE_FAILED")
    assert stuck["counts"]["available"] == 2 and len(stuck["warnings"]) == 1
    assert stuck["warnings"][0].startswith("the final record of this run could not be published")
    stuck_dir = stack.root / "experiments" / eid / "runs" / stuck["runId"]
    assert not (stuck_dir / "final.json").exists()
    assert [p.name for p in stuck_dir.rglob("*") if ".tmp" in p.name] == []
    # a new experiment and a new run are refused while nothing can be written
    assert _refusal(stack.create(mine.sid, cases=BASE_AND_D120))[0] == 500
    assert _refusal(stack.start(eid)) == (500, "EXPERIMENT_STORAGE_FAILED")
    assert len(stack.store.list_run_ids(eid)) == 3

    # ---- the disk has room again: the record of the stuck run is offered
    # once more before the next change (here: a new run), and is then on disk
    # as this process decided it. Looking at the run did NOT write it.
    monkeypatch.undo()
    stack.service._checkpoint = lambda _name, _ordinal: None
    assert stack.run(eid, stuck["runId"]).json() == stuck
    assert not (stuck_dir / "final.json").exists()
    assert stack.finished(eid)["status"] == "SUCCEEDED"
    settled = stack.run(eid, stuck["runId"]).json()
    assert (stuck_dir / "final.json").is_file() and settled["warnings"] == []
    assert {**settled, "warnings": stuck["warnings"]} == stuck
    again = stack.restart()
    assert again.run(eid, stuck["runId"]).json() == settled  # a restart takes nothing back
    assert _outcomes(settled)[:2] == _outcomes(sound)[:2]
    assert _outcomes(again.finished(eid, {"retryOf": stuck["runId"]})) == _outcomes(sound)
    again.close()


def test_b06_a_complete_run_whose_final_record_cannot_be_published_is_not_a_success(
    evaluation_mines: Mines, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review finding 2: every case is published, the final record is refused.
    The run is FAILED / STORAGE_FAILED here — not SUCCEEDED now and FAILED
    after the next start — and when the process ends before the record could
    be offered again, the next owner ends it FAILED / PROCESS_INTERRUPTED:
    FAILED both times, the nine results kept both times."""
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments")
    eid = stack.created(mine.sid, axes=GRID)["experimentId"]
    sound = stack.finished(eid)
    real = store_module.publish_bytes

    def no_final(path: Path, data: bytes) -> str:
        if path.name == "final.json":
            raise OSError(errno.EIO, "Input/output error")
        return real(path, data)

    monkeypatch.setattr(store_module, "publish_bytes", no_final)
    run = stack.finished(eid)
    assert (run["status"], run["reasonCode"]) == ("FAILED", "STORAGE_FAILED")
    assert "the final record (the run had ended SUCCEEDED)" in run["reason"]
    assert run["counts"]["available"] == 9 and run["counts"]["notRun"] == 0
    assert _outcomes(run) == _outcomes(sound) and len(run["warnings"]) == 1
    run_dir = stack.root / "experiments" / eid / "runs" / run["runId"]
    assert not (run_dir / "final.json").exists()
    assert len(list((run_dir / "cases").iterdir())) == 9
    assert stack.experiment(eid).json()["runs"][-1]["status"] == "FAILED"
    # the process ends here, the record never offered again (no clean stop)
    stack.store.release_ownership()
    monkeypatch.undo()
    after = ExperimentStack(mine.store, tmp_path / "experiments")
    assert after.service.start()
    ended = after.run(eid, run["runId"]).json()
    assert (ended["status"], ended["reasonCode"]) == ("FAILED", "PROCESS_INTERRUPTED")
    assert ended["counts"] == run["counts"] and _outcomes(ended) == _outcomes(sound)
    assert ended["warnings"] == []
    retried = after.finished(eid, {"retryOf": run["runId"]})
    assert retried["status"] == "SUCCEEDED" and _outcomes(retried) == _outcomes(sound)
    after.close()
    stack.close()  # the first service adopts what is on disk; it writes nothing
    assert after.run(eid, run["runId"]).json() == ended


def test_b06_a_run_that_could_not_even_end_takes_no_place_in_the_queue(
    evaluation_mines: Mines, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review finding 9, at the service: a worker that fails outside every
    catch leaves a run without an end. It is not held here any more — it says
    so, asking for it is not an error, and the queue is not blocked by it."""
    mine = evaluation_mines["longhole"]
    stack = ExperimentStack(mine.store, tmp_path / "experiments", max_pending_runs=1)
    eid = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]

    def broken(self: Any, restore: Any) -> Any:
        raise RuntimeError("a defect outside every catch")

    monkeypatch.setattr(runner_module.RunExecution, "execute", broken)
    lost = stack.start(eid).json()["runId"]
    stack.service._pool.submit(lambda: None).result(30)  # type: ignore[union-attr]
    monkeypatch.undo()
    seen = stack.run(eid, lost)
    assert seen.status_code == 200 and seen.json()["status"] == "QUEUED"
    assert seen.json()["warnings"][0].startswith("this run is no longer held by this server")
    assert stack.cancel(eid, lost).json() == seen.json()
    assert stack.finished(eid)["status"] == "SUCCEEDED"  # a queue of ONE is free
    again = stack.restart()
    ended = again.run(eid, lost).json()
    assert (ended["status"], ended["reasonCode"]) == ("FAILED", "PROCESS_INTERRUPTED")
    assert ended["counts"]["notRun"] == 2 and ended["warnings"] == []
    again.close()


def test_b06_two_runs_on_the_same_kept_inputs_and_what_the_mine_notices_of_a_run(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    source = evaluation_mines["longhole"]
    mine = copy_of(source, tmp_path / "copy")
    gate = Gate("before_case", 2)
    stack = ExperimentStack(
        mine.store, tmp_path / "experiments", checkpoint=gate, max_pending_runs=2
    )
    one = stack.created(mine.sid, cases=BASE_AND_D120)["experimentId"]
    two = stack.created(mine.sid, axes=[GRID[1]])["experimentId"]  # the same kept bytes
    blobs = {k: v for k, v in stack.files().items() if k.startswith("blobs/")}
    jobs = JobService()
    first = stack.start(one).json()["runId"]
    gate.wait()  # a run is in the middle of its work, held
    second = stack.start(two).json()["runId"]
    assert _refusal(stack.start(two)) == (429, "EXPERIMENT_QUEUE_FULL")

    # ---- the ORIGINAL mine, meanwhile: read, changed, its lock free, no job
    lock = mine.store.lock(mine.sid)
    got: list[bool] = []

    def take_and_release() -> None:
        taken = lock.acquire(timeout=1.0)
        got.append(taken)
        if taken:
            lock.release()

    probe = threading.Thread(target=take_and_release)
    probe.start()
    probe.join(5.0)
    assert got == [True], "a run holds the lock of the mine it was captured from"
    assert jobs.running_job(mine.sid) is None
    assert mine.client.post(mine.url("/analysis/what-if"), json=D120).status_code == 200
    assert mine.client.get(mine.url("/analysis/sensitivity")).status_code == 200
    config = mine.client.get(mine.url(ECONOMICS)).json()["config"]
    config["grossRevenuePerMinedTonne"] *= 2.0
    assert mine.client.put(mine.url(ECONOMICS), json=config).status_code == 200
    (mine.derived / "timeline.json").unlink()  # even a source of the capture
    assert stack.experiment(one).json()["source"]["relation"] == "CHANGED"
    gate.open()
    done, other = stack.wait(one, first), stack.wait(two, second)
    assert done["status"] == other["status"] == "SUCCEEDED"
    # each run is of the inputs that were KEPT — the mine as it was captured
    assert _outcomes(done) == [_live(source, {}), _live(source, D120)]
    assert _outcomes(other) == [
        _live(source, f) for f in ({"miningRate": 0.8}, {}, {"miningRate": 1.2})
    ]
    assert {k: v for k, v in stack.files().items() if k.startswith("blobs/")} == blobs
    jobs.shutdown()
    stack.close()
    mine.close()


def test_b06_every_shared_mine_is_still_as_it_was_built(
    evaluation_mines: Mines,
) -> None:
    """Every test above that used a shared mine left it as it was built."""
    for name in METHODS:
        mine: Mine = evaluation_mines[name]
        assert state(mine) == evaluation_mines.built_state(name), name

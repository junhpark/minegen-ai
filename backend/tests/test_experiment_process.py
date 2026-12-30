"""Phase 24 (rule 237) through REAL server processes — the application as
uvicorn serves it, asked over HTTP, stopped, killed and started again on the
same data directory.

A01  an experiment made and run by one process is opened by the next, value
     for value, and run again by it
B05  a process killed (SIGKILL) right after a run was registered, right after
     a result was published, right before and right after the final record:
     after the restart no run claims a success it did not record, none runs
     for ever, none is run twice — and the explicit retry is a new run
     …    and while one process owns the store, a second one reads and refuses
69-01 (PR #69 review) the FIRST requests of a process on a data directory
     that never held an experiment: two of them at once make ONE experiment
     (201 and 200), the process goes on creating, running and cancelling, its
     lock is back when it stops, and the same key answers the same experiment
     to the next process

The same recovery on a worker thread that dies inside one process is
``test_experiment_runs_api.py``; here nothing is shared between "before" and
"after" but the files. Registered ``e2e`` in ``conftest``.
"""

from __future__ import annotations

import json
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest

from minegen.services.experiment_store import ExperimentStore
from tests.evaluation_support import Mine, Mines
from tests.experiment_support import GRID

BACKEND = Path(__file__).resolve().parents[1]
BASE_AND_D120 = [
    {"label": "BASE", "factors": {}},
    {"label": "D120", "factors": {"developmentRate": 1.2}},
]


def _port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


class Server:
    """One server process on ``data``; ``point`` makes it kill itself there."""

    def __init__(self, data: Path, point: str = "") -> None:
        self.port = _port()
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "tests.experiment_process_child",
                str(data),
                str(self.port),
                *([point] if point else []),
            ],
            cwd=BACKEND,
            env={**__import__("os").environ, "PYTHONPATH": str(BACKEND / "src")},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}/api/v1", timeout=120.0)
        deadline = time.monotonic() + 60.0
        while True:
            if self.process.poll() is not None:
                raise AssertionError(f"the server did not start: {self._stderr()}")
            try:
                if self.http.get("/health").status_code == 200:
                    return
            except httpx.TransportError:
                pass
            assert time.monotonic() < deadline, "the server did not answer in 60 s"
            time.sleep(0.05)

    def _stderr(self) -> str:
        assert self.process.stderr is not None
        return self.process.stderr.read().decode(errors="replace")[-2000:]

    def get(self, path: str) -> Any:
        r = self.http.get(path)
        assert r.status_code == 200, (path, r.status_code, r.text[:300])
        return r.json()

    def finished(self, experiment_id: str, body: Any = None) -> dict[str, Any]:
        r = self.http.post(f"/experiments/{experiment_id}/runs", json=body)
        assert r.status_code == 202, r.text[:300]
        return self.wait(experiment_id, r.json()["runId"])

    def wait(self, experiment_id: str, run_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + 120.0
        while True:
            view: dict[str, Any] = self.get(f"/experiments/{experiment_id}/runs/{run_id}")
            if view["status"] not in ("QUEUED", "RUNNING"):
                return view
            assert time.monotonic() < deadline, "the run did not end in 120 s"
            time.sleep(0.05)

    def stop(self) -> None:
        """Stop as an operator does (SIGTERM): the application shuts down
        (uvicorn runs the lifespan exit and then ends with the signal it was
        sent, or with 0)."""
        self.http.close()
        assert self.process.poll() is None, f"the server ended by itself: {self._stderr()}"
        self.process.send_signal(signal.SIGTERM)
        code = self.process.wait(60)
        assert code in (0, -signal.SIGTERM), (code, self._stderr())

    def died(self) -> int:
        """Wait for the process to be gone (it killed itself)."""
        code = self.process.wait(120)
        self.http.close()
        self._stderr()
        return code


@contextmanager
def serving(data: Path, point: str = "") -> Iterator[Server]:
    server = Server(data, point)
    try:
        yield server
    finally:
        if server.process.poll() is None:
            server.process.kill()
            server.process.wait(30)
        server.http.close()


def _data(mine: Mine, root: Path) -> Path:
    """A data directory holding a copy of ``mine`` (every revision kept)."""
    shutil.copytree(mine.root, root / "scenarios" / mine.sid, copy_function=shutil.copy2)
    return root


def _define(server: Server, sid: str, **definition: Any) -> dict[str, Any]:
    revision = server.get(f"/scenarios/{sid}/analysis")["sources"]["scenarioRevision"]
    r = server.http.post(
        f"/scenarios/{sid}/experiments",
        json={"kind": "WHAT_IF", "expectedScenarioRevision": revision, **definition},
    )
    assert r.status_code == 201, r.text[:300]
    view: dict[str, Any] = r.json()
    return view


def _files(root: Path) -> dict[str, tuple[int, int]]:
    return {
        p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != ".owner.lock"
    }


def _outcomes(run: dict[str, Any]) -> list[Any]:
    return [case["outcome"] for case in run["cases"]]


# --------------------------------------------------------------------------- #
# A01 — a new process opens what the last one kept, and runs it again
# --------------------------------------------------------------------------- #
def test_a01_what_one_server_process_kept_the_next_one_opens_and_runs_again(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    data = _data(mine, tmp_path / "data")
    with serving(data) as first:
        experiment = _define(first, mine.sid, cases=BASE_AND_D120)
        eid = experiment["experimentId"]
        run = first.finished(eid)
        assert run["status"] == "SUCCEEDED" and run["counts"]["available"] == 2
        # the build says which code computed it
        sha = run["contracts"]["engineSha"]
        assert sha is None or (len(sha) == 40 and set(sha) <= set("0123456789abcdef"))
        assert run["contracts"]["evaluationContract"] == "evaluation-v1"
        # the existing single route of the SAME process answers the same numbers
        live = [
            first.http.post(f"/scenarios/{mine.sid}/analysis/what-if", json=f).json()
            for f in ({}, {"developmentRate": 1.2})
        ]
        assert _outcomes(run) == live
        first.stop()
    kept = _files(data / "experiments")

    # ---- another process, nothing in common with the first but the files
    with serving(data) as second:
        assert second.process.pid != first.process.pid
        listed = second.get("/experiments")
        assert [item["experimentId"] for item in listed["items"]] == [eid]
        opened = second.get(f"/experiments/{eid}")
        assert opened["snapshot"] == experiment["snapshot"]
        assert opened["definition"] == experiment["definition"]
        assert opened["source"]["relation"] == "SAME" and opened["inputs"]["state"] == "OK"
        assert second.get(f"/experiments/{eid}/runs/{run['runId']}") == run
        # opening wrote nothing
        assert _files(data / "experiments") == kept
        # the mine is removed; what was kept is run again by the new process
        shutil.rmtree(data / "scenarios" / mine.sid)
        assert second.get(f"/experiments/{eid}")["source"]["relation"] == "DELETED"
        again = second.finished(eid, {"retryOf": run["runId"]})
        assert again["runId"] != run["runId"] and again["parentRunId"] == run["runId"]
        assert again["status"] == "SUCCEEDED" and _outcomes(again) == _outcomes(run)
        assert second.get(f"/experiments/{eid}/runs/{run['runId']}") == run
        second.stop()


# --------------------------------------------------------------------------- #
# B05 — a process that is killed
# --------------------------------------------------------------------------- #
#: where the process kills itself → (results on disk, status after the restart,
#: reason code, AVAILABLE, not run)
KILLED: dict[str, tuple[int, str, str | None, int, int]] = {
    # the run is registered on disk and was never handed to a worker
    "run_registered": (0, "FAILED", "PROCESS_INTERRUPTED", 0, 9),
    # three results are published, the fourth case was not started
    "case_published:3": (3, "FAILED", "PROCESS_INTERRUPTED", 3, 6),
    # every result is published, the final record is not: NOT a success
    "before_final": (9, "FAILED", "PROCESS_INTERRUPTED", 9, 0),
    # the final record is published: the run ended, whatever happened next
    "final_published": (9, "SUCCEEDED", None, 9, 0),
}


@pytest.mark.parametrize("point", sorted(KILLED))
def test_b05_a_server_process_killed_at_one_point_of_a_run(
    evaluation_mines: Mines, tmp_path: Path, point: str
) -> None:
    results, status, reason_code, available, not_run = KILLED[point]
    mine = evaluation_mines["longhole"]
    data = _data(mine, tmp_path / "data")
    with serving(data) as sound:
        experiment = _define(sound, mine.sid, axes=GRID)
        eid = experiment["experimentId"]
        whole = sound.finished(eid)  # what a complete run of it is
        assert whole["status"] == "SUCCEEDED"
        sound.stop()

    with serving(data, point) as doomed:
        try:
            r = doomed.http.post(f"/experiments/{eid}/runs")
            assert r.status_code == 202, r.text[:200]
        except httpx.TransportError:
            # killed inside the request (the run was registered, the answer never sent)
            assert point == "run_registered"
        assert doomed.died() == -signal.SIGKILL
    runs = sorted((data / "experiments" / "experiments" / eid / "runs").iterdir())
    killed = next(p for p in runs if p.name != whole["runId"])
    assert len(runs) == 2
    assert len(list((killed / "cases").glob("[0-9]*.json"))) == results
    assert (killed / "final.json").exists() == (point == "final_published")
    left = _files(data / "experiments")

    # ---- the next process
    with serving(data) as next_one:
        ended = next_one.get(f"/experiments/{eid}/runs/{killed.name}")
        assert (ended["status"], ended["reasonCode"]) == (status, reason_code)
        assert ended["counts"]["available"] == available and ended["counts"]["notRun"] == not_run
        assert (
            ended["counts"]["total"]
            == 9
            == sum(
                ended["counts"][k]
                for k in (
                    "available",
                    "notAvailable",
                    "evaluationFailed",
                    "executionErrors",
                    "notRun",
                )
            )
        )
        assert [c["execution"] for c in ended["cases"]] == ["COMPLETED"] * results + ["NOT_RUN"] * (
            9 - results
        )
        # what was published is what a complete run publishes for those cases
        assert _outcomes(ended)[:results] == _outcomes(whole)[:results]
        assert ended["finishedAt"] is not None and ended["warnings"] == []
        if point == "final_published":
            assert ended["evaluations"] == 9 and ended["reason"] is None
        else:
            assert ended["evaluations"] is None
            assert ended["reason"] == (
                "the server process that held the run ended before the run did"
            )
        # nothing was run to find that out: no result appeared or changed, and
        # the only new file is the final record of the interrupted run
        now = _files(data / "experiments")
        final = f"experiments/{eid}/runs/{killed.name}/final.json"
        assert {k: v for k, v in now.items() if k != final} == {
            k: v for k, v in left.items() if k != final
        }
        assert (final in left) == (point == "final_published") and final in now
        # it stays ended — asked again, and after a moment: no run goes on
        time.sleep(0.5)
        assert next_one.get(f"/experiments/{eid}/runs/{killed.name}") == ended
        assert _files(data / "experiments") == now
        # the complete run of before is untouched
        assert next_one.get(f"/experiments/{eid}/runs/{whole['runId']}") == whole
        history = next_one.get(f"/experiments/{eid}")["runs"]
        assert [r["runId"] for r in history] == [whole["runId"], killed.name]

        # ---- the explicit retry: a new run; the killed one stays in the history
        retried = next_one.finished(eid, {"retryOf": killed.name})
        assert retried["status"] == "SUCCEEDED" and retried["parentRunId"] == killed.name
        assert _outcomes(retried) == _outcomes(whole)
        assert next_one.get(f"/experiments/{eid}/runs/{killed.name}") == ended
        assert len(next_one.get(f"/experiments/{eid}")["runs"]) == 3
        next_one.stop()
    # … and a third start finds nothing left to end
    settled = _files(data / "experiments")
    with serving(data) as third:
        assert third.get(f"/experiments/{eid}/runs/{killed.name}") == ended
        third.stop()
    assert _files(data / "experiments") == settled


def test_b05_while_one_process_owns_the_store_a_second_reads_and_refuses(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    mine = evaluation_mines["longhole"]
    data = _data(mine, tmp_path / "data")
    with serving(data) as owner:
        experiment = _define(owner, mine.sid, cases=BASE_AND_D120)
        eid = experiment["experimentId"]
        run = owner.finished(eid)
        kept = _files(data / "experiments")
        with serving(data) as second:
            # it reads what is there …
            assert second.get(f"/experiments/{eid}/runs/{run['runId']}") == run
            assert second.get(f"/experiments/{eid}")["runs"][0]["status"] == "SUCCEEDED"
            # … and starts, defines and cancels nothing
            revision = second.get(f"/scenarios/{mine.sid}/analysis")["sources"]["scenarioRevision"]
            for response in (
                second.http.post(f"/experiments/{eid}/runs"),
                second.http.post(f"/experiments/{eid}/runs/{run['runId']}/cancel"),
                second.http.post(
                    f"/scenarios/{mine.sid}/experiments",
                    json={
                        "kind": "WHAT_IF",
                        "expectedScenarioRevision": revision,
                        "cases": BASE_AND_D120,
                    },
                ),
            ):
                assert response.status_code == 503, response.text[:200]
                assert response.json()["detail"]["code"] == "EXPERIMENT_STORE_UNAVAILABLE"
            assert _files(data / "experiments") == kept
            second.stop()
        # the owner goes on as if nobody had come
        assert owner.finished(eid, {"retryOf": run["runId"]})["status"] == "SUCCEEDED"
        owner.stop()


# --------------------------------------------------------------------------- #
# 69-01 — the first requests of a process
# --------------------------------------------------------------------------- #
def test_69_01_two_first_requests_at_once_make_one_experiment_and_the_process_goes_on(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """The reviewer's reproduction, in an interpreter of its own
    (``tests/experiment_cold_child.py``): the product's application and
    providers, the interleaving steered at the point of the race. Before the
    fix: two services, 201 and 503, and 503 for every later request."""
    mine = evaluation_mines["longhole"]
    data = _data(mine, tmp_path / "data")
    child = subprocess.run(
        [sys.executable, "-m", "tests.experiment_cold_child", str(data), mine.sid],
        cwd=BACKEND,
        env={**__import__("os").environ, "PYTHONPATH": str(BACKEND / "src")},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert child.returncode == 0, child.stderr[-3000:]
    report = json.loads(child.stdout.strip().splitlines()[-1])
    # nothing of an experiment existed, and starting the application made nothing
    assert report["storeBefore"] is False and report["storeAtStart"] is False
    # ONE service: built once, and the one every request used
    assert (report["servicesBuilt"], report["servicesUsed"]) == (1, 1), report
    first = sorted(report["first"])
    assert [status for status, _id, _code in first] == [200, 201], report
    identifier = first[0][1]
    assert identifier and all(answer == [200, identifier, None] for answer in report["repeats"])
    assert first[1][1] == identifier
    # … and it creates, runs and cancels afterwards
    assert report["anotherExperiment"][0] == 201
    assert report["anotherExperiment"][1] not in (None, identifier)
    assert report["run"] == [202, "SUCCEEDED", 2]
    assert report["cancel"] == [200, "SUCCEEDED"]  # a run that has ended is returned as it ended
    assert report["listed"] == 2
    # the store is its own while it lives, and free the moment it has stopped
    assert report["takenByAnotherWhileRunning"] is False
    assert report["takenByAnotherAfterStop"] is True and report["workerThreads"] == []
    # the next application: the same key, the same experiment — and it runs
    assert report["afterRestart"] == [200, identifier, None]
    assert report["servicesBuiltInAll"] == 2  # one per application, never two at once
    assert report["runAfterRestart"] == [202, "SUCCEEDED"]


def test_69_01_a_real_server_on_an_empty_store_answers_two_concurrent_first_creates(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """The same through real server processes and HTTP, nothing steered: two
    clients send the first create of the process at the same moment."""
    mine = evaluation_mines["longhole"]
    data = _data(mine, tmp_path / "data")
    store = data / "experiments"
    assert not store.exists()
    with serving(data) as server:
        assert not store.exists()  # a server that was only started has no experiment store
        revision = server.get(f"/scenarios/{mine.sid}/analysis")["sources"]["scenarioRevision"]
        body = {"kind": "WHAT_IF", "expectedScenarioRevision": revision, "cases": BASE_AND_D120}
        start = threading.Barrier(2, timeout=30.0)

        def post() -> tuple[int, Any]:
            with httpx.Client(base_url=str(server.http.base_url), timeout=120.0) as client:
                start.wait()
                answer = client.post(
                    f"/scenarios/{mine.sid}/experiments",
                    json=body,
                    headers={"Idempotency-Key": "first"},
                )
                return answer.status_code, answer.json().get("experimentId")

        with ThreadPoolExecutor(2) as pool:
            answers = sorted(f.result(timeout=180) for f in [pool.submit(post) for _ in range(2)])
        assert [status for status, _id in answers] == [200, 201], answers
        eid = answers[0][1]
        assert eid and answers[1][1] == eid
        # the process is not left refusing: it defines, runs and cancels
        assert _define(server, mine.sid, cases=BASE_AND_D120)["experimentId"] != eid
        run = server.finished(eid)
        assert run["status"] == "SUCCEEDED"
        cancelled = server.http.post(f"/experiments/{eid}/runs/{run['runId']}/cancel")
        assert cancelled.status_code == 200 and cancelled.json()["status"] == "SUCCEEDED"
        # it owns the store …
        watcher = ExperimentStore(store)
        assert watcher.acquire_ownership() is False
        server.stop()
    # … and gave it back when it stopped
    assert watcher.acquire_ownership() is True
    watcher.release_ownership()
    with serving(data) as again:
        answer = again.http.post(
            f"/scenarios/{mine.sid}/experiments", json=body, headers={"Idempotency-Key": "first"}
        )
        assert (answer.status_code, answer.json()["experimentId"]) == (200, eid)
        assert again.get(f"/experiments/{eid}/runs/{run['runId']}") == run
        assert again.finished(eid, {"retryOf": run["runId"]})["status"] == "SUCCEEDED"
        again.stop()


# --------------------------------------------------------------------------- #
# Phase 24C (rule 238) — C03: a design run whose server is killed between two
# stages of a candidate
# --------------------------------------------------------------------------- #
def _define_design(server: Server, sid: str) -> tuple[dict[str, Any], list[str]]:
    listing = server.get(f"/scenarios/{sid}/experiments/design-candidates")
    eligible = [c for c in listing["candidates"] if c["eligible"]]
    ids = [
        eligible[0]["candidateId"],
        next(
            c["candidateId"]
            for c in eligible
            if c["targetGradient"] != eligible[0]["targetGradient"]
        ),
    ]
    r = server.http.post(
        f"/scenarios/{sid}/experiments",
        json={
            "kind": "LAYOUT_CANDIDATE",
            "expectedScenarioRevision": listing["scenarioRevision"],
            "expectedLayoutRevision": listing["layoutRevision"],
            "candidateIds": ids,
            "baselineCandidateId": ids[0],
        },
    )
    assert r.status_code == 201, r.text[:300]
    view: dict[str, Any] = r.json()
    return view, ids


def test_c03_a_design_run_killed_between_two_stages_is_ended_swept_and_run_again(
    evaluation_mines: Mines, tmp_path: Path
) -> None:
    """The server dies (SIGKILL) while the SECOND candidate is half designed.
    What it leaves: a run without a final record, the published first
    candidate, and the private root of the second. The next server ends the
    run as interrupted, removes what it worked in, keeps the published
    candidate — and designs both again as a NEW run when asked to."""
    mine = evaluation_mines["longhole"]
    data = _data(mine, tmp_path / "data")
    work = data / "experiments-work"
    copied = {
        p.relative_to(data / "scenarios").as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted((data / "scenarios").rglob("*"))
        if p.is_file()
    }
    with serving(data, "stage_PRODUCTION:2") as server:
        experiment, ids = _define_design(server, mine.sid)
        eid = experiment["experimentId"]
        r = server.http.post(f"/experiments/{eid}/runs")
        assert r.status_code == 202, r.text[:300]
        run_id = r.json()["runId"]
        assert server.died() == -signal.SIGKILL
    run_dir = data / "experiments" / "experiments" / eid / "runs" / run_id
    assert not (run_dir / "final.json").exists()  # the run never ended
    assert len(list((run_dir / "cases").iterdir())) == 1  # the first candidate was published
    left = sorted(p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file())
    assert any(name.endswith("derived/network.json") for name in left), left  # half a design
    assert not any(name.endswith("derived/timeline.json") for name in left)
    assert [p.name for p in work.iterdir()] == [run_id]
    with serving(data) as server:
        ended = server.get(f"/experiments/{eid}/runs/{run_id}")
        assert (ended["status"], ended["reasonCode"]) == ("FAILED", "PROCESS_INTERRUPTED")
        assert [c["execution"] for c in ended["cases"]] == ["COMPLETED", "NOT_RUN"]
        assert ended["cases"][0]["candidateId"] == ids[0] and ended["current"] is None
        assert ended["cases"][0]["outcome"]["status"] == "AVAILABLE"
        assert ended["cases"][1]["outcome"] is None and ended["evaluations"] is None
        # what the dead run worked in is gone; nothing else was touched
        assert not any(work.iterdir())
        exported = server.http.get(f"/experiments/{eid}/runs/{run_id}/export")
        assert exported.status_code == 200
        assert [c["execution"] for c in exported.json()["cases"]] == ["COMPLETED", "NOT_RUN"]
        again = server.finished(eid, {"retryOf": run_id})
        assert again["runId"] != run_id and again["parentRunId"] == run_id
        assert again["status"] == "SUCCEEDED"
        assert again["cases"][0]["outcome"] == ended["cases"][0]["outcome"]
        assert server.get(f"/experiments/{eid}/runs/{run_id}") == ended  # it stays what it was
        assert not any(work.iterdir())
        server.stop()
    after = {
        p.relative_to(data / "scenarios").as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted((data / "scenarios").rglob("*"))
        if p.is_file()
    }
    assert after == copied, "the mine was written"

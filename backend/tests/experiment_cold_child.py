"""The FIRST requests of a process, on a data directory that has never held an
experiment — in an interpreter of its own (PR #69 review 69-01; for
``test_experiment_process.py``).

    python -m tests.experiment_cold_child DATA_DIR SCENARIO_ID

The application is the product's: ``create_app()`` and the providers of
``api/deps.py``, nothing overridden. Two requests that create the SAME
experiment (one body, one ``Idempotency-Key``) are sent at the same moment.
Nothing of the storage, the lock or the answers is replaced; only the
INTERLEAVING is steered, at the one point where the review found the race:
building the service asks git for the commit, and every caller that gets as
far as that waits there for a second one (three seconds at most — when the
service is built once, nobody else comes). Before the fix both callers built
a service, one of them took the store, and the process answered 503 from then
on.

Prints one JSON document: what the two requests answered, how many services
were built and used, that create / run / cancel work afterwards, who can take
the store while the application lives and after it stopped, and what the same
key answers to a second application of this process. Not a test module; never
imported by the product.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any


def main() -> None:
    data, sid = Path(sys.argv[1]), sys.argv[2]
    os.environ["MINEGEN_DATA_DIR"] = str(data)
    os.environ["MINEGEN_DEMOS_AUTOBAKE"] = "0"

    from fastapi.testclient import TestClient

    from minegen.api import deps
    from minegen.main import create_app
    from minegen.services.experiment_service import ExperimentService
    from minegen.services.experiment_store import ExperimentStore

    root = data / "experiments"
    report: dict[str, Any] = {"storeBefore": root.exists()}

    together = threading.Barrier(2, timeout=3.0)
    built: list[int] = []
    used: set[int] = set()
    real_revision = deps.engine_revision
    real_create = ExperimentService.create

    def revision(*args: Any, **kwargs: Any) -> str | None:
        built.append(threading.get_ident())
        value = real_revision(*args, **kwargs)
        with contextlib.suppress(threading.BrokenBarrierError):
            together.wait()
        return value

    def create(self: ExperimentService, *args: Any, **kwargs: Any) -> Any:
        used.add(id(self))
        return real_create(self, *args, **kwargs)

    deps.engine_revision = revision  # type: ignore[assignment]
    ExperimentService.create = create  # type: ignore[method-assign]

    api = "/api/v1"

    def body(client: TestClient) -> dict[str, Any]:
        sources = client.get(f"{api}/scenarios/{sid}/analysis").json()["sources"]
        return {
            "kind": "WHAT_IF",
            "expectedScenarioRevision": sources["scenarioRevision"],
            "cases": [
                {"label": "BASE", "factors": {}},
                {"label": "D120", "factors": {"developmentRate": 1.2}},
            ],
        }

    def post(client: TestClient, request: dict[str, Any], key: str | None) -> list[Any]:
        headers = {} if key is None else {"Idempotency-Key": key}
        answer = client.post(f"{api}/scenarios/{sid}/experiments", json=request, headers=headers)
        document = answer.json()
        return [
            answer.status_code,
            document.get("experimentId"),
            (document.get("detail") or {}).get("code"),
        ]

    def ended(client: TestClient, eid: str, rid: str) -> dict[str, Any]:
        deadline = time.monotonic() + 120.0
        while True:
            view: dict[str, Any] = client.get(f"{api}/experiments/{eid}/runs/{rid}").json()
            if view["status"] not in ("QUEUED", "RUNNING"):
                return view
            assert time.monotonic() < deadline, "the run did not end in 120 s"
            time.sleep(0.02)

    with TestClient(create_app(autobake=False)) as client:
        request = body(client)
        report["storeAtStart"] = root.exists()  # the application started: still no store
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(post, client, request, "cold") for _ in range(2)]
            report["first"] = [future.result(timeout=120) for future in futures]
        report["servicesBuilt"], report["servicesUsed"] = len(built), len(used)
        report["repeats"] = [post(client, request, "cold") for _ in range(3)]
        eid = next(answer[1] for answer in report["first"] if answer[1])

        # the service every request is handed creates, runs and cancels
        report["anotherExperiment"] = post(client, request, None)
        started = client.post(f"{api}/experiments/{eid}/runs")
        run = ended(client, eid, started.json()["runId"])
        report["run"] = [started.status_code, run["status"], run["evaluations"]]
        cancelled = client.post(f"{api}/experiments/{eid}/runs/{run['runId']}/cancel")
        report["cancel"] = [cancelled.status_code, cancelled.json().get("status")]
        report["listed"] = len(client.get(f"{api}/experiments").json()["items"])
        # while this application lives, the store is its own
        other = ExperimentStore(root)
        report["takenByAnotherWhileRunning"] = other.acquire_ownership()
        other.release_ownership()

    # the application stopped: its worker and its lock on the store are back
    other = ExperimentStore(root)
    report["takenByAnotherAfterStop"] = other.acquire_ownership()
    other.release_ownership()
    report["workerThreads"] = sorted(
        t.name for t in threading.enumerate() if t.name.startswith("minegen-experiment")
    )

    # a second application of this process: the same key, the experiment of before
    with TestClient(create_app(autobake=False)) as client:
        report["afterRestart"] = post(client, body(client), "cold")
        report["servicesBuiltInAll"] = len(built)
        after = client.post(f"{api}/experiments/{eid}/runs")
        report["runAfterRestart"] = [
            after.status_code,
            ended(client, eid, after.json()["runId"])["status"],
        ]
    print(json.dumps(report))


if __name__ == "__main__":
    main()

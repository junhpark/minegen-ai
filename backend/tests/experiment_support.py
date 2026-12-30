"""Support for the Phase 24 experiment tests (rule 237).

* :class:`MemoryRunStore` — the ``RunStore`` of a run in memory, recording
  the ORDER in which records were published (the runner's unit tests);
* :func:`definition` / :func:`experiment_record` / :func:`run_record` —
  records without a mine;
* :class:`WrittenPaths` — every path a write, a deletion or a rename was
  aimed at while it is active (``evaluation_support.Watch`` counts such
  calls; this one says WHERE they went);
* :class:`ExperimentStack` — the application over one scenario store and one
  experiment store, with the experiment service the routes use; ``restart``
  is what a new server process is to the files: a new service and a new
  application on the same two directories.
"""

from __future__ import annotations

import builtins
import io
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from minegen.analysis.evaluation import EVALUATION_CONTRACT
from minegen.api.deps import (
    get_analysis_service,
    get_experiment_service,
    get_scenario_store,
)
from minegen.experiments.definitions import (
    ExperimentDefinition,
    ExperimentRequest,
    normalize,
)
from minegen.experiments.integrity import definition_digest, run_request_digest
from minegen.experiments.ports import PublishedFile
from minegen.experiments.records import (
    STORE_FORMAT,
    CaseResult,
    Contracts,
    ExperimentRecord,
    Limits,
    RequestIdentity,
    RunBudget,
    RunFinal,
    RunProgress,
    RunRecord,
    Units,
)
from minegen.experiments.runner import Checkpoint
from minegen.main import create_app
from minegen.services.analysis_service import AnalysisService
from minegen.services.experiment_service import ExperimentService
from minegen.services.experiment_store import ExperimentStore
from minegen.services.scenario_service import ScenarioStore

__all__ = [
    "GRID",
    "ExperimentStack",
    "Gate",
    "MemoryRunStore",
    "WrittenPaths",
    "at",
    "definition",
    "experiment_record",
    "run_record",
]

#: the directive's 3 × 3: development rate × mining rate, the right axis fastest
GRID: list[dict[str, Any]] = [
    {"key": "developmentRate", "values": [0.8, 1.0, 1.2]},
    {"key": "miningRate", "values": [0.8, 1.0, 1.2]},
]
CONTRACTS = Contracts(
    store_format=STORE_FORMAT, evaluation_contract=EVALUATION_CONTRACT, engine_sha=None
)


def definition(body: dict[str, Any], max_cases: int = 100) -> ExperimentDefinition:
    request = ExperimentRequest.model_validate(
        {"kind": "WHAT_IF", "expectedScenarioRevision": "rev", **body}
    )
    return normalize(request, max_cases=max_cases)


def experiment_record(body: dict[str, Any]) -> ExperimentRecord:
    defined = definition(body)
    return ExperimentRecord(
        experiment_id="e" * 16,
        scenario_id="mine",
        snapshot_id="5" * 16,
        snapshot_digest="5d" * 32,
        content_id="c" * 64,
        created_at="2026-01-01T00:00:00.000Z",
        definition=defined,
        definition_digest=definition_digest(defined),
        units=Units(currency="USD"),
        limits=Limits(
            max_cases=100, case_count=len(defined.cases), input_bytes=0, estimated_run_bytes=0
        ),
        contracts=CONTRACTS,
        request=RequestIdentity(key_digest=None, request_digest="d" * 64),
    )


def run_record(
    experiment: ExperimentRecord,
    run_id: str = "a" * 16,
    *,
    per_case: int = 20_000,
    per_run: int = 500_000,
    parent_run_id: str | None = None,
) -> RunRecord:
    """A run of ``experiment`` as the service registers one: on its capture
    and content, with a copy of its definition, a budget — and the digest of
    the request that registers it (its experiment and the run it retries)."""
    return RunRecord(
        run_id=run_id,
        experiment_id=experiment.experiment_id,
        scenario_id=experiment.scenario_id,
        snapshot_id=experiment.snapshot_id,
        snapshot_digest=experiment.snapshot_digest,
        content_id=experiment.content_id,
        parent_run_id=parent_run_id,
        created_at="2026-01-01T00:00:01.000Z",
        case_count=len(experiment.definition.cases),
        definition=experiment.definition.model_copy(deep=True),
        definition_digest=experiment.definition_digest,
        budget=RunBudget(per_case=per_case, per_run=per_run),
        contracts=CONTRACTS,
        request=RequestIdentity(
            key_digest=None,
            request_digest=run_request_digest(experiment.experiment_id, parent_run_id),
        ),
    )


class MemoryRunStore:
    """A ``RunStore`` in memory. ``calls`` is everything that was published,
    in order; ``fail`` names a call (``("case", 3)``, ``("final",)``,
    ``("progress", n)`` — the n-th progress record) that raises instead."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.cases: dict[str, CaseResult] = {}
        self.progress: list[RunProgress] = []
        self.final: RunFinal | None = None
        self.fail: set[tuple[Any, ...]] = set()
        self._lock = threading.Lock()

    def publish_case(self, result: CaseResult) -> PublishedFile:
        with self._lock:
            if ("case", result.ordinal) in self.fail:
                raise OSError(28, "No space left on device")
            assert result.case_id not in self.cases, "a case result was published twice"
            assert self.final is None, "a case result was published after the final record"
            self.cases[result.case_id] = result
            self.calls.append(("case", result.ordinal))
            return PublishedFile(f"cases/{result.ordinal:04d}-{result.case_id}.json", 1, "0" * 64)

    def write_progress(self, experiment_id: str, run_id: str, progress: RunProgress) -> None:
        with self._lock:
            if ("progress", len(self.progress) + 1) in self.fail:
                raise OSError(28, "No space left on device")
            assert self.final is None, "progress was written after the final record"
            self.progress.append(progress)
            self.calls.append(("progress", progress.status, progress.completed))

    def publish_final(self, final: RunFinal) -> None:
        with self._lock:
            if ("final",) in self.fail:
                raise OSError(28, "No space left on device")
            assert self.final is None, "the final record was published twice"
            self.final = final
            self.calls.append(("final", final.status))


def at(name: str, ordinal: int | None, then: Callable[[], None]) -> Checkpoint:
    """A checkpoint callback that runs ``then`` ONCE, when the run reaches the
    named point (of the given case, where one is named)."""
    done: list[bool] = []

    def checkpoint(reached: str, case: int | None) -> None:
        if not done and reached == name and (ordinal is None or case == ordinal):
            done.append(True)
            then()

    return checkpoint


class Gate:
    """A checkpoint that HOLDS the worker at one named point (of one case,
    where one is named) until ``open()``: ``reached`` is set when the worker
    is there. Used once."""

    def __init__(self, name: str, ordinal: int | None = None) -> None:
        self.name = name
        self.ordinal = ordinal
        self.reached = threading.Event()
        self._released = threading.Event()

    def __call__(self, reached: str, case: int | None) -> None:
        if self.reached.is_set() or reached != self.name:
            return
        if self.ordinal is not None and case != self.ordinal:
            return
        self.reached.set()
        assert self._released.wait(120.0), f"the gate at {self.name} was never opened"

    def wait(self, timeout: float = 120.0) -> None:
        assert self.reached.wait(timeout), f"the run never reached {self.name}"

    def open(self) -> None:
        self._released.set()


# --------------------------------------------------------------------------- #
# where a write went
# --------------------------------------------------------------------------- #
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
#: os functions that change the file system, and which argument(s) they aim at
_OS_TARGETS: dict[str, tuple[int, ...]] = {
    "replace": (0, 1),
    "rename": (0, 1),
    "remove": (0,),
    "unlink": (0,),
    "rmdir": (0,),
    "mkdir": (0,),
    "makedirs": (0,),
    "utime": (0,),
    "truncate": (0,),
    "link": (1,),
    "symlink": (1,),
}


class WrittenPaths:
    """Every path a write, deletion, rename or creation was aimed at while
    active — where the standard library itself ends up, so ``pathlib``,
    ``shutil`` and ``core.publication`` are all seen. Paths are made absolute
    WITHOUT resolving links: a write through a link is recorded at the name
    it was aimed at, and ``real`` says where that leads."""

    def __init__(self) -> None:
        self.paths: list[str] = []
        self._undo: list[Callable[[], None]] = []

    def _record(self, target: Any, dir_fd: Any = None) -> None:
        if isinstance(target, int):
            return  # a file descriptor: its path was recorded when it was opened
        name = os.fspath(target)
        if isinstance(name, bytes):
            name = os.fsdecode(name)
        if dir_fd is not None and not os.path.isabs(name):
            # a name RELATIVE TO AN OPEN DIRECTORY (``shutil.rmtree`` removes a
            # tree that way): it is aimed at that directory, wherever the
            # process happens to stand — recorded where it really goes
            name = os.path.join(os.readlink(f"/proc/self/fd/{dir_fd}"), name)
        self.paths.append(os.path.abspath(name))

    def _wrap(self, owner: Any, name: str, note: Callable[..., None]) -> None:
        original = getattr(owner, name)

        def recording(*args: Any, **kwargs: Any) -> Any:
            note(*args, **kwargs)
            return original(*args, **kwargs)

        setattr(owner, name, recording)
        self._undo.append(lambda: setattr(owner, name, original))

    def __enter__(self) -> WrittenPaths:
        for name, positions in _OS_TARGETS.items():

            def note(*args: Any, _positions: tuple[int, ...] = positions, **kw: Any) -> None:
                for position in _positions:
                    if position < len(args):
                        relative_to = kw.get("dir_fd")
                        if relative_to is None:  # rename / replace / link name one per side
                            relative_to = kw.get(("src_dir_fd", "dst_dir_fd")[min(position, 1)])
                        self._record(args[position], relative_to)

            self._wrap(os, name, note)

        def os_opened(*args: Any, **kwargs: Any) -> None:
            if int(kwargs.get("flags", args[1] if len(args) > 1 else 0)) & _WRITE_FLAGS:
                self._record(args[0], kwargs.get("dir_fd"))

        def opened(*args: Any, **kwargs: Any) -> None:
            mode = str(kwargs.get("mode", args[1] if len(args) > 1 else "r"))
            if set(mode) & set("wax+"):
                self._record(args[0])

        self._wrap(os, "open", os_opened)
        self._wrap(io, "open", opened)
        self._wrap(builtins, "open", opened)
        self._wrap(shutil, "rmtree", lambda *a, **_k: self._record(a[0]))
        return self

    def __exit__(self, *_exc: object) -> None:
        while self._undo:
            self._undo.pop()()

    def outside(self, root: Path) -> list[str]:
        """The recorded paths that are not below ``root`` — by name, and by
        where the name really leads."""
        base = os.path.abspath(root)
        real = os.path.realpath(root)
        out = []
        for path in self.paths:
            if path == base:
                continue  # the root itself
            named = path.startswith(base + os.sep)
            leads = os.path.realpath(os.path.dirname(path))
            inside = leads == real or leads.startswith(real + os.sep)
            if not (named and inside):
                out.append(path)
        return sorted(set(out))


# --------------------------------------------------------------------------- #
# the application over a scenario store and an experiment store
# --------------------------------------------------------------------------- #
class ExperimentStack:
    def __init__(
        self,
        scenarios: ScenarioStore,
        root: Path,
        *,
        checkpoint: Checkpoint | None = None,
        **limits: Any,
    ) -> None:
        self.scenarios = scenarios
        self.root = root
        self.analysis = AnalysisService(scenarios)
        self.store = ExperimentStore(root)
        self.service = ExperimentService(self.analysis, self.store, checkpoint=checkpoint, **limits)
        app = create_app(autobake=False)
        app.dependency_overrides[get_scenario_store] = lambda: scenarios
        app.dependency_overrides[get_analysis_service] = lambda: self.analysis
        app.dependency_overrides[get_experiment_service] = lambda: self.service
        self.client = TestClient(app)

    # -- requests ---------------------------------------------------------------- #

    def revision(self, sid: str) -> str:
        r = self.client.get(f"/api/v1/scenarios/{sid}/analysis")
        assert r.status_code == 200, r.text
        revision: str = r.json()["sources"]["scenarioRevision"]
        return revision

    def body(self, sid: str, **definition: Any) -> dict[str, Any]:
        return {"kind": "WHAT_IF", "expectedScenarioRevision": self.revision(sid), **definition}

    def create(self, sid: str, key: str | None = None, **definition: Any) -> Any:
        return self.post_experiment(sid, self.body(sid, **definition), key)

    def post_experiment(self, sid: str, body: Any, key: str | None = None) -> Any:
        headers = {} if key is None else {"Idempotency-Key": key}
        return self.client.post(f"/api/v1/scenarios/{sid}/experiments", json=body, headers=headers)

    def created(self, sid: str, key: str | None = None, **definition: Any) -> dict[str, Any]:
        r = self.create(sid, key, **definition)
        assert r.status_code == 201, r.text
        view: dict[str, Any] = r.json()
        return view

    def experiment(self, experiment_id: str) -> Any:
        return self.client.get(f"/api/v1/experiments/{experiment_id}")

    def start(self, experiment_id: str, body: Any = None, key: str | None = None) -> Any:
        headers = {} if key is None else {"Idempotency-Key": key}
        return self.client.post(
            f"/api/v1/experiments/{experiment_id}/runs", json=body, headers=headers
        )

    def run(self, experiment_id: str, run_id: str) -> Any:
        return self.client.get(f"/api/v1/experiments/{experiment_id}/runs/{run_id}")

    def cancel(self, experiment_id: str, run_id: str) -> Any:
        return self.client.post(f"/api/v1/experiments/{experiment_id}/runs/{run_id}/cancel")

    def finished(
        self, experiment_id: str, body: Any = None, key: str | None = None
    ) -> dict[str, Any]:
        """Register a run and wait for its end."""
        r = self.start(experiment_id, body, key)
        assert r.status_code == 202, r.text
        return self.wait(experiment_id, r.json()["runId"])

    def wait(self, experiment_id: str, run_id: str, timeout: float = 300.0) -> dict[str, Any]:
        self.service.wait(experiment_id, run_id, timeout)
        r = self.run(experiment_id, run_id)
        assert r.status_code == 200, r.text
        view: dict[str, Any] = r.json()
        return view

    # -- life cycle ---------------------------------------------------------------- #

    def restart(self, *, checkpoint: Checkpoint | None = None, **limits: Any) -> ExperimentStack:
        """What a new server process is to the files: this service is stopped
        (its store released) and a NEW service and application are built on
        the same two directories, and started as an application start does."""
        self.close()
        again = ExperimentStack(self.scenarios, self.root, checkpoint=checkpoint, **limits)
        again.service.start()
        return again

    def close(self) -> None:
        self.service.close()

    def files(self) -> dict[str, tuple[int, int]]:
        """Every file of the experiment store: size and modification time."""
        return {
            p.relative_to(self.root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(self.root.rglob("*"))
            if p.is_file()
        }


@contextmanager
def stack_on(scenarios: ScenarioStore, root: Path, **kw: Any) -> Iterator[ExperimentStack]:
    stack = ExperimentStack(scenarios, root, **kw)
    try:
        yield stack
    finally:
        stack.close()

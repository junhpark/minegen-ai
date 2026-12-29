"""Real mines for the read-only-request tests (A1-09) and the evaluation
snapshot tests (A2), built ONCE per session through the API and never changed.

A test that has to change a file — corrupt the assumptions, remove the
timeline, downgrade the scenario document, replace the economics while a
request runs — does it on :func:`copy_of`: a copy of the whole scenario
directory made with ``shutil.copy2``, so every file keeps its size AND its
modification time and therefore its store revision. A copy whose revisions
moved would be a stale mine, not the same mine somewhere else.

:func:`state` is what "unchanged" means here: for every file under the
scenario directory its size, modification time in nanoseconds, SHA-256 and the
store's own revision. :class:`Watch` counts the calls that could change or
read the file system while it is active — a file written and removed again
leaves the state as it was, but not the count.
"""

from __future__ import annotations

import builtins
import hashlib
import io
import os
import shutil
import socket
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from minegen.core.models import SCENARIO_SCHEMA_VERSION
from minegen.core.revision import file_revision
from minegen.services.scenario_service import ScenarioStore
from tests import analysis_support as fx

__all__ = [
    "RECIPES",
    "Mine",
    "Mines",
    "Watch",
    "as_version_1",
    "copy_of",
    "state",
    "unchanged",
]

#: name → what it is. The four production methods are the E2 recipes (the
#: mines of ``test_capacity_api``); the two ``*_shaft`` mines are the LEGACY
#: and LAYOUT_V2 chains of ``test_artifact_read_api`` with one declared shaft.
RECIPES: dict[str, str] = {
    "longhole": "Longhole, LAYOUT_V2 ramp",
    "cut_fill_v1": "Cut & Fill PER_CUT_V1, LAYOUT_V2 ramp",
    "cut_fill_v2": "Cut & Fill PANEL_LIFT_V2, LAYOUT_V2 ramp",
    "room_pillar": "Room & Pillar, LAYOUT_V2 ramp",
    "legacy_shaft": "Longhole, LEGACY ramp, one shaft",
    "layout_shaft": "Longhole, LAYOUT_V2 ramp, one shaft",
}

FileState = dict[str, tuple[int, int, str, str | None]]


@dataclass
class Mine:
    name: str
    store: ScenarioStore
    sid: str
    client: TestClient
    _close: Callable[[], None] = field(repr=False)

    @property
    def root(self) -> Path:
        return self.store.scenario_path(self.sid).parent

    @property
    def derived(self) -> Path:
        return self.store.derived_dir(self.sid)

    def url(self, tail: str = "") -> str:
        return f"/api/v1/scenarios/{self.sid}{tail}"

    def close(self) -> None:
        self._close()


def state(mine: Mine) -> FileState:
    """Every file of the mine: size, mtime_ns, SHA-256, store revision."""
    out: FileState = {}
    for path in sorted(mine.root.rglob("*")):
        if path.is_file():
            stat = path.stat()
            out[path.relative_to(mine.root).as_posix()] = (
                stat.st_size,
                stat.st_mtime_ns,
                hashlib.sha256(path.read_bytes()).hexdigest(),
                file_revision(path),
            )
    return out


def _open(root: Path, name: str, sid: str) -> Mine:
    from tests.test_exchange_bundle import TabularStack

    stack = TabularStack(root)
    stack.sid = sid
    return Mine(name, stack.store, sid, stack.client, stack.close)


def _build(root: Path, name: str) -> Mine:
    from tests.test_analysis_api import _put_config
    from tests.test_capacity_api import FILL, SLOW, _stack

    if name.endswith("_shaft"):
        from tests.test_artifact_read_api import _build as build_with_shaft

        built, context = build_with_shaft(root, "LEGACY" if name == "legacy_shaft" else "LAYOUT_V2")
        sid = built.sid
        context.__exit__(None, None, None)
        built.jobs.shutdown()
        mine = _open(root, name, sid)
        r = mine.client.put(mine.url("/analysis/economics-config"), json=fx.config_doc())
        assert r.status_code == 200, r.text
        return mine
    recipes: dict[str, tuple[str, dict[str, Any] | None, dict[str, float]]] = {
        "longhole": ("LONGHOLE_OPEN_STOPING", None, {}),
        "cut_fill_v1": ("CUT_AND_FILL", None, SLOW),
        "cut_fill_v2": ("CUT_AND_FILL", {"kind": "CUT_AND_FILL", "fillCycle": FILL}, SLOW),
        "room_pillar": (
            "ROOM_AND_PILLAR",
            {"kind": "ROOM_AND_PILLAR", "roomWidthM": 12.0, "pillarWidthM": 8.0, "benchCount": 1},
            {},
        ),
    }
    method, params, schedule = recipes[name]
    stack = _stack(root, method, params, schedule)
    _put_config(stack, fx.config_doc())
    return Mine(name, stack.store, stack.sid, stack.client, stack.close)


class Mines:
    """The session's mines, each built on first use. At the end of the
    session every one of them is held against the state it was built in: a
    test that changed a shared mine fails the session, whichever test it was."""

    def __init__(self, make_root: Callable[[str], Path]) -> None:
        self._make_root = make_root
        self._built: dict[str, Mine] = {}
        self._state: dict[str, FileState] = {}

    def __getitem__(self, name: str) -> Mine:
        if name not in RECIPES:
            raise KeyError(name)
        if name not in self._built:
            self._built[name] = _build(self._make_root(f"mine-{name}"), name)
            self._state[name] = state(self._built[name])
        return self._built[name]

    def built_state(self, name: str) -> FileState:
        self[name]
        return self._state[name]

    def close(self) -> list[str]:
        changed = [name for name, mine in self._built.items() if state(mine) != self._state[name]]
        for mine in self._built.values():
            mine.close()
        return changed


def as_version_1(document: dict[str, Any]) -> dict[str, Any]:
    """The scenario document as Phase 17 wrote it: ``blockModel {dx, dy, dz}``
    and no ``schemaVersion`` — the one shape ``scenario_migration`` upgrades."""
    assert document["schemaVersion"] == SCENARIO_SCHEMA_VERSION == 2
    old = {k: v for k, v in document.items() if k not in ("schemaVersion", "fieldSampling")}
    spacing = document["fieldSampling"]
    old["blockModel"] = {
        "dx": spacing["spacingX"],
        "dy": spacing["spacingY"],
        "dz": spacing["spacingZ"],
    }
    return old


def copy_of(mine: Mine, root: Path) -> Mine:
    """The same mine somewhere else: every file with its bytes, size and
    modification time, so every revision is the one of the original."""
    target = root / "scenarios" / mine.sid
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(mine.root, target, copy_function=shutil.copy2)
    copied = _open(root, f"{mine.name}-copy", mine.sid)
    assert state(copied) == state(mine), "the copy is not the same mine"
    return copied


# --------------------------------------------------------------------------- #
# what touched the file system
# --------------------------------------------------------------------------- #
#: counted where the standard library itself ends up — ``pathlib``, ``shutil``,
#: ``numpy`` and ``core.publication`` all call these through the ``os`` /
#: ``io`` module attribute, so a function imported by name somewhere else
#: (``from minegen.core.publication import publish_text``) is counted too
_OS_WRITES = (
    "replace",
    "rename",
    "remove",
    "unlink",
    "rmdir",
    "mkdir",
    "makedirs",
    "utime",
    "truncate",
    "link",
    "symlink",
)
_OS_READS = ("stat", "lstat", "listdir", "scandir")
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_STORE_METHODS = (
    "get",
    "get_bound",
    "lock",
    "scenario_path",
    "scenario_dir",
    "arrays_path",
    "derived_dir",
    "is_demo",
    "list",
    "create",
    "replace",
    "delete",
    "clear_derived",
)


class Watch:
    """Counts, while active, the calls that write or delete (``writes``) and
    — with ``reads=True`` — the ones that read the file system, open a socket
    or reach the scenario store (``reads``). Nothing is blocked: the calls go
    through, the counters say whether any were made."""

    def __init__(self, *, reads: bool = False) -> None:
        self.writes: Counter[str] = Counter()
        self.reads: Counter[str] = Counter()
        self._watch_reads = reads
        self._undo: list[Callable[[], None]] = []

    def _wrap(self, owner: Any, name: str, count: Callable[..., None]) -> None:
        original = getattr(owner, name)

        def counted(*args: Any, **kwargs: Any) -> Any:
            count(*args, **kwargs)
            return original(*args, **kwargs)

        setattr(owner, name, counted)
        self._undo.append(lambda: setattr(owner, name, original))

    def _count(self, counter: Counter[str], label: str) -> Callable[..., None]:
        def count(*_args: Any, **_kwargs: Any) -> None:
            counter[label] += 1

        return count

    def _opened(self, *args: Any, **kwargs: Any) -> None:
        mode = str(kwargs.get("mode", args[1] if len(args) > 1 else "r"))
        if set(mode) & set("wax+"):
            self.writes[f"open({mode})"] += 1
        elif self._watch_reads:
            self.reads["open"] += 1

    def _os_opened(self, *args: Any, **kwargs: Any) -> None:
        flags = int(kwargs.get("flags", args[1] if len(args) > 1 else 0))
        if flags & _WRITE_FLAGS:
            self.writes["os.open(write)"] += 1
        elif self._watch_reads:
            self.reads["os.open"] += 1

    def __enter__(self) -> Watch:
        for name in _OS_WRITES:
            self._wrap(os, name, self._count(self.writes, f"os.{name}"))
        self._wrap(shutil, "rmtree", self._count(self.writes, "shutil.rmtree"))
        self._wrap(os, "open", self._os_opened)
        self._wrap(io, "open", self._opened)
        self._wrap(builtins, "open", self._opened)
        if self._watch_reads:
            for name in _OS_READS:
                self._wrap(os, name, self._count(self.reads, f"os.{name}"))
            self._wrap(socket.socket, "connect", self._count(self.reads, "socket.connect"))
            for name in _STORE_METHODS:
                self._wrap(ScenarioStore, name, self._count(self.reads, f"ScenarioStore.{name}"))
        return self

    def __exit__(self, *_exc: object) -> None:
        while self._undo:
            self._undo.pop()()


@contextmanager
def unchanged(mine: Mine) -> Iterator[Watch]:
    """The block may not write, delete or leave ONE file of the mine other
    than it was — same list of files, same sizes, hashes, modification times
    and revisions."""
    before = state(mine)
    with Watch() as watch:
        yield watch
    assert dict(watch.writes) == {}, dict(watch.writes)
    after = state(mine)
    assert sorted(after) == sorted(before), sorted(set(after) ^ set(before))
    assert after == before, sorted(k for k in before if before[k] != after[k])

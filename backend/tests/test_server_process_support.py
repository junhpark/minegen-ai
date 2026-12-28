"""The server-process contracts of the browser e2e harness
(``tests/server_process_support.py``), on stand-in servers — no browser, no
Node, no backend: FAST tier.

Two failure paths of ``tests/test_shell_e2e.py`` that a passing e2e run never
takes:

1. the START of a later server fails (``Popen`` itself raises) while an
   earlier server is already running — the earlier one must still be stopped;
2. a server outlives SIGTERM — the kill fallback must reach the whole group,
   and the process the harness spawned must be reaped, not left a zombie.

A stand-in is what ``npm run dev`` is to the harness: a launcher (``sh``)
whose CHILD is "the server". Both write to one pipe, so EOF on that pipe
means both are gone — an exited process holds no descriptor, reaped or not,
which makes the check independent of how fast PID 1 reaps orphans. The
children sleep 30 s, not forever: a regression here must not leave processes
behind for long either.
"""

from __future__ import annotations

import contextlib
import io
import os
import select
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.server_process_support import start_server, stop_process_group

#: launcher + child, both exit on SIGTERM
COOPERATIVE = "sleep 30 & echo ready; wait"


@pytest.fixture
def stdout_pipe() -> Iterator[tuple[io.FileIO, io.FileIO]]:
    """``(reader, writer)``: the pipe a stand-in server gets as its stdout."""
    r, w = os.pipe()
    with open(r, "rb", buffering=0) as reader, open(w, "wb", buffering=0) as writer:
        yield reader, writer


def _wait_ready(reader: io.FileIO) -> None:
    readable, _, _ = select.select([reader], [], [], 10)
    assert readable, "the stand-in server never started"
    assert reader.read(64) == b"ready\n"


def _all_gone(reader: io.FileIO) -> bool:
    """EOF on the stand-in's stdout: neither the launcher nor its child runs."""
    readable, _, _ = select.select([reader], [], [], 5)
    return bool(readable) and reader.read(64) == b""


# --------------------------------------------------------------------------- #
# failure path 1 — the start of a later server fails
# --------------------------------------------------------------------------- #


def test_a_running_server_is_stopped_when_the_next_start_fails(
    stdout_pipe: tuple[io.FileIO, io.FileIO], tmp_path: Path
) -> None:
    """The backend is up and starting the dev server raises in ``Popen``
    itself, before any readiness wait: the backend — launcher AND child — is
    stopped and reaped by the stop registered when it was started."""
    reader, writer = stdout_pipe
    with pytest.raises(FileNotFoundError), contextlib.ExitStack() as servers:
        first = start_server(servers, ["sh", "-c", COOPERATIVE], stdout=writer)
        writer.close()
        _wait_ready(reader)
        start_server(servers, [str(tmp_path / "no-such-launcher")])
    assert first.returncode == -signal.SIGTERM  # stopped and reaped, not merely signalled
    assert _all_gone(reader), "the running server (or its child) outlived the failed start"


def test_the_browser_e2e_starts_its_servers_through_start_server_only() -> None:
    """The guarantee above holds for the e2e fixtures only while they start no
    server behind its back: a bare ``Popen`` is stopped only if the code after
    it reaches a ``finally`` — and the next server's start is code after it."""
    source = (Path(__file__).parent / "test_shell_e2e.py").read_text(encoding="utf-8")
    assert "start_server(" in source
    for bare in ("subprocess.Popen", "start_new_session"):
        assert bare not in source, f"tests/test_shell_e2e.py starts a process with {bare}"


# --------------------------------------------------------------------------- #
# failure path 2 — the group outlives SIGTERM
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("script", "launcher_exit"),
    [
        # the launcher itself stays: only SIGKILL ends it, and the stop must
        # reap it afterwards (returncode is set by a wait, never by a signal)
        pytest.param(
            "trap '' TERM; sleep 30 & echo ready; wait",
            -signal.SIGKILL,
            id="launcher-ignores-sigterm",
        ),
        # the launcher exits on SIGTERM, its child stays: the kill has to
        # reach a process whose launcher is already gone
        pytest.param(
            "(trap '' TERM; echo ready; exec sleep 30) & wait",
            -signal.SIGTERM,
            id="child-ignores-sigterm",
        ),
    ],
)
def test_a_group_that_outlives_sigterm_is_killed_and_its_launcher_reaped(
    stdout_pipe: tuple[io.FileIO, io.FileIO], script: str, launcher_exit: int
) -> None:
    reader, writer = stdout_pipe
    proc = subprocess.Popen(["sh", "-c", script], stdout=writer, start_new_session=True)
    writer.close()
    _wait_ready(reader)
    bound = 0.5
    started = time.monotonic()
    stop_process_group(proc, timeout=bound)
    assert time.monotonic() - started >= bound  # SIGTERM did not end the group: the kill path ran
    assert proc.returncode == launcher_exit  # reaped by the stop itself
    assert _all_gone(reader), "a member of the group outlived SIGKILL"

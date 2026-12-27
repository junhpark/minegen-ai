"""Server processes of the browser e2e harness (test-side, never production code).

``tests/test_shell_e2e.py`` runs three real servers — a uvicorn backend, the
Vite dev server and ``vite preview``. Two of them are started through a
launcher (``npm`` / ``npx``): the process that serves is the launcher's
``node`` child. The two contracts every one of those servers is held to live
here, so they are regression-tested without a browser
(``tests/test_server_process_support.py``, FAST tier):

- ``start_server`` — a server is registered for its stop the moment it
  exists, so whatever fails after it (the next server's start, a readiness
  wait, a test) still stops it;
- ``stop_process_group`` — the server is stopped as a process GROUP, and the
  process this harness spawned is reaped on every path, the kill fallback
  included.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from collections.abc import Sequence
from typing import Any

#: how long a server's process group gets to exit on SIGTERM before SIGKILL —
#: and how long its launcher then gets to be reaped
STOP_TIMEOUT_S = 10.0


def _signal_group(pgid: int, sig: int) -> bool:
    """Send ``sig`` to a process group (``0`` only probes it). ``False`` when no
    member is left to signal: ESRCH, or EPERM — how macOS answers for a group
    whose members have all exited and are not reaped yet."""
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def stop_process_group(proc: subprocess.Popen[bytes], timeout: float = STOP_TIMEOUT_S) -> None:
    """Stop a server started by ``start_server``: SIGTERM to its whole process
    group, a bounded wait, SIGKILL for what is still there — and ``proc``
    itself reaped on every path.

    The GROUP, because ``npm`` / ``npx`` only launch the server: it is their
    ``node`` child, and terminating the launcher alone leaves that child
    serving — one orphaned ``vite`` (parent PID 1) per run of the e2e module.
    The wait covers the group for the same reason. Measured on the dev server:
    the launcher is reaped ≈ 4 ms after the signal, the server exits
    0.1–0.2 s after the signal — a wait on the launcher alone returns while
    the server is still there, and its kill fallback could never reach the
    server.

    An exited member counts until its new parent reaps it: at once under a
    real init; where PID 1 never reaps, the wait runs to its bound and the
    SIGKILL finds nothing to kill."""
    _signal_group(proc.pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=timeout)  # reaps the launcher, the group leader
    while _signal_group(proc.pid, 0):
        if time.monotonic() >= deadline:
            _signal_group(proc.pid, signal.SIGKILL)
            # a launcher that outlived SIGTERM is this harness's own child:
            # SIGKILL cannot be ignored, so the wait is short — and bounded
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=timeout)
            return
        time.sleep(0.05)


def start_server(
    servers: contextlib.ExitStack, args: Sequence[str], **popen: Any
) -> subprocess.Popen[bytes]:
    """Start a server in its own process group and register its stop on
    ``servers`` before anything else can happen.

    The registration is the point: a server started with a bare ``Popen`` is
    only stopped if the code after it reaches a ``finally``, and the START of
    the next server is code after it. Leaving ``servers`` stops what was
    started, last first, whether it is left by a teardown or by an exception;
    one stop that raises does not skip the others (``ExitStack``)."""
    proc: subprocess.Popen[bytes] = subprocess.Popen(args, start_new_session=True, **popen)
    servers.callback(stop_process_group, proc)
    return proc

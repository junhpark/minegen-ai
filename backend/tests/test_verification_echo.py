"""The browser e2e gate says where it is while it runs.

The run on main after PR #71 (``debe0e4``, workflow run 52921881648) was cut
off at the e2e job's time limit. The gate had run 57.1 minutes and the job log
held nothing of it: ``Runner.run`` sends a gate's output to its log file and
prints one line when the gate has ENDED, so a run that is cancelled prints
nothing — and "the suite was slow on this runner" could not be told from "one
test never ended". The same tree had passed on the pull request in 42.4
minutes.

Two things are pinned here, on the runner itself (the workflow's side is in
``test_verification_workflows.py``):

* ``LogEcho`` — what a running gate has written, said once: completed lines,
  and a begun line as ``(running)``;
* the e2e gate is run at verbosity 1 (one line per test, begun when the test
  starts) and echoed; every other gate is as quiet as before, and what a gate
  is JUDGED on — exit code, log, junit counts, the skip rule — is unchanged.

No browser, no server, no engineering judgement: FAST tier by construction.
"""

from __future__ import annotations

import importlib.util
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
VERIFY = ROOT / "scripts" / "verify.py"

SAID = re.compile(r"^    \[ *(\d+\.\d) s\] (.*)$")


def _load_verify():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("verify_echo_under_test", VERIFY)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


verify = _load_verify()


def _said(capsys: Any) -> list[str]:
    """The echoed lines printed since the last call, without their seconds."""
    out = []
    for line in capsys.readouterr().out.splitlines():
        found = SAID.match(line)
        assert found, f"not an echoed line: {line!r}"
        out.append(found.group(2))
    return out


def _append(log: Path, data: bytes) -> None:
    with log.open("ab") as fh:
        fh.write(data)


# --------------------------------------------------------------------------- #
# LogEcho
# --------------------------------------------------------------------------- #


def test_a_completed_line_is_said_once_with_the_seconds_since_the_gate_started(
    tmp_path: Path, capsys: Any
) -> None:
    log = tmp_path / "gate.log"
    log.write_bytes(b"first\nsecond\n")
    echo = verify.LogEcho(log, time.perf_counter() - 12.0)
    echo.poll()
    printed = capsys.readouterr().out.splitlines()
    assert [SAID.match(ln).group(2) for ln in printed] == ["first", "second"]  # type: ignore[union-attr]
    # the seconds are those since the gate started, not since the echo was made
    assert all(12.0 <= float(SAID.match(ln).group(1)) < 14.0 for ln in printed)  # type: ignore[union-attr]
    echo.poll()
    assert _said(capsys) == [], "a line already said is said again"
    _append(log, b"third\n")
    echo.poll()
    assert _said(capsys) == ["third"]


def test_a_begun_line_is_said_once_as_running_and_whole_when_it_ends(
    tmp_path: Path, capsys: Any
) -> None:
    """pytest at verbosity 1: the id when the test starts, the outcome on the
    same line when it ends — the two things a cut-off run has to have said."""
    log = tmp_path / "gate.log"
    log.write_bytes(b"collected 2 items\n\ntests/test_shell_e2e.py::test_one ")
    echo = verify.LogEcho(log, time.perf_counter())
    echo.poll()
    assert _said(capsys) == ["collected 2 items", "tests/test_shell_e2e.py::test_one  (running)"]
    for _ in range(3):  # the test runs for many polls
        echo.poll()
    assert _said(capsys) == []
    _append(log, b"PASSED    [ 50%]\ntests/test_shell_e2e.py::test_two ")
    echo.poll()
    assert _said(capsys) == [
        "tests/test_shell_e2e.py::test_one PASSED    [ 50%]",
        "tests/test_shell_e2e.py::test_two  (running)",
    ]
    # the gate is cut off here: the last thing said names the test it was in
    echo.poll()
    assert _said(capsys) == []


def test_a_line_that_only_grows_is_said_running_once_and_blank_lines_never(
    tmp_path: Path, capsys: Any
) -> None:
    """A quiet pytest writes one growing line of dots: it must not be printed
    again at every poll."""
    log = tmp_path / "gate.log"
    log.write_bytes(b"\n\n..")
    echo = verify.LogEcho(log, time.perf_counter())
    echo.poll()
    assert _said(capsys) == ["..  (running)"]
    _append(log, b"...")
    echo.poll()
    _append(log, b"F")
    echo.poll()
    assert _said(capsys) == []
    _append(log, b"   [100%]\n   \n")
    echo.poll()
    assert _said(capsys) == [".....F   [100%]"]


def test_colour_is_removed_bytes_that_are_not_text_are_shown_and_long_lines_are_cut(
    tmp_path: Path, capsys: Any
) -> None:
    log = tmp_path / "gate.log"
    log.write_bytes(
        b"\x1b[32mgreen\x1b[0m line\r\n" + b"caf\xc3\xa9 \xff end\n" + b"x" * 500 + b"\n"
    )
    echo = verify.LogEcho(log, time.perf_counter())
    echo.poll()
    said = _said(capsys)
    assert said[0] == "green line"
    assert said[1] == "café \ufffd end"
    assert said[2] == "x" * 200
    # the offset counts the BYTES read, whatever they decoded to
    assert echo.offset == log.stat().st_size
    _append(log, b"after\n")
    echo.poll()
    assert _said(capsys) == ["after"]


def test_a_multibyte_character_cut_by_a_poll_is_whole_when_its_line_ends(
    tmp_path: Path, capsys: Any
) -> None:
    log = tmp_path / "gate.log"
    whole = "광산 하나".encode()
    log.write_bytes(whole[:4])  # one character and a third of the next
    echo = verify.LogEcho(log, time.perf_counter())
    echo.poll()
    capsys.readouterr()
    _append(log, whole[4:] + b"\n")
    echo.poll()
    assert _said(capsys) == ["광산 하나"]


def test_a_log_that_is_not_there_is_nothing_to_say(tmp_path: Path, capsys: Any) -> None:
    echo = verify.LogEcho(tmp_path / "absent.log", time.perf_counter())
    echo.poll()
    assert capsys.readouterr().out == ""
    assert echo.offset == 0


#: says one line of a log through ``LogEcho`` and then stays alive, as a runner
#: does whose gate is still running
SAYS_AND_STAYS = """
import importlib.util, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location("verify_in_a_child", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.LogEcho(Path(sys.argv[2]), time.perf_counter()).poll()
time.sleep(60)
"""


def test_what_is_said_reaches_a_pipe_at_once_not_when_the_runner_ends(tmp_path: Path) -> None:
    """The point of the echo. On a CI runner the output of ``verify.py`` is a
    pipe, and Python keeps what is printed to a pipe until its buffer is full
    or the process ends — a cancelled job would lose every line. Each line is
    flushed: it is read here while the process that said it is still alive.
    (``PYTHONUNBUFFERED`` would flush for it and hide a missing flush: the
    child runs without it, as ``verify.py`` does on a runner.)"""
    log = tmp_path / "gate.log"
    log.write_bytes(b"tests/test_shell_e2e.py::test_one ")
    buffered = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
    proc = subprocess.Popen(
        [sys.executable, "-c", SAYS_AND_STAYS, str(VERIFY), str(log)],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=buffered,
    )
    lines: queue.Queue[str] = queue.Queue()
    assert proc.stdout is not None
    threading.Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True).start()  # type: ignore[union-attr]
    try:
        try:
            line = lines.get(timeout=20)
        except queue.Empty:
            pytest.fail("nothing reached the pipe while the runner was alive: not flushed")
        assert proc.poll() is None, "the line arrived only because the process ended"
        found = SAID.match(line.rstrip("\n"))
        assert found and found.group(2) == "tests/test_shell_e2e.py::test_one  (running)", line
    finally:
        proc.kill()
        proc.wait()


# --------------------------------------------------------------------------- #
# Runner.run(echo=True)
# --------------------------------------------------------------------------- #

#: a gate that begins a line, then ends ONLY when the runner has said so while
#: it was still running; if nothing is said in 20 s it ends with exit code 9
WAITS_TO_BE_HEARD = """
import os, sys, time
print("gate started", flush=True)
print("tests/probe.py::test_long ", end="", flush=True)
for _ in range(400):
    if os.path.exists(sys.argv[1]):
        print("PASSED", flush=True)
        sys.exit(int(sys.argv[2]))
    time.sleep(0.05)
print("NEVER HEARD", flush=True)
sys.exit(9)
"""


@pytest.fixture
def runner(tmp_path: Path, monkeypatch: Any) -> Any:
    monkeypatch.setattr(verify, "VERIFICATION", tmp_path / "verification")
    monkeypatch.setattr(verify, "ECHO_POLL_SECONDS", 0.05)
    made = verify.Runner("full")  # reads the identity of the real checkout
    # ``run`` records its log and its directory relative to the repository:
    # from here on the repository is the temporary directory the gates run in
    monkeypatch.setattr(verify, "ROOT", tmp_path)
    return made


@pytest.mark.parametrize(("exit_code", "status"), [(0, "PASS"), (3, "FAIL")])
def test_an_echoed_gate_is_said_while_it_runs_and_judged_as_a_quiet_one(
    runner: Any, tmp_path: Path, monkeypatch: Any, capsys: Any, exit_code: int, status: str
) -> None:
    heard = tmp_path / "heard"
    real_say = verify.LogEcho._say

    def say(self: Any, raw: bytes, suffix: str = "") -> None:
        real_say(self, raw, suffix)
        if suffix.strip() == "(running)" and b"test_long" in raw:
            heard.write_text("said while the gate ran", encoding="utf-8")

    monkeypatch.setattr(verify.LogEcho, "_say", say)
    cmd = [sys.executable, "-c", WAITS_TO_BE_HEARD, str(heard), str(exit_code)]
    step = runner.run("probe", cmd, tmp_path, echo=True)

    assert step["exitCode"] == exit_code, "the gate was not heard while it ran (exit 9)"
    assert step["status"] == status
    assert runner.failed is (exit_code != 0)
    log = tmp_path / step["log"]
    assert log.read_text(encoding="utf-8") == "gate started\ntests/probe.py::test_long PASSED\n"
    lines = capsys.readouterr().out.splitlines()
    said = [SAID.match(ln).group(2) for ln in lines if SAID.match(ln)]  # type: ignore[union-attr]
    assert said == [
        "gate started",
        "tests/probe.py::test_long  (running)",
        "tests/probe.py::test_long PASSED",
    ]
    # … and then the gate's own line, as for every gate
    assert any(ln.startswith(f"  {status}  probe (") for ln in lines)
    assert runner.steps == [step]


def test_a_gate_that_is_not_echoed_prints_only_its_result(
    runner: Any, tmp_path: Path, capsys: Any
) -> None:
    """Every gate but the browser e2e: as before this change."""
    cmd = [sys.executable, "-c", "print('line one'); print('line two')"]
    step = runner.run("quiet", cmd, tmp_path)
    assert step["exitCode"] == 0
    assert (tmp_path / step["log"]).read_text(encoding="utf-8") == "line one\nline two\n"
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and out[0].startswith("  PASS  quiet (")


def test_an_interrupted_runner_takes_the_echoed_gate_with_it(
    runner: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    """``subprocess.run`` kills its child when it is interrupted; the echoed
    path must not leave a browser suite running behind a cancelled runner."""
    pid_file = tmp_path / "pid"
    sleeper = (
        "import os, sys, time\n"
        "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
        "print('begun', flush=True)\n"
        "time.sleep(60)\n"
    )

    def interrupted(self: Any) -> None:
        if pid_file.exists():
            raise KeyboardInterrupt

    monkeypatch.setattr(verify.LogEcho, "poll", interrupted)
    started = time.perf_counter()
    with pytest.raises(KeyboardInterrupt):
        runner.run("sleeper", [sys.executable, "-c", sleeper, str(pid_file)], tmp_path, echo=True)
    assert time.perf_counter() - started < 30, "the runner waited for the gate to end by itself"
    pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


# --------------------------------------------------------------------------- #
# the e2e gate, and only it
# --------------------------------------------------------------------------- #


def _recording(monkeypatch: Any, counts: dict[str, Any]) -> list[dict[str, Any]]:
    """``Runner.run`` replaced by a record of how each gate was asked for."""
    calls: list[dict[str, Any]] = []

    def run(
        self: Any,
        name: str,
        cmd: list[str],
        cwd: Path,
        env: dict[str, str] | None = None,
        echo: bool = False,
    ) -> dict[str, Any]:
        calls.append({"name": name, "cmd": cmd, "cwd": cwd, "env": env, "echo": echo})
        step = {"name": name, "command": " ".join(cmd), "exitCode": 0, "status": "PASS"}
        self.steps.append(step)
        return step

    monkeypatch.setattr(verify.Runner, "run", run)
    monkeypatch.setattr(verify, "_junit_counts", lambda xml: dict(counts))
    monkeypatch.setattr(verify, "_vitest_counts", lambda log: {})
    return calls


def test_the_e2e_gate_runs_one_line_per_test_echoed_and_selects_nothing(
    runner: Any, monkeypatch: Any, capsys: Any
) -> None:
    calls = _recording(monkeypatch, {"testsPassed": 23, "testsFailed": 0, "testsSkipped": 0})
    runner.e2e_full()
    (call,) = calls
    assert call["name"] == "pytest-e2e"
    assert call["echo"] is True
    assert call["env"] == {"MINEGEN_E2E_REQUIRED": "1"}
    assert call["cwd"] == verify.BACKEND
    cmd = call["cmd"]
    assert cmd[1:3] == ["-m", "pytest"]
    assert "--verbosity=1" in cmd
    assert "-q" not in cmd and "--quiet" not in cmd, "a quiet run begins no line per test"
    assert cmd[-1] == verify.E2E_TEST_FILE
    options = cmd[3:]  # what pytest is given (``-m`` before it is the interpreter's)
    assert not set(options) & set(verify.PYTEST_SELECTION_FLAGS), "the gate runs the whole file"
    assert any(part.startswith("--junitxml=") for part in options)
    (step,) = runner.steps
    assert step["status"] == "PASS" and step["required"] is True
    assert runner.failed is False
    assert "e2e: 23 passed, 0 failed, 0 skipped" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("counts", "reason"),
    [
        ({"testsPassed": 0, "testsFailed": 0, "testsSkipped": 0}, "E2E_NOT_EXECUTED"),
        ({"testsPassed": 22, "testsFailed": 0, "testsSkipped": 1}, "E2E_SKIPPED:1"),
    ],
)
def test_the_e2e_gate_still_refuses_a_run_that_executed_nothing_or_skipped(
    runner: Any, monkeypatch: Any, counts: dict[str, Any], reason: str
) -> None:
    """Round 3 B3, unchanged by the echo: a green exit code over a skipped
    browser test is not a pass."""
    _recording(monkeypatch, counts)
    runner.e2e_full()
    (step,) = runner.steps
    assert step["status"] == "FAIL"
    assert step["gateReason"] == reason
    assert runner.failed is True


def test_no_other_gate_is_echoed_or_made_verbose(runner: Any, monkeypatch: Any) -> None:
    calls = _recording(monkeypatch, {"testsPassed": 1, "testsFailed": 0, "testsSkipped": 0})
    runner.backend_static()
    runner.pytest("pytest-full", [])
    runner.pytest("pytest-fast", ["-m", verify.FAST_EXPR])
    runner.frontend_full()
    assert {c["name"] for c in calls} >= set(verify.RELEASE_BACKEND_GATES) | set(
        verify.RELEASE_FRONTEND_GATES
    )
    assert [c["name"] for c in calls if c["echo"]] == []
    for call in calls:
        if call["name"].startswith("pytest"):
            assert "-q" in call["cmd"] and "--verbosity=1" not in call["cmd"]


def test_verbosity_one_is_one_line_per_test_under_the_projects_own_quiet_options(
    tmp_path: Path,
) -> None:
    """``backend/pyproject.toml`` sets ``addopts = "-q …"``. The gate's
    ``--verbosity=1`` comes after it and IS the verbosity: the log then holds
    one line per test (what the echo says), where the quiet run holds dots.
    Run against the project's real options, on two tests that do nothing."""
    tests = tmp_path / "test_probe_of_verbosity.py"
    tests.write_text("def test_first():\n    pass\n\n\ndef test_second():\n    pass\n", "utf-8")

    def lines_of(flag: str) -> list[str]:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                flag,
                "-p",
                "no:cacheprovider",
                "-c",
                str(BACKEND / "pyproject.toml"),
                str(tests),
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        return proc.stdout.splitlines()

    verbose = lines_of("--verbosity=1")
    per_test = [ln for ln in verbose if "::test_" in ln]
    assert len(per_test) == 2, verbose
    assert "::test_first PASSED" in per_test[0] and "::test_second PASSED" in per_test[1]
    quiet = lines_of("-q")
    assert not [ln for ln in quiet if "::test_" in ln], quiet


# --------------------------------------------------------------------------- #
# what is shown of a failed gate
# --------------------------------------------------------------------------- #


def _excerpt(runner: Any, tmp_path: Path, capsys: Any, text: str) -> list[str]:
    log = tmp_path / "failed.log"
    log.write_text(text, encoding="utf-8")
    capsys.readouterr()
    runner._show_failure_excerpt(log)
    return [ln[4:] for ln in capsys.readouterr().out.splitlines()]


def test_the_excerpt_of_a_verbose_run_starts_at_the_failures_not_at_a_progress_line(
    runner: Any, tmp_path: Path, capsys: Any
) -> None:
    """At verbosity 1 a progress line says FAILED long before the traceback:
    forty progress lines are not "the first actionable region"."""
    progress = [f"tests/test_shell_e2e.py::test_{i:02d} PASSED   [{i:3d}%]" for i in range(60)]
    progress[3] = "tests/test_shell_e2e.py::test_03 FAILED   [  3%]"
    text = "\n".join(
        [
            *progress,
            "",
            "=================================== FAILURES ===================================",
            "___________________________________ test_03 ____________________________________",
            "    def test_03():",
            ">       assert shown == expected",
            "E       AssertionError: assert 'a' == 'b'",
            "=========================== short test summary info ============================",
            "FAILED tests/test_shell_e2e.py::test_03 - AssertionError",
        ]
    )
    shown = _excerpt(runner, tmp_path, capsys, text)
    assert shown[0].startswith("=") and "FAILURES" in shown[0]
    assert "E       AssertionError: assert 'a' == 'b'" in shown
    assert not any("PASSED" in ln for ln in shown)


def test_a_collection_error_and_a_log_without_a_pytest_section_are_shown_as_before(
    runner: Any, tmp_path: Path, capsys: Any
) -> None:
    errors = "\n".join(
        [
            "collecting ...",
            "==================================== ERRORS ====================================",
            "_____________ ERROR collecting tests/test_shell_e2e.py _____________",
            "ImportError: cannot import name 'x'",
        ]
    )
    shown = _excerpt(runner, tmp_path, capsys, errors)
    assert "ERRORS" in shown[0] and shown[-1] == "ImportError: cannot import name 'x'"
    # a tool that is not pytest: the first error marker, as before
    tool = "checking\nsrc/a.py:1:1: error: something\nFound 1 error\n"
    assert _excerpt(runner, tmp_path, capsys, tool) == [
        "src/a.py:1:1: error: something",
        "Found 1 error",
    ]
    # nothing that looks like an error: the tail
    assert _excerpt(runner, tmp_path, capsys, "one\ntwo\n") == ["one", "two"]

"""PR #73 review R3 — ``services/shared_computation.py`` without a mine:
requests that ask the same question at the same time are answered by ONE
computation; nothing is kept once it has ended; whoever waited is handed the
answer or the failure; another question never sees this one.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from minegen.services.shared_computation import SharedComputations


class _Gate:
    """A computation that counts its calls and answers when it is let go."""

    def __init__(self, answer: Any = None, failure: BaseException | None = None) -> None:
        self.calls = 0
        self.entered = threading.Semaphore(0)
        self.release = threading.Event()
        self._answer, self._failure = answer, failure
        self._lock = threading.Lock()

    def __call__(self) -> Any:
        with self._lock:
            self.calls += 1
        self.entered.release()
        assert self.release.wait(60), "the test never released the computation"
        if self._failure is not None:
            raise self._failure
        return self._answer


def _until(condition: Any, what: str) -> None:
    deadline = time.monotonic() + 60.0
    while not condition():
        assert time.monotonic() < deadline, what
        time.sleep(0.005)


def test_the_same_key_asked_together_is_computed_once_and_everyone_gets_the_answer() -> None:
    shared = SharedComputations()
    answer = {"endDay": 1529.7}
    gate = _Gate(answer)
    with ThreadPoolExecutor(5) as pool:
        first = pool.submit(shared.run, ("mine", "rev-1", "V2"), gate)
        assert gate.entered.acquire(timeout=60)
        others = [pool.submit(shared.run, ("mine", "rev-1", "V2"), gate) for _ in range(4)]
        _until(lambda: shared.waiting() == 4, "four callers should be waiting")
        assert (shared.running(), gate.calls) == (1, 1)
        gate.release.set()
        results = [future.result(timeout=60) for future in (first, *others)]
    # the one answer, the very object: nothing was computed for the others
    assert all(result is answer for result in results)
    assert gate.calls == 1
    assert (shared.running(), shared.waiting()) == (0, 0)


def test_nothing_is_kept_the_next_request_computes_again() -> None:
    shared = SharedComputations()
    counted = {"calls": 0}

    def compute() -> int:
        counted["calls"] += 1
        return counted["calls"]

    assert shared.run("key", compute) == 1
    assert shared.run("key", compute) == 2
    assert (shared.running(), shared.waiting()) == (0, 0)


def test_a_failure_is_handed_to_everyone_who_waited_and_occupies_nothing() -> None:
    shared = SharedComputations()
    failure = RuntimeError("the engine gave up")
    gate = _Gate(failure=failure)
    with ThreadPoolExecutor(3) as pool:
        first = pool.submit(shared.run, "key", gate)
        assert gate.entered.acquire(timeout=60)
        others = [pool.submit(shared.run, "key", gate) for _ in range(2)]
        _until(lambda: shared.waiting() == 2, "two callers should be waiting")
        gate.release.set()
        for future in (first, *others):
            with pytest.raises(RuntimeError) as raised:
                future.result(timeout=60)
            assert raised.value is failure
    assert gate.calls == 1
    assert (shared.running(), shared.waiting()) == (0, 0)
    # asked again after the failure: computed again, and answered
    assert shared.run("key", lambda: "answered") == "answered"


def test_the_key_is_released_before_the_waiting_callers_are_woken() -> None:
    """A caller woken with the answer may ask again at once: it must start a
    computation of its own, not find the ended one still registered."""
    shared = SharedComputations()
    gate = _Gate("first")
    seen_running: list[int] = []
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(shared.run, "key", gate)
        assert gate.entered.acquire(timeout=60)

        def wait_then_look() -> str:
            got = shared.run("key", gate)
            seen_running.append(shared.running())
            return str(got)

        second = pool.submit(wait_then_look)
        _until(lambda: shared.waiting() == 1, "the second caller should be waiting")
        gate.release.set()
        assert first.result(timeout=60) == "first" and second.result(timeout=60) == "first"
    assert seen_running == [0]


def test_another_key_is_a_computation_of_its_own() -> None:
    shared = SharedComputations()
    one, other = _Gate("one"), _Gate("other")
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(shared.run, ("mine", "rev-1", "V2", 5.0), one)
        assert one.entered.acquire(timeout=60)
        # another alternative, and the same alternative on other files
        second = pool.submit(shared.run, ("mine", "rev-1", "V2", 4.0), other)
        assert other.entered.acquire(timeout=60), "another key waited for this one"
        assert (shared.running(), shared.waiting()) == (2, 0)
        one.release.set()
        other.release.set()
        assert (first.result(timeout=60), second.result(timeout=60)) == ("one", "other")
    assert (one.calls, other.calls) == (1, 1)


def test_a_caller_nobody_waits_for_any_more_takes_nothing_away() -> None:
    """The caller that started the computation is given up on (its result is
    never read); the callers that waited still get the answer."""
    shared = SharedComputations()
    gate = _Gate("kept")
    pool = ThreadPoolExecutor(3)
    try:
        abandoned = pool.submit(shared.run, "key", gate)
        assert gate.entered.acquire(timeout=60)
        waiting = [pool.submit(shared.run, "key", gate) for _ in range(2)]
        _until(lambda: shared.waiting() == 2, "two callers should be waiting")
        del abandoned  # nobody reads the first caller's answer
        gate.release.set()
        assert [future.result(timeout=60) for future in waiting] == ["kept", "kept"]
    finally:
        pool.shutdown(wait=True)
    assert gate.calls == 1 and (shared.running(), shared.waiting()) == (0, 0)

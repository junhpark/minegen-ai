"""PR #73 review R3 — ``services/shared_computation.py`` without a mine:
requests that ask the same question at the same time are answered by ONE
computation; nothing is kept once it has ended; whoever waited is handed the
answer or the failure; another question never sees this one.

Follow-up (the second half of this file): DIFFERENT questions take turns — a
bounded number run at a time, in a registry and in a group, in the order of
arrival; too many waiting is refused at once; a caller that goes away is
taken off, and a computation nobody waits for gives its turn up or stops at
its next checkpoint, while one that somebody still waits for goes on.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from minegen.services.shared_computation import (
    ComputationBusyError,
    ComputationCancelledError,
    Interest,
    SharedComputations,
)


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


# --------------------------------------------------------------------------- #
# PR #73 follow-up — turns, limits, and callers that go away
# --------------------------------------------------------------------------- #
class _Stages:
    """A computation of several stages with a checkpoint before each: it says
    which stages it ran and stops where its checkpoint raises."""

    def __init__(self, answer: Any, stages: int = 3) -> None:
        self.answer, self.stages = answer, stages
        self.ran: list[int] = []
        self.entered = threading.Semaphore(0)
        self.go = threading.Event()

    def __call__(self, checkpoint: Any) -> Any:
        self.entered.release()
        assert self.go.wait(60), "the test never let the computation go on"
        for stage in range(self.stages):
            checkpoint()
            self.ran.append(stage)
        return self.answer


def test_different_keys_take_turns_within_the_limit_in_the_order_they_arrived() -> None:
    shared = SharedComputations(limit=1)
    gates = [_Gate(f"answer {n}") for n in range(3)]
    started: list[int] = []

    def numbered(n: int) -> Any:
        def compute() -> Any:
            started.append(n)
            return gates[n]()

        return compute

    with ThreadPoolExecutor(3) as pool:
        asked = []
        for n in range(3):
            asked.append(pool.submit(shared.run, ("question", n), numbered(n)))
            _until(lambda n=n: shared.running() + shared.queued() == n + 1, "it did not arrive")
        assert gates[0].entered.acquire(timeout=60)
        assert (shared.running(), shared.queued(), started) == (1, 2, [0])
        time.sleep(0.2)  # a second one that is not held back is given time to start
        assert started == [0], "two different computations ran at the same time"
        gates[0].release.set()
        assert gates[1].entered.acquire(timeout=60)
        assert (shared.running(), shared.queued(), started) == (1, 1, [0, 1])
        gates[1].release.set()
        gates[2].release.set()
        assert [future.result(timeout=60) for future in asked] == [
            "answer 0",
            "answer 1",
            "answer 2",
        ]
    assert started == [0, 1, 2]
    assert (shared.running(), shared.queued(), shared.waiting()) == (0, 0, 0)


def test_one_at_a_time_in_a_group_and_the_registry_limit_over_all_groups() -> None:
    shared = SharedComputations(limit=2, per_group=1)
    gates = {name: _Gate(name) for name in ("a1", "a2", "b1", "c1")}
    with ThreadPoolExecutor(4) as pool:
        asked = {}
        for name in ("a1", "a2", "b1", "c1"):
            asked[name] = pool.submit(shared.run, name, gates[name], group=name[0])
            arrived = len(asked)
            _until(
                lambda arrived=arrived: shared.running() + shared.queued() == arrived,
                "it did not arrive",
            )
        # a1 runs; a2 is of the same group and waits; b1 takes the second
        # place although it arrived after a2; c1 finds the registry full
        assert gates["a1"].entered.acquire(timeout=60)
        assert gates["b1"].entered.acquire(timeout=60)
        assert (shared.running(), shared.queued()) == (2, 2)
        assert (gates["a2"].calls, gates["c1"].calls) == (0, 0)
        # b1 ends: its place goes to the computation that arrived first and
        # may start — a2 may not (its group is busy), c1 may
        gates["b1"].release.set()
        assert gates["c1"].entered.acquire(timeout=60)
        assert gates["a2"].calls == 0
        gates["a1"].release.set()
        assert gates["a2"].entered.acquire(timeout=60)
        for gate in gates.values():
            gate.release.set()
        assert {name: f.result(timeout=60) for name, f in asked.items()} == {
            name: name for name in gates
        }
    assert (shared.running(), shared.queued()) == (0, 0)


def test_too_many_waiting_is_refused_at_once_and_nothing_is_queued() -> None:
    shared = SharedComputations(limit=1, max_waiting=1)
    running, waiting = _Gate("running"), _Gate("waiting")
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(shared.run, "running", running)
        assert running.entered.acquire(timeout=60)
        second = pool.submit(shared.run, "waiting", waiting)
        _until(lambda: shared.queued() == 1, "the second should wait for its turn")
        refused = _Gate("refused")
        with pytest.raises(ComputationBusyError) as busy:
            shared.run("one too many", refused)
        assert (busy.value.running, busy.value.waiting) == (1, 1)
        assert refused.calls == 0 and shared.queued() == 1
        running.release.set()
        waiting.release.set()
        assert (first.result(timeout=60), second.result(timeout=60)) == ("running", "waiting")
    # … and with nothing waiting it is admitted again
    assert shared.run("one too many", lambda: "now") == "now"


def test_a_question_that_is_already_waiting_is_shared_not_refused() -> None:
    shared = SharedComputations(limit=1, max_waiting=1)
    running, waiting = _Gate("running"), _Gate("waiting")
    with ThreadPoolExecutor(3) as pool:
        first = pool.submit(shared.run, "running", running)
        assert running.entered.acquire(timeout=60)
        second = pool.submit(shared.run, "waiting", waiting)
        _until(lambda: shared.queued() == 1, "the second should wait for its turn")
        third = pool.submit(shared.run, "waiting", waiting)
        _until(lambda: shared.waiting() == 1, "the third should share the second's computation")
        running.release.set()
        waiting.release.set()
        assert [f.result(timeout=60) for f in (first, second, third)] == [
            "running",
            "waiting",
            "waiting",
        ]
    assert waiting.calls == 1


def test_a_waiting_computation_whose_caller_left_gives_its_turn_up_without_computing() -> None:
    shared = SharedComputations(limit=1)
    running, abandoned, next_one = _Gate("running"), _Gate("abandoned"), _Gate("next")
    gone = Interest()
    with ThreadPoolExecutor(3) as pool:
        first = pool.submit(shared.run, "running", running)
        assert running.entered.acquire(timeout=60)
        second = pool.submit(shared.run, "abandoned", abandoned, interest=gone)
        _until(lambda: shared.queued() == 1, "the second should wait for its turn")
        third = pool.submit(shared.run, "next", next_one)
        _until(lambda: shared.queued() == 2, "the third should wait for its turn")
        gone.leave()
        with pytest.raises(ComputationCancelledError):
            second.result(timeout=60)
        assert abandoned.calls == 0 and shared.queued() == 1
        gone.leave()  # saying it twice changes nothing
        running.release.set()
        next_one.release.set()
        assert (first.result(timeout=60), third.result(timeout=60)) == ("running", "next")
    assert abandoned.calls == 0
    assert (shared.running(), shared.queued()) == (0, 0)


def test_a_running_computation_nobody_waits_for_stops_at_its_next_checkpoint() -> None:
    shared = SharedComputations(limit=1)
    staged, after = _Stages("never handed out"), _Gate("after")
    gone = Interest()
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(shared.run, "staged", checked=staged, interest=gone)
        assert staged.entered.acquire(timeout=60)
        second = pool.submit(shared.run, "after", after)
        _until(lambda: shared.queued() == 1, "the second should wait for its turn")
        gone.leave()
        staged.go.set()
        with pytest.raises(ComputationCancelledError):
            first.result(timeout=60)
        # it stopped before its first stage, and its place went to the next
        assert staged.ran == []
        assert after.entered.acquire(timeout=60)
        after.release.set()
        assert second.result(timeout=60) == "after"
    assert (shared.running(), shared.queued()) == (0, 0)


def test_a_computation_somebody_still_waits_for_goes_on_when_the_first_caller_leaves() -> None:
    shared = SharedComputations(limit=1)
    answer = {"endDay": 14248.1}
    staged = _Stages(answer)
    first_caller, second_caller = Interest(), Interest()
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(shared.run, "staged", checked=staged, interest=first_caller)
        assert staged.entered.acquire(timeout=60)
        second = pool.submit(shared.run, "staged", checked=staged, interest=second_caller)
        _until(lambda: shared.waiting() == 1, "the second caller should share the computation")
        first_caller.leave()  # the one whose request started it
        staged.go.set()
        # the computation ran to its end, for the caller that stayed
        assert second.result(timeout=60) is answer
        assert first.result(timeout=60) is answer
    assert staged.ran == [0, 1, 2]
    assert (shared.running(), shared.waiting()) == (0, 0)


def test_a_caller_that_arrives_while_an_abandoned_computation_ends_asks_for_itself() -> None:
    """Everybody left, the computation was told to stop — and before it got
    to its checkpoint somebody asks the same question again. That caller is
    never handed "cancelled": the computation goes on for it, or, if it had
    already stopped, the caller computes for itself."""
    shared = SharedComputations(limit=1)
    staged = _Stages("the answer")
    gone = Interest()
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(shared.run, "staged", checked=staged, interest=gone)
        assert staged.entered.acquire(timeout=60)
        gone.leave()
        late = pool.submit(shared.run, "staged", checked=staged)
        _until(lambda: shared.waiting() == 1 or late.done(), "the late caller should have arrived")
        staged.go.set()
        assert late.result(timeout=60) == "the answer"
        # the first caller's thread ends with the answer nobody of it reads
        assert first.result(timeout=60) == "the answer"
    assert (shared.running(), shared.queued(), shared.waiting()) == (0, 0, 0)


def test_a_caller_that_was_gone_before_it_asked_computes_nothing() -> None:
    shared = SharedComputations()
    gone = Interest()
    gone.leave()
    gate = _Gate("never")
    with pytest.raises(ComputationCancelledError):
        shared.run("question", gate, interest=gone)
    assert gate.calls == 0
    assert (shared.running(), shared.queued()) == (0, 0)


def test_a_failure_frees_the_place_for_the_computation_that_waits() -> None:
    shared = SharedComputations(limit=1)
    failing, waiting = _Gate(failure=RuntimeError("the engine gave up")), _Gate("next")
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(shared.run, "failing", failing)
        assert failing.entered.acquire(timeout=60)
        second = pool.submit(shared.run, "next", waiting)
        _until(lambda: shared.queued() == 1, "the second should wait for its turn")
        failing.release.set()
        with pytest.raises(RuntimeError, match="gave up"):
            first.result(timeout=60)
        assert waiting.entered.acquire(timeout=60)
        waiting.release.set()
        assert second.result(timeout=60) == "next"
    assert (shared.running(), shared.queued()) == (0, 0)


def test_the_limits_are_whole_positive_numbers_and_one_kind_of_computation_is_given() -> None:
    for bad in ({"limit": 0}, {"per_group": 0}, {"max_waiting": -1}):
        with pytest.raises(ValueError):
            SharedComputations(**bad)
    shared = SharedComputations()
    with pytest.raises(TypeError):
        shared.run("question")
    with pytest.raises(TypeError):
        shared.run("question", lambda: 1, checked=lambda checkpoint: 2)
    assert shared.run("question", checked=lambda checkpoint: checkpoint() or "checked") == "checked"

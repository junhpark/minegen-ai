"""A LIMITED path for read-only computations that take seconds: ONE
computation for the requests that ask the same question, a bounded number of
computations at a time, and nothing left behind when a request goes away
(PR #73 review R3 and its follow-up).

The fill-cycle comparison generates a production plan and a timeline in
memory. It was computed once PER REQUEST (review R3), and after identical
requests were made to share one computation, requests for DIFFERENT
alternatives still all entered the engines at the same moment (follow-up:
preparation days 4, 5 and 6 of one mine, three computations at once).

``SharedComputations.run(key, compute)``:

* **the same question is computed once.** The first caller of a ``key``
  computes; every caller that arrives with the same key while it does WAITS
  and is handed the same answer — or the same exception;
* **a bounded number of computations run at a time** — ``limit`` in this
  registry and ``per_group`` of one ``group`` (for a comparison: one per mine,
  two in the process — the size of the design job pool). A computation that
  may not start yet WAITS ITS TURN, in the order of arrival; when
  ``max_waiting`` computations are already waiting, the next is refused at
  once (:class:`ComputationBusyError`) instead of queueing without end;
* **nothing is kept.** The key and the place are released the moment the
  computation ends, whether it answered or failed, BEFORE the waiting callers
  are woken: the next request for it computes again, on what it reads then. A
  failure is retried by asking again; a stale answer cannot be served;
* **a caller that goes away is taken off** (``Interest.leave``, called when
  its client disconnected). While other callers of the same key remain, the
  computation goes on for them — the answer belongs to the computation, not
  to who asked first. When NOBODY is left, a computation that has not started
  gives its turn up without ever computing, and one that is running is told
  to stop: it ends at its next ``checkpoint()``
  (:class:`ComputationCancelledError`) and its place is free for the next.
  A caller that arrives while such a computation is ending is not handed
  its cancellation: it asks again, for itself. A caller that never says it
  left (no ``interest``) is counted as waiting for good;
* the key is everything that makes two requests the same question — for a
  mine that is the store, the scenario, every observed file revision
  (economics included) and the normalized alternative. Requests that differ
  in one of them never see each other's answer.

In memory, per process, and only while a computation runs or waits: no
cache, no worker, no file. ``compute`` must not ask for its own key.
"""

from __future__ import annotations

import itertools
import threading
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from typing import TypeVar, cast

__all__ = [
    "Checkpoint",
    "ComputationBusyError",
    "ComputationCancelledError",
    "Interest",
    "SharedComputations",
]

T = TypeVar("T")

#: what a computation calls between its stages: returns, or raises
#: :class:`ComputationCancelledError` when nobody waits for the answer any more
Checkpoint = Callable[[], None]


class ComputationBusyError(RuntimeError):
    """Too many computations are already waiting for their turn."""

    def __init__(self, running: int, waiting: int) -> None:
        super().__init__(
            f"{running} computation(s) are running and {waiting} more are waiting for their "
            "turn; this one was not queued. Ask again when one of them has ended."
        )
        self.running = running
        self.waiting = waiting


class ComputationCancelledError(RuntimeError):
    """Every caller of the computation went away before it answered."""


class _Entry:
    """One computation: waiting for its turn, or running."""

    def __init__(self, key: Hashable, group: Hashable, order: int) -> None:
        self.key = key
        self.group = group
        self.order = order
        self.future: Future[object] = Future()
        self.started = False
        #: callers that still want the answer
        self.interested = 0
        self.cancelled = threading.Event()

    def checkpoint(self) -> None:
        if self.cancelled.is_set():
            raise ComputationCancelledError("nobody waits for this computation any more")


class Interest:
    """ONE caller's wish for ONE answer. ``leave()`` says the caller is gone
    (its client disconnected); it may be called from any thread, at any time,
    more than once, and before or after the computation ended."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._left = False
        self._registry: SharedComputations | None = None
        self._entry: _Entry | None = None

    @property
    def left(self) -> bool:
        return self._left

    def _bind(self, registry: SharedComputations, entry: _Entry) -> bool:
        """Attach to the computation; False when the caller already left."""
        with self._lock:
            if self._left:
                return False
            self._registry, self._entry = registry, entry
            return True

    def leave(self) -> None:
        with self._lock:
            if self._left:
                return
            self._left = True
            registry, entry = self._registry, self._entry
        if registry is not None and entry is not None:
            registry.caller_left(entry)


class SharedComputations:
    def __init__(
        self,
        *,
        limit: int | None = None,
        per_group: int | None = None,
        max_waiting: int | None = None,
    ) -> None:
        """``limit``: computations running at a time (None: any number);
        ``per_group``: of one group; ``max_waiting``: computations that may
        wait for their turn before the next is refused (None: any number)."""
        for name, value in (("limit", limit), ("per_group", per_group)):
            if value is not None and value < 1:
                raise ValueError(f"{name} must be at least 1, not {value}")
        if max_waiting is not None and max_waiting < 0:
            raise ValueError(f"max_waiting must not be negative, not {max_waiting}")
        self._limit, self._per_group, self._max_waiting = limit, per_group, max_waiting
        self._turn = threading.Condition()
        self._entries: dict[Hashable, _Entry] = {}
        self._order = itertools.count()
        self._sharing = 0

    # -- the one entry point ------------------------------------------------ #
    def run(
        self,
        key: Hashable,
        compute: Callable[[], T] | None = None,
        *,
        group: Hashable = None,
        interest: Interest | None = None,
        checked: Callable[[Checkpoint], T] | None = None,
    ) -> T:
        """The answer of the computation of ``key`` — this caller's own, or
        the one of the caller that is already computing it. ``compute`` takes
        nothing; ``checked`` takes the checkpoint it calls between its stages
        (exactly one of the two is given). ``group`` is what ``per_group``
        counts; ``interest`` is how this caller says it went away."""
        if (compute is None) == (checked is None):
            raise TypeError("give exactly one of compute and checked")
        while True:
            with self._turn:
                entry = self._entries.get(key)
                owner = entry is None
                if entry is None:
                    entry = self._admit_locked(key, group)
                entry.interested += 1
                if not owner:
                    # somebody wants the answer again: a computation that was
                    # told to stop and has not stopped yet goes on
                    entry.cancelled.clear()
                if interest is not None and not interest._bind(self, entry):
                    self._left_locked(entry)  # the caller was gone before it asked
                if not owner:
                    self._sharing += 1
            if owner:
                return self._compute(entry, compute, checked)
            try:
                return cast(T, entry.future.result())
            except ComputationCancelledError:
                # the computation it joined was ending because everybody ELSE
                # had left: that is not this caller's answer — it asks again
                if interest is not None and interest.left:
                    raise
            finally:
                with self._turn:
                    self._sharing -= 1

    def _compute(
        self,
        entry: _Entry,
        compute: Callable[[], T] | None,
        checked: Callable[[Checkpoint], T] | None,
    ) -> T:
        """This caller computes: it waits for its turn — unless nobody is left
        to compute for — computes, releases and hands the answer out."""
        with self._turn:
            while not entry.cancelled.is_set() and entry.order not in self._startable_locked():
                self._turn.wait()
            if entry.cancelled.is_set():
                del self._entries[entry.key]
                self._turn.notify_all()
                gone = ComputationCancelledError(
                    "every caller of this computation went away before it started"
                )
            else:
                entry.started = True
                gone = None
        if gone is not None:
            entry.future.set_exception(gone)
            raise gone
        try:
            answer = (
                checked(entry.checkpoint)
                if checked is not None
                else cast(Callable[[], T], compute)()
            )
        except BaseException as failure:
            self._release(entry)
            entry.future.set_exception(failure)
            raise
        self._release(entry)
        entry.future.set_result(answer)
        return answer

    # -- turns ---------------------------------------------------------------- #
    def _admit_locked(self, key: Hashable, group: Hashable) -> _Entry:
        """A new computation: admitted (to start, or to wait its turn), or
        refused because too many are waiting already."""
        entry = _Entry(key, group, next(self._order))
        if (
            self._max_waiting is not None
            and entry.order not in self._startable_locked(entry)
            and self._waiting_locked() >= self._max_waiting
        ):
            raise ComputationBusyError(self._running_locked(), self._waiting_locked())
        self._entries[key] = entry
        return entry

    def _running_locked(self) -> int:
        return sum(1 for e in self._entries.values() if e.started)

    def _waiting_locked(self) -> int:
        return sum(1 for e in self._entries.values() if not e.started and not e.cancelled.is_set())

    def _startable_locked(self, arriving: _Entry | None = None) -> set[int]:
        """The waiting computations that may start now (their ``order``): the
        free places are handed out in the order of arrival; a computation
        whose group is full is passed over, not waited for."""
        total = 0
        per_group: dict[Hashable, int] = {}
        for e in self._entries.values():
            if e.started:
                total += 1
                per_group[e.group] = per_group.get(e.group, 0) + 1
        waiting = sorted(
            (e for e in self._entries.values() if not e.started and not e.cancelled.is_set()),
            key=lambda e: e.order,
        )
        if arriving is not None:
            waiting.append(arriving)
        may: set[int] = set()
        for e in waiting:
            if self._limit is not None and total >= self._limit:
                break
            if self._per_group is not None and per_group.get(e.group, 0) >= self._per_group:
                continue
            total += 1
            per_group[e.group] = per_group.get(e.group, 0) + 1
            may.add(e.order)
        return may

    def _release(self, entry: _Entry) -> None:
        with self._turn:
            del self._entries[entry.key]
            self._turn.notify_all()

    # -- a caller went away ---------------------------------------------------- #
    def caller_left(self, entry: _Entry) -> None:
        """Called by :class:`Interest`; not for anything else."""
        with self._turn:
            self._left_locked(entry)

    def _left_locked(self, entry: _Entry) -> None:
        if entry.interested > 0:
            entry.interested -= 1
        if entry.interested == 0:
            # nobody is left: a waiting computation gives its turn up, a
            # running one stops at its next checkpoint
            entry.cancelled.set()
            self._turn.notify_all()

    # -- what is going on (tests, diagnostics) --------------------------------- #
    def running(self) -> int:
        """Computations that have started and not ended."""
        with self._turn:
            return self._running_locked()

    def queued(self) -> int:
        """Computations waiting for their turn."""
        with self._turn:
            return self._waiting_locked()

    def waiting(self) -> int:
        """Callers waiting for a computation that is not their own."""
        with self._turn:
            return self._sharing

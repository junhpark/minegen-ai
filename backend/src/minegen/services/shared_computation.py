"""ONE computation for the requests that ask the same question at the same
time (PR #73 review R3).

A read-only projection that takes seconds — the fill-cycle comparison
generates a production plan and a timeline in memory — was computed once PER
REQUEST: two tabs, or a request sent again after its first was given up,
each started the engines for the same answer.

``SharedComputations.run(key, compute)``:

* the first caller of a ``key`` computes; every caller that arrives with the
  same key while it does WAITS and is handed the same answer — or the same
  exception;
* nothing is kept. The key is released the moment the computation ends,
  whether it answered or failed, BEFORE the waiting callers are woken: the
  next request for it computes again, on what it reads then. A failure is
  retried by asking again; a stale answer cannot be served;
* the key is everything that makes two requests the same question — for a
  mine that is the store, the scenario, every observed file revision
  (economics included) and the normalized alternative. Requests that differ
  in one of them never see each other;
* a caller that stops waiting takes nothing away: the answer belongs to the
  computation, not to who asked first. (A request handler is a thread of the
  server; when its client goes away the thread still ends, and its answer
  is simply not read.)

In memory, per process, and only while a computation runs: no cache, no
queue, no worker, no file. ``compute`` must not ask for its own key.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from typing import TypeVar, cast

__all__ = ["SharedComputations"]

T = TypeVar("T")


class SharedComputations:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: dict[Hashable, Future[object]] = {}
        self._waiting = 0

    def run(self, key: Hashable, compute: Callable[[], T]) -> T:
        """The answer of ``compute`` — this caller's own computation, or the
        one of the caller that is already computing ``key``."""
        with self._lock:
            future = self._running.get(key)
            if future is None:
                mine: Future[object] = Future()
                self._running[key] = mine
            else:
                self._waiting += 1
        if future is not None:
            try:
                return cast(T, future.result())
            finally:
                with self._lock:
                    self._waiting -= 1
        try:
            answer = compute()
        except BaseException as failure:
            self._release(key)
            mine.set_exception(failure)
            raise
        self._release(key)
        mine.set_result(answer)
        return answer

    def _release(self, key: Hashable) -> None:
        with self._lock:
            del self._running[key]

    def running(self) -> int:
        """Computations in progress."""
        with self._lock:
            return len(self._running)

    def waiting(self) -> int:
        """Callers waiting for a computation that is not their own."""
        with self._lock:
            return self._waiting

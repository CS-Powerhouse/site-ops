"""Stops a run waiting out every check's timeout on a host that is not answering at all.

A host that accepts a connection and never replies (or drops every packet) cost one run 190 s on 12/10/2026: the
timing samples, then each web check in turn, each waiting its own 10-20 s. After `threshold` straight failures
to one host -- a timeout or a refused or reset connection, never an HTTP status -- further requests to it fail at
once for `cooldown_seconds` since the last real attempt, and any answer at all closes it again.
"""
from __future__ import annotations

import threading
import time
from typing import Callable


class HostBreaker:
    """Per-host count of straight silences, shared by every check of every site in this process."""

    def __init__(self, threshold: int = 3, cooldown_seconds: float = 60.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._threshold = threshold
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: dict[str, tuple[int, float]] = {}

    def is_open(self, host: str) -> bool:
        with self._lock:
            count, last = self._failures.get(host, (0, 0.0))
            if count >= self._threshold and self._clock() - last < self._cooldown:
                return True
            if count >= self._threshold:
                self._failures.pop(host, None)  # cooled down: the next request is a fresh try
            return False

    def record_failure(self, host: str) -> None:
        with self._lock:
            count, _ = self._failures.get(host, (0, 0.0))
            self._failures[host] = (count + 1, self._clock())

    def reset(self) -> None:
        """Forget every host; a test's own state, never called by the app."""
        with self._lock:
            self._failures.clear()

    def record_success(self, host: str) -> None:
        with self._lock:
            self._failures.pop(host, None)


#: One for the process: the same site is checked from several threads and several checks.
PROCESS_BREAKER = HostBreaker()

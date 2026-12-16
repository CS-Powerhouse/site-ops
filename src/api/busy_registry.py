"""One place that says whether this backend is in the middle of work.

WHY. A self-update restart (`self_update.py`) must not cut off work in flight, but
the work lives in many places: background tasks, the standing sweep, the key-page
check, checkout-order reconciliation, portal maintenance, the crawler census and
the request-thread checks that hold a per-site lock. Its busy test used to look
at two of them, so a restart could land in the middle of the rest. Each job now
registers here while it works, and the restart asks this registry alone.
"""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager


class BusyRegistry:
    """Named, re-entrant "I am working" markers, safe across threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: Counter[str] = Counter()

    @contextmanager
    def working(self, name: str) -> Iterator[None]:
        """Mark `name` busy for the duration of the block, however it ends."""
        with self._lock:
            self._active[name] += 1
        try:
            yield
        finally:
            with self._lock:
                self._active[name] -= 1
                if self._active[name] <= 0:
                    del self._active[name]

    def busy_names(self) -> list[str]:
        with self._lock:
            return sorted(self._active)

    def is_busy(self) -> bool:
        with self._lock:
            return bool(self._active)


#: The process-wide registry every job reports to.
busy_registry = BusyRegistry()

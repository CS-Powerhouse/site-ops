"""The one way to change the admin state: load, change and save under the store's lock.

WHY THIS EXISTS. Every piece of state this app keeps between runs -- each
check's interval clock, canary markers, alert state, the issue each alert
opened, acknowledged errors -- lives in one document (`site_ops.admin_state`
since 10/04/2026; `config/admin_data.json` before), and every writer did the
same three steps: load the whole document, change its own key, save it back.
Two writers overlapping lost the first one's change: both load, each changes a
different key, and the second save writes back the first's key as it was
before. The standing sweep, on-demand and deploy-triggered checks, the alert
dispatcher and (from 2026-09-27) the 15-minute key-page check all write it,
several on their own threads.

WHY THE STORE'S LOCK AS WELL AS A THREAD LOCK. The writers are not all in one
process: the deploy tool's deploy runs `manage.py check` as its own process beside
the backend's sweep, and the health dashboard is a third. The store's lock
serializes processes -- a Postgres advisory lock held for one transaction, or a
lock file for the file store (src/site_data/admin_state.py); the thread lock in
front of it serializes one process's threads.

A MUTATOR MAY NOT CALL update_admin_data ITSELF. The inner update would save
first and the outer one would then save its own, older copy over it -- the
same lost update, on one thread. That is refused with NestedUpdateError
rather than left to deadlock or to drop a change quietly.
"""
from __future__ import annotations

import copy
import threading
from collections.abc import Callable
from functools import lru_cache
from typing import Any, TypeVar

from src.config import loader
from src.site_data.backend import active_backend

T = TypeVar("T")


class NestedUpdateError(RuntimeError):
    """update_admin_data was called from inside another update's mutator."""


class AdminDataUpdates:
    """Applies a change to the admin state with no other writer in between."""

    def __init__(self) -> None:
        self._thread_lock = threading.Lock()
        self._inside = threading.local()

    def apply(self, mutator: Callable[[dict[str, Any]], T]) -> T:
        """Load the document, let `mutator` change the dict in place, save it if it
        changed, and return whatever `mutator` returned. A mutator that raises
        leaves the store untouched."""
        if getattr(self._inside, "active", False):
            raise NestedUpdateError("update_admin_data called inside another update; the outer save would undo it")
        # The store is looked up per call: tests point the file store at a temporary file.
        with self._thread_lock, active_backend().admin_state().locked():
            self._inside.active = True
            try:
                data = loader.SiteConfigManager.load_admin_data()
                before = copy.deepcopy(data)
                result = mutator(data)
                if data != before:
                    loader.SiteConfigManager.save_admin_data(data)
                return result
            finally:
                self._inside.active = False


@lru_cache(maxsize=1)
def _updates() -> AdminDataUpdates:
    return AdminDataUpdates()


def update_admin_data(mutator: Callable[[dict[str, Any]], T]) -> T:
    """Change the admin state safely against every other writer; see AdminDataUpdates.apply."""
    return _updates().apply(mutator)

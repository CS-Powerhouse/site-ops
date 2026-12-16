"""Which backend process runs the background schedulers -- at most one.

The standing sweep, the key-page check, the crawler census and the cleanup
loop all start before the server binds its port. On 09/27/2026 two backend
processes started in the same second, and both ran every scheduler: two full
health sweeps went through the same sites in lockstep, gave two different
results one check ID, and the second overwrote the first one's screenshots.
Nothing in-process can see another process, so the claim is a file lock held
for the life of the process; the OS releases it when that process exits,
however it exits.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from filelock import FileLock, Timeout

from src.config.checkout_tree import main_tree_root

logger = logging.getLogger(__name__)

#: How long a starting backend waits for the lease. `runserver` stops the old
#: backend first, and this covers the moment before that process has exited.
DEFAULT_WAIT_SECONDS = 15.0


class BackgroundWorkLease:
    """Holds the one-per-machine right to run this app's background schedulers."""

    def __init__(self, lock_path: Path, wait_seconds: float = DEFAULT_WAIT_SECONDS) -> None:
        self._lock = FileLock(str(lock_path))
        self._wait_seconds = wait_seconds

    @property
    def is_held(self) -> bool:
        return self._lock.is_locked

    def acquire(self) -> bool:
        """True when this process now runs the schedulers; False when another one does."""
        try:
            self._lock.acquire(timeout=self._wait_seconds)
        except Timeout:
            logger.warning(
                "Another Site Ops backend already runs the background schedulers (sweeps, key-page "
                "checks, census, cleanup); this process serves requests only. Two running at once "
                "checks every site twice."
            )
            return False
        return True


def is_main_working_tree(project_root: Path) -> bool:
    """Whether this checkout may run the schedulers at all: only the main tree.

    A linked worktree carries the real site list since it became tracked
   , but its generated ENCRYPTION_KEY decrypts no stored secret,
    so its checks would reach live sites without the canary token -- and every
    locked page they touched would email the operator. The lease alone does not stop
    it, because each checkout has its own `logs/`.
    """
    main_root = os.path.normcase(os.path.abspath(main_tree_root(project_root)))
    return main_root == os.path.normcase(os.path.abspath(project_root))

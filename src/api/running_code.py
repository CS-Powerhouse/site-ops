"""Whether this backend is still running the code its checkout now holds.

WHY THIS EXISTS. On 2026-09-27 the dashboard showed no sites at all. The
backend had been started on 09-24; on 09-26 a commit moved each site's name
out of sites.yaml and into the registry, and the local sites.yaml
was edited to match. The old process still required a name on every site, so
it rejected the whole list -- and nothing said the process was older than the
code beside it. A restart fixed it. This module makes that visible: it notes
the commit the process started on, and reports when the checkout has moved on
since, so the dashboard can say "restart me" instead of looking broken.

WHY THE COMMIT AND NOT FILE TIMES. A commit is how code reaches the tree the
backend runs from; a checkout that touches files without changing them would
otherwise read as stale. Uncommitted edits in progress are deliberately not
counted -- another session's half-written change is not something to restart
onto.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from src.execution.base import BaseExecutor
from src.execution.local import LocalExecutor
from src.execution.shell import is_windows_local, quote_path
from src.logging.logger import logger

#: How long a read of the checkout's commit is reused. The status endpoint is
#: polled; a git process per poll buys nothing a minute-old answer does not.
RECHECK_SECONDS = 60

_GIT_TIMEOUT_SECONDS = 10


class CodeFreshness(Enum):
    CURRENT = "current"
    STALE = "stale"
    UNKNOWN = "unknown"
    #: The tree has no git history (an exported copy): there is nothing to fall behind.
    NOT_A_CHECKOUT = "not_a_checkout"


@dataclass(frozen=True)
class RunningCodeState:
    """One reading: the commit this process loaded against the checkout's now."""

    freshness: CodeFreshness
    loaded_commit: str | None
    checkout_commit: str | None
    restart_command: str
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "freshness": self.freshness.value,
            "loaded_commit": self.loaded_commit,
            "checkout_commit": self.checkout_commit,
            "restart_command": self.restart_command,
            "error": self.error,
        }


class CommitReadError(RuntimeError):
    """The checkout's current commit could not be read."""


class RunningCodeWatch:
    """Records the commit this process started on and reports when the checkout moves past it.

    Built once, at app start-up (`AppFactory.create_app`), because the commit
    read in the constructor *is* the claim about what this process loaded --
    built lazily on the first status request, it would record whatever the
    checkout held at that later moment and report a stale process as current.
    """

    def __init__(
        self,
        project_root: Path,
        executor: BaseExecutor,
        restart_command: str,
        clock: Callable[[], float] = time.monotonic,
        recheck_seconds: float = RECHECK_SECONDS,
    ) -> None:
        self._project_root = project_root
        self._executor = executor
        self._clock = clock
        self._recheck_seconds = recheck_seconds
        self._restart_command = restart_command
        self._reported: set[CodeFreshness] = set()
        self._cached: RunningCodeState | None = None
        self._cached_at = 0.0
        # `.git` is a folder in a checkout and a file in a worktree; neither in an exported copy.
        self._is_checkout = (project_root / ".git").exists()
        try:
            self._loaded_commit: str | None = self._read_commit()
            self._load_error: str | None = None
        except CommitReadError as exc:
            self._loaded_commit = None
            self._load_error = str(exc)

    def state(self) -> RunningCodeState:
        """The current reading, re-read at most once per recheck interval."""
        now = self._clock()
        if self._cached is None or now - self._cached_at >= self._recheck_seconds:
            self._cached = self._read_state()
            self._cached_at = now
            self._report(self._cached)
        return self._cached

    def _read_state(self) -> RunningCodeState:
        if not self._is_checkout:
            return self._state(CodeFreshness.NOT_A_CHECKOUT, None)
        if self._loaded_commit is None:
            return self._state(CodeFreshness.UNKNOWN, None, f"Start-up commit unknown: {self._load_error}")
        try:
            checkout = self._read_commit()
        except CommitReadError as exc:
            return self._state(CodeFreshness.UNKNOWN, None, str(exc))
        freshness = CodeFreshness.CURRENT if checkout == self._loaded_commit else CodeFreshness.STALE
        return self._state(freshness, checkout)

    def _state(self, freshness: CodeFreshness, checkout: str | None, error: str | None = None) -> RunningCodeState:
        return RunningCodeState(freshness, self._loaded_commit, checkout, self._restart_command, error)

    def _read_commit(self) -> str:
        root = quote_path(str(self._project_root), "project root", is_windows_local(self._executor), subject="Site Ops")
        result = self._executor.execute(f"git -C {root} rev-parse HEAD", timeout=_GIT_TIMEOUT_SECONDS)
        commit = result.stdout.strip()
        if not result.success or not commit:
            raise CommitReadError(f"git rev-parse HEAD failed in {self._project_root}: {result.stderr.strip()}")
        return commit

    def _report(self, state: RunningCodeState) -> None:
        """Log each kind of bad reading once per process, not once per poll."""
        quiet = (CodeFreshness.CURRENT, CodeFreshness.NOT_A_CHECKOUT)
        if state.freshness in quiet or state.freshness in self._reported:
            return
        self._reported.add(state.freshness)
        if state.freshness is CodeFreshness.STALE:
            logger.warning(
                f"This backend is running commit {state.loaded_commit[:7]}, but the checkout is now at "
                f"{state.checkout_commit[:7]}. Restart it to load the change: {state.restart_command}"
            )
        else:
            logger.warning(f"Cannot tell whether this backend is running current code: {state.error}")


@lru_cache(maxsize=1)
def running_code_watch() -> RunningCodeWatch:
    """The process's one watch; `create_app` calls this at start-up so it records the start commit."""
    project_root = Path(__file__).resolve().parent.parent.parent
    return RunningCodeWatch(project_root, LocalExecutor(), restart_command_for(project_root, os.environ.get("APP_MODE")))


def restart_command_for(project_root: Path, app_mode: str | None) -> str:
    """The Windows cmd line that restarts this process in place.

    Both verbs stop whatever holds their port before binding. `run.bat` is
    the backend's usual launcher and rebuilds the frontend first, which a
    stale backend usually needs too; it uses relative paths, hence the `cd`.
    """
    launcher = "python manage.py health-dashboard --no-debug" if app_mode == "health-dashboard" else "run.bat"
    return f'cd /d "{project_root}" && {launcher}'

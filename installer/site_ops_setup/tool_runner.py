"""Runs the programs the installer needs (pip, the browser download, `manage.py init`) and keeps their output in a log."""
from __future__ import annotations

import subprocess  # noqa: S404 -- the one module that starts programs; argument lists only, never a shell
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


class ToolFailed(RuntimeError):
    """A program the install depends on did not finish cleanly; the message ends with the tail of its output."""


class ToolRunner:
    """Runs argument lists (never a shell string) from one folder, appending everything they print to one log file."""

    def __init__(self, cwd: Path, log: Path, *, env: Mapping[str, str] | None = None) -> None:
        self._cwd = cwd
        self._log = log
        self._env = dict(env) if env is not None else None

    def run(self, arguments: Sequence[str], *, what: str, timeout: int = 1800) -> str:
        """Run to completion and return the output; raise ToolFailed naming `what` when it exits non-zero."""
        self._log.parent.mkdir(parents=True, exist_ok=True)
        try:
            done = subprocess.run(  # noqa: S603 -- argv list built by this installer, no shell
                list(arguments), cwd=self._cwd, env=self._env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout, check=False,
                creationflags=CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as failure:
            self._append(what, f"could not run: {failure}")
            raise ToolFailed(f"{what} could not run: {failure}") from failure
        output = (done.stdout or "") + (done.stderr or "")
        self._append(what, output)
        if done.returncode != 0:
            tail = " ".join(output.split())[-400:] or "no output"
            raise ToolFailed(f"{what} failed (exit {done.returncode}). Its output ends: {tail} -- the whole of it is in {self._log}")
        return output

    def _append(self, what: str, output: str) -> None:
        with self._log.open("a", encoding="utf-8") as log:
            log.write(f"\n===== {what}\n{output}\n")


def python_version_ok(minimum: tuple[int, int] = (3, 12)) -> bool:
    return sys.version_info[:2] >= minimum

"""sturdykit's `quiet` (no console window, UTF-8 text) with a child's stdin defaulted to the null device.

A process with no console (pythonw.exe, a scheduled task) or one started by a tool that hands it a closed pipe
(git's pre-push hook) can have an invalid stdin handle. A child that inherits it fails to start on Windows with
`[WinError 6] The handle is invalid`, so every local command failed (the pre-push gate, 12/10/2026). Nothing here
reads a child's stdin unless the caller asks for a pipe or passes `input=`, so the default is the null device.

A `timeout` is a real limit: sturdykit stops the whole tree, and gives up on output a grandchild keeps open
(v0.1.1; found here on 12/22/2026).
"""
from __future__ import annotations

import subprocess
from typing import Any

from sturdykit import quiet as _quiet

NO_WINDOW = _quiet.NO_WINDOW
NEW_PROCESS_GROUP = _quiet.NEW_PROCESS_GROUP
stop_and_collect = _quiet.stop_and_collect


def _with_stdin(kwargs: dict[str, Any]) -> dict[str, Any]:
    if kwargs.get("input") is None:  # `input=` makes subprocess open its own pipe, and refuses a stdin beside it
        kwargs.setdefault("stdin", subprocess.DEVNULL)
    return kwargs


def run(args: Any, **kwargs: Any) -> subprocess.CompletedProcess:
    """`sturdykit.quiet.run`, stdin the null device unless the caller says otherwise."""
    return _quiet.run(args, **_with_stdin(kwargs))


def popen(args: Any, **kwargs: Any) -> subprocess.Popen:
    """`sturdykit.quiet.popen`, stdin the null device unless the caller says otherwise."""
    return _quiet.popen(args, **_with_stdin(kwargs))

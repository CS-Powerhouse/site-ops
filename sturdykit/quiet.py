"""Run a child process without giving it a console window.

A process started windowless (a service launcher, `pythonw.exe`, a scheduled
task) has no console to lend, so Windows gives a console child a new,
visible one. `CREATE_NO_WINDOW` suppresses it. Measured from a parent with no console: the unflagged child owned one visible top-level
window, the flagged child none, while *both* allocated conhosts -- so counting
`conhost.exe` cannot answer the question either way.

**Not `DETACHED_PROCESS`.** It sounds like the same thing and does the
opposite: it only says the child must not inherit the parent's console, so
Windows hands it one of its own. The two flags are mutually exclusive.

**A default, not a wrapper.** Every keyword passes straight through; the flag
is or-ed into any `creationflags` the caller already set, so a caller asking
for `NEW_PROCESS_GROUP` keeps it.

**Text output is read as UTF-8 unless the caller says otherwise.** With `text=True` and no `encoding`, Python decodes a child's
output with the Windows code page, which cannot map every byte; one stray byte
killed the reader thread and turned a successful push into a reported failure.
So a text-mode call with no `encoding` gets `encoding="utf-8",
errors="replace"`. A caller that names an encoding keeps it.

    from sturdykit import quiet

    quiet.run(["git", "status"], capture_output=True, text=True)
    quiet.popen(args, creationflags=quiet.NEW_PROCESS_GROUP)

Off Windows both flags are 0, and these are `subprocess.run` and
`subprocess.Popen` with only the encoding default added.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from typing import Any

#: `CREATE_NO_WINDOW`, or 0 off Windows. Spelled numerically because the
#: `subprocess` attribute does not exist on non-Windows Pythons.
NO_WINDOW: int = 0x08000000 if os.name == "nt" else 0

#: `CREATE_NEW_PROCESS_GROUP`, so a Ctrl-C in the caller's terminal does not
#: travel into a detached child.
NEW_PROCESS_GROUP: int = 0x00000200 if os.name == "nt" else 0

_Args = str | bytes | os.PathLike[str] | Sequence[str | bytes | os.PathLike[str]]


def run(args: _Args, **kwargs: Any) -> subprocess.CompletedProcess:
    """`subprocess.run`, with no console window and UTF-8 text output."""
    return subprocess.run(args, **_quiet_kwargs(kwargs))  # noqa: PLW1510 -- `check` passes through from the caller


def popen(args: _Args, **kwargs: Any) -> subprocess.Popen:
    """`subprocess.Popen`, with no console window and UTF-8 text output."""
    return subprocess.Popen(args, **_quiet_kwargs(kwargs))


def _quiet_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """The caller's keywords with the no-window flag or-ed in and the text encoding defaulted."""
    kwargs["creationflags"] = kwargs.get("creationflags", 0) | NO_WINDOW
    if (kwargs.get("text") or kwargs.get("universal_newlines")) and not kwargs.get("encoding"):
        kwargs["encoding"] = "utf-8"
        kwargs.setdefault("errors", "replace")
    return kwargs

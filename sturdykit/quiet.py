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

**A `timeout` given to `run` is a real limit.** `subprocess.run` kills only the
program it started, then waits with no limit for the output pipes to close. On
Windows a grandchild (a shell's command, a build tool's worker) inherits those
pipes and is not killed, so a 2-second limit took as long as the grandchild
lived. `run` stops the whole tree there, and gives up after
`CLOSE_GRACE_SECONDS` on pipes that still do not close. It raises
`subprocess.TimeoutExpired` either way, with whatever output it could collect.

    from sturdykit import quiet

    quiet.run(["git", "status"], capture_output=True, text=True)
    quiet.popen(args, creationflags=quiet.NEW_PROCESS_GROUP)

Off Windows both flags are 0 and only the started program is killed at the
limit; the grace period still bounds the wait.
"""

from __future__ import annotations

import contextlib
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

#: Seconds a stopped program's output may take to close before it is abandoned.
CLOSE_GRACE_SECONDS: float = 5

#: Seconds `taskkill` itself may take.
_STOP_SECONDS = 10

_Args = str | bytes | os.PathLike[str] | Sequence[str | bytes | os.PathLike[str]]


def run(args: _Args, **kwargs: Any) -> subprocess.CompletedProcess:
    """`subprocess.run`, with no console window, UTF-8 text output and a `timeout` that is always honored."""
    timeout = kwargs.pop("timeout", None)
    if timeout is None:
        return subprocess.run(args, **_quiet_kwargs(kwargs))  # noqa: PLW1510 -- `check` passes through from the caller
    return _run_within(args, timeout, **kwargs)


def popen(args: _Args, **kwargs: Any) -> subprocess.Popen:
    """`subprocess.Popen`, with no console window and UTF-8 text output."""
    return subprocess.Popen(args, **_quiet_kwargs(kwargs))


def stop_and_collect(process: subprocess.Popen) -> tuple[Any, Any]:
    """Stop `process` and what it started; what it had printed, or (None, None) when its pipes stay open."""
    if os.name == "nt":
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):  # kill() below is the fallback
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=_STOP_SECONDS, check=False, creationflags=NO_WINDOW,
            )
    process.kill()
    try:
        return process.communicate(timeout=CLOSE_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        return None, None


def _run_within(
    args: _Args,
    timeout: float,
    *,
    input: Any = None,
    capture_output: bool = False,
    check: bool = False,
    **kwargs: Any,
) -> subprocess.CompletedProcess:
    """`subprocess.run` with a limit, refusing the same contradictory arguments it refuses."""
    if input is not None:
        if kwargs.get("stdin") is not None:
            raise ValueError("stdin and input arguments may not both be used.")
        kwargs["stdin"] = subprocess.PIPE
    if capture_output:
        if kwargs.get("stdout") is not None or kwargs.get("stderr") is not None:
            raise ValueError("stdout and stderr arguments may not be used with capture_output.")
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    process = popen(args, **kwargs)
    try:
        out, err = process.communicate(input, timeout=timeout)
    except subprocess.TimeoutExpired:
        out, err = stop_and_collect(process)
        raise subprocess.TimeoutExpired(process.args, timeout, output=out, stderr=err) from None
    except BaseException:
        process.kill()
        raise
    done = subprocess.CompletedProcess(process.args, process.returncode, out, err)
    if check:
        done.check_returncode()
    return done


def _quiet_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """The caller's keywords with the no-window flag or-ed in and the text encoding defaulted."""
    kwargs["creationflags"] = kwargs.get("creationflags", 0) | NO_WINDOW
    if (kwargs.get("text") or kwargs.get("universal_newlines")) and not kwargs.get("encoding"):
        kwargs["encoding"] = "utf-8"
        kwargs.setdefault("errors", "replace")
    return kwargs

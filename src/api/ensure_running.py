r"""Make sure Site Ops is up, without disturbing it if it already is.

WHY THIS EXISTS. 2026-09-06, on Site Ops becoming the deploy tool's quality
assurance partner: if it is not on and is needed, the deploy tool should start
it. Site Ops is a local Flask app, so a deploy that wants a check run against
a live site has to be able to find it, and to start it when it is not there.
The point that matters most for correctness: **a check skipped because a service was not running must not
read as a check that passed.** So the caller needs an answer it can act on --
running, started, or could not start and here is why -- rather than silence.

WHY `runserver` IS NOT THAT COMMAND. It kills whatever holds the port before it
binds (`_kill_process_on_port`), which is right for an operator restarting their
own server and wrong for anything calling speculatively: a deploy that ran it
while Site Ops was already up would kill the running instance, take the health
sweep down with it, and look like it had succeeded. This never kills anything.

HOW "IS IT ALREADY RUNNING" IS ANSWERED. By asking the service what it is, not
by finding something bound to the port. A readiness check that accepts any HTTP
response will happily accept somebody else's server -- that is a standing rule on
this drive and it has already cost a session three failed test runs. `/health`
answers `{"status": "ok", "service": "site-ops"}` (`site-manager` before the
rename, still accepted: `service_identity.py`), and only those answers count.

AND WHY THE LAUNCH LOOKS THE WAY IT DOES. Nothing on this machine pops up a
window. On Windows `DETACHED_PROCESS` sounds like it suppresses one and does the
opposite -- it grants a console application a console of its own -- so
`CREATE_NO_WINDOW` is the flag, and `pythonw.exe` is preferred over `python.exe`
where it exists. The consequence, worth knowing before writing anything that
looks for this process later: it runs as `pythonw.exe`, so anything selecting by
executable name will miss it. Select on the command line instead.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from typing import Iterator, Optional, Tuple

import requests
from filelock import FileLock, Timeout
from src.execution import quiet

from src.api.service_identity import ACCEPTED_SERVICES
from src.config.service_ports import SiteOpsServer, port_or_registry

DEFAULT_HOST = "127.0.0.1"

#: A probe against a local port that is either answering or not. Long enough to
#: survive a busy moment, short enough that a caller is not left waiting on a
#: port nothing is listening to.
PROBE_TIMEOUT = 3

#: How long to wait for a server we just started to answer. A cold start loads
#: the credential store and the whole health stack.
DEFAULT_START_TIMEOUT = 90
#: Extra time a second caller waits for the lock: the first's gate run (minutes).
LAUNCH_LOCK_EXTRA_WAIT = 300
POLL_INTERVAL = 1.0

#: One launch at a time on this machine, whichever checkout or caller asks: the
#: watchdog, a deploy's `ensure-running`, `run.bat`, self-update and self-recovery.
LAUNCH_LOCK_PATH = os.path.join(tempfile.gettempdir(), "site-ops-backend-launch.lock")

ALREADY_RUNNING = "already-running"
STARTED = "started"
FAILED = "failed"


def health_url(host: str = DEFAULT_HOST, port: Optional[int] = None) -> str:
    port = port_or_registry(port, SiteOpsServer.BACKEND)
    return f"http://{host}:{port}/health"


def is_running(host: str = DEFAULT_HOST, port: Optional[int] = None) -> bool:
    """Whether *this* service is answering there -- not whether anything is."""
    try:
        # An empty proxy for both schemes (None is not enough: requests puts the environment's back). A proxy named
        # in the environment or Windows' settings never answers for this machine, so a running backend read as absent
        # and a second one was started against its port.
        res = requests.get(health_url(host, port), timeout=PROBE_TIMEOUT, proxies={"http": "", "https": ""})
    except requests.RequestException:
        return False
    if res.status_code != 200:
        return False
    try:
        return (res.json() or {}).get("service") in ACCEPTED_SERVICES
    except ValueError:
        # Something answered on the port and it was not this. Reported as "not
        # running" rather than as running, which is the safe direction: the
        # caller starts nothing it should not, and the port collision surfaces
        # as a failure to start rather than as a check run against a stranger.
        return False


def port_is_held(host: str = DEFAULT_HOST, port: Optional[int] = None) -> bool:
    """Whether anything accepts a connection on the port, whatever it is."""
    port = port_or_registry(port, SiteOpsServer.BACKEND)
    try:
        with socket.create_connection((host, port), timeout=PROBE_TIMEOUT):
            return True
    except OSError:
        return False


def _interpreter() -> str:
    """`pythonw.exe` where it exists, so no console is created at all."""
    if os.name != "nt":
        return sys.executable
    candidate = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return candidate if os.path.isfile(candidate) else sys.executable


class LaunchInProgress(Exception):
    """Another process on this machine is already launching the backend."""


@contextmanager
def launch_lock(timeout: float) -> Iterator[None]:
    """Hold the machine-wide right to launch the backend, from the check to the answer.

    Two callers used to both see a free port, both run the two-to-three-minute
    gate, and both launch; in the estate the second `runserver` then stopped
    the first one mid-sweep. Raises LaunchInProgress when the lock is not free
    within `timeout` seconds.
    """
    lock = FileLock(LAUNCH_LOCK_PATH)
    try:
        lock.acquire(timeout=timeout)
    except Timeout as e:
        raise LaunchInProgress(
            f"another process has been launching the backend for over {timeout:.0f}s"
        ) from e
    try:
        yield
    finally:
        lock.release()


def launch_detached(project_root: str, host: str, port: int) -> subprocess.Popen:
    """Start the backend detached and windowless. Never waits for it.

    Public because `ensure_running` is not the only caller: `src/health/
    self_recovery.py` uses the exact same launch -- a stuck process
    restarting itself is still "start the backend, windowless" -- rather than
    a second copy of the `CREATE_NO_WINDOW` handling PREFERENCES.md asks for.
    """
    # CREATE_NEW_PROCESS_GROUP so a Ctrl-C in the caller's terminal does not
    # travel into it. `quiet.popen` adds CREATE_NO_WINDOW itself, and is
    # deliberately not DETACHED_PROCESS, which would give this a console of its
    # own -- see that module for why the two are not interchangeable.

    command = [
        _interpreter(), os.path.join(project_root, "manage.py"), "runserver",
        "--host", host, "--port", str(port), "--no-debug",
        # Wait for the port, never take it over: a second launcher must not
        # stop a backend another caller just started. A restarting backend
        # exits by itself, so its successor needs no takeover either.
        "--no-takeover",
    ]
    return quiet.popen(
        command,
        cwd=project_root,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=quiet.NEW_PROCESS_GROUP,
        close_fds=True,
    )


def ensure_browser(project_root: str) -> bool:
    """Make sure the headless browser the health checks launch is on disk.

    On 10/30/2026 every site read degraded because Playwright's browser folder
    was gone while the package was present. `playwright install` is a no-op when
    the matching build exists, so this runs it before every start. Best effort:
    an offline machine must still start the backend, so `ensure_running`
    ignores the answer. True when the browser is (now) on disk; self-recovery
    reads False as "do not restart onto a missing browser, it would loop".
    """
    try:
        done = quiet.run(
            [sys.executable, "-m", "playwright", "install", "chromium-headless-shell"],
            cwd=project_root, capture_output=True, timeout=300,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return getattr(done, "returncode", 0) == 0


def ensure_running(
    project_root: str,
    host: str = DEFAULT_HOST,
    port: Optional[int] = None,
    timeout: int = DEFAULT_START_TIMEOUT,
    bypass_reason: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    """Probe, start if absent, wait until it answers.

    Returns `(outcome, detail)` where outcome is one of ALREADY_RUNNING,
    STARTED or FAILED. Three outcomes rather than a boolean on purpose: a
    caller has to be able to tell "I started it" from "it was there", and both
    from "it is not there and here is why", so that a check it then skips can
    be reported as skipped rather than as passed.
    """
    port = port_or_registry(port, SiteOpsServer.BACKEND)
    if is_running(host, port):
        return ALREADY_RUNNING, None
    try:
        # Held from the check to the answer, so a second caller waits for the
        # first and then finds it running. The wait covers a full gate run.
        with launch_lock(timeout + LAUNCH_LOCK_EXTRA_WAIT):
            return _start_locked(project_root, host, port, timeout, bypass_reason)
    except LaunchInProgress as e:
        return FAILED, f"not starting a second server: {e}"


def _start_locked(project_root: str, host: str, port: int, timeout: int, bypass_reason: Optional[str]) -> Tuple[str, Optional[str]]:
    if is_running(host, port):
        return ALREADY_RUNNING, None  # the caller ahead of us started it
    if port_is_held(host, port):
        # Something holds the port and did not answer /health in time: a busy
        # Site Ops, or another program. Launching a second server beside it is
        # what ran two backends at once on 11/29/2026 (src/api/listen_socket.py).
        return FAILED, (
            f"{host}:{port} is held by something that did not answer {health_url(host, port)} "
            f"within {PROBE_TIMEOUT}s -- a busy Site Ops or another program; not starting a second server"
        )

    # The unit tier passes before anything starts. Run here, in
    # this process, so the wait below times the server's start and not the
    # tests; the runserver this launches then finds the same tree already passed.
    from src.predeploy import gate as predeploy
    try:
        predeploy.predeploy_gate().require("ensure-running", bypass_reason)
    except predeploy.PredeployRefused as refused:
        return FAILED, str(refused)

    # The gate takes minutes; the port is free only if it still is.
    if is_running(host, port):
        return ALREADY_RUNNING, None
    if port_is_held(host, port):
        return FAILED, f"{host}:{port} was taken while the tests ran; not starting a second server"

    ensure_browser(project_root)
    try:
        process = launch_detached(project_root, host, port)
    except OSError as e:
        return FAILED, f"could not launch the server: {e}"

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_running(host, port):
            return STARTED, None
        exit_code = process.poll()
        if exit_code is not None:
            # It died rather than bound. Waiting out the remaining timeout would
            # turn a fast, knowable failure into a slow, mysterious one.
            return FAILED, (
                f"the server exited with status {exit_code} before answering on "
                f"{host}:{port} -- run `python manage.py runserver` by hand to see why"
            )
        time.sleep(POLL_INTERVAL)

    return FAILED, (
        f"the server did not answer on {health_url(host, port)} within {timeout}s; "
        f"it may still be starting, or something else may hold the port"
    )

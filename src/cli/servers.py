"""The two long-running server verbs: `runserver` (the backend) and
`health-dashboard` (the standalone health view).

Moved out of commands.py. What changed in the move is how a
replaced server's helpers are stopped: `runserver` starts a `vite build --watch`
through a shell, and stopping only the process at the top -- whether this
server's own shutdown or the next server killing the port holder -- left the
watcher running. Four were found at once, all writing into the static/ this
server serves. Now each stop takes the whole process tree, and a starting
server first stops any watcher still running for this checkout's frontend.

What a start does around the server is the edition's (`StartupDuties`). The
estate's start takes the port over from whatever holds it and runs its own
helpers. The public edition's does neither: on someone else's machine the
program holding the port is theirs, and the helpers are the estate's tools.
"""

from __future__ import annotations

import logging
import os
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import dotenv

from src.cli.commands import BaseCommand
from src.config.edition import Edition
from src.config.loader import ENV_PATH, PROJECT_ROOT
from src.config.service_ports import SiteOpsServer
from src.execution import get_executor

logger = logging.getLogger(__name__)

FRONTEND_DIR = os.path.join(PROJECT_ROOT, "frontend")
#: The watcher as it appears on a command line: the shell that runs the npm
#: script, and the node process vite runs as. This checkout's frontend only, so
#: a worktree's watcher is never touched.
BUILD_WATCHER_PATTERNS = [f"*{FRONTEND_DIR}*build:watch*", f"*{FRONTEND_DIR}*build --watch*"]


@dataclass(frozen=True)
class StartupDuties:
    """What a server start does besides serving, per edition."""

    #: Stop whatever already listens on the port (a previous Site Ops, as a
    #: rule), rather than refusing to start.
    takes_over_port: bool
    #: Run the estate's Headroom proxy on 8787 and a frontend build watcher.
    starts_helpers: bool

    @classmethod
    def for_edition(cls, edition: Edition) -> StartupDuties:
        return _STARTUP_DUTIES[edition]


_STARTUP_DUTIES = {
    Edition.ESTATE: StartupDuties(takes_over_port=True, starts_helpers=True),
    Edition.PUBLIC: StartupDuties(takes_over_port=False, starts_helpers=False),
}


#: Hosts that only this machine can reach.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def debugger_exposed(host: str, no_debug: bool) -> bool:
    """True, and says why, when debug mode would put Werkzeug's debugger on a non-loopback address.

    Debug is the default, and the debugger runs any Python a visitor types once they have its PIN,
    which the server prints to the console. Bound to the network, that is one PIN away from running
    code on this machine, so a server meant for other machines must say --no-debug.
    """
    if no_debug or host in LOOPBACK_HOSTS:
        return False
    print(f"Refusing to start in debug mode on {host}: the debugger would be reachable from other machines. "
          "Add --no-debug.")
    return True


def _port_in_use(host: str, port: int) -> bool:
    """Whether something already answers on `port` (a wildcard host is asked on loopback)."""
    target = "127.0.0.1" if host in ("", "0.0.0.0") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        return probe.connect_ex((target, port)) == 0


#: How long a start that may not take the port waits for it to come free. A
#: backend that restarts itself (`src/health/self_recovery.py`) launches its
#: successor and then exits, so the successor can find the port held briefly.
PORT_RELEASE_WAIT_SECONDS = 15
_PORT_POLL_SECONDS = 0.5


def _claim_port(duties: StartupDuties, host: str, port: int, no_takeover: bool = False) -> bool:
    """Make the port free to serve on, or say why not. False means do not start.

    `no_takeover` (`--no-takeover`) is for a launcher that is not the operator:
    it waits for the port like the public edition does and never stops what holds it.
    """
    if duties.takes_over_port and not no_takeover:
        _kill_process_on_port(port)
        return True
    deadline = time.monotonic() + PORT_RELEASE_WAIT_SECONDS
    while _port_in_use(host, port) and time.monotonic() < deadline:
        time.sleep(_PORT_POLL_SECONDS)
    if _port_in_use(host, port):
        print(f"Port {port} is already in use by another program, so nothing was started. "
              f"Stop that program, or choose another port with --port.")
        return False
    return True


def _stop_leftover_build_watchers(executor: Any) -> None:
    """Stop every build watcher still running for this frontend, whoever started it."""
    if not hasattr(executor, "stop_processes_matching"):
        return
    stopped = executor.stop_processes_matching(BUILD_WATCHER_PATTERNS)
    if stopped:
        print(f"Stopped {len(stopped)} leftover frontend build watcher process(es).")


def _stop_tree(executor: Any, process: Any, what: str) -> None:
    """Stop a process this server started, with everything it started."""
    print(f"Stopping {what}...")
    try:
        executor.stop_process_tree(process.pid)
    except Exception as e:  # shutdown goes on; the next start sweeps up a survivor
        logger.warning(f"Could not stop {what} (pid {process.pid}): {e}")


def _kill_process_on_port(port: int):
    executor = get_executor()
    if hasattr(executor, "kill_port_process"):
        executor.kill_port_process(port)


class RunServerCommand(BaseCommand):
    """Start the Web Dashboard API server."""

    def execute(self, args: Any) -> int:
        dotenv.load_dotenv(ENV_PATH)
        if not self.resolve_port(args, SiteOpsServer.BACKEND) or debugger_exposed(args.host, args.no_debug):
            return 1
        duties = StartupDuties.for_edition(Edition.from_environment())

        if duties.starts_helpers:
            # Set environment variables for the headroom proxy sticky configuration
            os.environ["GEMINI_API_URL"] = "http://127.0.0.1:8787"
            os.environ["GEMINI_BASE_URL"] = "http://127.0.0.1:8787"

        # Under Flask's Werkzeug reloader (when debug=True), the execution runs twice:
        # first in the parent process, then in the child process.
        # We only clean up processes and start the proxy in the parent process (or if reloader is disabled)
        # to prevent terminating the proxy/reloader on every auto-reload cycle.
        is_reloader_child = os.environ.get("WERKZEUG_RUN_MAIN") == "true"
        proxy_process = None
        frontend_build_process = None
        executor = get_executor()

        if not is_reloader_child and not _claim_port(duties, args.host, args.port, getattr(args, "no_takeover", False)):
            return 1
        if not is_reloader_child and duties.starts_helpers:
            # Clean up whatever still holds the proxy's port
            _kill_process_on_port(8787)

            # Start headroom proxy as a background process via executor abstraction
            try:
                print("Starting Headroom Proxy on port 8787...")
                if hasattr(executor, "start_background_process"):
                    proxy_process = executor.start_background_process(["headroom", "proxy", "--port", "8787"])
                # Give the proxy a brief moment to start up
                time.sleep(0.5)
            except Exception as e:
                print(f"Warning: Failed to start headroom proxy: {e}")

            # This server has no idea the frontend even has source files -- it
            # only ever reads the built ../static bundle vite.config.js writes.
            # Without this, an edit to frontend/src only reaches this server
            # after someone remembers to run `npm run build` by hand, which is
            # how a finished UI change kept showing the previous one here on
            # 2026-09-11. `vite build --watch` keeps that bundle current for
            # as long as this server runs; `--prefix` targets the frontend
            # package without changing this process's own cwd.
            _stop_leftover_build_watchers(executor)
            try:
                print("Starting frontend build watcher...")
                if hasattr(executor, "start_background_process"):
                    frontend_build_process = executor.start_background_process(
                        ["npm", "--prefix", FRONTEND_DIR, "run", "build:watch"]
                    )
            except Exception as e:
                print(f"Warning: Failed to start frontend build watcher: {e}")

        from src.api.app import create_app, serve_app
        from src.api.background_jobs import BackgroundJobs
        debug_mode = not args.no_debug
        print(f"Starting server on {args.host}:{args.port} (debug={debug_mode})...")

        # At most one backend runs the schedulers (src/api/background_lease.py).
        # Held until this process exits. Under the debug reloader only the
        # worker asks: the monitor process starts no schedulers anyway, and
        # holding the lease there would lock the worker out.
        runs_background_work = not debug_mode or is_reloader_child
        from src.api.background_lease import BackgroundWorkLease, is_main_working_tree
        if runs_background_work and not is_main_working_tree(Path(PROJECT_ROOT)):
            print("This is a linked worktree: serving requests only, no sweeps or scheduled checks "
                  "(src/api/background_lease.py, is_main_working_tree).")
            runs_background_work = False
        lease = BackgroundWorkLease(Path(PROJECT_ROOT) / "logs" / "background-work.lock")
        if runs_background_work and lease.acquire():
            # The sweeps and scheduled checks this edition runs. The dashboard
            # process deliberately does not start them -- see the module docstring.
            BackgroundJobs().start(debug=debug_mode)

        try:
            app = create_app()
            serve_app(app, args.host, args.port, debug=debug_mode)
        finally:
            if not is_reloader_child:
                if proxy_process:
                    _stop_tree(executor, proxy_process, "Headroom Proxy")
                if duties.starts_helpers:
                    # Make absolutely sure it's dead
                    _kill_process_on_port(8787)
                if frontend_build_process:
                    _stop_tree(executor, frontend_build_process, "frontend build watcher")

        return 0


class HealthDashboardCommand(BaseCommand):
    """Start a standalone Production Health dashboard on its own port, independent of runserver."""

    def execute(self, args: Any) -> int:
        dotenv.load_dotenv(ENV_PATH)
        if not self.resolve_port(args, SiteOpsServer.HEALTH_DASHBOARD) or debugger_exposed(args.host, args.no_debug):
            return 1

        # Flags this process as the locked-down, read-mostly dashboard via /api/system/mode
        # so the frontend hides Admin/Manage Sites and lands directly on Production Health.
        os.environ["APP_MODE"] = "health-dashboard"

        is_reloader_child = os.environ.get("WERKZEUG_RUN_MAIN") == "true"
        duties = StartupDuties.for_edition(Edition.from_environment())
        if not is_reloader_child and not _claim_port(duties, args.host, args.port):
            return 1

        from src.api.app import create_app, serve_app, start_cleanup_scheduler
        debug_mode = not args.no_debug
        print(f"Starting Production Health dashboard on {args.host}:{args.port} (debug={debug_mode})...")

        start_cleanup_scheduler(debug=debug_mode)

        app = create_app()
        serve_app(app, args.host, args.port, debug=debug_mode)
        return 0

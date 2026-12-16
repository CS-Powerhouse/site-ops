"""The running app: asking whether it is up, starting it without a window, and stopping it."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess  # noqa: S404 -- starts the app's own server process; argument list, no shell
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from pathlib import Path

from site_ops_setup.layout import DEFAULT_PORT, FALLBACK_PORTS, InstallLayout
from site_ops_setup.tool_runner import CREATE_NEW_PROCESS_GROUP, CREATE_NO_WINDOW

#: What `/health` answers for this app; another program on the same port answers something else.
#: `/health` answers `site-ops`; `site-manager` is the name before the rename, still accepted so a
#: running older app is recognized as Site Ops.
HEALTH_SERVICES = ("site-ops", "site-manager")
START_TIMEOUT_SECONDS = 120


#: Talks to this machine directly: urllib otherwise sends even 127.0.0.1 through a proxy set in the environment or
#: Windows' settings, which never answers for it, so a running app looked absent and a start timed out after 120 s.
_LOOPBACK = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # noqa: S310 -- fixed http loopback URLs only


class AppDidNotStart(RuntimeError):
    """The server process exited, or never answered, after it was started."""


class Port:
    """One local TCP port: whether this app answers there, and whether anything does."""

    HOST = "127.0.0.1"

    def __init__(self, number: int) -> None:
        self.number = number

    @property
    def url(self) -> str:
        return f"http://{self.HOST}:{self.number}"

    def has_site_ops(self, timeout: float = 2.0) -> bool:
        try:
            with _LOOPBACK.open(f"{self.url}/health", timeout=timeout) as answer:
                return json.loads(answer.read().decode("utf-8")).get("service") in HEALTH_SERVICES
        except (OSError, ValueError, urllib.error.URLError):
            return False

    def is_held(self, timeout: float = 1.0) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(timeout)
            return probe.connect_ex((self.HOST, self.number)) == 0


class PortChoice:
    """Picks the port an installation serves on and remembers it in the installation's settings file."""

    def __init__(self, layout: InstallLayout) -> None:
        self._layout = layout

    def remembered(self) -> int | None:
        try:
            return int(json.loads(self._layout.settings_file.read_text(encoding="utf-8"))["port"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def choose(self, requested: int | None = None) -> int:
        """The requested port, else the remembered one, else the default, else the first free fallback."""
        wanted = requested or self.remembered() or DEFAULT_PORT
        candidates = [wanted, *FALLBACK_PORTS]
        for number in candidates:
            port = Port(number)
            if port.has_site_ops() or not port.is_held():
                return number
        raise AppDidNotStart(f"no free port found; {wanted} and {FALLBACK_PORTS.start}-{FALLBACK_PORTS.stop - 1} are all in use")

    def remember(self, number: int) -> None:
        self._layout.run_dir.mkdir(parents=True, exist_ok=True)
        self._layout.settings_file.write_text(json.dumps({"port": number}), encoding="utf-8")


class AppProcess:
    """Starts and stops the dashboard server of one installation."""

    def __init__(self, layout: InstallLayout) -> None:
        self._layout = layout
        self._child: subprocess.Popen | None = None
        self._earlier_pid: int | None = None

    @property
    def port(self) -> Port:
        return Port(PortChoice(self._layout).remembered() or DEFAULT_PORT)

    def is_running(self) -> bool:
        return self.port.has_site_ops()

    def is_running_anywhere(self) -> bool:
        """Whether Site Ops answers on its remembered port or on any port it could have chosen.

        For the upgrade and uninstall refusals only: a server started by hand with --port, or after the settings
        file was lost, would otherwise look absent and files would be replaced under it. Launching keeps
        `is_running`, since another installation's server on a nearby port must not be opened as this one.
        """
        if self.port.has_site_ops():
            return True
        others = [number for number in (DEFAULT_PORT, *FALLBACK_PORTS) if number != self.port.number]
        with ThreadPoolExecutor(max_workers=len(others)) as pool:
            return any(pool.map(_answers_quickly, others))

    def start(self) -> int:
        """Start the server detached from this process, with no window, and return its process id."""
        self._layout.server_log.parent.mkdir(parents=True, exist_ok=True)
        self._layout.run_dir.mkdir(parents=True, exist_ok=True)
        with self._layout.server_log.open("ab") as log:
            process = subprocess.Popen(  # noqa: S603 -- argv list from this installation's own paths, no shell
                [str(self._layout.python), str(self._layout.manage_py), "runserver", "--no-debug",
                 "--port", str(self.port.number)],
                cwd=self._layout.root, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                start_new_session=os.name != "nt")
        self._child = process
        self._earlier_pid = self._recorded_pid()
        self._layout.pid_file.write_text(str(process.pid), encoding="utf-8")
        return process.pid

    def wait_until_up(self, pid: int, timeout: float = START_TIMEOUT_SECONDS) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.port.has_site_ops():
                return
            if not self._still_alive(pid):
                if self._earlier_pid is not None and _process_alive(self._earlier_pid):
                    # A second Start lost the port to a server that is still booting: that one is the app,
                    # so its process id is the one Stop must find, not this dead one's.
                    self._layout.pid_file.write_text(str(self._earlier_pid), encoding="utf-8")
                    pid, self._child = self._earlier_pid, None
                    time.sleep(0.5)
                    continue
                raise AppDidNotStart(f"the server stopped right after it started; its log is {self._layout.server_log}")
            time.sleep(0.5)
        raise AppDidNotStart(f"the server did not answer on port {self.port.number} within {int(timeout)} seconds; "
                             f"its log is {self._layout.server_log}")

    def _still_alive(self, pid: int) -> bool:
        # A child this object started is asked directly: a finished one lingers as a zombie to a pid probe.
        if self._child is not None and self._child.pid == pid:
            return self._child.poll() is None
        return _process_alive(pid)

    def stop(self, wait_seconds: float = 20.0) -> bool:
        """Stop the server this installation started. False when it was not running.

        Only the process id written at start is stopped, and only while the app answers on
        its port, so a stale file after a restart of the machine stops nothing.
        """
        pid = self._recorded_pid()
        if pid is None or not self.port.has_site_ops():
            return False
        _terminate(pid)
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline and self.port.has_site_ops():
            time.sleep(0.3)
        self._layout.pid_file.unlink(missing_ok=True)
        return not self.port.has_site_ops()

    def _recorded_pid(self) -> int | None:
        try:
            return int(Path(self._layout.pid_file).read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None


def _answers_quickly(number: int) -> bool:
    """Whether Site Ops answers on `number`; a port nobody listens on is skipped after a short connect, not a full request."""
    port = Port(number)
    return port.is_held(timeout=0.3) and port.has_site_ops(timeout=1.0)


def _process_alive(pid: int) -> bool:
    if sys.platform.startswith("win"):
        done = subprocess.run(  # noqa: S603 -- fixed tasklist argument list
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False,  # noqa: S607
            creationflags=CREATE_NO_WINDOW)
        return str(pid) in done.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _terminate(pid: int) -> None:
    if sys.platform.startswith("win"):
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False,  # noqa: S603, S607
                       creationflags=CREATE_NO_WINDOW)
        return
    os.kill(pid, signal.SIGTERM)

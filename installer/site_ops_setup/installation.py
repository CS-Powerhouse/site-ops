"""Installing, upgrading and removing the app: the ordered steps behind the double-click."""
from __future__ import annotations

import os
import shutil
import time
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from site_ops_setup.app_process import AppProcess, PortChoice
from site_ops_setup.console import Console
from site_ops_setup.dashboard_launch import DashboardLauncher
from site_ops_setup.launchers import Launchers
from site_ops_setup.layout import DATA_FOLDERS, PRODUCT_NAME, InstallLayout
from site_ops_setup.program_files import ProgramFiles
from site_ops_setup.python_environment import PythonEnvironment
from site_ops_setup.tool_runner import ToolFailed, ToolRunner, python_version_ok

MINIMUM_PYTHON = (3, 12)
EXIT_REFUSED_RUNNING = 3
EXIT_FAILED = 1


class InstallRefused(RuntimeError):
    """The installer will not go on, and says why in words a person can act on."""

    def __init__(self, message: str, exit_code: int = EXIT_FAILED) -> None:
        super().__init__(message)
        self.exit_code = exit_code


@dataclass(frozen=True)
class InstallOptions:
    port: int | None = None
    start: bool = True
    open_browser: bool = True
    desktop_shortcut: bool | None = None  # None: ask


class Installer:
    """Installs this release into `layout`, or upgrades what is there, keeping the person's configuration and data."""

    def __init__(self, source: Path, layout: InstallLayout, console: Console, options: InstallOptions,
                 launchers: Launchers | None = None) -> None:
        self._source = source
        self._layout = layout
        self._console = console
        self._options = options
        self._launchers = launchers or Launchers(layout, console)

    def run(self) -> str | None:
        """Install or upgrade. Returns the signed-in dashboard address when it was started, else None."""
        self._check_python()
        upgrading = self._layout.is_installed
        self._refuse_while_running()
        self._console.step(f"{'Upgrading' if upgrading else 'Installing'} {PRODUCT_NAME} in {self._layout.root}")
        self._layout.root.mkdir(parents=True, exist_ok=True)
        self._console.step("Putting the program files in place")
        ProgramFiles(self._source, self._layout.root).install()
        runner = ToolRunner(self._layout.root, self._layout.install_log)
        environment = PythonEnvironment(self._layout, self._console, runner)
        self._console.step("Preparing Python")
        self._guarded(environment.ensure_venv)
        self._guarded(environment.install_packages)
        self._console.step("Preparing the browser")
        self._guarded(environment.install_browser)
        self._console.step("First-time setup" if not upgrading else "Checking your settings")
        self._guarded(environment.initialize)
        PortChoice(self._layout).remember(PortChoice(self._layout).choose(self._options.port))
        self._console.step("Adding the shortcuts")
        add_desktop = self._options.desktop_shortcut
        if add_desktop is None:
            add_desktop = self._console.confirm("Add a Site Ops shortcut to your desktop?")
        self._launchers.write(add_desktop=add_desktop)
        self._console.step("Done")
        self._console.say(f"{PRODUCT_NAME} is {'upgraded' if upgrading else 'installed'}. Your sites and settings were kept." if upgrading
                          else f"{PRODUCT_NAME} is installed.")
        if not self._options.start:
            return None
        return DashboardLauncher(self._layout, self._console, open_browser=self._options.open_browser).launch()

    def _check_python(self) -> None:
        if not python_version_ok(MINIMUM_PYTHON):
            raise InstallRefused(f"Python {MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]} or newer is needed; this is {sys.version.split()[0]}.")

    def _refuse_while_running(self) -> None:
        if AppProcess(self._layout).is_running_anywhere():
            raise InstallRefused(
                f"{PRODUCT_NAME} is running from {self._layout.root}. Close it first (the Start menu has a "
                f"'Stop {PRODUCT_NAME}' entry), then run this installer again. Nothing was changed.", EXIT_REFUSED_RUNNING)

    def _guarded(self, step: Callable[[], None]) -> None:
        try:
            step()
        except ToolFailed as failure:
            raise InstallRefused(str(failure)) from failure


class Uninstaller:
    """Removes the program and keeps the person's data, unless asked to remove that too."""

    def __init__(self, layout: InstallLayout, console: Console, *, remove_data: bool,
                 leftovers: tuple[Path, ...] = (), home_data: Path | None = None) -> None:
        self._layout = layout
        self._console = console
        self._remove_data = remove_data
        self._leftovers = leftovers
        self._home_data = home_data

    def run(self) -> None:
        if AppProcess(self._layout).is_running_anywhere():
            raise InstallRefused(f"{PRODUCT_NAME} is running. Close it first, then uninstall. Nothing was removed.", EXIT_REFUSED_RUNNING)
        if not self._layout.root.is_dir():
            self._console.say(f"{PRODUCT_NAME} is not installed in {self._layout.root}: nothing to remove.")
            return
        step_out_of(self._layout.root)
        kept = [] if self._remove_data else [self._layout.root / name for name in DATA_FOLDERS if (self._layout.root / name).exists()]
        for entry in sorted(self._layout.root.iterdir()):
            if entry in kept:
                continue
            _remove_path(entry)
        for leftover in self._leftovers:
            _remove_path(leftover)
        if self._remove_data and self._home_data is not None:
            shutil.rmtree(self._home_data, ignore_errors=True)
        if kept:
            self._console.say(f"{PRODUCT_NAME} is removed. Your sites, history and settings were left in {self._layout.root}; "
                              "installing again picks them up.")
        else:
            _waiting_for_locks(self._layout.root.rmdir)
            self._console.say(f"{PRODUCT_NAME} and its data are removed.")


def step_out_of(folder: Path) -> None:
    """Move this process's working folder out of `folder`: Windows will not delete a folder a process stands in.

    The Start-menu Uninstall shortcut starts in the install folder, so without this the final removal failed.
    """
    try:
        inside = Path.cwd().resolve().is_relative_to(folder.resolve())
    except OSError:
        inside = True
    if inside:
        os.chdir(folder.resolve().parent)


LOCK_WAIT_SECONDS, LOCK_POLL_SECONDS = 30, 0.5


def _remove_path(path: Path) -> None:
    """Delete a file or folder, waiting a short while for one that is still held (the venv's launcher is released
    only when the process that started this removal has exited; antivirus can hold a file a moment too)."""
    def remove() -> None:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)

    _waiting_for_locks(remove)


def _waiting_for_locks(action: Callable[[], object]) -> None:
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            action()
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(LOCK_POLL_SECONDS)

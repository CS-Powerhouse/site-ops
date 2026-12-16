"""The installer's commands: install, launch, stop, uninstall."""
from __future__ import annotations

import argparse
import shutil
import subprocess  # noqa: S404 -- hands the removal to a copy of this installer; argument list, no shell
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from site_ops_setup.app_process import AppDidNotStart, AppProcess
from site_ops_setup.console import Console
from site_ops_setup.dashboard_launch import DashboardLauncher, TokenUnreadable
from site_ops_setup.installation import EXIT_FAILED, InstallOptions, InstallRefused, Installer, Uninstaller, step_out_of
from site_ops_setup.launchers import Launchers
from site_ops_setup.layout import PRODUCT_NAME, InstallLayout, default_install_root

#: The installer's own folder sits at the top of a release and of an installation; its parent is the program folder.
PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="site_ops_installer", description=f"Install, open, stop or remove {PRODUCT_NAME}.")
    commands = parser.add_subparsers(dest="command", required=True)
    install = commands.add_parser("install", help="install, or upgrade in place keeping your sites and settings")
    install.add_argument("--install-dir", type=Path, help="where to install (default: your per-user programs folder)")
    install.add_argument("--port", type=int, help="the port the dashboard serves on (default 8710, or the next free one)")
    install.add_argument("--yes", action="store_true", help="answer every question with its default")
    install.add_argument("--no-start", action="store_true", help="install without starting the dashboard")
    install.add_argument("--no-browser", action="store_true", help="start the dashboard without opening a browser")
    install.add_argument("--desktop-shortcut", choices=("yes", "no"), help="add a desktop shortcut without asking")
    for name, text in (("launch", "start the dashboard if needed and open it, signed in"),
                       ("stop", "stop the dashboard"), ("uninstall", "remove the program")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--install-dir", type=Path, default=PACKAGE_ROOT)
        if name == "launch":
            sub.add_argument("--no-browser", action="store_true", help="print the signed-in address instead of opening it")
        if name == "uninstall":
            sub.add_argument("--remove-data", action="store_true", help="also remove your sites, history and saved passwords")
            sub.add_argument("--yes", action="store_true")
            sub.add_argument("--from-copy", action="store_true", help=argparse.SUPPRESS)
            sub.add_argument("--cleanup-copy", type=Path, default=None, help=argparse.SUPPRESS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    console = Console(assume_yes=getattr(arguments, "yes", False))
    try:
        return _COMMANDS[arguments.command](arguments, console)
    except InstallRefused as refused:
        console.say(f"\n{refused}")
        return refused.exit_code
    except (AppDidNotStart, TokenUnreadable) as failure:
        console.say(f"\n{failure}")
        return EXIT_FAILED
    finally:
        if _ends_with_a_pause(arguments):
            console.pause_before_closing()


def _ends_with_a_pause(arguments: argparse.Namespace) -> bool:
    """A window opened by double-click stays up until read; the first process of a hand-off leaves that to the second."""
    handing_off = arguments.command == "uninstall" and not arguments.from_copy and _inside_virtual_environment()
    return arguments.command in ("install", "uninstall") and not getattr(arguments, "yes", False) and not handing_off


def _inside_virtual_environment() -> bool:
    return sys.prefix != sys.base_prefix


def _install(arguments: argparse.Namespace, console: Console) -> int:
    layout = InstallLayout((arguments.install_dir or default_install_root()).resolve())
    options = InstallOptions(port=arguments.port, start=not arguments.no_start, open_browser=not arguments.no_browser,
                             desktop_shortcut=None if arguments.desktop_shortcut is None else arguments.desktop_shortcut == "yes")
    address = Installer(PACKAGE_ROOT, layout, console, options, Launchers(layout, console)).run()
    if address and arguments.no_browser:
        console.say(f"Signed-in address: {address}")
    return 0


def _launch(arguments: argparse.Namespace, console: Console) -> int:
    layout = InstallLayout(arguments.install_dir.resolve())
    address = DashboardLauncher(layout, console, open_browser=not arguments.no_browser).launch()
    if arguments.no_browser:
        console.say(address)
    return 0


def _stop(arguments: argparse.Namespace, console: Console) -> int:
    stopped = AppProcess(InstallLayout(arguments.install_dir.resolve())).stop()
    console.say(f"{PRODUCT_NAME} is closed." if stopped else f"{PRODUCT_NAME} was not running.")
    return 0


def _uninstall(arguments: argparse.Namespace, console: Console) -> int:
    layout = InstallLayout(arguments.install_dir.resolve())
    step_out_of(layout.root)  # this process may be the one standing in the folder (the shortcut starts there)
    if not arguments.from_copy and _inside_virtual_environment():
        return _rerun_outside_environment(arguments)
    remove_data = arguments.remove_data or console.confirm(
        "Also remove your sites, history and saved passwords? Choose no to keep them for a later install", default=False)
    try:
        Uninstaller(layout, console, remove_data=remove_data, leftovers=Launchers(layout, console).outside_the_install_folder(),
                    home_data=Path.home() / ".site-ops").run()
    finally:
        if arguments.cleanup_copy is not None:  # this run is the copy: its folder goes with it
            shutil.rmtree(arguments.cleanup_copy, ignore_errors=True)
    return 0


def base_python() -> str:
    """The Python the virtual environment was made from (`sys._base_executable`; there is no public name for it)."""
    return getattr(sys, "_base_executable", "") or sys.executable


def _rerun_outside_environment(arguments: argparse.Namespace) -> int:
    """A program cannot delete the interpreter it runs on, so the removal runs from a copy under the base Python.

    This process does not wait for it. The venv's python.exe is a launcher that stays alive while this process
    does, and it is one of the files the removal must delete, so waiting held it ("Access is denied"). The copy
    inherits this console and output, retries a file that is still locked for a moment, and removes its own
    folder at the end. A caller that reads this process's output still sees the removal's lines, and ends only
    when the copy has, but this exit code only says the copy was started.
    """
    scratch = Path(tempfile.mkdtemp(prefix="site-ops-uninstall-"))
    try:
        shutil.copytree(PACKAGE_ROOT / "installer", scratch / "installer")
        command = [base_python(), str(scratch / "installer" / "site_ops_installer.py"), "uninstall",
                   "--install-dir", str(arguments.install_dir.resolve()), "--from-copy", "--cleanup-copy", str(scratch)]
        command += ["--remove-data"] if arguments.remove_data else []
        command += ["--yes"] if arguments.yes else []
        subprocess.Popen(command)  # noqa: S603 -- argv list of this installer's own paths, no shell
    except BaseException:
        shutil.rmtree(scratch, ignore_errors=True)
        raise
    return 0


_COMMANDS = {"install": _install, "launch": _launch, "stop": _stop, "uninstall": _uninstall}

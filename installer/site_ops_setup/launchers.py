"""The ways a person starts, stops and removes the app afterwards: scripts in the folder and menu shortcuts."""
from __future__ import annotations

import os
import shlex
import stat
import sys
from pathlib import Path

from site_ops_setup.console import Console
from site_ops_setup.layout import LINUX_SLUG, PRODUCT_NAME, InstallLayout
from site_ops_setup.tool_runner import ToolFailed, ToolRunner

START_NAME = f"Start {PRODUCT_NAME}"
STOP_NAME = f"Stop {PRODUCT_NAME}"
UNINSTALL_NAME = f"Uninstall {PRODUCT_NAME}"
#: Windows' shortcut writer, given its values through the environment so no path is ever quoted into code.
_SHORTCUT_SCRIPT = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SO_LINK); "
    "$s.TargetPath = $env:SO_TARGET; $s.Arguments = $env:SO_ARGS; $s.WorkingDirectory = $env:SO_DIR; "
    "$s.Description = $env:SO_TEXT; $s.Save()"
)


_DESKTOP_FOLDER_ID = "B4BFCC3A-DB2C-424C-B029-7FE99A87C641"  # FOLDERID_Desktop


def windows_desktop_folder() -> Path | None:
    """The Desktop folder Windows reports, which OneDrive redirects away from ``~/Desktop``; None when it cannot say."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import ctypes
        import uuid

        guid = (ctypes.c_ubyte * 16)(*uuid.UUID(_DESKTOP_FOLDER_ID).bytes_le)
        answer = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(answer)) != 0:
            return None
        found = Path(answer.value)
        ctypes.windll.ole32.CoTaskMemFree(answer)
        return found
    except (OSError, AttributeError, ValueError, TypeError):
        return None


class Launchers:
    """Writes the start, stop and uninstall entry points for the platform the installer is running on."""

    def __init__(self, layout: InstallLayout, console: Console, *, menu_dir: Path | None = None,
                 desktop_dir: Path | None = None, platform: str | None = None) -> None:
        self._layout = layout
        self._console = console
        self._menu_dir = menu_dir
        self._desktop_dir = desktop_dir
        self._platform = platform or sys.platform

    def outside_the_install_folder(self) -> tuple[Path, ...]:
        """Menu folders and entries the installer put outside the installation, for the uninstaller to remove."""
        if self._platform.startswith("win"):
            return (self._windows_menu(), self._windows_desktop() / f"{START_NAME}.lnk")
        if self._platform == "darwin":
            return ()
        return (self._applications_dir() / f"{LINUX_SLUG}.desktop",)

    def write(self, *, add_desktop: bool) -> list[Path]:
        """Write the entry points; return what was written."""
        if self._platform.startswith("win"):
            return self._write_windows(add_desktop)
        return self._write_posix(add_desktop)

    def _command(self, verb: str) -> list[str]:
        return [str(self._layout.python), str(self._layout.installer_script), verb]

    # -- Windows
    def _write_windows(self, add_desktop: bool) -> list[Path]:
        menu = self._windows_menu()
        menu.mkdir(parents=True, exist_ok=True)
        written = [self._shortcut(menu / f"{START_NAME}.lnk", self._layout.windowless_python, "launch", "Open Site Ops")]
        written.append(self._shortcut(menu / f"{STOP_NAME}.lnk", self._layout.windowless_python, "stop", "Close Site Ops"))
        written.append(self._shortcut(menu / f"{UNINSTALL_NAME}.lnk", self._layout.python, "uninstall", "Remove Site Ops"))
        if add_desktop:
            desktop = self._windows_desktop()
            desktop.mkdir(parents=True, exist_ok=True)
            written.append(self._shortcut(desktop / f"{START_NAME}.lnk", self._layout.windowless_python, "launch", "Open Site Ops"))
        written.append(self._script(f"{START_NAME}.cmd", f'@echo off\r\nstart "" "{self._layout.windowless_python}" "{self._layout.installer_script}" launch\r\n'))
        return written

    def _windows_desktop(self) -> Path:
        """Where the optional desktop shortcut goes, and so where the uninstaller looks for it.

        `SITE_OPS_DESKTOP_DIR` names another folder, for a trial install that must leave the real desktop alone.
        """
        named = os.environ.get("SITE_OPS_DESKTOP_DIR")
        return self._desktop_dir or (Path(named) if named else None) or windows_desktop_folder() or Path.home() / "Desktop"

    def _windows_menu(self) -> Path:
        programs = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        return self._menu_dir or programs / PRODUCT_NAME

    def _shortcut(self, link: Path, target: Path, verb: str, text: str) -> Path:
        env = {**os.environ, "SO_LINK": str(link), "SO_TARGET": str(target),
               "SO_ARGS": f'"{self._layout.installer_script}" {verb}', "SO_DIR": str(self._layout.root), "SO_TEXT": text}
        runner = ToolRunner(self._layout.root, self._layout.install_log, env=env)
        try:
            runner.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SHORTCUT_SCRIPT], what=f"shortcut {link.name}")
        except ToolFailed as failure:
            self._console.say(f"Could not write the shortcut {link.name}: {failure}")
        return link

    # -- macOS and Linux
    def _write_posix(self, add_desktop: bool) -> list[Path]:
        written = []
        for name, verb in ((START_NAME, "launch"), (STOP_NAME, "stop"), (UNINSTALL_NAME, "uninstall")):
            extension = ".command" if self._platform == "darwin" else ".sh"
            body = "#!/bin/sh\nexec " + " ".join(shlex.quote(part) for part in self._command(verb)) + "\n"
            written.append(self._script(f"{name}{extension}", body, executable=True))
        written.append(self._desktop_entry(written[0]))
        return written

    def _desktop_entry(self, start_script: Path) -> Path:
        if self._platform == "darwin":
            return start_script
        applications = self._applications_dir()
        applications.mkdir(parents=True, exist_ok=True)
        entry = applications / f"{LINUX_SLUG}.desktop"
        entry.write_text(f"[Desktop Entry]\nType=Application\nName={PRODUCT_NAME}\nExec=\"{start_script}\"\nTerminal=false\n"
                         "Categories=Network;Utility;\n", encoding="utf-8")
        return entry

    def _applications_dir(self) -> Path:
        return self._menu_dir or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "applications"

    def _script(self, name: str, body: str, *, executable: bool = False) -> Path:
        path = self._layout.root / name
        path.write_bytes(body.encode("utf-8"))
        if executable:
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
        return path


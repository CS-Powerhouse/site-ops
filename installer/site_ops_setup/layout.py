"""Where everything lives inside one installation, and where installations go by default."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

PRODUCT_NAME = "CS Powerhouse Site Ops"
DEFAULT_PORT = 8710
#: Searched, in order, when the default port is held by another program.
FALLBACK_PORTS = range(8720, 8800)
#: What belongs to the person, not the release: an upgrade never overwrites or removes these.
DATA_FOLDERS = ("config", "logs", "screenshots", "backups")
#: The installer's own bookkeeping; kept across upgrades, removed with the program.
RUN_FOLDER = "run"
#: The name of the installation's folder and menu entry where file names are lowercase words (Linux).
LINUX_SLUG = "site-ops"
#: Files inside a data folder that ship with the release and are refreshed on every upgrade.
SHIPPED_EXAMPLE_SUFFIX = ".example"


@dataclass(frozen=True)
class InstallLayout:
    """The folders of one installation. The installation is the program's own folder: `manage.py` sits in `root`."""

    root: Path

    @property
    def venv(self) -> Path:
        return self.root / "venv"

    @property
    def python(self) -> Path:
        windows = self.venv / "Scripts" / "python.exe"
        return windows if windows.is_file() else self.venv / "bin" / "python"

    @property
    def windowless_python(self) -> Path:
        """The interpreter that opens no console window; on a platform without one, the ordinary interpreter."""
        windowless = self.venv / "Scripts" / "pythonw.exe"
        return windowless if windowless.is_file() else self.python

    @property
    def manage_py(self) -> Path:
        return self.root / "manage.py"

    @property
    def installer_script(self) -> Path:
        return self.root / "installer" / "site_ops_installer.py"

    @property
    def run_dir(self) -> Path:
        return self.root / RUN_FOLDER

    @property
    def pid_file(self) -> Path:
        return self.run_dir / "app.pid"

    @property
    def settings_file(self) -> Path:
        return self.run_dir / "app.json"

    @property
    def install_log(self) -> Path:
        return self.root / "logs" / "install.log"

    @property
    def server_log(self) -> Path:
        return self.root / "logs" / "dashboard.log"

    @property
    def env_file(self) -> Path:
        return self.root / "config" / ".env"

    @property
    def is_installed(self) -> bool:
        return self.manage_py.is_file() and self.settings_file.is_file()


def default_install_root(environ: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """Where an installation goes when the person does not choose: the platform's per-user program folder."""
    env = os.environ if environ is None else environ
    kind = platform or sys.platform
    home = Path(env.get("HOME") or env.get("USERPROFILE") or Path.home())
    if kind.startswith("win"):
        return Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local") / PRODUCT_NAME
    if kind == "darwin":
        return home / "Library" / "Application Support" / PRODUCT_NAME
    return Path(env.get("XDG_DATA_HOME") or home / ".local" / "share") / LINUX_SLUG

"""The installation's private Python environment: the virtual environment, its packages, the browser, and `init`."""
from __future__ import annotations

import subprocess  # noqa: S404 -- only to name the error venv raises
import sys
import venv

from site_ops_setup.console import Console
from site_ops_setup.layout import InstallLayout
from site_ops_setup.tool_runner import ToolFailed, ToolRunner

PIP_TIMEOUT_SECONDS = "60"
PIP_RETRIES = "10"

#: The headless browser every page check uses (the user's guide installs the same one).
BROWSER = "chromium-headless-shell"
BROWSER_START_CHECK = ("from playwright.sync_api import sync_playwright\n"
                       "with sync_playwright() as p:\n    p.chromium.launch().close()")


class PythonEnvironment:
    """Builds and refreshes `venv/` from the release's `requirements.txt`; safe to run again on an upgrade."""

    def __init__(self, layout: InstallLayout, console: Console, runner: ToolRunner) -> None:
        self._layout = layout
        self._console = console
        self._runner = runner

    def ensure_venv(self) -> None:
        """Create the environment, or rebuild one that no longer runs (moved folder, Python replaced)."""
        if self._venv_runs():
            self._console.say("The private Python environment is already in place.")
            return
        self._console.say("Creating a private Python environment (nothing else on this computer is touched)...")
        try:
            venv.EnvBuilder(with_pip=True, clear=True).create(self._layout.venv)
        except (subprocess.CalledProcessError, OSError) as failure:
            raise ToolFailed(
                f"Python could not create its private environment in {self._layout.venv} ({failure}). On Debian and Ubuntu "
                "the missing piece is usually the venv package: run `sudo apt install python3-venv`, then run the installer again."
            ) from failure

    def install_packages(self) -> None:
        self._console.say("Downloading and installing the packages Site Ops needs (a few minutes the first time)...")
        # pip's own 15 s read timeout failed a whole install on one slow answer from the package host
        # (12/10/2026): a customer on a slow line needs patience, not a failed first install.
        self._runner.run([str(self._layout.python), "-m", "pip", "install", "--disable-pip-version-check",
                          "--no-input", "--default-timeout", PIP_TIMEOUT_SECONDS, "--retries", PIP_RETRIES,
                          "-r", str(self._layout.root / "requirements.txt")], what="pip install")

    def install_browser(self) -> None:
        """Download the headless browser; on Linux also the system libraries it needs, after asking."""
        self._console.say("Downloading the headless browser the page checks use...")
        arguments = [str(self._layout.python), "-m", "playwright", "install", BROWSER]
        if sys.platform.startswith("linux") and self._console.confirm(
                "Also install the system libraries that browser needs? This runs sudo and asks for your password", default=False):
            arguments.insert(4, "--with-deps")
        self._runner.run(arguments, what="browser download")
        if sys.platform.startswith("linux"):
            self._warn_if_browser_cannot_start()

    def _warn_if_browser_cannot_start(self) -> None:
        """A downloaded browser on a bare Linux has no system libraries and fails on every page check; say so now."""
        try:
            self._runner.run([str(self._layout.python), "-c", BROWSER_START_CHECK], what="browser start", timeout=120)
        except ToolFailed:
            self._console.say(
                "\nThe headless browser was downloaded but cannot start here: this Linux is missing system libraries it needs. "
                "Until they are installed, every page check will report the browser as unavailable. Install them with:\n"
                f"    sudo {self._layout.python} -m playwright install-deps {BROWSER}\n"
                "then restart Site Ops.")

    def initialize(self) -> None:
        """Create `config/.env` (a new encryption key and access token) and the empty site list, unless they exist."""
        self._runner.run([str(self._layout.python), str(self._layout.manage_py), "init"], what="manage.py init")

    def _venv_runs(self) -> bool:
        if not self._layout.python.is_file():
            return False
        try:
            self._runner.run([str(self._layout.python), "-c", "import sys; print(sys.version_info[:2])"], what="venv check")
        except ToolFailed:
            return False
        return True

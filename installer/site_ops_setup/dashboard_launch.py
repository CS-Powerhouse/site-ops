"""Opening the dashboard already signed in, so a person never copies a token."""
from __future__ import annotations

import webbrowser
from urllib.parse import quote

from site_ops_setup.app_process import AppProcess, PortChoice
from site_ops_setup.console import Console
from site_ops_setup.layout import InstallLayout

TOKEN_KEY = "API_TOKEN"  # noqa: S105 -- the name of the setting, not a secret
#: The address fragment the dashboard reads, stores and removes from the address bar (a fragment is never sent to a server).
FRAGMENT_KEY = "token"


class TokenUnreadable(RuntimeError):
    """`config/.env` holds no access token, so the dashboard cannot be signed in."""


class DashboardLauncher:
    """Starts the app when it is not running, then opens the browser on an address that signs it in."""

    def __init__(self, layout: InstallLayout, console: Console, *, open_browser: bool = True) -> None:
        self._layout = layout
        self._console = console
        self._open_browser = open_browser
        self._app = AppProcess(layout)

    def launch(self, requested_port: int | None = None) -> str:
        """Return the signed-in address, after the app answers on it."""
        port = PortChoice(self._layout)
        if not self._app.is_running():
            number = port.choose(requested_port)
            port.remember(number)
            self._console.say("Starting Site Ops...")
            self._app.wait_until_up(self._app.start())
        address = self.signed_in_address()
        if self._open_browser:
            webbrowser.open(address)
        return address

    def signed_in_address(self) -> str:
        return f"{self._app.port.url}/#{FRAGMENT_KEY}={quote(self._token(), safe='')}"

    def _token(self) -> str:
        try:
            lines = self._layout.env_file.read_text(encoding="utf-8").splitlines()
        except OSError as unreadable:
            raise TokenUnreadable(f"{self._layout.env_file} cannot be read: {unreadable.strerror}") from unreadable
        for line in lines:
            name, _, value = line.partition("=")
            token = _dotenv_value(value)
            if name.strip().removeprefix("export ").strip() == TOKEN_KEY and token:
                return token
        raise TokenUnreadable(f"{self._layout.env_file} has no {TOKEN_KEY} line; run the installer again to repair it")


def _dotenv_value(raw: str) -> str:
    """A value the way dotenv reads it: surrounding quotes dropped, an unquoted trailing ``# comment`` ignored."""
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value.split(" #", 1)[0].strip()

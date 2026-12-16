"""`dashboard-token`: print the token the dashboard asks for, so nobody opens `config/.env` to find it.

`init` generates `API_TOKEN` into `config/.env`; the dashboard asks for it once
per browser. This prints that one value alone on stdout (to the person's own
terminal, for a paste), and nothing else there. It never prints a token the API
guard would refuse (src/api/auth.py): an absent one exits 1 and says to run
`init`.
"""
from __future__ import annotations

import argparse
import os
import sys

from src.api.auth import _INSECURE_DEFAULT_TOKEN
from src.cli.commands import BaseCommand

NO_TOKEN = 1


class DashboardTokenCommand(BaseCommand):
    """Prints the dashboard's access token from Site Ops' own settings."""

    def execute(self, args: argparse.Namespace) -> int:
        token = os.getenv("API_TOKEN") or ""
        if not token or token == _INSECURE_DEFAULT_TOKEN:
            print("No dashboard token is set. Run: python manage.py init", file=sys.stderr)
            return NO_TOKEN
        print(token)
        return 0

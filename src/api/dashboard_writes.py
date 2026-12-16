"""What the standalone health dashboard (`manage.py health-dashboard`) lets a request change.

Its `--help` calls it read-only, and its frontend hides the site settings and Admin, but until
11/29/2026 the API behind it accepted every write the full app does: adding and deleting sites,
restoring a settings archive, testing an SSH login. Anyone given its address and token could do
all of that. It now answers reads, and the writes its own pages make: running a site's checks and
acknowledging what they found. Deleting a site's history stays with the full app.
"""
from __future__ import annotations

import os
import re

from flask import Flask, request

from src.api.response import err

DASHBOARD_MODE = "health-dashboard"
_READS = frozenset({"GET", "HEAD", "OPTIONS"})
#: A site's own health routes: run a check, acknowledge an error, accept a visual change.
_HEALTH_WRITE = re.compile(r"^/api/sites/[^/]+/health(?:/(?!purge(?:/|$)).*)?$")


def write_allowed(method: str, path: str) -> bool:
    """True when the health dashboard answers this request."""
    return method.upper() in _READS or bool(_HEALTH_WRITE.match(path))


def guard_dashboard_writes(app: Flask) -> None:
    """In the health dashboard's process, refuse every write its pages do not make."""
    if os.environ.get("APP_MODE") != DASHBOARD_MODE:
        return

    @app.before_request
    def _refuse_writes():
        if not write_allowed(request.method, request.path):
            return err("The health dashboard is read-only: make this change in the full app (runserver).", 403)
        return None

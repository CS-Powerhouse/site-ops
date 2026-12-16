"""Where DreamHost keeps a registered site's HTTPS access and error logs.

The one place that knows the layout, shared by the health check that tails
today's log (`src/health/server_log_check.py`) and the crawler census that
copies whole rotated days (`src/crawler_census/`).

`~/logs/<domain>/https` is a symlink DreamHost maintains into
`/home/_domain_logs/<user>/<domain>/https.<id>/`, and it followed the live
folder when the ids were renumbered on 2026-09-09 (verified 2026-09-24 over
SSH on all five sites). `~/logs/<domain>/http` points at the plain-HTTP
folder, which stopped receiving traffic once every site redirected to HTTPS,
so nothing here reads it.

What rotation looks like inside that folder, verified the same day:
`access.log` is the live file; each rotation renames it to
`access.log.YYYY-MM-DD`, and DreamHost gzips those after about two days.
Rotation happens near midnight server time but not at it -- one file ended at
23:53, the next at 00:44 -- so a file's name is not an exact day boundary.
Roughly eight days are retained.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

ACCESS_LOG_NAME = "access.log"
ERROR_LOG_NAME = "error.log"


@dataclass(frozen=True)
class SiteLogLocation:
    """A site's log domain and the server-side paths derived from it."""

    domain: str

    @property
    def https_dir(self) -> str:
        return f"~/logs/{self.domain}/https"

    @property
    def access_log(self) -> str:
        return f"{self.https_dir}/{ACCESS_LOG_NAME}"

    @property
    def error_log(self) -> str:
        return f"{self.https_dir}/{ERROR_LOG_NAME}"

    def file(self, name: str) -> str:
        return f"{self.https_dir}/{name}"

    @classmethod
    def for_site(cls, site_config: Mapping[str, Any]) -> SiteLogLocation | None:
        """From `static_checks.log_domain` if set, else the health-check URL's host.

        None when neither gives a host -- the site has no log this app can find.
        """
        override = (site_config.get("static_checks") or {}).get("log_domain")
        domain = override or urlparse(site_config.get("health_check_url") or "").hostname
        return cls(domain) if domain else None

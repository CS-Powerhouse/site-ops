"""Fetching one page or one reference, and the verdict on a reference."""

from __future__ import annotations

from typing import Any, Dict, NamedTuple, Optional, Set
from urllib.parse import urlsplit

import requests

from src.config.canary_secret import CanarySecretStore
from src.health.crawl.settings import BOT_WALLED_HOSTS, EXTERNAL_BROKEN_STATUSES, LOCKED_STATUS, USER_AGENT
from src.health.page_lock_check import shows_login_form
from src.health.page_rules import own_reference_is_broken
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests
from src.logging.logger import logger


class _Page(NamedTuple):
    """One page fetch: its HTML when readable, and whether the lock gate refused it."""

    body: Optional[str]
    status_code: Optional[int]
    locked: bool = False


class TargetProber:
    """The part of `LinkCrawlCheck` that asks a server about one URL.

    Relies on the attributes `LinkCrawlCheck.__init__` sets, declared below.
    """

    site_config: Dict[str, Any]
    session: requests.Session
    own_hosts: Set[str]
    known_hosts: Set[str]
    _canary_secrets: Optional[CanarySecretStore]

    @property
    def _http(self) -> SiteRequests:
        """Every request goes through this, never `self.session` directly: it signs a
        request to this site and nothing else -- the crawl also checks every
        external link, and the token must never reach those (site_requests.py).
        Built per use so a test that swaps `session` is honored."""
        return SiteRequests(self.site_config, self._canary_secrets, transport=self.session, user_agent=USER_AGENT,
                            settings=ProbeSettings.for_site(self.site_config))

    def _classify(self, url: str) -> str:
        """`internal`, `estate`, or `external`.

        The middle one is the whole point of knowing the site list. A link from
        one site to a page on another of the operator's sites that 404s is not a stranger's
        broken server -- it is one of the operator's pages linking to another of
        their own pages that no longer exists, and both ends are theirs to fix. Graded
        purely on hostname it read as external, which is the milder verdict.
        """
        host = urlsplit(url).netloc.split("@")[-1].split(":")[0].strip().lower().rstrip(".")
        if host in self.own_hosts:
            return "internal"
        if host in self.known_hosts:
            return "estate"
        return "external"

    def _is_internal(self, url: str) -> bool:
        return self._classify(url) == "internal"

    def _fetch_page(self, url: str) -> _Page:
        try:
            res = self._http.get(url, timeout=PROBE_TIMEOUTS.standard,
                                 allow_redirects=True)
        except requests.RequestException as e:
            logger.debug(f"Crawl could not fetch {url}: {e}")
            return _Page(None, None)
        if res.status_code == LOCKED_STATUS and shows_login_form(res.text):
            return _Page(None, res.status_code, locked=True)
        if res.status_code >= 400:
            return _Page(None, res.status_code)
        if "html" not in (res.headers.get("Content-Type") or "").lower():
            return _Page(None, res.status_code)
        return _Page(res.text, res.status_code)

    def _is_locked(self, url: str) -> bool:
        """Whether `url` answers with the lock gate's login form. A HEAD has no
        body to tell a lock from any other 401, so this costs one GET."""
        try:
            res = self._http.get(url, timeout=PROBE_TIMEOUTS.quick,
                                 allow_redirects=True)
        except requests.RequestException:
            return False
        return res.status_code == LOCKED_STATUS and shows_login_form(res.text)

    @staticmethod
    def _is_bot_walled(url: str) -> bool:
        """Is `url` on a host known to answer scripts with a false 404?"""
        host = (urlsplit(url).hostname or "").lower()
        return any(host == walled or host.endswith("." + walled) for walled in BOT_WALLED_HOSTS)

    def _check_target(self, url: str) -> Dict[str, Any]:
        """One reference, fetched as cheaply as the far end allows."""
        scope = self._classify(url)
        internal = scope == "internal"
        # An estate link is held to the same standard as an internal one: this
        # estate serves that page too, so any 4xx or 5xx on it is a real fault
        # somebody here can fix, not a foreign server's opinion of a crawler.
        ours = scope in ("internal", "estate")
        try:
            res = self._http.head(url, timeout=PROBE_TIMEOUTS.quick,
                                  allow_redirects=True)
            # Plenty of servers refuse HEAD outright while serving GET happily.
            # Treating that as a broken link would be a finding about the
            # method, not about the page.
            # The same goes for a foreign 404/410 on a HEAD: support.google.com
            # answers HEAD with 404 for help pages that serve fine to GET (found
            # 10/01/2026, two YouTube help links reported broken that were not).
            # Only a GET that also says so makes an external link broken. Our
            # own pages are not re-asked: this estate's servers answer HEAD
            # truthfully, and a retry would double the crawl's requests to them.
            if res.status_code in (403, 405, 501) or (
                    not ours and res.status_code in EXTERNAL_BROKEN_STATUSES):
                res = self._http.get(url, timeout=PROBE_TIMEOUTS.quick,
                                     allow_redirects=True, stream=True)
                res.close()
        except requests.RequestException as e:
            return {"url": url, "scope": scope, "internal": internal, "status_code": None,
                    "verdict": "unreachable" if ours else "unverified",
                    "detail": str(e)[:160]}

        code = res.status_code
        if ours and code == LOCKED_STATUS and self._is_locked(url):
            verdict = "locked"
        elif ours:
            verdict = "broken" if own_reference_is_broken(code) else "ok"
        elif code in EXTERNAL_BROKEN_STATUSES and self._is_bot_walled(url):
            verdict = "unverified"
        else:
            verdict = "broken" if code in EXTERNAL_BROKEN_STATUSES else (
                "ok" if code < 400 else "unverified")
        return {"url": url, "scope": scope, "internal": internal,
                "status_code": code, "verdict": verdict}

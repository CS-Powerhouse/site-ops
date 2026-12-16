"""A quick, frequent check of each site's key pages, between the six-hour sweeps.

WHY THIS EXISTS. 2026-09-27: when something serious breaks on a
live site, hear about it sooner. The standing sweep runs every six hours and
opens a browser and SSH per site; a homepage that starts failing at 9:05 was
not noticed until the next sweep. This asks only "does each key page still
answer", with plain HTTP and no browser, often enough to matter.

WHICH PAGES. The homepage, every page a declared form lives on (the forms
manifest the site's deploy publishes, re-read hourly over the read-only SSH
connection rather than every run), and any `static_checks.key_routes` a site
lists in sites.yaml.

NEVER A PASSWORD-LOCKED PAGE (2026-09-27). The lock gate emails a
"gate viewed" notice for a visit to a locked page, so a check that visited
the Program Blueprint every fifteen minutes was mailing the operator about Site
Ops itself. Routes the link crawl last found behind the lock gate are left
out, and a route that answers with the lock form is dropped for an hour --
LOCK_RECHECK_SECONDS -- and then visited once more. It used to be dropped for
the rest of the process, so the Program Blueprint, unlocked on 09/27/2026,
went unchecked until Site Ops restarted. Whether a lock still holds is page_lock_check.py's question.

WHY TWO FAILURES BEFORE A PAGE IS DOWN. One timeout is a network blip as
often as an outage, and alerting on it sends a "down" email and a "recovered"
one fifteen minutes apart for nothing. A page is reported failing only after
`failures_to_alert` misses in a row, and recovers on its first success.

Alerts go through the same HealthAlertDispatcher as the sweep (one email per
transition, keyed `key_page:<route>`), so this adds no second alert path.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests

from src.config.canary_secret import CanarySecretStore
from src.health.page_lock_check import shows_login_form
from src.health.probe_settings import PROBE_TIMEOUTS, TLS_VERIFY_DEFAULT, ProbeSettings
from src.health.site_requests import SiteRequests
from src.logging.logger import logger

USER_AGENT = "site-ops-key-page-check"
FAILURES_TO_ALERT = 2
MANIFEST_REFRESH_SECONDS = 60 * 60
#: How long a route found behind the page lock is left alone before it is
#: visited again, in case it has since been unlocked.
LOCK_RECHECK_SECONDS = 60 * 60
CHECK_NAME = "key_pages"
LOCKED_DETAIL = "behind the page lock"


@dataclass(frozen=True)
class PageVerdict:
    """One request to one page: whether it answered as a working page should."""

    route: str
    ok: bool
    status_code: int | None
    detail: str = ""


class KeyPageProbe:
    """Fetches one page and judges it. Never raises for the page's own failure."""

    def __init__(self, session: requests.Session | None = None, verify_ssl: bool = TLS_VERIFY_DEFAULT,
                 canary_secrets: CanarySecretStore | None = None) -> None:
        self._session = session or requests.Session()
        self._settings = ProbeSettings(verify_tls=verify_ssl)
        self._canary_secrets = canary_secrets

    def check(self, base_url: str, route: str, site_name: str = "") -> PageVerdict:
        url = urljoin(base_url.rstrip("/") + "/", route.lstrip("/"))
        # The one visit a locked key page still gets (see NEVER A
        # PASSWORD-LOCKED PAGE) is signed, so the gate sends no email for it.
        http = SiteRequests({"site_name": site_name, "health_check_url": base_url}, self._canary_secrets,
                            transport=self._session, user_agent=USER_AGENT, settings=self._settings)
        try:
            res = http.get(url, timeout=PROBE_TIMEOUTS.standard)
        except requests.RequestException as exc:
            return PageVerdict(route, False, None, f"no answer: {exc.__class__.__name__}")
        if res.status_code < 400:
            return PageVerdict(route, True, res.status_code)
        if res.status_code == 401 and shows_login_form(res.text):
            return PageVerdict(route, True, res.status_code, LOCKED_DETAIL)
        return PageVerdict(route, False, res.status_code, f"answered {res.status_code}")


class KeyRouteResolver:
    """Which routes count as a site's key pages; form routes cached for an hour per site."""

    def __init__(self, form_routes: Callable[[Mapping[str, Any]], list[str]],
                 locked_routes: Callable[[str, Mapping[str, Any]], list[str]] = lambda site, config: [],
                 clock: Callable[[], float] = time.monotonic,
                 refresh_seconds: float = MANIFEST_REFRESH_SECONDS) -> None:
        self._form_routes = form_routes
        self._locked_routes = locked_routes
        self._clock = clock
        self._refresh_seconds = refresh_seconds
        self._cache: dict[str, tuple[float, list[str]]] = {}

    def routes(self, site_name: str, site_config: Mapping[str, Any]) -> list[str]:
        listed = (site_config.get("static_checks") or {}).get("key_routes") or []
        ordered = ["/", *self._cached_form_routes(site_name, site_config), *listed]
        locked = {_path_of(route) for route in self._locked_routes(site_name, site_config)}
        return [route for route in dict.fromkeys(_path_of(r) for r in ordered) if route not in locked]

    def _cached_form_routes(self, site_name: str, site_config: Mapping[str, Any]) -> list[str]:
        now = self._clock()
        cached = self._cache.get(site_name)
        if cached and now - cached[0] < self._refresh_seconds:
            return cached[1]
        try:
            routes = self._form_routes(site_config)
        except Exception as exc:  # a manifest that cannot be read must not stop the homepage check
            logger.warning(f"Key-page check could not read {site_name}'s form routes: {exc}")
            routes = cached[1] if cached else []
        self._cache[site_name] = (now, routes)
        return routes


class KeyPageWatch:
    """Probes every site's key pages and hands the debounced result to the alert dispatcher."""

    def __init__(self, probe: KeyPageProbe, resolver: KeyRouteResolver, dispatcher: Any,
                 failures_to_alert: int = FAILURES_TO_ALERT,
                 clock: Callable[[], float] = time.monotonic,
                 lock_recheck_seconds: float = LOCK_RECHECK_SECONDS) -> None:
        self._probe = probe
        self._resolver = resolver
        self._dispatcher = dispatcher
        self._failures_to_alert = failures_to_alert
        self._clock = clock
        self._lock_recheck_seconds = lock_recheck_seconds
        self._misses: dict[tuple[str, str], int] = {}
        #: When each route was last found behind the lock gate.
        self._locked: dict[tuple[str, str], float] = {}

    def run_once(self, sites: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        """One pass over every site with a health-check URL; returns each site's report."""
        reports = {}
        for site_name, config in sites.items():
            base_url = config.get("health_check_url")
            if not base_url:
                continue
            now = self._clock()
            routes = [r for r in self._resolver.routes(site_name, config) if not self._still_locked(site_name, r, now)]
            verdicts = [self._probe.check(base_url, route, site_name) for route in routes]
            self._locked.update(((site_name, v.route), now) for v in verdicts if v.detail == LOCKED_DETAIL)
            reports[site_name] = self._report(site_name, verdicts)
            try:
                self._dispatcher.notify(site_name, reports[site_name])
            except Exception as exc:  # one site's alert failing must not stop the others being checked
                logger.error(f"Key-page alert for {site_name} failed: {exc}", exc_info=True)
        return reports

    def _still_locked(self, site_name: str, route: str, now: float) -> bool:
        found_at = self._locked.get((site_name, route))
        return found_at is not None and now - found_at < self._lock_recheck_seconds

    def _report(self, site_name: str, verdicts: list[PageVerdict]) -> dict[str, Any]:
        pages: dict[str, dict[str, Any]] = {}
        reasons = []
        for verdict in verdicts:
            key = (site_name, verdict.route)
            self._misses[key] = 0 if verdict.ok else self._misses.get(key, 0) + 1
            status = self._status(self._misses[key])
            pages[verdict.route] = {"status": status, "status_code": verdict.status_code, "detail": verdict.detail}
            if status == "fail":
                reasons.append(f"{verdict.route} {verdict.detail} ({self._misses[key]} checks in a row)")
        return {"checks": {CHECK_NAME: {"pages": pages}}, "status_reasons": reasons}

    def _status(self, misses: int) -> str:
        if misses == 0:
            return "pass"
        # A first miss is not yet a verdict either way; the dispatcher leaves
        # the page's recorded state alone for anything it cannot judge.
        return "fail" if misses >= self._failures_to_alert else "pending"


def _path_of(route: str) -> str:
    path = urlsplit(route).path if "://" in route else route
    return "/" + path.lstrip("/")

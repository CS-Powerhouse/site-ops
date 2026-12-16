"""Every HTTP request a health check makes to one site, signed as Site Ops's
own -- and only while it is going to that site.

WHY THIS EXISTS. A site's lock gate emails the operator a "gate viewed" alert for
every visit to a locked page, and the relay throttles and reCAPTCHA-checks
every submission. Both let a request carrying `X-Site-Ops-Canary` (the daily
token canary_secret.py computes) through without that, so Site Ops's checks
must carry it or every sweep emails the operator about Site Ops itself (09/27/2026:
the contact-form check fetched the Program Blueprint's page unsigned).

WHY ONLY THE SITE'S OWN HOST. The token is a credential for that site for the
rest of the UTC day. The first version put it on the link crawl's session,
which then sent it to every external site a page links to. So the header is
added per request, only when the URL's host is the site's own (it and its
`www` twin), and redirects are followed here rather than by `requests`, so a
hop that leaves the site goes out without it -- `requests` keeps custom
headers across a cross-host redirect.

THE TRANSPORT is the `requests` module by default, so the suite's
`@patch("requests.get")` still intercepts every call; a check that keeps a
Session (the crawl, the key-page probe) passes that instead.

TLS VERIFICATION is the check's choice: built with `settings`
(`ProbeSettings.for_site`), every request carries the site's `verify` unless
the call names its own; built without, none is sent and `requests` verifies.
probe_settings.py says why both kinds exist and which decision settles them.

tests/unit/test_site_request_guard.py fails any new HTTP call in src/ that does not
come through here or name its reason for not needing to.
"""
from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

import requests

from src.config.canary_secret import CanarySecretStore, installed_trust_header
from src.health.host_breaker import PROCESS_BREAKER, HostBreaker
from src.health.probe_settings import ProbeSettings

USER_AGENT = "site-ops-health-check"
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
MAX_REDIRECTS = 10


def host_variants(url_or_host: str) -> set[str]:
    """A host and its `www` twin, both spellings, lowercased."""
    try:
        netloc = urlsplit(url_or_host).netloc
    except ValueError:  # an unparsable address (``http://[::1``) names no host; it must not stop every site's checks
        return set()
    host = (netloc or url_or_host).split("@")[-1].split(":")[0]
    host = host.strip().lower().rstrip(".")
    if not host:
        return set()
    bare = host[4:] if host.startswith("www.") else host
    return {bare, f"www.{bare}"}


class SiteRequests:
    """GET, HEAD and POST for one site's checks; see the module docstring."""

    def __init__(self, site_config: dict[str, Any], canary_secrets: CanarySecretStore | None = None,
                 transport: Any = None, user_agent: str = USER_AGENT,
                 trust_headers: Callable[[str], dict[str, str]] | None = None,
                 settings: ProbeSettings | None = None, breaker: HostBreaker | None = None) -> None:
        self.site_name = site_config.get("site_name") or ""
        self.own_hosts = host_variants(site_config.get("health_check_url") or "")
        self._transport = transport or requests
        self._user_agent = user_agent
        self._trust_headers = trust_headers or (lambda site: installed_trust_header(site, canary_secrets))
        self._settings = settings
        self._breaker = breaker or PROCESS_BREAKER

    def get(self, url: str, **kwargs: Any) -> Any:
        return self._send("get", url, kwargs.pop("allow_redirects", True), **kwargs)

    def head(self, url: str, **kwargs: Any) -> Any:
        return self._send("head", url, kwargs.pop("allow_redirects", False), **kwargs)

    def post(self, url: str, **kwargs: Any) -> Any:
        return self._send("post", url, kwargs.pop("allow_redirects", True), **kwargs)

    def is_own(self, url: str) -> bool:
        """Whether `url` is an absolute https address on this site's own host.

        Plain http is never signed: the token would cross the wire in the clear
        and pass a site's reCAPTCHA and throttle for the rest of the UTC day."""
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        return parts.scheme == "https" and host in self.own_hosts

    def headers_for(self, url: str, headers: dict[str, str] | None = None) -> dict[str, str]:
        """`headers` plus a user agent, and the signed header only if `url` is this site's."""
        merged = {"User-Agent": self._user_agent, **(headers or {})}
        if self.is_own(url):
            merged.update(self._trust_headers(self.site_name))
        return merged

    def _send(self, method: str, url: str, follow: bool, headers: dict[str, str] | None = None,
              **kwargs: Any) -> Any:
        if self._settings is not None:
            kwargs.setdefault("verify", self._settings.verify_tls)
        send = getattr(self._transport, method)
        response = self._guarded(send, url, headers_for=lambda target: self.headers_for(target, headers), **kwargs)
        for _ in range(MAX_REDIRECTS if follow else 0):
            location = self._redirect_location(response)
            if location is None:
                break
            url = urljoin(url, location)
            if response.status_code == 303 or (method == "post" and response.status_code in (301, 302)):
                method, send = "get", self._transport.get
                kwargs.pop("data", None)
                kwargs.pop("json", None)
            response = self._guarded(send, url, headers_for=lambda target: self.headers_for(target, headers), **kwargs)
        if follow and self._redirect_location(response) is not None:
            # Still being sent on after the cap: a loop, not an answer. Returning the
            # last 3xx read as "up" to every caller that treats < 400 as healthy.
            raise requests.TooManyRedirects(f"more than {MAX_REDIRECTS} redirects from {url}", response=response)
        return response

    def _guarded(self, send: Callable[..., Any], url: str, headers_for: Callable[[str], dict[str, str]],
                 **kwargs: Any) -> Any:
        """One request, with this site's own host under the breaker (see host_breaker.py)."""
        host = (urlsplit(url).hostname or "").rstrip(".").lower()
        watched = host in self.own_hosts
        if watched and self._breaker.is_open(host):
            raise requests.exceptions.ConnectionError(
                f"{host} has not answered the last few requests; not trying again for a minute")
        try:
            answer = send(url, headers=headers_for(url), allow_redirects=False, **kwargs)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if watched:
                self._breaker.record_failure(host)
            raise
        if watched:
            self._breaker.record_success(host)
        return answer

    @staticmethod
    def _redirect_location(response: Any) -> str | None:
        status = getattr(response, "status_code", None)
        if not isinstance(status, int) or status not in REDIRECT_STATUSES:
            return None
        location = (getattr(response, "headers", None) or {}).get("Location")
        return location if isinstance(location, str) and location else None

"""What the live site says about a URL its access log recorded as missing."""

from typing import Any, Dict, Optional
from urllib.parse import urljoin

import requests

from src.health.probe_settings import PROBE_TIMEOUTS
from src.health.site_requests import SiteRequests


class LiveLinkEvidence:
    """What the live site says about a missing URL: whether each referring page
    really links to it, and whether each path is still missing. Every request
    goes through SiteRequests, so this site's own pages are fetched signed and
    a referrer on someone else's site is not (site_requests.py)."""

    def __init__(self, site_config: Dict[str, Any]) -> None:
        self._http = SiteRequests(site_config)
        self._base_url = site_config.get("health_check_url") or ""

    def referrer_pages(self, referrers) -> Dict[str, Optional[str]]:
        """Each referring page's HTML, or None where it is not live.

        The body, not just the status, because a referrer header is set by the
        client rather than by the page: a feed reader requesting `/post/feed` sends
        the homepage as referrer without the homepage linking anywhere near it. Only
        the HTML settles whether a link actually exists.

        A page that cannot be fetched is None, so an outbound failure downgrades a
        finding to "reported" rather than inventing an alarm.
        """
        pages = {}
        for url in referrers:
            try:
                res = self._http.get(url, timeout=PROBE_TIMEOUTS.standard, allow_redirects=False)
                pages[url] = res.text if res.status_code == 200 else None
            except requests.RequestException:
                pages[url] = None
        return pages

    def path_statuses(self, paths) -> Dict[str, Optional[int]]:
        """Ask the site whether each path is still missing.

        HEAD, not GET: the status is the whole answer and a page body can be
        megabytes. A request that fails returns None, which the classifier reads as
        "still broken" -- not being able to confirm a fix is not evidence of one.
        """
        out = {}
        for path in paths:
            try:
                res = self._http.head(urljoin(self._base_url, path), timeout=PROBE_TIMEOUTS.standard, allow_redirects=True)
                out[path] = res.status_code
            except requests.RequestException:
                out[path] = None
        return out

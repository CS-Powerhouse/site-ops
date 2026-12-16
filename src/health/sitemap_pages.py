"""Every page a site's sitemaps list, following a sitemap index one level at a time.

WHY ITS OWN MODULE. The preview-vs-live comparison walked the sitemaps inline
to get its page list, and the guarded-booking check needs the same list. One
walk, two callers: the comparison asks with its preview header, the booking
check asks plain. `sitemap_check.py` keeps discovery (robots.txt's `Sitemap:`
lines) and the hygiene checks; this only turns what it discovered into pages.

A sitemap that cannot be fetched, answers anything but 200 or is not XML raises
`SitemapUnreadable` with a message naming it, so a caller can say "could not
look" rather than reporting an empty list as nothing to look at.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any, Callable, Dict, List

import requests

from src.health.probe_settings import PROBE_TIMEOUTS
from src.health.sitemap_check import child_locations, is_sitemap_index

__all__ = ["SitemapPages", "SitemapUnreadable"]


class SitemapUnreadable(Exception):
    """A sitemap could not be fetched or parsed; the message says which and why."""


class SitemapPages:
    """Lists every page URL a site's sitemaps name, in the order they name them."""

    def __init__(self, http: Any, discover: Callable[[], List[str]], timeout: int = PROBE_TIMEOUTS.patient) -> None:
        """`http` is the site's SiteRequests (or a fake); `discover` returns the sitemap URLs to start from."""
        self._http = http
        self._discover = discover
        self._timeout = timeout

    def list_pages(self, headers: Dict[str, str] | None = None, slot: str = "live") -> List[str]:
        """Every page, de-duplicated; `slot` only names the copy in an error message."""
        pending = list(self._discover())
        seen: set[str] = set()
        pages: List[str] = []
        while pending:
            url = pending.pop(0)
            if url in seen:
                continue
            seen.add(url)
            root = self._fetch_xml(url, headers or {}, slot)
            if is_sitemap_index(root):
                pending.extend(child_locations(root, "sitemap"))
            else:
                pages.extend(page for page in child_locations(root, "url") if page not in pages)
        return pages

    def _fetch_xml(self, url: str, headers: Dict[str, str], slot: str) -> ET.Element:
        try:
            response = self._http.get(url, headers=headers, timeout=self._timeout)
        except requests.exceptions.RequestException as exc:
            raise SitemapUnreadable(f"could not fetch the {slot} sitemap {url}: {exc}") from exc
        if response.status_code != 200:
            raise SitemapUnreadable(f"the {slot} sitemap {url} answered {response.status_code}")
        try:
            return ET.fromstring(response.content)
        except ET.ParseError as exc:
            raise SitemapUnreadable(f"the {slot} sitemap {url} is not valid XML: {exc}") from exc

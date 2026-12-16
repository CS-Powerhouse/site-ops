"""Reading a page's HTML into the references it makes, and making each one absolute."""

from __future__ import annotations

from html.parser import HTMLParser
from typing import List, Optional, Tuple
from urllib.parse import urldefrag, urljoin, urlsplit

from src.health.crawl.settings import SKIP_PREFIXES


class _LinkParser(HTMLParser):
    """Every fetchable reference on a page, and which of them are navigable.

    Navigable links (an `<a href>` to a page on this site) are what the crawl
    follows; everything else -- images, stylesheets, scripts, media -- is
    checked but never walked into, because a stylesheet has no links to offer
    and fetching one as a page would waste a request per asset.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: List[str] = []
        self.resources: List[str] = []

    def _add_srcset(self, value: str) -> None:
        # "a.webp 1x, b.webp 2x" -- the descriptor after each URL is not part
        # of it, and a naive split would request "a.webp 1x" and get a 404 that
        # says more about this parser than about the site.
        for candidate in value.split(","):
            url = candidate.strip().split()[0] if candidate.strip() else ""
            if url:
                self.resources.append(url)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attributes = {k.lower(): (v or "") for k, v in attrs}
        if tag == "a":
            href = attributes.get("href", "").strip()
            if href:
                self.anchors.append(href)
            return
        if tag == "link":
            # Only the ones that fetch something. `rel=preconnect` and friends
            # name an origin rather than a file.
            rel = attributes.get("rel", "").lower()
            if any(r in rel for r in ("stylesheet", "icon", "manifest", "preload")):
                href = attributes.get("href", "").strip()
                if href:
                    self.resources.append(href)
            return
        for attr in ("src", "poster"):
            value = attributes.get(attr, "").strip()
            if value:
                self.resources.append(value)
        srcset = attributes.get("srcset", "").strip()
        if srcset:
            self._add_srcset(srcset)


def _normalise(base: str, reference: str) -> Optional[str]:
    reference = reference.strip()
    if not reference or reference.lower().startswith(SKIP_PREFIXES):
        return None
    absolute, _fragment = urldefrag(urljoin(base, reference))
    scheme = urlsplit(absolute).scheme
    # Anything that is not plain web traffic cannot be checked with a request,
    # and reporting it as unreachable would be this check's fault, not the
    # site's.
    return absolute if scheme in ("http", "https") else None

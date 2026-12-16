"""Walking a site page by page and collecting every reference it makes."""

from __future__ import annotations

from typing import Any, Dict, List, Set

from src.health.crawl.links import _LinkParser, _normalise
from src.health.crawl.settings import ADSENSE_MARKERS, MAX_PAGES, MAX_TARGETS
from src.logging.logger import logger


class SiteWalker:
    """The part of `LinkCrawlCheck` that walks the site from its home page.

    Relies on `base_url` and `forbid_ads`, and on `TargetProber`'s `_fetch_page`
    and `_is_internal`.
    """

    base_url: str
    forbid_ads: bool

    def _crawl(self) -> Dict[str, Any]:
        seen_pages: Set[str] = set()
        queue: List[str] = [self.base_url + "/"]
        # target -> the first page it was referenced from, so a finding says
        # where to go and fix it rather than only what is broken.
        targets: Dict[str, str] = {}
        pages_crawled = 0
        unreadable_pages: List[Dict[str, Any]] = []
        locked_pages: Set[str] = set()
        ad_pages: List[str] = []

        while queue and pages_crawled < MAX_PAGES:
            page_url = queue.pop(0)
            if page_url in seen_pages:
                continue
            seen_pages.add(page_url)

            body, code, locked = self._fetch_page(page_url)
            if locked:
                locked_pages.add(page_url)
                continue
            if body is None:
                if code is not None and code >= 400:
                    unreadable_pages.append({"url": page_url, "status_code": code})
                continue
            pages_crawled += 1
            if self.forbid_ads and ADSENSE_MARKERS.search(body):
                ad_pages.append(page_url)

            parser = _LinkParser()
            try:
                parser.feed(body)
            except Exception as e:  # a malformed document is the site's problem to report, not a crash
                logger.debug(f"Crawl could not parse {page_url}: {e}")
                continue

            for reference in parser.anchors + parser.resources:
                target = _normalise(page_url, reference)
                if not target or target in targets:
                    continue
                if len(targets) >= MAX_TARGETS:
                    break
                targets[target] = page_url

            for reference in parser.anchors:
                target = _normalise(page_url, reference)
                if target and self._is_internal(target) and target not in seen_pages:
                    queue.append(target)

        return {
            "pages_crawled": pages_crawled,
            "pages_unreadable": unreadable_pages,
            "locked_pages": locked_pages,
            "ad_pages": ad_pages,
            "targets": targets,
            "hit_page_cap": pages_crawled >= MAX_PAGES,
            "hit_target_cap": len(targets) >= MAX_TARGETS,
        }

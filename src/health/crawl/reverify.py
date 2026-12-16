"""Dropping a reused crawl's broken-link findings that are no longer true."""

from __future__ import annotations

from typing import Any, Dict, Optional, Set

from src.health.crawl.links import _LinkParser, _normalise
from src.logging.logger import logger


class StaleFindingFilter:
    """The part of `LinkCrawlCheck` that re-checks cached findings before reuse.

    Relies on `TargetProber`'s `_fetch_page` and `_check_target`.
    """

    def _still_linked(self, found_on: str, target: str, cache: Dict[str, Optional[Set[str]]]) -> bool:
        """Whether `found_on` still references `target`, checked right now.

        Cached per source page within one call to `_drop_stale_broken_links`
        so several broken links reported from the same page cost one fetch,
        not one each. `None` in the cache means the page could not be
        re-fetched or parsed just now -- treated as "still linked", because a
        transient failure to re-check is not evidence the link was removed,
        and the fault this guards against was a false positive, not about hiding a real
        one behind a network blip.
        """
        if found_on not in cache:
            body = self._fetch_page(found_on).body
            if body is None:
                cache[found_on] = None
            else:
                parser = _LinkParser()
                try:
                    parser.feed(body)
                except Exception as e:
                    logger.debug(f"Re-verify could not parse {found_on}: {e}")
                    cache[found_on] = None
                else:
                    refs = parser.anchors + parser.resources
                    cache[found_on] = {_normalise(found_on, r) for r in refs}
        current = cache[found_on]
        return current is None or target in current

    def _target_still_broken(self, url: str, cache: Dict[str, bool]) -> bool:
        """Whether `url` itself still fails, checked right now.

        `_still_linked` only confirms the source page still references the
        target -- it says nothing about whether the target has since been
        fixed. A crawl's broken-link findings can be reused for up to
        `interval_hours`, and without this, a link that started failing at
        crawl time but was fixed minutes later (on this site, or on another
        property in this estate the source page owner does not control) kept
        being reported as broken for the rest of that window. Confirmed live
        on 2026-09-07: one site linked to a page on another of the operator's
        sites that 404'd when crawled, and that site was fixed a few hours later, but
        the cached finding was still being surfaced because the source page
        still contained the same href. Cached per target within one call so
        several stale findings sharing a target cost one fetch, not one each.
        """
        if url not in cache:
            cache[url] = self._check_target(url)["verdict"] in ("broken", "unreachable")
        return cache[url]

    def _drop_stale_broken_links(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """Before a cached crawl's broken-link findings are reused, confirm
        the source page still contains each link, and that the link itself is
        still broken.

        A crawl can be reused for up to `interval_hours` (24h by default), and
        without the first check, a link fixed an hour after the crawl kept
        being reported for the rest of that window -- which is exactly what
        was once reported: a page that no longer linked to a dead
        URL on another site was still being cited for it. Without the second
        check, the mirror case slips through: the source page still links to
        it, but the *target* has since been fixed. Re-crawling the whole site
        on every request would defeat the point of the interval, so this only
        re-fetches the specific pages a broken link was found on, plus the
        broken targets themselves -- cheap next to a full crawl, and precise
        about what it's confirming.
        """
        link_cache: Dict[str, Optional[Set[str]]] = {}
        target_cache: Dict[str, bool] = {}
        fresh = dict(result)
        changed = False
        for key in ("broken_internal", "broken_estate", "broken_external"):
            entries = fresh.get(key) or []
            kept = [
                e for e in entries
                if (not e.get("found_on") or self._still_linked(e["found_on"], e["url"], link_cache))
                and self._target_still_broken(e["url"], target_cache)
            ]
            if len(kept) != len(entries):
                changed = True
            fresh[key] = kept
        if changed:
            # The cached status may no longer hold once a stale entry is
            # dropped -- recomputed the same way a fresh crawl would grade it.
            if fresh.get("broken_internal") or fresh.get("broken_estate") or fresh.get("pages_unreadable"):
                fresh["status"] = "fail"
            elif fresh.get("broken_external"):
                fresh["status"] = "notice"
            else:
                fresh["status"] = "pass"
        return fresh

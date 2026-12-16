"""Every link on every page, including the pages nobody has asked for yet.

`log_classify` already pulls broken-link 404s out of real server logs, and for
the pages people actually request that is better evidence than a crawl: it
reflects traffic that happened rather than traffic somebody imagined. What it
cannot see is a page nobody has visited. A link broken on a page with no
visitors stays invisible in the logs and is found by the first person who ever
goes there -- which, on a small site, is usually a prospective customer
following a link somebody sent them.

So this is the complement to the log classifier, not a replacement for it: it
walks the site itself and asks about every reference on every page it can
reach, whether or not anyone has ever loaded it.

Two rules keep it from crying wolf, which matters more here than in any other
check because a crawl produces the most findings and the fastest fatigue:

**An external link is only broken if the far end says so.** 404 and 410 count.
A 403, a 999, a timeout or a refused connection do not -- large sites answer
exactly that way to anything that is not a browser, and a check that reports
LinkedIn as broken every run is one people stop reading. Those are recorded as
unverified, which is honestly what they are.

**An internal link is held to the stricter standard**, because this estate
serves those pages and any 4xx or 5xx on one is a real fault a visitor would
hit.

**And a link to another site in this estate is internal for that purpose, not
external.** The first fleet run found one site linking to a page on
another of the operator's sites that answers 404. Graded on hostname alone that
reads as a stranger's broken server and earns the milder verdict, when in fact
both ends are the operator's and either one can be fixed. Which hosts count is read from the site
list, so a property added to the fleet is known to every other site's crawl
without a second edit anywhere.

Interval-gated at 24 hours by default, following the contact-form check's
pattern and for a related reason: this is by far the most expensive check here,
issuing one request per page plus one per unique reference. Running it on every
routine health check would multiply the fleet's traffic against itself for an
answer that changes when someone edits the site, not minute to minute.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set
from urllib.parse import urlsplit

import requests

from src.config.canary_secret import CanarySecretStore
from src.config.loader import SiteConfigManager
from src.health.crawl.estate import estate_hosts
from src.health.crawl.links import _LinkParser, _normalise
from src.health.crawl.memory import CrawlMemory
from src.health.crawl.probe import TargetProber, _Page
from src.health.crawl.reverify import StaleFindingFilter
from src.health.crawl.settings import (
    ADSENSE_MARKERS,
    BOT_WALLED_HOSTS,
    DEFAULT_INTERVAL_HOURS,
    EXTERNAL_BROKEN_STATUSES,
    EXTERNAL_INTERVAL_DAYS,
    LOCKED_STATUS,
    MAX_AD_PAGES_LISTED,
    MAX_PAGES,
    MAX_TARGETS,
    SKIP_PREFIXES,
    TARGET_WORKERS,
    USER_AGENT,
)
from src.health.crawl.walk import SiteWalker
from src.health.site_requests import host_variants

#: Every name this module offered before its parts moved to `src.health.crawl`,
#: still importable from here. `SiteConfigManager` is listed because the tests
#: patch it through this module.
__all__ = [
    "ADSENSE_MARKERS", "BOT_WALLED_HOSTS", "DEFAULT_INTERVAL_HOURS", "EXTERNAL_BROKEN_STATUSES",
    "EXTERNAL_INTERVAL_DAYS", "LOCKED_STATUS", "MAX_AD_PAGES_LISTED", "MAX_PAGES", "MAX_TARGETS",
    "SKIP_PREFIXES", "TARGET_WORKERS", "USER_AGENT", "LinkCrawlCheck", "SiteConfigManager",
    "_LinkParser", "_Page", "_normalise", "estate_hosts",
]


class LinkCrawlCheck(TargetProber, SiteWalker, StaleFindingFilter, CrawlMemory):
    def __init__(self, site_config: Dict[str, Any], interval_hours: int = DEFAULT_INTERVAL_HOURS,
                 known_hosts: Optional[Set[str]] = None, canary_secrets: Optional[CanarySecretStore] = None,
                 forbid_ads: bool = False):
        self.site_config = site_config
        self.site_name = site_config.get("site_name") or ""
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        self.interval_hours = interval_hours
        self.origin = urlsplit(self.base_url).netloc.lower()
        self.own_hosts = host_variants(self.base_url)
        # Resolved here, once, rather than per link: it reads the site list off
        # disk. Injectable so a test does not need the real one.
        self.known_hosts = estate_hosts() if known_hosts is None else set(known_hosts)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._canary_secrets = canary_secrets
        # True for a property whose advertising policy does not permit ads:
        # every page read is searched for the AdSense script.
        self.forbid_ads = forbid_ads

    def run_full_check(self, force: bool = False) -> Dict[str, Any]:
        if not self.base_url:
            return {"status": "skipped", "reason": "no health_check_url configured"}

        if not force:
            previous = self._previous()
            if previous and previous.get("checked_at"):
                try:
                    last = datetime.fromisoformat(previous["checked_at"])
                    age_hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
                    if age_hours < self.interval_hours:
                        reused = self._drop_stale_broken_links(previous)
                        reused["reused"] = True
                        reused["reason"] = (
                            f"last crawled {age_hours:.1f}h ago "
                            f"(interval is {self.interval_hours}h) -- reusing previous result"
                        )
                        return reused
                except ValueError:
                    pass

        started = time.time()
        walk = self._crawl()
        kept = None if force else self._external_verdicts_still_good(self._previous())
        known = set(kept["verified"]) if kept else set()
        due = [url for url in walk["targets"] if url not in known or self._classify(url) != "external"]
        with ThreadPoolExecutor(max_workers=TARGET_WORKERS) as pool:
            checked = list(pool.map(self._check_target, due))
        external_checked_at = (kept["checked_at"] if kept else datetime.now(timezone.utc).isoformat())

        broken = [
            {**entry, "found_on": walk["targets"][entry["url"]]}
            for entry in checked if entry["verdict"] in ("broken", "unreachable")
        ]
        unverified = [entry for entry in checked if entry["verdict"] == "unverified"]
        locked = {entry["url"]: walk["targets"][entry["url"]] for entry in checked if entry["verdict"] == "locked"}
        for page_url in walk["locked_pages"]:
            locked.setdefault(page_url, None)
        broken_internal = [e for e in broken if e.get("scope") == "internal"]
        broken_estate = [e for e in broken if e.get("scope") == "estate"]
        broken_external = [e for e in broken if e.get("scope") == "external"]
        unverified_urls = [e["url"] for e in unverified if e.get("scope") == "external"]
        external_verified = [e["url"] for e in checked if e.get("scope") == "external"]
        if kept:
            # What was verified under the last full external pass, for the links still on the site.
            broken_external += [e for e in kept["broken"] if e["url"] in walk["targets"]]
            unverified_urls += [u for u in kept["unverified"] if u in walk["targets"]]
            external_verified += [u for u in kept["verified"] if u in walk["targets"]]

        if walk["pages_crawled"] == 0:
            status = "skipped"
        elif broken_internal or broken_estate or walk["pages_unreadable"]:
            status = "fail"
        elif broken_external:
            status = "notice"
        else:
            status = "pass"

        result = {
            "status": status,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "duration_seconds": round(time.time() - started, 1),
            "pages_crawled": walk["pages_crawled"],
            "pages_unreadable": walk["pages_unreadable"],
            # Every reference on the site, this crawl's own checks plus the external verdicts still good.
            "links_checked": len(walk["targets"]),
            "external_checked_at": external_checked_at,
            "external_verified": sorted(set(external_verified)),
            "external_unverified_urls": sorted(set(unverified_urls)),
            "broken_internal": broken_internal,
            # Broken links to another property in this same estate. Kept in its
            # own bucket rather than folded into either neighbour: it is graded
            # as severely as an internal one, because both ends are ours, but a
            # reader has to be told which of your sites to go and fix.
            "broken_estate": broken_estate,
            "broken_external": broken_external,
            # Counted, not listed: an external host that blocks crawlers is not
            # a finding, but a site where every external link is unverifiable
            # is worth being able to see.
            "unverified_external": len(set(unverified_urls)),
            # Pages behind the lock gate's password, with where each is linked
            # from. Not a fault: remembered so page_lock_check.py can keep
            # proving each one still keeps a visitor out.
            "locked_internal": [{"url": url, "found_on": found_on} for url, found_on in sorted(locked.items())],
            "hit_page_cap": walk["hit_page_cap"],
            "hit_target_cap": walk["hit_target_cap"],
        }
        if self.forbid_ads:
            # Only for a property that may not carry ads, so a site that may has no such key.
            result["ad_pages_count"] = len(walk["ad_pages"])
            result["ad_pages"] = walk["ad_pages"][:MAX_AD_PAGES_LISTED]
        if status == "skipped":
            result["reason"] = "no page on this site could be read"
        self._remember(result)
        return result

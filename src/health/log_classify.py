"""Telling three kinds of 404 apart, because one count cannot.

An access log's 404s mix things that mean opposite amounts:

  probe        a scanner asking for something that never existed here
  orphan       a real URL of the site's past, nothing linking to it now
  broken-link  a page that is live today links to a page that is not

Only the third is unambiguously a fault, and it deserves alarming on at **one**.
The second is a redirect candidate and worth reporting, never worth waking
anyone. The first says nothing about the site at all.

Measured across the five sites on 2026-09-06, probes were 9-24% of the total,
so the old "more than 100 404s is degraded" threshold was alarming mostly on
history -- a number people learn to ignore, which is the state a check is worth
least in.

Everything here is pure except `fetch_referrers`, which is injected, so the
classification can be tested without a network.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit
from src.display.counts import counted

#: Apache combined: host - - [time] "METHOD path proto" status bytes "ref" "ua"
ACCESS_LINE = re.compile(
    r'^(\S+) \S+ \S+ \[[^\]]+\] "(\S+) (\S+) [^"]*" (\d{3}) \S+ "([^"]*)" "([^"]*)"'
)

#: Asked for on every host on the internet. Their presence in a 404 count says
#: nothing about this site, so they are counted and never alarmed on.
PROBE_PATH = re.compile(
    r"""
    ^/\.(git|env|svn|aws|ssh|vscode|hg|bzr|DS_Store)   # dotfile fishing
  | wp-login | wp-admin | xmlrpc\.php | wp-includes    # WordPress, on a static site
  | /vendor/ | phpunit | eval-stdin | /_ignition       # PHP RCE chains
  | \.php$ | ^/cgi-bin/                                # PHP on a site that has none
  | /administrator/ | /phpmyadmin | /pma/              # admin panels
  | /telescope/ | /actuator | /solr/ | /boaform        # framework and appliance probes
  | /api/v1/(pods|namespaces)                          # kubernetes
  | ^/(backup|dump|db|sql)[./-]                        # dump fishing
  | ^/\.well-known/(apple-app-site-association|assetlinks\.json|gpc\.json|nodeinfo|
                    change-password|traffic-advice|security\.txt)
  | ^/apple-app-site-association$                      # OS/browser probes, not this site
    """,
    re.IGNORECASE | re.VERBOSE,
)

PROBE = "probe"
ORPHAN = "orphan"
BROKEN_LINK = "broken-link"
REFERRED_UNVERIFIED = "referred-unverified"
#: Requested and 404ed earlier today, answering now. Someone fixed it
#: between the log line and this check; history, not a fault.
HEALED = "healed"

#: Above this many orphans, the report names them as a redirect backlog. It does
#: not degrade the site: an old URL nobody links to is history, not a fault.
ORPHAN_REPORT_THRESHOLD = 25

#: Distinct referrers to verify per run. Capped because each one is an HTTP
#: request, and the tail is dominated by a handful of referrers in practice.
MAX_REFERRERS_VERIFIED = 12

#: Broken-link candidates whose target is re-fetched to confirm it is still
#: missing. Small on purpose: after the referrer test there are rarely more than
#: a handful, and each one is another HTTP request.
MAX_TARGETS_VERIFIED = 10


def parse_404s(lines: Iterable[str]) -> List[Dict[str, str]]:
    """Pull the 404s out of an access log tail."""
    out = []
    for line in lines:
        match = ACCESS_LINE.match(line)
        if not match:
            continue
        _, method, path, status, referrer, agent = match.groups()
        if status != "404":
            continue
        out.append({"path": path, "referrer": referrer, "agent": agent, "method": method,
                    "line": line[:300]})
    return out


def _links_to(html: str, path: str) -> bool:
    """Does this page actually reference that path?

    Matched inside an href/src attribute rather than anywhere in the document,
    so a path mentioned in prose or in a script's data does not count as a link.
    The query string is dropped: a link is to a page, and the parameters are the
    client's.

    The path has to be the whole URL path, not a leading part of a longer one:
    a request for the directory `/assets/` is not made a broken link by a page
    that embeds `/assets/photo.webp` (10/13/2026).
    """
    target = path.split("?")[0].rstrip("/")
    if not target:
        return False
    return bool(re.search(
        r'(?:href|src)\s*=\s*["\'](?:(?:https?:)?//[^/"\']+)?'
        + re.escape(target) + r'/?(?:[?#][^"\']*)?["\']',
        html,
    ))


def _referrer_host(referrer: str) -> Optional[str]:
    if not referrer or referrer == "-":
        return None
    host = urlsplit(referrer).netloc.lower()
    return host or None


def classify(entries: List[Dict[str, str]], site_host: str,
             fetch_referrers: Optional[Callable[[List[str]], Dict[str, Optional[str]]]] = None,
             fetch_status: Optional[Callable[[List[str]], Dict[str, Optional[int]]]] = None
             ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Label each 404 and return the labelled entries plus counts.

    `fetch_referrers` maps referrer URLs to that page's HTML, or None if it is
    not live. A 404 is a broken link only when its referrer is live **and that
    page actually contains the path**.

    Both halves are load-bearing, and the second was learned by shipping without
    it. A referrer header is set by the client, not by the page: feed readers and
    WordPress-aware crawlers request `/wp-json/...`, `/author/admin` and
    `/<post>/feed` with the *homepage* as referrer, because that is where they
    started, not because anything links there. On 2026-09-06 that produced six
    confident "broken link" findings across two sites, and not one of those paths
    appeared in the referring page's HTML.

    There is a third condition, and it was learned the same way: **the target
    has to still be missing**. The log is a record of what happened earlier
    today, not of what is true now, so a page that 404'd this morning and has
    since been published is still in the tail and was still being called a
    broken link. On 2026-09-07 that was the only thing keeping one site
    degraded -- an article path that answers 200. `fetch_status`
    re-fetches each surviving candidate and a target that now answers is
    dropped to `healed`.

    That is the same defect the 5xx and PHP-fatal counters had (issue #13):
    evidence with a timestamp, graded as though it were current. Fixed there by
    dating the finding; fixed here by re-asking the question, which is cheaper
    and more certain than a time window because the answer is one request away.

    Without a fetcher, anything with a same-host referrer is
    `referred-unverified`: reported, never alarmed on.
    """
    site_host = (site_host or "").lower()

    referrers = []
    for entry in entries:
        if PROBE_PATH.search(entry["path"]):
            continue
        host = _referrer_host(entry["referrer"])
        if host and not host.endswith(site_host):
            continue  # external referrer: someone else's stale link, not ours to fix
        if host:
            referrers.append(entry["referrer"])

    pages: Dict[str, Optional[str]] = {}
    if fetch_referrers and referrers:
        distinct = list(dict.fromkeys(referrers))[:MAX_REFERRERS_VERIFIED]
        pages = fetch_referrers(distinct)

    labelled = []
    for entry in entries:
        if PROBE_PATH.search(entry["path"]):
            kind = PROBE
        else:
            host = _referrer_host(entry["referrer"])
            if not host or not host.endswith(site_host):
                kind = ORPHAN
            elif entry["referrer"] in pages:
                html = pages[entry["referrer"]]
                kind = BROKEN_LINK if html and _links_to(html, entry["path"]) else ORPHAN
            else:
                kind = REFERRED_UNVERIFIED
        labelled.append({**entry, "kind": kind})

    labelled = _drop_healed(labelled, fetch_status)

    counts = Counter(e["kind"] for e in labelled)
    return labelled, {
        PROBE: counts[PROBE],
        ORPHAN: counts[ORPHAN],
        BROKEN_LINK: counts[BROKEN_LINK],
        REFERRED_UNVERIFIED: counts[REFERRED_UNVERIFIED],
        HEALED: counts[HEALED],
        "total": len(labelled),
    }


def _drop_healed(labelled, fetch_status):
    """Re-ask whether each broken-link target is still missing.

    Only the broken-link candidates, because they are the only kind that
    degrades a site. An orphan or a probe costs nothing to leave stale, and
    re-fetching every 404 in the tail would be hundreds of requests for
    findings nobody acts on.

    A target we cannot reach stays BROKEN_LINK. Failing to confirm a fault is
    not evidence that the fault is gone, and quietly clearing a finding because
    our own request failed is the worst of the mistakes available here.
    """
    if not fetch_status:
        return labelled

    candidates = [e for e in labelled if e["kind"] == BROKEN_LINK]
    if not candidates:
        return labelled

    paths = list(dict.fromkeys(e["path"] for e in candidates))[:MAX_TARGETS_VERIFIED]
    statuses = fetch_status(paths)

    out = []
    for entry in labelled:
        status = statuses.get(entry["path"]) if entry["kind"] == BROKEN_LINK else None
        if status is not None and status < 400:
            out.append({**entry, "kind": HEALED, "current_status": status})
        else:
            out.append(entry)
    return out


def summarise(labelled: List[Dict[str, Any]], counts: Dict[str, int]) -> Dict[str, Any]:
    """The reportable shape: a verdict, why, and the evidence worth showing."""
    broken = [e for e in labelled if e["kind"] == BROKEN_LINK]
    orphans = Counter(e["path"] for e in labelled if e["kind"] == ORPHAN)

    reasons = []
    status = "pass"
    if broken:
        status = "degraded"
        reasons.append(
            f"{counted(len(broken), 'request')} for a missing page, linked from a page that is live"
        )
    if counts[ORPHAN] >= ORPHAN_REPORT_THRESHOLD:
        reasons.append(
            f"{counted(counts[ORPHAN], 'request')} for retired URLs -- redirect candidates, not a fault"
        )

    healed = [e for e in labelled if e["kind"] == HEALED]
    return {
        "status": status,
        "counts": counts,
        "reasons": reasons,
        "broken_links": [
            {"path": e["path"], "linked_from": e["referrer"]} for e in broken[:10]
        ],
        # Carried but never a reason. A link that 404'd this morning and answers
        # now is worth being able to see -- it is how someone confirms a fix
        # landed -- and is not worth a word in the verdict.
        "healed_links": [
            {"path": e["path"], "now": e.get("current_status")} for e in healed[:10]
        ],
        "redirect_candidates": [p for p, _ in orphans.most_common(15)],
    }

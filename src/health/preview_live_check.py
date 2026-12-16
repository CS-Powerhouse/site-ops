"""Before a live swap: what would a visitor notice?

WHY. On 09/14/2026 a change put two "Back to top" buttons on every page and
passed every gate; a hand-run comparison of the staged build against live caught
it -- identical text, one more button. On 09/25/2026 the same question was a
hand-written curl loop over one site's 39 sitemap pages. This turns it into a
list: every sitemap page fetched from
the preview slot and from live, compared on visible text and on counts of the
elements a visitor sees.

REPORT, DON'T FAIL. A deploy that changes no content shows nothing; one that
does shows the pages it touched. Differences are a `notice`, which a deploy
reads as exit 0. Only "could not compare" stops it: `skipped`, exit 2 -- no
preview routing on the server, no sitemap, or a preview slot that answered no
page at all. A comparison that never happened must not read as "no change".

WHERE THE PREVIEW HEADER COMES FROM. The site's live `.htaccess`, which the
deploy tool's install-htaccess.sh writes with
`RewriteCond %{HTTP:X-<SITE>-Preview} ^1$` in front of each route to the green
slot. Read over SSH, it is the routing actually in force, where a copy kept
here would drift. The deploy tool's editor reads it from the same rules.

Deploy-time only: the standing sweep does not run it, since between deploys the
preview slot holds whatever was last staged.
"""

from __future__ import annotations

import difflib
import posixpath
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

import requests

from src.health.probe_settings import ProbeSettings
from src.health.site_requests import SiteRequests
from src.health.sitemap_check import SitemapHealthCheck
from src.health.sitemap_pages import SitemapPages, SitemapUnreadable
from src.config.site_kind import is_static
from src.display.counts import counted, noun

#: `RewriteCond %{HTTP:X-BRA-Preview} ^1$` -> X-BRA-Preview.
PREVIEW_RULE = re.compile(r"%\{HTTP:(X-[A-Za-z0-9-]*Preview)\}\s+\^1\$")
HTACCESS_MAX_LINES = 2000

#: What a visitor sees, by the name a report gives it.
COUNTED_ELEMENTS = {
    "img": "images", "a": "links", "section": "sections", "button": "buttons",
    "form": "forms", "iframe": "iframes",
    "h1": "headings", "h2": "headings", "h3": "headings",
    "h4": "headings", "h5": "headings", "h6": "headings",
}
#: Elements whose text no visitor reads.
INVISIBLE_ELEMENTS = frozenset({"script", "style", "noscript", "template", "svg", "head"})

MAX_PAGES = 200
FETCH_WORKERS = 4
#: A page answers in about half a second, so a wait of ten is twenty times that. At twenty seconds, each stalled
#: fetch held one of four workers for twenty, and a few of them turned a 33 s comparison into 125 s (12/15/2026).
PAGE_FETCH_TIMEOUT = (5, 10)
#: A fetch that got no answer is asked once more before it counts as one: one dropped connection is not a page.
PAGE_FETCH_ATTEMPTS = 2
#: Pages that still got no answer after that, across both slots, before the run stops and says it could not compare.
#: A host that silent has no page worth comparing, and every one fetched after it costs a timeout.
MAX_UNANSWERED_PAGES = 6
#: Changed lines quoted per page; the full page is one fetch away.
MAX_TEXT_LINES_PER_PAGE = 6
MAX_LINE_CHARS = 120


@dataclass(frozen=True)
class PageSnapshot:
    """One page as a visitor meets it: its status, its visible text, its element counts."""

    status: int
    text: Tuple[str, ...] = ()
    counts: Tuple[Tuple[str, int], ...] = ()

    @property
    def count_map(self) -> Dict[str, int]:
        return dict(self.counts)


@dataclass(frozen=True)
class PageDifference:
    """One thing that differs between the preview and live copies of a page."""

    url: str
    kind: str  # "added", "removed", "status", "counts" or "text"
    detail: Tuple[str, ...] = field(default_factory=tuple)

    def describe(self) -> str:
        return f"{self.url}: {self.kind}" + (f" -- {'; '.join(self.detail)}" if self.detail else "")


class _VisibleContent(HTMLParser):
    """Collects the text a visitor can read and counts the elements they see."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: List[str] = []
        self.counts: Dict[str, int] = {}
        self._invisible_depth = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in INVISIBLE_ELEMENTS:
            self._invisible_depth += 1
        label = COUNTED_ELEMENTS.get(tag)
        if label and not self._invisible_depth:
            self.counts[label] = self.counts.get(label, 0) + 1

    def handle_endtag(self, tag: str) -> None:
        if tag in INVISIBLE_ELEMENTS and self._invisible_depth:
            self._invisible_depth -= 1

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if text and not self._invisible_depth:
            self.chunks.append(text)


def snapshot_page(status: int, html: str) -> PageSnapshot:
    """A page's snapshot; only a 200 is read, since an error page is compared by status."""
    if status != 200:
        return PageSnapshot(status)
    parser = _VisibleContent()
    parser.feed(html)
    parser.close()
    return PageSnapshot(status, tuple(parser.chunks), tuple(sorted(parser.counts.items())))


def compare_pages(url: str, preview: PageSnapshot, live: PageSnapshot) -> List[PageDifference]:
    """Every difference a visitor could notice between two copies of one page."""
    if preview.status != live.status:
        return [PageDifference(url, "status", (f"preview {preview.status}, live {live.status}",))]
    if preview.status != 200:
        return []
    differences = []
    preview_counts, live_counts = preview.count_map, live.count_map
    changed = [f"{label} {live_counts.get(label, 0)} -> {preview_counts.get(label, 0)}"
               for label in sorted(set(preview_counts) | set(live_counts))
               if preview_counts.get(label, 0) != live_counts.get(label, 0)]
    if changed:
        differences.append(PageDifference(url, "counts", tuple(changed)))
    if preview.text != live.text:
        differences.append(PageDifference(url, "text", _changed_lines(live.text, preview.text)))
    return differences


def _changed_lines(live: Tuple[str, ...], preview: Tuple[str, ...]) -> Tuple[str, ...]:
    lines = [line for line in difflib.unified_diff(list(live), list(preview), lineterm="", n=0)
             if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    shown = [line[:MAX_LINE_CHARS] for line in lines[:MAX_TEXT_LINES_PER_PAGE]]
    if len(lines) > MAX_TEXT_LINES_PER_PAGE:
        shown.append(f"... {len(lines) - MAX_TEXT_LINES_PER_PAGE} more changed {noun(len(lines) - MAX_TEXT_LINES_PER_PAGE, 'line')}")
    return tuple(shown)


class CouldNotCompare(Exception):
    """The comparison cannot be made; the message says why."""


class _UnansweredPages:
    """Counts pages that got no answer, across the fetching threads, and says when to stop asking."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._count = 0
        self._lock = threading.Lock()

    def record(self) -> None:
        with self._lock:
            self._count += 1

    @property
    def count(self) -> int:
        return self._count

    @property
    def exhausted(self) -> bool:
        return self._count >= self._limit


class PreviewLiveComparison:
    """Compares each sitemap page on a site's preview slot with the same page live."""

    def __init__(self, site_config: Dict[str, Any], executor: Any,
                 http: Optional[SiteRequests] = None,
                 sitemap: Optional[SitemapHealthCheck] = None) -> None:
        self._site_config = site_config
        self._executor = executor
        self._http = http or SiteRequests(site_config, settings=ProbeSettings.for_site(site_config))
        self._sitemap = sitemap or SitemapHealthCheck(site_config)

    def run_full_check(self) -> Dict[str, Any]:
        if not is_static(self._site_config):
            return {"status": "not_applicable", "reason": "not a static site, so it has no preview slot"}
        try:
            header = self._preview_header()
            preview_pages = self._sitemap_pages({header: "1"})
            live_pages = self._sitemap_pages({})
        except CouldNotCompare as exc:
            return {"status": "skipped", "reason": str(exc)}

        differences = [PageDifference(url, "added") for url in preview_pages if url not in live_pages]
        differences += [PageDifference(url, "removed") for url in live_pages if url not in preview_pages]
        in_both = [url for url in preview_pages if url in live_pages]
        shared = in_both[:MAX_PAGES]
        try:
            snapshots = self._fetch_all(shared, header)
        except CouldNotCompare as exc:
            return {"status": "skipped", "reason": str(exc)}

        if shared and not any(preview.status == 200 for preview, _live in snapshots.values()):
            return {"status": "skipped",
                    "reason": f"the preview slot ({header}: 1) answered none of {len(shared)} pages with a 200 -- "
                              "has this site been staged?"}
        for url in shared:
            preview, live = snapshots[url]
            differences += compare_pages(url, preview, live)

        return {
            "status": "notice" if differences else "pass",
            "preview_header": header,
            "pages_compared": len(shared),
            "pages_not_compared": len(in_both) - len(shared),
            "summary": self._summary(len(shared), differences),
            "differences": [difference.describe() for difference in differences],
        }

    def _preview_header(self) -> str:
        static_root = self._site_config.get("static_root")
        if not self._executor or not static_root:
            raise CouldNotCompare("no SSH connection or web root, so the preview routing cannot be read")
        path = posixpath.join(static_root, ".htaccess")
        result = self._executor.execute(f"tail -n {HTACCESS_MAX_LINES} {path}")
        if not result.success:
            raise CouldNotCompare(f"could not read {path}: {result.stderr.strip() or result.exit_code}")
        match = PREVIEW_RULE.search(result.stdout)
        if not match:
            raise CouldNotCompare(f"{path} routes no preview header to the green slot")
        return match.group(1)

    def _sitemap_pages(self, headers: Dict[str, str]) -> List[str]:
        """Every page the slot's sitemaps list (sitemap_pages.py walks them)."""
        slot = "preview" if headers else "live"
        try:
            pages = SitemapPages(self._http, self._sitemap.discover_sitemap_urls).list_pages(headers, slot)
        except SitemapUnreadable as exc:
            raise CouldNotCompare(str(exc)) from exc
        if not pages:
            raise CouldNotCompare("the sitemap lists no pages")
        return pages

    def _fetch_all(self, urls: List[str], header: str) -> Dict[str, Tuple[PageSnapshot, PageSnapshot]]:
        unanswered = _UnansweredPages(MAX_UNANSWERED_PAGES)
        with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
            previews = pool.map(lambda url: self._fetch_page(url, {header: "1"}, unanswered), urls)
            lives = pool.map(lambda url: self._fetch_page(url, {}, unanswered), urls)
            snapshots = dict(zip(urls, zip(previews, lives, strict=True), strict=True))
        if unanswered.exhausted:
            raise CouldNotCompare(
                f"{counted(unanswered.count, 'page fetch', 'page fetches')} got no answer from the host after {PAGE_FETCH_ATTEMPTS} tries "
                f"each, so the rest were not asked and nothing was compared")
        return snapshots

    def _fetch_page(self, url: str, headers: Dict[str, str], unanswered: _UnansweredPages) -> PageSnapshot:
        """A fetch that fails twice is status 0, so it differs from a copy that answered.

        Once the run has given up (`unanswered.exhausted`) the pages still waiting are not asked at all; the run
        then ends as "could not compare", so the placeholder they return is never compared."""
        for _attempt in range(PAGE_FETCH_ATTEMPTS):
            if unanswered.exhausted:
                return PageSnapshot(0)
            try:
                response = self._http.get(url, headers=headers, timeout=PAGE_FETCH_TIMEOUT)
            except requests.exceptions.RequestException:
                continue
            return snapshot_page(response.status_code, response.text)
        unanswered.record()
        return PageSnapshot(0)

    @staticmethod
    def _summary(compared: int, differences: List[PageDifference]) -> str:
        if not differences:
            return f"{counted(compared, 'page')} compared; a visitor would notice nothing"
        pages = len({difference.url for difference in differences})
        return f"{counted(compared, 'page')} compared; {counted(pages, 'page')} {'differs' if pages == 1 else 'differ'} ({counted(len(differences), 'difference')})"

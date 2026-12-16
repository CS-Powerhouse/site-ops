import random
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse

import requests

from src.health.holds import SiteHolds
from src.health.page_lock_check import shows_login_form
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests
from src.display.counts import counted, noun

DEFAULT_SITEMAP_PATH = "/sitemap.xml"
SAMPLE_LINK_CHECK_COUNT = 5
LARGE_SITEMAP_URL_COUNT_WARNING = 50_000
VIDEO_EMBED_PATTERNS = [
    r"youtube(?:-nocookie)?\.com/embed",
    r"player\.vimeo\.com/video",
    r"<video[\s>]",
]
VIDEO_NS = "{http://www.google.com/schemas/sitemap-video/1.1}"
REQUIRED_VIDEO_FIELDS = ["thumbnail_loc", "title", "description"]


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def is_sitemap_index(root: ET.Element) -> bool:
    """Whether a parsed sitemap is an index of other sitemaps rather than a urlset."""
    return _localname(root.tag) == "sitemapindex"


def child_locations(root: ET.Element, element_name: str) -> List[str]:
    """The <loc> of each `element_name` child: "url" in a urlset, "sitemap" in an index."""
    locations = []
    for element in root:
        if _localname(element.tag) != element_name:
            continue
        loc_el = next((c for c in element if _localname(c.tag) == "loc"), None)
        if loc_el is not None and loc_el.text:
            locations.append(loc_el.text.strip())
    return locations


class SitemapHealthCheck:
    """Sitemap discovery, hygiene, and video-sitemap checks — kind-agnostic,
    HTTP-only, so it runs for every site (WordPress and static) regardless of
    SSH access. Requested alongside issue #7 after the static-site checks
    already shipped there surfaced two real, live findings: one site (a video
    production company) has no video sitemap despite having video
    content, and another's sitemap.xml exists but isn't declared in
    robots.txt.
    """

    def __init__(self, site_config: Dict[str, Any], holds: Optional[SiteHolds] = None):
        self.site_config = site_config
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        self._http = SiteRequests(site_config, settings=ProbeSettings.for_site(site_config))
        self._holds = holds or SiteHolds(None, None)

    def _is_locked_on_purpose(self, link: str, resp) -> bool:
        """A held page answering with the lock gate's login form: working as declared, not broken."""
        return (resp.status_code == 401 and self._holds.is_held(urlparse(link).path)
                and shows_login_form(resp.text))

    def _get(self, url: str, timeout: int = PROBE_TIMEOUTS.quick):
        return self._http.get(url, timeout=timeout)

    def discover_sitemap_urls(self) -> List[str]:
        """Convenience wrapper returning just the URLs; see
        discover_sitemap_urls_with_source for whether each was actually
        declared in robots.txt or only guessed."""
        return [url for url, _declared in self.discover_sitemap_urls_with_source()]

    def discover_sitemap_urls_with_source(self) -> List[tuple]:
        """Every `Sitemap:` directive declared in robots.txt (a site can
        legitimately declare more than one — a regular sitemap and a
        separate video sitemap, for instance), each paired with True. Falls
        back to the conventional /sitemap.xml path, paired with False, only
        if robots.txt declares none — a fallback hit is itself a hygiene
        issue (see check_sitemaps): a sitemap a crawler can only find by
        guessing the same conventional filename is one most crawlers that
        respect robots.txt strictly will simply never discover."""
        try:
            response = self._get(urljoin(self.base_url + "/", "robots.txt"))
        except requests.exceptions.RequestException:
            return [(urljoin(self.base_url + "/", DEFAULT_SITEMAP_PATH.lstrip("/")), False)]

        declared = []
        if response.status_code == 200:
            for line in response.text.splitlines():
                if line.strip().lower().startswith("sitemap:"):
                    url = line.split(":", 1)[1].strip()
                    if url:
                        declared.append(url)

        if declared:
            return [(url, True) for url in declared]
        return [(urljoin(self.base_url + "/", DEFAULT_SITEMAP_PATH.lstrip("/")), False)]

    def _fetch_xml(self, url: str):
        """Returns (root_element, error_message). error_message is None on success."""
        try:
            response = self._get(url)
        except requests.exceptions.RequestException as e:
            return None, f"Could not fetch {url}: {e}"
        if response.status_code != 200:
            return None, f"{url} returned status {response.status_code}"
        try:
            return ET.fromstring(response.content), None
        except ET.ParseError as e:
            return None, f"{url} is not valid XML: {e}"

    def _check_urlset(self, url: str, root: ET.Element) -> Dict[str, Any]:
        """Hygiene checks for a regular (non-video) urlset: localhost leaks,
        duplicate entries, a sample of links actually resolving, and a sane
        URL count."""
        locs = child_locations(root, "url")

        issues = []

        local_urls = [loc for loc in locs if "127.0.0.1" in loc or "://localhost" in loc]
        if local_urls:
            issues.append(f"{counted(len(local_urls), 'localhost URL')} — likely a build-time misconfiguration")

        seen = set()
        duplicates = set()
        for loc in locs:
            if loc in seen:
                duplicates.add(loc)
            seen.add(loc)
        if duplicates:
            issues.append(f"{len(duplicates)} duplicate <loc> entry/entries")

        if len(locs) > LARGE_SITEMAP_URL_COUNT_WARNING:
            issues.append(f"{len(locs)} URLs — approaching/over the 50,000-URL sitemap protocol limit")

        broken_links = []
        sample = random.sample(locs, min(SAMPLE_LINK_CHECK_COUNT, len(locs))) if locs else []
        for link in sample:
            try:
                resp = self._get(link)
                if resp.status_code >= 400 and not self._is_locked_on_purpose(link, resp):
                    broken_links.append(f"{link} -> {resp.status_code}")
            except requests.exceptions.RequestException as e:
                broken_links.append(f"{link} -> {e}")
        if broken_links:
            issues.append(f"{len(broken_links)}/{len(sample)} sampled {noun(len(broken_links), 'link')} did not resolve")

        return {
            "status": "fail" if issues else "pass",
            "url": url,
            "url_count": len(locs),
            "issues": issues,
            "sampled_links_checked": len(sample),
            "broken_link_samples": broken_links[:5],
        }

    def _check_video_sitemap(self, url: str, root: ET.Element) -> Dict[str, Any]:
        """Schema validation for a video sitemap's <video:video> entries —
        each needs at minimum a thumbnail, title, and description, plus
        either content_loc or player_loc (Google's video sitemap spec)."""
        entries = 0
        invalid = []
        for url_el in root:
            if _localname(url_el.tag) != "url":
                continue
            for video_el in url_el:
                if _localname(video_el.tag) != "video":
                    continue
                entries += 1
                fields_present = {_localname(c.tag) for c in video_el}
                missing = [f for f in REQUIRED_VIDEO_FIELDS if f not in fields_present]
                if "content_loc" not in fields_present and "player_loc" not in fields_present:
                    missing.append("content_loc or player_loc")
                if missing:
                    invalid.append(f"entry {entries}: missing {', '.join(missing)}")

        status = "fail" if invalid or entries == 0 else "pass"
        return {
            "status": status,
            "url": url,
            "video_entry_count": entries,
            "invalid_entries": invalid[:5],
        }

    def check_sitemaps(self) -> Dict[str, Any]:
        """Discover and validate every sitemap the site declares — following
        one level into a sitemap index, classifying each leaf urlset as
        regular or video."""
        discovered_with_source = self.discover_sitemap_urls_with_source()
        discovered = [url for url, _declared in discovered_with_source]
        regular_results = []
        video_results = []
        index_results = []
        errors = []

        undeclared_but_found = []
        for url, declared_in_robots in discovered_with_source:
            if declared_in_robots:
                continue
            root, error = self._fetch_xml(url)
            if not error:
                undeclared_but_found.append(url)
        if undeclared_but_found:
            errors.append(
                f"{', '.join(undeclared_but_found)} — reachable but not declared via a Sitemap: "
                "directive in robots.txt, so a crawler that respects robots.txt strictly "
                "(rather than guessing the conventional filename) will never find it"
            )

        urls_to_check = list(discovered)
        seen_urls = set()

        while urls_to_check:
            url = urls_to_check.pop(0)
            if url in seen_urls:
                continue
            seen_urls.add(url)

            root, error = self._fetch_xml(url)
            if error:
                errors.append(error)
                continue

            root_name = _localname(root.tag)
            if root_name == "sitemapindex":
                sub_urls = child_locations(root, "sitemap")
                index_results.append({"url": url, "sub_sitemap_count": len(sub_urls)})
                urls_to_check.extend(sub_urls)
            elif root_name == "urlset":
                has_video = any(
                    _localname(url_el.tag) == "url" and any(_localname(c.tag) == "video" for c in url_el)
                    for url_el in root
                )
                if has_video:
                    video_results.append(self._check_video_sitemap(url, root))
                else:
                    regular_results.append(self._check_urlset(url, root))
            else:
                errors.append(f"{url}: unrecognized root element <{root_name}>")

        has_failures = any(r["status"] == "fail" for r in regular_results + video_results) or bool(errors)
        return {
            "status": "fail" if has_failures else "pass",
            "declared_sitemap_urls": discovered,
            "sitemap_indexes": index_results,
            "regular_sitemaps": regular_results,
            "video_sitemaps": video_results,
            "errors": errors,
        }

    def check_video_content_has_video_sitemap(self, video_sitemaps_found: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Heuristic: if the homepage embeds video (YouTube/Vimeo iframe or a
        native <video> tag) but the site declared no video sitemap at all,
        that's worth flagging — a video sitemap is how a site tells search
        engines "index this video", not just something nice to have."""
        try:
            response = self._get(self.base_url)
        except requests.exceptions.RequestException as e:
            return {"status": "skipped", "reason": f"could not fetch homepage: {e}"}

        if response.status_code != 200:
            return {"status": "skipped", "reason": f"homepage returned status {response.status_code}"}

        has_video_embed = any(re.search(pattern, response.text, re.IGNORECASE) for pattern in VIDEO_EMBED_PATTERNS)
        if not has_video_embed:
            return {"status": "pass", "homepage_has_video": False}

        if video_sitemaps_found:
            return {"status": "pass", "homepage_has_video": True}

        return {
            "status": "fail",
            "homepage_has_video": True,
            "error": "Homepage embeds video content but the site declares no video sitemap",
        }

    def run_full_check(self) -> Dict[str, Any]:
        sitemaps = self.check_sitemaps()
        video_coverage = self.check_video_content_has_video_sitemap(sitemaps["video_sitemaps"])

        status = "fail" if sitemaps["status"] == "fail" or video_coverage["status"] == "fail" else "pass"
        return {
            "status": status,
            "sitemaps": sitemaps,
            "video_coverage": video_coverage,
        }

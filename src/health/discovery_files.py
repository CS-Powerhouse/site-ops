"""The crawler-facing discovery files of a static site: sitemap, feed, JSON-LD and robots.txt-style ancillary files."""
import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urljoin

import requests
from src.display.counts import counted

DEFAULT_ANCILLARY_FILES = ["robots.txt", "ads.txt", "llms.txt"]
DEFAULT_SITEMAP_PATH = "/sitemap.xml"
DEFAULT_FEED_PATHS = ["/feed", "/feed.xml", "/rss.xml"]

# Files whose presence/validity is not optional — every static site is expected
# to have these. Anything else (video sitemap, JSON-LD) is only checked when a
# URL for it is explicitly configured, since not every site has one.
REQUIRED_ANCILLARY_FILES = {"robots.txt"}


class DiscoveryFileChecks:
    """Fetches and validates the files crawlers read to discover a site; `fetch` is the owning check's signed GET."""

    def __init__(self, fetch: Callable[..., Any], base_url: str, *,
                 sitemap_url_override: Optional[str], feed_url: Optional[str],
                 json_ld_pages: List[str], ancillary_files: List[str]) -> None:
        self._get = fetch
        self.base_url = base_url
        self.sitemap_url_override = sitemap_url_override
        self.feed_url = feed_url
        self.json_ld_pages = json_ld_pages
        self.ancillary_files = ancillary_files

    def _resolve_sitemap_url(self) -> str:
        """Read robots.txt's `Sitemap:` directive, since many static-site
        generators declare a sitemap-index.xml (or similar) rather than
        serving a literal /sitemap.xml. Falls back to the default path if
        robots.txt is unreachable or declares nothing."""
        if self.sitemap_url_override:
            return self.sitemap_url_override
        try:
            response = self._get(urljoin(self.base_url + "/", "robots.txt"))
            if response.status_code == 200:
                for line in response.text.splitlines():
                    if line.strip().lower().startswith("sitemap:"):
                        declared = line.split(":", 1)[1].strip()
                        if declared:
                            return declared
        except requests.exceptions.RequestException:
            pass
        return urljoin(self.base_url + "/", DEFAULT_SITEMAP_PATH.lstrip("/"))

    def check_sitemap(self, url: Optional[str] = None, required: bool = True) -> Dict[str, Any]:
        """Fetch a sitemap, confirm it parses as XML, and scan <loc> entries for
        localhost/127.0.0.1 URLs (the "build produced a local sitemap" trap)."""
        target = url or self._resolve_sitemap_url()
        try:
            response = self._get(target)
        except requests.exceptions.RequestException as e:
            if not required:
                return {"status": "skipped", "reason": str(e)}
            return {"status": "fail", "error": f"Could not fetch sitemap: {e}"}

        if response.status_code == 404 and not required:
            return {"status": "skipped", "reason": "not configured"}
        if response.status_code != 200:
            return {"status": "fail", "error": f"Sitemap returned status {response.status_code}"}

        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as e:
            return {"status": "fail", "error": f"Sitemap is not valid XML: {e}"}

        locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
        local_urls = [loc for loc in locs if "127.0.0.1" in loc or "://localhost" in loc]
        if local_urls:
            return {
                "status": "fail",
                "error": f"Sitemap contains {counted(len(local_urls), 'localhost URL')} — likely a build-time misconfiguration",
                "sample": local_urls[:5],
                "url_count": len(locs),
            }

        return {"status": "pass", "url_count": len(locs)}

    def check_feed(self) -> Dict[str, Any]:
        """Confirm the RSS/Atom feed exists and parses as XML. Skipped (not
        failed) if no feed_url is configured and none of the common paths respond."""
        urls_to_try = [self.feed_url] if self.feed_url else [urljoin(self.base_url + "/", p.lstrip("/")) for p in DEFAULT_FEED_PATHS]
        last_error = None
        for target in urls_to_try:
            try:
                response = self._get(target)
            except requests.exceptions.RequestException as e:
                last_error = str(e)
                continue
            if response.status_code != 200:
                last_error = f"status {response.status_code}"
                continue
            try:
                ET.fromstring(response.content)
            except ET.ParseError as e:
                return {"status": "fail", "error": f"Feed at {target} is not valid XML: {e}", "url": target}
            return {"status": "pass", "url": target}

        if self.feed_url:
            return {"status": "fail", "error": f"Configured feed_url unreachable: {last_error}", "url": self.feed_url}
        return {"status": "skipped", "reason": "no feed found at common paths"}

    def check_json_ld(self) -> Dict[str, Any]:
        """Confirm each configured page has at least one valid application/ld+json block."""
        results = []
        for page_url in self.json_ld_pages:
            try:
                response = self._get(page_url)
            except requests.exceptions.RequestException as e:
                results.append({"url": page_url, "status": "fail", "error": str(e)})
                continue
            if response.status_code != 200:
                results.append({"url": page_url, "status": "fail", "error": f"status {response.status_code}"})
                continue

            blocks = re.findall(
                r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                response.text,
                re.IGNORECASE | re.DOTALL,
            )
            if not blocks:
                results.append({"url": page_url, "status": "fail", "error": "no application/ld+json block found"})
                continue

            invalid = []
            for block in blocks:
                try:
                    json.loads(block.strip())
                except json.JSONDecodeError as e:
                    invalid.append(str(e))
            if invalid:
                results.append({"url": page_url, "status": "fail", "error": f"{counted(len(invalid), 'invalid JSON-LD block')}: {invalid[0]}"})
            else:
                results.append({"url": page_url, "status": "pass", "block_count": len(blocks)})

        overall = "pass" if all(r["status"] == "pass" for r in results) else "fail"
        return {"status": overall, "pages": results}

    def check_ancillary_files(self) -> Dict[str, Any]:
        """Confirm each configured ancillary file (robots.txt, ads.txt, llms.txt,
        etc.) is present. This is presence-only in this batch — byte-level drift
        against the deploy repo is a separate, SSH-dependent check."""
        results = {}
        for filename in self.ancillary_files:
            target = urljoin(self.base_url + "/", filename)
            required = filename in REQUIRED_ANCILLARY_FILES
            try:
                response = self._get(target)
            except requests.exceptions.RequestException as e:
                results[filename] = {"status": "fail" if required else "skipped", "error": str(e)}
                continue
            if response.status_code == 200:
                results[filename] = {"status": "pass"}
            elif required:
                results[filename] = {"status": "fail", "error": f"status {response.status_code}"}
            else:
                results[filename] = {"status": "skipped", "reason": f"status {response.status_code}"}
        return results

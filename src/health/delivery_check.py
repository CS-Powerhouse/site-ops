"""How the site hands its bytes over: caching, compression, CORS, and two
presence questions that need the homepage HTML and nothing else.

Kept apart from `headers_check.py` on purpose. That module answers "is this
site configured safely" -- security headers and canonical host routing, where
a finding is about exposure. This one answers "is this site served well", where
a finding is about speed, cost and completeness. They both read response
headers, which is the only thing they have in common, and merging them would
produce one module with two unrelated reasons to change.

Everything here is HTTP-only and kind-agnostic: it needs no SSH, no build
output and no browser, so it runs for every site in `sites.yaml` whatever
serves it. Issue #10 grouped these as "cheap but low yield", which is the right
description -- nothing in the fleet is currently failing any of them, and they
exist so that a regression is caught rather than discovered.
"""

import re
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlsplit

import requests

from src.logging.logger import logger
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests

USER_AGENT = "site-ops-health-check"

#: A hashed, immutable build asset should be cached for a long time. Astro,
#: Vite and every other bundler in use here fingerprint their output, so a
#: short max-age on one is pure waste -- the URL changes when the bytes do.
#: Anything at or above a day clears this; the point is to catch `no-cache` and
#: single-digit-minute values, not to argue about a week versus a year.
MIN_ASSET_MAX_AGE = 86400

#: Where a privacy policy is conventionally found. Checked in order, and the
#: homepage's own links are checked first -- a site that links to its policy
#: from the footer has one wherever it happens to live.
PRIVACY_PATHS = ("/privacy/", "/privacy-policy/", "/privacy.html", "/legal/privacy/")

#: Modern video containers worth serving beside MP4.
MODERN_VIDEO_TYPES = ("webm", "av1", " av01")

#: Compressible on the wire. A font or an image is already compressed, and
#: reporting "served uncompressed" for a .woff2 would be a finding that can
#: never be fixed -- Brotli-ing a WOFF2 makes it bigger.
COMPRESSIBLE_EXTENSIONS = ("css", "js", "mjs", "svg", "json", "xml", "txt")

#: Assets worth measuring caching on, best first. CSS and JS come first because
#: they answer the compression question as well as the caching one; fonts and
#: images are the fallback for a site that inlines its CSS entirely, which
#: every Astro build in this fleet does. Without them this check skipped on
#: one live site for having no external stylesheet -- a check that is
#: always skipped is no more use than one that always fails.
ASSET_EXTENSIONS = ("css", "js", "mjs", "woff2", "woff", "webp", "avif", "png", "jpg", "svg")

#: Below this an uncompressed text file is not a finding. Gzip's own header and
#: trailer are about 20 bytes, so a tiny file gains nothing or grows, and a host
#: rightly serves it as-is. On 11/25/2026 every Astro site here was flagged
#: "served uncompressed" for a 68-byte script stub while the same host gzipped
#: every larger file -- a finding no site could clear.
MIN_COMPRESSIBLE_BYTES = 1024

#: How many homepage assets the delivery check fetches looking for one large
#: enough to answer the compression question, before settling for the first.
MAX_ASSET_PROBES = 4

ASSET_RE = re.compile(
    r'<(?:link[^>]+href|script[^>]+src|img[^>]+src)=["\']([^"\']+\.(?:%s))(?:\?[^"\']*)?["\']'
    % "|".join(ASSET_EXTENSIONS),
    re.I,
)
AMBIENT_VIDEO_MARK = "data-ambient-src"
VIDEO_BLOCK_RE = re.compile(r"<video\b.*?</video>", re.I | re.S)
SOURCE_SRC_RE = re.compile(r'<source[^>]+(?:src|type)=["\']([^"\']+)["\']', re.I)


def _skipped(reason: str) -> Dict[str, Any]:
    return {"status": "skipped", "reason": reason}


class DeliveryHealthCheck:
    def __init__(self, site_config: Dict[str, Any]):
        self.site_config = site_config
        self.url = site_config.get("health_check_url") or ""
        self._http = SiteRequests(site_config, user_agent=USER_AGENT, settings=ProbeSettings.for_site(site_config))
        self._homepage: Optional[str] = None
        self._homepage_response: Optional[requests.Response] = None
        self._homepage_fetched = False

    # ------------------------------------------------------------------ utils

    def _get(self, url: str, headers: Optional[Dict[str, str]] = None, stream: bool = False):
        merged = {"User-Agent": USER_AGENT}
        merged.update(headers or {})
        return self._http.get(
            url, timeout=PROBE_TIMEOUTS.standard, headers=merged,
            allow_redirects=True, stream=stream,
        )

    def homepage(self) -> Optional[str]:
        """The homepage HTML, fetched at most once per run.

        None means it could not be read, which every caller reports as skipped
        rather than as a pass -- the site being unreachable is the HTTP check's
        finding to make, not this module's, and making it twice would put the
        same outage on the dashboard under two different names.
        """
        if self._homepage_fetched:
            return self._homepage
        self._homepage_fetched = True
        try:
            # gzip and deflate offered explicitly, so the page's own compression can be
            # judged from this same response (check_page_compression); requests decodes
            # both, so `text` is the page either way. Brotli is not offered here because
            # decoding it would depend on an optional package being installed.
            res = self._get(self.url, headers={"Accept-Encoding": "gzip, deflate"})
            if res.status_code == 200:
                self._homepage = res.text
                self._homepage_response = res
        except requests.RequestException as e:
            logger.debug(f"Could not fetch homepage for delivery checks: {e}")
        return self._homepage

    def _static_assets(self) -> List[str]:
        """This site's own homepage assets, best to measure delivery on first.

        Ranked by extension rather than taken in document order, so a page
        whose first asset is a favicon still gets measured on its stylesheet;
        within one extension, document order. Only this site's own assets: a
        CDN-hosted framework file would report that CDN's caching policy,
        which is not ours to fix.
        """
        html = self.homepage()
        if not html:
            return []
        own_netloc = urlsplit(self.url).netloc
        ranked: List[Tuple[int, int, str]] = []
        seen: Set[str] = set()
        for position, match in enumerate(ASSET_RE.finditer(html)):
            absolute = urljoin(self.url, match.group(1))
            if absolute in seen or urlsplit(absolute).netloc != own_netloc:
                continue
            seen.add(absolute)
            ext = urlsplit(absolute).path.rsplit(".", 1)[-1].lower()
            if ext in ASSET_EXTENSIONS:
                ranked.append((ASSET_EXTENSIONS.index(ext), position, absolute))
        return [asset for _, _, asset in sorted(ranked)]

    @staticmethod
    def _extension(asset: str) -> str:
        return urlsplit(asset).path.rsplit(".", 1)[-1].lower()

    @staticmethod
    def _is_too_small_to_compress(res: Any) -> bool:
        """True for an uncompressed response under MIN_COMPRESSIBLE_BYTES.

        Content-Length first, which a static host sends; otherwise the body,
        read whole (these are single build assets, fetched streamed).
        """
        headers = {k.lower(): v for k, v in res.headers.items()}
        if headers.get("content-encoding"):
            return False
        length = str(headers.get("content-length") or "")
        size = int(length) if length.isdigit() else len(res.content)
        return size < MIN_COMPRESSIBLE_BYTES

    def _fetch_asset_to_measure(
        self, assets: List[str],
    ) -> Tuple[Optional[str], Optional[requests.Response], Optional[str]]:
        """The asset and response the delivery check grades.

        The first of the best-ranked assets that can answer the compression
        question: anything not compressible (its caching is still measured),
        or a text file of at least MIN_COMPRESSIBLE_BYTES. When every text
        file probed is smaller than that, the first one is graded with its
        compression marked not applicable, rather than flagged for something
        gzip could not improve. Returns (asset, response, skip_reason), the
        last set only when nothing could be measured at all.
        """
        fallback: Optional[Tuple[str, requests.Response]] = None
        last_problem: Optional[str] = None
        for asset in assets[:MAX_ASSET_PROBES]:
            try:
                # Both encodings offered together, so the server picks its best and
                # we learn what it actually prefers rather than what it tolerates.
                res = self._get(asset, headers={"Accept-Encoding": "br, gzip, deflate"}, stream=True)
            except requests.RequestException as e:
                last_problem = f"could not fetch {asset}: {e}"
                continue
            if res.status_code != 200:
                last_problem = f"{asset} answered {res.status_code}"
                continue
            compressible = self._extension(asset) in COMPRESSIBLE_EXTENSIONS
            if compressible and self._is_too_small_to_compress(res):
                fallback = fallback or (asset, res)
                continue
            return asset, res, None
        if fallback:
            return fallback[0], fallback[1], None
        return None, None, last_problem or "no first-party CSS or JS asset referenced by the homepage"

    # ------------------------------------------------------ caching and bytes

    def check_asset_delivery(self) -> Dict[str, Any]:
        """Cache lifetime, revalidation and compression on a real build asset.

        Measured on an asset the homepage actually references rather than a
        guessed path, because the answer depends on the rules that matched that
        URL -- a `.htaccess` block keyed on `/assets/` says nothing about a
        file somewhere else, and probing a path that 404s would report the
        error document's headers as the site's caching policy.
        """
        assets = self._static_assets()
        if not assets:
            return _skipped("no first-party CSS or JS asset referenced by the homepage")

        asset, res, problem = self._fetch_asset_to_measure(assets)
        if not asset:
            return _skipped(problem)

        headers = {k.lower(): v for k, v in res.headers.items()}
        cache_control = headers.get("cache-control", "")
        encoding = (headers.get("content-encoding") or "").lower()
        etag = headers.get("etag")
        last_modified = headers.get("last-modified")

        max_age_match = re.search(r"max-age=(\d+)", cache_control)
        max_age = int(max_age_match.group(1)) if max_age_match else None

        findings: List[str] = []
        if "no-store" in cache_control or "no-cache" in cache_control:
            findings.append("build asset is served no-cache")
        elif max_age is None:
            findings.append("build asset has no max-age")
        elif max_age < MIN_ASSET_MAX_AGE:
            findings.append(f"build asset max-age is only {max_age}s")

        if not etag and not last_modified:
            # Without either, a client that has the file still cannot ask
            # "has this changed?" and gets the whole body back every time.
            findings.append("no ETag or Last-Modified, so nothing can be revalidated")

        compressible = (self._extension(asset) in COMPRESSIBLE_EXTENSIONS
                        and not self._is_too_small_to_compress(res))
        if not compressible:
            # A font or an image is already compressed, and a text file under
            # MIN_COMPRESSIBLE_BYTES gains nothing from gzip, so there is no
            # finding to make either way.
            pass
        elif not encoding:
            findings.append("served uncompressed despite Brotli and gzip being offered")
        elif encoding != "br" and encoding not in ("gzip", "x-gzip"):
            # An encoding that is neither Brotli nor gzip is unusual enough to name.
            findings.append(f"compressed with {encoding}, not Brotli or gzip")
        # gzip is a pass (10/01/2026): it is correct and universally
        # supported, and the host does not serve Brotli, so a notice here was
        # one no site could clear. It is reported as `content_encoding` and
        # `brotli`, so the gap stays visible without colouring the card.

        return {
            "status": "notice" if findings else "pass",
            "asset": asset,
            "compression_applicable": compressible,
            "cache_control": cache_control or None,
            "max_age": max_age,
            "content_encoding": encoding or None,
            "brotli": encoding == "br" if compressible else None,
            "has_etag": bool(etag),
            "has_last_modified": bool(last_modified),
            "findings": findings,
        }

    def check_page_compression(self) -> Dict[str, Any]:
        """Whether the homepage HTML itself arrives compressed.

        The asset check above never looks at the page: it grades one CSS or JS
        file, and on an Astro site that is often a script stub too small to
        count. On 11/29/2026 three sites' home pages (75-106 KB) went out with
        no Content-Encoding for days because a `.htaccess` that names any type
        for DEFLATE replaces the host's whole list -- the page, the biggest
        thing every visitor downloads, was the part nobody measured.
        """
        html = self.homepage()
        res = self._homepage_response
        if html is None or res is None:
            return _skipped("homepage could not be read")
        headers = {k.lower(): v for k, v in res.headers.items()}
        encoding = (headers.get("content-encoding") or "").lower()
        size = len(res.content)
        if encoding:
            return {"status": "pass", "content_encoding": encoding, "finding": None}
        if size < MIN_COMPRESSIBLE_BYTES:
            return {"status": "pass", "content_encoding": None, "bytes": size, "finding": None}
        return {
            "status": "fail",
            "content_encoding": None,
            "bytes": size,
            "finding": (f"the homepage HTML ({size // 1024} KB) is served uncompressed although gzip "
                        "was offered -- an AddOutputFilterByType DEFLATE line in .htaccess replaces "
                        "the host's whole list, so it must name text/html and the script types too"),
        }

    # ------------------------------------------------------------------ CORS

    def check_cors(self) -> Dict[str, Any]:
        """Whether the site hands its HTML to any origin that asks.

        `Access-Control-Allow-Origin: *` on a static marketing page is close to
        harmless -- the content is public either way. It is worth a line
        because it is almost always unintended, copied from an API's
        configuration, and because paired with `Allow-Credentials` it stops
        being harmless at all. That pair is the finding; the wildcard alone is
        a note.
        """
        try:
            res = self._get(self.url, headers={"Origin": "https://example.invalid"})
        except requests.RequestException as e:
            return _skipped(f"could not fetch {self.url}: {e}")

        headers = {k.lower(): v for k, v in res.headers.items()}
        allow_origin = headers.get("access-control-allow-origin")
        allow_credentials = (headers.get("access-control-allow-credentials") or "").lower() == "true"

        if allow_origin == "*" and allow_credentials:
            status, finding = "fail", "wildcard CORS origin combined with Allow-Credentials"
        elif allow_origin == "*":
            status, finding = "notice", "wildcard CORS origin on the site's HTML"
        elif allow_origin == "https://example.invalid":
            status, finding = "fail", "CORS reflects any requesting origin back"
        else:
            status, finding = "pass", None

        return {
            "status": status,
            "allow_origin": allow_origin,
            "allow_credentials": allow_credentials,
            "finding": finding,
        }

    # -------------------------------------------------------------- presence

    def check_privacy_policy(self) -> Dict[str, Any]:
        """A privacy policy that a visitor can actually reach.

        The homepage's own links are the real answer: a policy is only useful
        if something points at it, and a page sitting at a conventional URL
        that nothing links to satisfies no regulator and no visitor. The path
        probe is a fallback, so a site linking from a footer script still gets
        credit.
        """
        html = self.homepage()
        if html is None:
            return _skipped("homepage could not be read")

        linked = re.search(r'href=["\']([^"\']*privacy[^"\']*)["\']', html, re.I)
        if linked:
            return {"status": "pass", "linked_from_homepage": True,
                    "url": urljoin(self.url, linked.group(1))}

        for path in PRIVACY_PATHS:
            candidate = urljoin(self.url, path)
            try:
                res = self._http.head(candidate, timeout=PROBE_TIMEOUTS.standard,
                                    allow_redirects=True, headers={"User-Agent": USER_AGENT})
            except requests.RequestException:
                continue
            if res.status_code == 200:
                return {"status": "notice", "linked_from_homepage": False, "url": candidate,
                        "finding": "a privacy policy exists but the homepage does not link to it"}

        return {"status": "notice", "linked_from_homepage": False, "url": None,
                "finding": "no privacy policy found or linked"}

    def check_video_formats(self) -> Dict[str, Any]:
        """WebM or AV1 alongside MP4, on pages that carry video at all.

        Skipped rather than passed where there is no `<video>` element: "this
        page has no videos" and "this page's videos are well encoded" are
        different answers, and a site that later adds an MP4-only video should
        start failing rather than inherit an old pass.
        """
        html = self.homepage()
        if html is None:
            return _skipped("homepage could not be read")

        blocks = VIDEO_BLOCK_RE.findall(html)
        if not blocks:
            return _skipped("no <video> element on the homepage")

        modern, mp4_only, ambient = 0, 0, 0
        for block in blocks:
            if AMBIENT_VIDEO_MARK in block.lower():
                # The deploy tool's ambient-video block: a silent, decorative loop,
                # 700 KB at most, MP4 by design (its schema and build gate read
                # the MP4 header), loaded only after the page has. Not a miss.
                ambient += 1
                continue
            sources = " ".join(SOURCE_SRC_RE.findall(block)).lower() + " " + block.lower()
            if any(fmt in sources for fmt in MODERN_VIDEO_TYPES):
                modern += 1
            elif "mp4" in sources:
                mp4_only += 1

        return {
            "status": "notice" if mp4_only else "pass",
            "video_count": len(blocks),
            "with_modern_format": modern,
            "mp4_only": mp4_only,
            "ambient_loops": ambient,
        }

    # ------------------------------------------------------------------- run

    def run_full_check(self) -> Optional[Dict[str, Any]]:
        if not self.url:
            return None
        try:
            results = {
                "asset_delivery": self.check_asset_delivery(),
                "page_compression": self.check_page_compression(),
                "cors": self.check_cors(),
                "privacy_policy": self.check_privacy_policy(),
                "video_formats": self.check_video_formats(),
            }
        except Exception as e:
            logger.warning(
                f"Delivery check failed for '{self.site_config.get('site_name')}': {e}. "
                f"Reporting it as unavailable rather than as a pass."
            )
            return {"status": "error", "error": str(e)}

        statuses = [r.get("status") for r in results.values()]
        if "fail" in statuses:
            status = "fail"
        elif all(s == "skipped" for s in statuses):
            status = "skipped"
        elif "notice" in statuses:
            status = "notice"
        else:
            status = "pass"

        return {"status": status, **results}

"""The Playwright page probe behind the browser health check: three viewports, console errors, broken assets and the page audit."""
import time
import threading
from typing import Any, Callable, Dict

from src.health.ad_free_browser import launch_ad_free, new_ad_free_context
from src.health.console_error_classifier import ConsoleErrorClassifier
from src.health.error_text import first_line
from src.health.page_rules import CONSOLE_ERROR_TYPES, asset_response_fails, page_answer_fails
from src.health.site_requests import SiteRequests
from src.logging.logger import logger

#: Playwright's sync API launches its driver in a background thread it manages
#: itself and is not documented as safe to enter from two application threads
#: at once. This process runs both a timed sweep (src/health/scheduler.py,
#: already serialised site-by-site) and on-demand checks triggered from the
#: API (src/api/tasks.py, each in its own new thread with only a *per-site*
#: lock) -- so a sweep and an on-demand check for a *different* site could
#: still call `sync_playwright()` at the same moment. On 2026-09-14 that
#: appears to have happened once: the next browser check in this process
#: failed to launch with 'PlaywrightContextManager' object has no attribute
#: '_playwright' (the driver connection died before the callback that assigns
#: it), and every browser check since has failed the same way -- the driver
#: does not recover, only a process restart does. Serialising every browser
#: check behind one process-wide lock, regardless of which site or thread
#: asked, is cheaper than that outage and costs nothing a sweep was not
#: already paying (checks were already run one at a time within a sweep).
_PLAYWRIGHT_LOCK = threading.Lock()


class BrowserProbe:
    """Loads one page in headless Chromium and reports what a visitor's browser would meet.

    `fallback` is the plain-HTTP check run when the browser cannot start, so
    reachability is still measured (see `_probe_failure`).
    """

    def __init__(self, url: str, verify_ssl: bool, http: SiteRequests, *,
                 expect_adsense: bool, forbid_adsense: bool,
                 fallback: Callable[..., Dict[str, Any]]) -> None:
        self.url = url
        self.verify_ssl = verify_ssl
        self._http = http
        self.expect_adsense = expect_adsense
        self.forbid_adsense = forbid_adsense
        self._run_fallback = fallback

    def run(self, site_name: str, check_id: str, screenshots_dir: str, timeout_ms: int = 15000) -> Dict[str, Any]:
        """Run the page check; see `HTTPHealthCheck.run_browser_check`."""
        import os
        from playwright.sync_api import sync_playwright

        from src.health import og_image_check, page_audit

        console_errors = []
        failed_asset_requests = []
        # Every URL the page asked for. Analytics is judged on what fired, not
        # on what the markup contains -- see page_audit.check_analytics.
        requested_urls = []
        status_code = 0
        start = time.perf_counter()

        # Broken images (a 404'd asset, or one that never got regenerated after a
        # cache flush/theme change) don't throw a JS error, so page.on("console")
        # never sees them. Catch them two ways instead, on the same page load
        # that's already open for the screenshot: any failed image/CSS/JS/font
        # network response, and any <img> that loaded but rendered at 0 width.
        MAX_ASSET_ISSUES = 50

        def handle_response(response):
            try:
                req = response.request
                if asset_response_fails(req.resource_type, response.status):
                    if len(failed_asset_requests) < MAX_ASSET_ISSUES:
                        failed_asset_requests.append({
                            "url": response.url[:300],
                            "status": response.status,
                            "resource_type": req.resource_type,
                        })
            except Exception:
                # Response handler failure is optional enrichment; page still loads and screenshots captured.
                pass

        MAX_TRACKED_REQUESTS = 400

        def handle_request(request):
            try:
                if len(requested_urls) < MAX_TRACKED_REQUESTS:
                    requested_urls.append(request.url[:300])
            except Exception:
                pass

        def handle_console(msg):
            if msg.type in CONSOLE_ERROR_TYPES:
                loc = msg.location or {}
                raw_url = str(loc.get("url", "") if isinstance(loc, dict) else getattr(loc, "url", ""))
                max_len = ConsoleErrorClassifier.MAX_ERROR_TEXT_LENGTH
                console_errors.append({
                    "text": msg.text,
                    "location": {
                        "url": raw_url if len(raw_url) <= max_len else raw_url[:max_len] + "…",
                        "lineNumber": int(loc.get("lineNumber", 0) if isinstance(loc, dict) else getattr(loc, "lineNumber", 0)),
                        "columnNumber": int(loc.get("columnNumber", 0) if isinstance(loc, dict) else getattr(loc, "columnNumber", 0)),
                    },
                })

        # Calculate YYYY-MM directory
        year_month = time.strftime("%Y-%m", time.gmtime())
        site_screenshots_dir = os.path.join(screenshots_dir, site_name, year_month)
        os.makedirs(site_screenshots_dir, exist_ok=True)

        desktop_filename = f"{check_id}_desktop.png"
        tablet_filename = f"{check_id}_tablet.png"
        mobile_filename = f"{check_id}_mobile.png"

        desktop_path = os.path.join(site_screenshots_dir, desktop_filename)
        # 768x1024 is the iPad portrait viewport and, more usefully, the width
        # every common CSS framework puts a breakpoint at -- so it is the size
        # most likely to catch a layout that was only ever looked at on the two
        # widths already captured.
        tablet_path = os.path.join(site_screenshots_dir, tablet_filename)
        mobile_path = os.path.join(site_screenshots_dir, mobile_filename)

        # "The browser never started" and "the site did not answer" are
        # different facts and must not both surface as status_code 0. A
        # Playwright driver that fails to launch reports itself as an opaque
        # AttributeError ('PlaywrightContextManager' object has no attribute
        # '_playwright' -- the connection died before the callback that assigns
        # it), which was being rendered on the dashboard as "Site unreachable"
        # and marking healthy sites critical. See _probe_failure below.
        browser_started = False
        # Initialised here, not inside the `with`, so a page that dies partway
        # through still returns whatever the audit had already established.
        audit: Dict[str, Any] = {}
        # Likewise: findings gathered before a crash survive it (see the except branch).
        broken_images: list = []

        try:
            with _PLAYWRIGHT_LOCK, sync_playwright() as p:
                # 1. Desktop Screenshot & Console Logs
                browser = launch_ad_free(p.chromium)
                browser_started = True
                desktop_context = new_ad_free_context(
                    browser,
                    viewport={"width": 1280, "height": 800},
                    ignore_https_errors=not self.verify_ssl
                )
                desktop_page = desktop_context.new_page()
                desktop_page.on("console", handle_console)
                desktop_page.on("response", handle_response)
                desktop_page.on("request", handle_request)

                response = desktop_page.goto(self.url, timeout=timeout_ms, wait_until="load")
                if response:
                    status_code = response.status
                # Captured right after the page's own 'load' event fires, before
                # any of the lazy-image-detection or screenshot work below —
                # that work's duration must never leak into the reported
                # response time, or a check that scrolls a long page looks
                # like a slow site regardless of how fast the site actually is.
                load_duration_ms = int((time.perf_counter() - start) * 1000)

                desktop_page.wait_for_timeout(500)

                # Scroll through the full page before checking for broken
                # images. Below-the-fold <img loading="lazy"> elements have
                # naturalWidth === 0 until the browser actually triggers their
                # fetch, which native lazy-loading only does once the image
                # nears the viewport — a real visitor scrolling the page
                # causes this; a page that never scrolls does not, and every
                # lazy image below the fold reads as "broken" even though it
                # loads fine (confirmed live on one site — 4 images
                # flagged, all returned 200 on direct fetch).
                desktop_page.evaluate("""
                    async () => {
                        const step = Math.max(window.innerHeight, 200);
                        const height = document.body.scrollHeight;
                        for (let y = 0; y < height; y += step) {
                            window.scrollTo(0, y);
                            await new Promise(r => setTimeout(r, 120));
                        }
                        window.scrollTo(0, 0);
                    }
                """)
                try:
                    desktop_page.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    # Some pages never go fully idle (polling scripts, live
                    # widgets) — the scroll pass above already gave lazy
                    # images their best chance to load either way.
                    pass
                desktop_page.wait_for_timeout(300)

                # `complete` is what separates broken from not-yet-requested:
                # an image whose fetch failed is complete with no width, while
                # a lazy image inside a hidden container (one site's
                # later reveal pairs) is never requested until the page shows
                # it, so scrolling cannot load it and it reads as not complete.
                broken_images = desktop_page.evaluate("""
                    () => Array.from(document.images)
                        .filter(img => img.complete && img.naturalWidth === 0 && img.src)
                        .slice(0, 50)
                        .map(img => ({ src: (img.currentSrc || img.src).slice(0, 300), alt: (img.alt || "").slice(0, 150) }))
                """)

                desktop_page.screenshot(path=desktop_path)

                # A Google tag that has loaded but not yet sent a hit is the
                # shape of a real fault -- and also the shape of a site that
                # defers analytics on purpose. One site schedules
                # its loader through requestIdleCallback with a 4s timeout, so
                # the tag arrived at 3.3s and the hit at 4.3s, both after this
                # check had already looked and called it broken.
                #
                # So wait, but only when about to report: a site whose hit has
                # already landed pays nothing, and a site that never fires pays
                # this once. Judging it earlier and being wrong is worse than
                # judging it later and being right, because a check that fires
                # on well-optimised sites is one people stop reading.
                if page_audit.analytics_needs_settling(requested_urls):
                    desktop_page.wait_for_timeout(page_audit.ANALYTICS_SETTLE_MS)

                # Everything the loaded document can be asked about, before the
                # context closes. Ordered cheapest first so a page that dies
                # mid-audit still yields the earlier answers; each function
                # reports its own failure as "skipped" rather than raising.
                audit = {
                    "mixed_content": page_audit.check_mixed_content(desktop_page, self.url),
                    "meta": page_audit.check_meta(desktop_page),
                    "image_formats": page_audit.check_image_formats(desktop_page),
                    "navigation_desktop": page_audit.check_navigation(desktop_page),
                    # Last: it injects a script from a CDN and is the only part
                    # that reaches off the page, so a failure here must not cost
                    # the answers above.
                    "accessibility": page_audit.check_accessibility(desktop_page),
                }
                desktop_context.close()

                # 2. Tablet screenshot. No audit re-run: the DOM assertions
                # above are viewport-independent, and the one that is not
                # (navigation visibility) is checked again at mobile width
                # below, which is where a menu actually collapses.
                tablet_context = new_ad_free_context(
                    browser,
                    viewport={"width": 768, "height": 1024},
                    ignore_https_errors=not self.verify_ssl
                )
                tablet_page = tablet_context.new_page()
                tablet_page.goto(self.url, timeout=timeout_ms, wait_until="load")
                tablet_page.wait_for_timeout(500)
                tablet_page.screenshot(path=tablet_path)
                tablet_context.close()

                # 3. Mobile Screenshot (using iPhone viewport/UA)
                mobile_context = new_ad_free_context(
                    browser,
                    viewport={"width": 375, "height": 667},
                    user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
                    is_mobile=True,
                    has_touch=True,
                    ignore_https_errors=not self.verify_ssl
                )
                mobile_page = mobile_context.new_page()
                mobile_page.goto(self.url, timeout=timeout_ms, wait_until="load")
                mobile_page.wait_for_timeout(500)
                mobile_page.screenshot(path=mobile_path)
                # The one audit worth repeating at this width. A desktop menu
                # that collapses to a hamburger is correct; one that collapses
                # to nothing is a site with no navigation on a phone, and the
                # desktop pass cannot see the difference.
                audit["navigation_mobile"] = page_audit.check_navigation(mobile_page)
                mobile_context.close()

                browser.close()

            # Enrich raw errors with severity + fingerprint
            enriched_errors = ConsoleErrorClassifier.enrich(console_errors)

            # A health check fails only if there are non-ignored errors, a bad status
            # code, or a broken image/asset was detected on the page.
            unacknowledged_errors = [e for e in enriched_errors if e["severity"] != "ignored"]
            status = "pass"
            if page_answer_fails(status_code) or unacknowledged_errors or broken_images or failed_asset_requests:
                status = "fail"

            audit["analytics"] = page_audit.check_analytics(
                requested_urls, expect_adsense=self.expect_adsense,
                forbid_adsense=self.forbid_adsense,
            )
            # After the browser has closed, because it reaches off the page --
            # the markup naming an image and the image being served are
            # different facts, and only the second one decides whether a shared
            # link shows anything. See og_image_check's module docstring.
            audit["og_image"] = og_image_check.check_og_image(
                ((audit.get("meta") or {}).get("meta") or {}).get("og_image"), session=self._http)

            return {
                "status_code": status_code,
                "response_time_ms": load_duration_ms,
                "status": status,
                "console_errors": enriched_errors,
                "broken_images": broken_images,
                "failed_asset_requests": failed_asset_requests,
                "audit": audit,
                "screenshots": {
                    "year_month": year_month,
                    "desktop": desktop_filename,
                    "tablet": tablet_filename,
                    "mobile": mobile_filename,
                },
                "error": None,
                "probe_error": None,
            }
        except Exception as e:
            if not browser_started:
                return self._probe_failure(e, timeout_ms)

            duration_ms = int((time.perf_counter() - start) * 1000)
            return {
                "status_code": status_code,
                "response_time_ms": duration_ms,
                "status": "fail",
                "console_errors": console_errors,
                # Kept, not cleared: a crash after the page answered must not
                # erase what was already found, nor read as a clean pass.
                "broken_images": broken_images,
                "failed_asset_requests": failed_asset_requests,
                "audit": audit,
                "screenshots": None,
                "error": str(e),
                # The probe died part-way: the verdict is incomplete, never a pass.
                "probe_error": f"browser probe failed part-way: {e}",
            }

    def _probe_failure(self, exc: Exception, timeout_ms: int) -> Dict[str, Any]:
        """
        The headless browser could not be started, so nothing was learned about
        the page itself. Fall back to a plain HTTP request so reachability is
        still measured, and report the tooling failure separately from the
        site's own status -- a broken probe is our problem, not the site's, and
        rendering it as an outage is a lie the dashboard cannot recover from.
        """
        # This exception is the only evidence of *why* the driver died, and
        # nothing upstream of here logs it -- a prior occurrence (2026-09-14)
        # left no trace in app.log at all, which is why it went unnoticed
        # until every site on the dashboard read "degraded". `exc_info=True`
        # keeps whatever traceback Python attached, when there is one.
        logger.warning(f"Playwright browser check could not launch: {exc}", exc_info=True)
        fallback = self._run_fallback(timeout=max(1, timeout_ms // 1000))
        return {
            "status_code": fallback["status_code"],
            "response_time_ms": fallback["response_time_ms"],
            "status": fallback["status"],
            "console_errors": [],
            "broken_images": [],
            "failed_asset_requests": [],
            # No page was ever loaded, so there is nothing to audit -- and an
            # empty audit must read as "not looked at", never as "clean".
            "audit": {},
            "screenshots": None,
            "error": fallback.get("error"),
            "probe_error": f"Headless browser unavailable: {first_line(exc)}",
        }

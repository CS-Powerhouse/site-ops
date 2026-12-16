"""Assertions about a page that is already loaded.

`http_check.run_browser_check` opens a real Chromium desktop, tablet and mobile
session for every site on every run, to capture screenshots and console errors.
Everything here rides that page rather than fetching anything of its own: the
marginal cost of asking a loaded document for its canonical tag, its image
formats or its navigation is a DOM query, not a page load.

That is the whole reason these live together. Issue #10 listed accessibility,
mixed content, image formats, menu rendering, analytics and the meta/canonical
set as six separate gaps, each sounding like its own project. They are one
change, and splitting them would mean six page loads for what one already
provides.

Each function answers with `status` on the same ladder the rest of the app
uses, and every one of them can answer "skipped". Not being able to look is
never reported as having looked and found nothing -- that distinction is load
bearing here, because these run against live third-party sites and a blocked
CDN or a slow page is our problem, not the site's.
"""

from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse
from src.display.counts import counted

# Vendored, not fetched: the verdict changes only when this file does, and the
# test suite reaches nothing off this machine (vendor/axe-core/README.md).
AXE_CORE_VERSION = "4.13.0"
AXE_CORE_PATH = Path(__file__).resolve().parent / "vendor" / "axe-core" / "axe.min.js"

# Only these two impact levels are worth a finding. axe reports "minor" and
# "moderate" for things like a heading order that skips a level, which are real
# but are not a visitor being unable to use the page -- and a check that fires
# on every site every run is one people route around (the lesson from CSP being
# left advisory in 7e94690).
AXE_BLOCKING_IMPACTS = ("critical", "serious")

#: The standard the audit holds a page to, as axe-core's rule tags: WCAG 2.1 A and AA.
AXE_STANDARD_TAGS = ("wcag2a", "wcag2aa")
AXE_STANDARD_NAME = "WCAG 2.1 A and AA"

# Formats worth serving in 2026, and the ones worth flagging when they are the
# only thing on offer. GIF is deliberately absent: an animated GIF has no
# lossless modern equivalent that a still-image audit can recommend.
MODERN_IMAGE_FORMATS = ("webp", "avif")
LEGACY_IMAGE_FORMATS = ("jpg", "jpeg", "png")

# A page carrying fewer than this many images is not worth an opinion about
# image formats -- one stray PNG logo is not a performance finding.
IMAGE_AUDIT_MIN_IMAGES = 5

# Below this share of modern formats the page is worth flagging.
MODERN_IMAGE_TARGET = 0.5


def _skipped(reason: str) -> Dict[str, Any]:
    return {"status": "skipped", "reason": reason}


def check_mixed_content(page, page_url: str) -> Dict[str, Any]:
    """Subresources fetched over plain HTTP by an HTTPS page.

    A browser blocks active mixed content outright and shows the padlock as
    broken for passive, so this is a visitor-visible fault rather than a
    hygiene note -- but only on an HTTPS page. On an HTTP page every resource
    is "mixed" and the finding would be meaningless.
    """
    if not page_url.lower().startswith("https://"):
        return _skipped("page is not served over HTTPS, so mixed content is not a meaningful question")
    try:
        insecure = page.evaluate(
            """
            () => {
                const urls = new Set();
                const attr = (el, name) => el.getAttribute(name) || "";
                for (const el of document.querySelectorAll("img,script,link,iframe,audio,video,source,embed,object")) {
                    for (const name of ["src", "href", "data", "srcset"]) {
                        const value = attr(el, name);
                        if (value.toLowerCase().startsWith("http://")) urls.add(value.slice(0, 300));
                    }
                }
                return Array.from(urls).slice(0, 25);
            }
            """
        )
    except Exception as e:
        return _skipped(f"could not read the document: {e}")

    return {
        "status": "fail" if insecure else "pass",
        "insecure_urls": insecure,
        "count": len(insecure),
    }


def check_meta(page) -> Dict[str, Any]:
    """Canonical, Open Graph, Twitter card, and an accidental noindex.

    The noindex case is the one that matters most and is the least visible: a
    `noindex` left behind after a staging deploy removes the page from search
    with nothing on the page itself looking wrong. It is graded separately from
    the social tags for that reason -- a missing og:image is cosmetic, a
    noindex on a live marketing site is not.
    """
    try:
        meta = page.evaluate(
            """
            () => {
                const content = (selector) => {
                    const el = document.querySelector(selector);
                    return el ? (el.getAttribute("content") || el.getAttribute("href") || "").slice(0, 300) : null;
                };
                // og:image is resolved against the page, not reported raw. A
                // scraper resolves a relative one; a dashboard given the raw
                // string cannot fetch it, and would report a working image as
                // missing. `new URL` throws on a value that is not a URL at
                // all, which is itself the honest answer.
                const resolved = (selector) => {
                    const raw = content(selector);
                    if (!raw) return null;
                    try { return new URL(raw, document.location.href).href.slice(0, 500); }
                    catch (e) { return null; }
                };
                return {
                    canonical: content('link[rel="canonical"]'),
                    robots: content('meta[name="robots"]'),
                    og_title: content('meta[property="og:title"]'),
                    og_description: content('meta[property="og:description"]'),
                    og_image: resolved('meta[property="og:image"]'),
                    twitter_card: content('meta[name="twitter:card"]'),
                    title: (document.title || "").slice(0, 300),
                };
            }
            """
        )
    except Exception as e:
        return _skipped(f"could not read the document: {e}")

    robots = (meta.get("robots") or "").lower()
    noindex = "noindex" in robots

    missing_social = [
        name for name in ("og_title", "og_description", "og_image", "twitter_card")
        if not meta.get(name)
    ]

    if noindex:
        status = "fail"
    elif not meta.get("canonical") or missing_social:
        status = "notice"
    else:
        status = "pass"

    return {
        "status": status,
        "noindex": noindex,
        "canonical": meta.get("canonical"),
        "missing_social": missing_social,
        "meta": meta,
    }


def check_image_formats(page) -> Dict[str, Any]:
    """How many of the page's images are served in a modern format.

    Counts what the browser actually fetched (`currentSrc`), not what the
    markup asked for, so a `<picture>` serving AVIF to Chromium is credited
    even where the `<img src>` fallback is a JPEG. Counting the markup instead
    would report every correctly-built responsive image as legacy.
    """
    try:
        srcs: List[str] = page.evaluate(
            """
            () => Array.from(document.images)
                .map(img => (img.currentSrc || img.src || ""))
                .filter(Boolean)
                .slice(0, 200)
            """
        )
    except Exception as e:
        return _skipped(f"could not read the document: {e}")

    counts: Dict[str, int] = {}
    legacy_examples: List[str] = []
    for src in srcs:
        ext = urlparse(src).path.rsplit(".", 1)[-1].lower() if "." in urlparse(src).path else ""
        if not ext or len(ext) > 5:
            # A data: URI or an extensionless CDN URL. Uncountable either way,
            # and guessing from the URL would invent findings.
            ext = "unknown"
        counts[ext] = counts.get(ext, 0) + 1
        if ext in LEGACY_IMAGE_FORMATS and len(legacy_examples) < 10:
            legacy_examples.append(src[:300])

    known = sum(count for ext, count in counts.items() if ext != "unknown")
    modern = sum(counts.get(ext, 0) for ext in MODERN_IMAGE_FORMATS)

    if known < IMAGE_AUDIT_MIN_IMAGES:
        return {
            "status": "pass",
            "reason": f"only {counted(known, 'image')} with a readable format; too few to have an opinion about",
            "counts": counts,
            "modern_share": None,
        }

    share = modern / known
    return {
        "status": "notice" if share < MODERN_IMAGE_TARGET else "pass",
        "counts": counts,
        "modern_share": round(share, 2),
        "legacy_examples": legacy_examples,
    }


def check_navigation(page) -> Dict[str, Any]:
    """Whether a menu exists and its links are actually usable.

    "Renders and is clickable" is two questions, and there is a third before
    either of them: whether this site has anywhere to navigate to. A one-page
    site with no menu is a design, not a fault -- one live site is
    exactly that, with no `<nav>`, no navigation role and no links in its
    header, and an earlier version of this check degraded it forever for
    something nobody intends to change. So the internal-link count decides
    whether the question applies at all.

    Where it does apply, a `<nav>` full of anchors that are `display: none` at
    this viewport is the mobile-menu-behind-a-toggle case and is correct. One
    whose anchors have no `href`, or which has none at all, is a navigation
    that looks present in the DOM and does nothing.
    """
    try:
        nav = page.evaluate(
            """
            () => {
                const navs = Array.from(document.querySelectorAll('nav, [role="navigation"], header ul'));
                const links = [];
                for (const n of navs) {
                    for (const a of n.querySelectorAll("a")) {
                        const rect = a.getBoundingClientRect();
                        const style = window.getComputedStyle(a);
                        links.push({
                            text: (a.textContent || "").trim().slice(0, 80),
                            href: a.getAttribute("href"),
                            visible: rect.width > 0 && rect.height > 0
                                     && style.visibility !== "hidden" && style.display !== "none",
                        });
                    }
                }
                // Somewhere else on this site, reached from this page. Anchors,
                // query strings and off-site links do not count as somewhere else.
                const here = window.location.origin + window.location.pathname;
                const internal = new Set();
                for (const a of document.querySelectorAll("a[href]")) {
                    let url;
                    try { url = new URL(a.getAttribute("href"), window.location.href); }
                    catch (e) { continue; }
                    if (url.origin !== window.location.origin) continue;
                    const target = url.origin + url.pathname;
                    if (target !== here) internal.add(target);
                }
                const toggle = document.querySelector(
                    '[aria-controls][aria-expanded], button.menu-toggle, .hamburger, [class*="menu-toggle"], [class*="nav-toggle"]'
                );
                return {
                    found: navs.length,
                    links: links.slice(0, 100),
                    has_toggle: Boolean(toggle),
                    internal_pages: internal.size,
                };
            }
            """
        )
    except Exception as e:
        return _skipped(f"could not read the document: {e}")

    links = nav.get("links") or []
    internal_pages = nav.get("internal_pages", 0)
    base = {
        "has_toggle": nav.get("has_toggle", False),
        "internal_pages": internal_pages,
    }

    if not nav.get("found") or not links:
        if not internal_pages:
            # Nowhere to go. A menu here would be a menu of one item.
            return {
                "status": "pass",
                "reason": "single-page site: no other internal page is linked from here",
                "link_count": 0,
                "visible_count": 0,
                **base,
            }
        return {
            "status": "notice",
            "reason": f"no navigation region, though {counted(internal_pages, 'other internal page')} {'is' if internal_pages == 1 else 'are'} linked from this page",
            "link_count": 0,
            "visible_count": 0,
            **base,
        }

    linked = [link for link in links if (link.get("href") or "").strip()]
    visible = [link for link in linked if link.get("visible")]

    if not linked:
        status = "fail"
        reason = f"{counted(len(links), 'navigation item')}, none of them carrying an href"
    elif not visible and not nav.get("has_toggle"):
        status = "fail"
        reason = f"{counted(len(linked), 'navigation link')}, none visible and no control to reveal them"
    else:
        status = "pass"
        reason = None

    return {
        "status": status,
        "reason": reason,
        "link_count": len(linked),
        "visible_count": len(visible),
        **base,
    }


def blocking_violations(violations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The violations of an impact worth a finding; the others are reported, not failed on."""
    return [v for v in violations if v.get("impact") in AXE_BLOCKING_IMPACTS]


def check_accessibility(page) -> Dict[str, Any]:
    """axe-core against the loaded page, counting only serious violations.

    Injected from the vendored build. When that fails the check is skipped,
    never passed: an accessibility verdict nobody computed must not render as
    an accessible page.
    """
    try:
        # Evaluated through the debugger protocol, not added as a <script>: a site
        # that enforces script-src refuses
        # an injected inline script and the scan was skipped. Evaluation is not
        # subject to the page's CSP, so no bypass is switched on for the page.
        page.evaluate(AXE_CORE_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        return _skipped(f"could not load axe-core {AXE_CORE_VERSION} from {AXE_CORE_PATH}: {e}")

    try:
        result = page.evaluate(
            """
            async (tags) => {
                const run = await axe.run(document, {
                    resultTypes: ["violations"],
                    runOnly: { type: "tag", values: tags },
                });
                return run.violations.map(v => ({
                    id: v.id,
                    impact: v.impact,
                    help: (v.help || "").slice(0, 200),
                    nodes: v.nodes.length,
                }));
            }
            """,
            list(AXE_STANDARD_TAGS),
        )
    except Exception as e:
        return _skipped(f"axe-core did not run: {e}")

    blocking = blocking_violations(result)
    return {
        "status": "fail" if blocking else "pass",
        "violations": result[:25],
        "blocking_count": len(blocking),
        "total_count": len(result),
        "standard": AXE_STANDARD_NAME,
    }


#: How long to wait for a deferred analytics hit before concluding none is
#: coming. Sized against the worst deferral in the fleet: one live site
#: schedules its loader through `requestIdleCallback(..., {timeout: 4000})`, and
#: measured on 2026-09-07 the tag arrived at 3.3s and the hit at 4.3s. Six
#: seconds clears that with room, and is only ever paid by a site that looks
#: like it is failing.
ANALYTICS_SETTLE_MS = 6000


def analytics_needs_settling(requests: List[str]) -> bool:
    """Would we report 'loads but never fires' if we judged right now?

    Asked before waiting rather than after, so the wait is paid only by a site
    about to be accused. A page whose hit has already landed, or which has no
    analytics at all, is judged immediately and costs nothing.
    """
    fired = _tags_fired(requests)
    return (fired["gtag"] or fired["gtm"]) and not fired["ga4"]


def _tags_fired(requests: List[str]) -> Dict[str, bool]:
    joined = " ".join(requests).lower()
    return {
        "ga4": "google-analytics.com/g/collect" in joined or "analytics.google.com/g/collect" in joined,
        "gtm": "googletagmanager.com/gtm.js" in joined,
        "gtag": "googletagmanager.com/gtag/js" in joined,
        "adsense": "pagead2.googlesyndication.com" in joined or "googleads.g.doubleclick.net" in joined,
    }


def check_analytics(requests: List[str], expect_adsense: bool = False,
                    forbid_adsense: bool = False) -> Dict[str, Any]:
    """Whether the tags actually fired, judged from the network, not the markup.

    A gtag script present in the HTML and a gtag script that sent a hit are
    different facts, and only the second means analytics is working. A
    misconfigured measurement ID, a consent banner blocking the tag, or an ad
    blocker in the check's own environment all leave the script tag in place
    and send nothing -- so this reads the requests the page actually made.

    `requests` is every URL the page requested, collected by the caller from
    the same page load. `expect_adsense` and `forbid_adsense` come from the
    property's advertising policy in the registry: enabled, and not
    permitted. An ad on a site that may not carry one is a policy breach, not
    a notice, so it is reported under `breaches` for the caller to grade.
    """
    fired = _tags_fired(requests)

    # Loading gtag.js but never sending a hit is the specific failure worth
    # naming: the site looks instrumented and is collecting nothing.
    loaded_not_firing = (fired["gtag"] or fired["gtm"]) and not fired["ga4"]

    missing = []
    if loaded_not_firing:
        missing.append("a Google tag loads but no analytics hit was sent")
    if expect_adsense and not fired["adsense"]:
        missing.append("AdSense is configured for this site but no ad request was made")

    breaches = []
    if forbid_adsense and fired["adsense"]:
        breaches.append("this page made an ad request, and this property's policy does not permit ads")

    return {
        "status": "fail" if breaches else "notice" if missing else "pass",
        "fired": fired,
        "findings": missing,
        "breaches": breaches,
    }

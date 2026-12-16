"""Graders for what a visitor sees and what search engines read: the page itself,
its links, sitemaps, headers, delivery and speed.

Each grader is a pure function of one run's GradingInputs that yields findings.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Tuple

from src.config.estate_hook import EstateHook
from src.health.grading.inputs import GradingInputs
from src.health.page_audit import blocking_violations
from src.health.severity import DEGRADED, NOTICE, Finding
from src.display.counts import counted, noun


def _fact_judge(module: str) -> EstateHook:
    """A fact check's own `findings`, named: only the estate runs these checks (site_facts.py),
    and `judge_fact` calls it only for a check that ran, so the public edition never imports it."""
    return EstateHook(f"src.health.{module}", "findings")


def soft_404(r: GradingInputs) -> Iterator[Finding]:
    if (r.static.get("soft_404") or {}).get("status") == "fail":
        # A missing page answering 200 tells crawlers it exists, and tells a
        # visitor nothing. Wrong for both.
        yield Finding(DEGRADED, "A missing page answers 200 rather than 404 (soft 404)")


def page_audit(r: GradingInputs) -> Iterator[Finding]:
    """The checks that ride the page load.

    A "skipped" sub-check contributes nothing at either level, deliberately.
    Every one of these can fail to run -- a page that navigates away
    mid-query, say -- and the difference between "we could not look" and "we
    looked and it was fine" is the one distinction this module is careful
    about. `checks.http.audit` still carries the skip and its reason.
    """
    degraded, notices = _page_audit_texts(r.browser_res.get("audit") or {})
    for text in degraded:
        yield Finding(DEGRADED, text)
    for text in notices:
        yield Finding(NOTICE, text)


def _page_audit_texts(audit: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    degraded: List[str] = []
    notices: List[str] = []
    if not audit:
        return degraded, notices

    mixed = audit.get("mixed_content") or {}
    if mixed.get("status") == "fail":
        # The browser blocks active mixed content and breaks the padlock for
        # passive, so this is visible to a visitor rather than a hygiene note.
        degraded.append(f"{counted(mixed.get('count', 0), 'resource')} loaded over plain HTTP on an HTTPS page")

    meta = audit.get("meta") or {}
    if meta.get("noindex"):
        # The quietest serious fault a marketing site can have: nothing on the
        # page looks wrong and it leaves the index anyway.
        degraded.append("Page carries a noindex directive and will drop out of search")
    elif meta.get("status") == "notice":
        detail = []
        if not meta.get("canonical"):
            detail.append("no canonical tag")
        if meta.get("missing_social"):
            detail.append(f"missing {', '.join(meta['missing_social'])}")
        notices.append(f"Page metadata: {'; '.join(detail)}")

    for key, where in (("navigation_desktop", "desktop"), ("navigation_mobile", "mobile")):
        nav = audit.get(key) or {}
        if nav.get("status") == "fail":
            degraded.append(f"Navigation unusable on {where}: {nav.get('reason')}")
        elif nav.get("status") == "notice":
            notices.append(f"Navigation on {where}: {nav.get('reason')}")

    a11y = audit.get("accessibility") or {}
    if a11y.get("status") == "fail":
        worst = ", ".join(sorted({v["id"] for v in blocking_violations(a11y.get("violations", []))}))[:200]
        degraded.append(f"{counted(a11y['blocking_count'], 'serious accessibility violation')} "
                        f"({a11y.get('standard')}): {worst}")

    images = audit.get("image_formats") or {}
    if images.get("status") == "notice":
        notices.append(f"Only {int((images.get('modern_share') or 0) * 100)}% of images are WebP or AVIF")

    analytics = audit.get("analytics") or {}
    for finding in analytics.get("findings", []):
        notices.append(f"Analytics: {finding}")
    for breach in analytics.get("breaches", []):
        degraded.append(f"Advertising: {breach}")

    return degraded, notices


def static_files(r: GradingInputs) -> Iterator[Finding]:
    failing = [name for name in ("sitemap", "video_sitemap", "feed", "json_ld")
               if (r.static.get(name) or {}).get("status") == "fail"]
    failing += [f"{fname} (ancillary file)" for fname, res in (r.static.get("ancillary_files") or {}).items()
                if res.get("status") == "fail"]
    if failing:
        yield Finding(NOTICE, f"Static site {noun(len(failing), 'check')}: {', '.join(failing)}")


def design_system(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("design_system", _design_system_findings)


def _design_system_findings(result: Dict[str, Any]) -> Iterator[Finding]:
    if result.get("status") == "fail":
        # NOTICE, not DEGRADED: no visitor is affected by a missing design doc
        # or page, but it is real drift from the drive-wide standard and worth
        # surfacing every run until it is fixed.
        yield Finding(NOTICE, f"Design system: missing {', '.join(result.get('missing') or [])}")


def release_download(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("release_download", _fact_judge("release_download_check"))


def downloads(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("downloads", _fact_judge("downloads_check"))


def ads_txt(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("ads_txt", _fact_judge("ads_txt_check"))


def dependency_audit(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("dependency_audit", _fact_judge("dependency_audit_check"))


def portal(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("portal", _fact_judge("portal_check"))


def guarded_booking(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("guarded_booking", _fact_judge("guarded_booking_check"))


def adsense_status(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("adsense_status", _fact_judge("adsense_status_check"))


def adsense_fill(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("adsense_fill", _fact_judge("adsense_fill_check"))


def deploy_outcome(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("deploy_outcome", _fact_judge("deploy_outcome"))


def uncommitted_work(r: GradingInputs) -> Iterator[Finding]:
    yield from r.judge_fact("uncommitted_work", lambda result: _fact_judge("uncommitted_work_check")(result, r.timestamp))


def sitemap(r: GradingInputs) -> Iterator[Finding]:
    if r.sitemap_res.get("status") != "fail":
        return
    sitemaps = r.sitemap_res.get("sitemaps", {})
    detail = list(sitemaps.get("errors", []))
    for entry in sitemaps.get("regular_sitemaps", []) + sitemaps.get("video_sitemaps", []):
        if entry.get("status") == "fail":
            detail.append(f"{entry['url']}: "
                          f"{', '.join(entry.get('issues') or entry.get('invalid_entries') or ['invalid'])}")
    if (r.sitemap_res.get("video_coverage") or {}).get("status") == "fail":
        detail.append(r.sitemap_res["video_coverage"]["error"])
    yield Finding(NOTICE, f"Sitemap {noun(len(detail), 'issue')}: {'; '.join(detail) if detail else 'see checks.sitemap for details'}")


def video_ownership(r: GradingInputs) -> Iterator[Finding]:
    result = r.video_ownership_res
    if result.get("dead"):
        pages = ", ".join(f"{d['id']} on {d['page']}" for d in result["dead"][:5])
        # DEGRADED, not NOTICE: a dead embed is a visitor-visible defect, not
        # a search-engine hygiene issue -- the page really does show a broken
        # player.
        yield Finding(DEGRADED, f"Embedded video no longer plays: {pages}")
    if result.get("wrong_uploader"):
        pages = ", ".join(f"{d['id']} on {d['page']}" for d in result["wrong_uploader"][:5])
        yield Finding(NOTICE, f"Video sitemap claims a video not uploaded by a declared channel: {pages}")
    if result.get("youtube_unreachable"):
        yield Finding(NOTICE, result.get("reason", "Could not check embedded video against YouTube"))


def headers(r: GradingInputs) -> Iterator[Finding]:
    result = r.headers_res
    if not result or result.get("status") not in ("fail", "degraded"):
        return
    # NOTICE, not DEGRADED. These are real and should stay visible until fixed,
    # but the site is up, fast and correct -- and spending the word a 500
    # needs on a missing Referrer-Policy is what made the whole fleet read
    # degraded while four of five were serving fine.
    detail = []
    sec = result.get("security_headers") or {}
    if sec.get("missing"):
        detail.append(f"no {', '.join(sec['missing'])}")
    hsts = sec.get("hsts") or {}
    if hsts.get("staged"):
        detail.append(f"HSTS still at max-age={hsts['max_age']} (staging value)")
    routing = result.get("canonical_host") or {}
    # One routing finding outranks the rest: a site served in full over plain
    # HTTP with no redirect to TLS, where every first-time arrival gets the
    # site in the clear and HSTS never reaches them. Which findings those are
    # is decided by headers_check and carried in `serious_issues`, never
    # recognised here by wording.
    serious = routing.get("serious_issues") or []
    for text in serious:
        yield Finding(DEGRADED, f"Site reachable unencrypted: {text}")
    detail.extend([i for i in (routing.get("issues") or []) if i not in serious][:3])
    if detail:
        yield Finding(NOTICE, f"Header or routing {noun(len(detail), 'issue')}: {'; '.join(detail)}")
    elif not serious:
        yield Finding(NOTICE, "Header or routing issues: see checks.headers for details")


def vitals(r: GradingInputs) -> Iterator[Finding]:
    result = r.vitals_res or {}
    if result.get("status") not in ("degraded", "notice"):
        return
    detail = ", ".join(
        f"{name} {m.get('percentile')} ({(m.get('category') or '').lower().replace('_', ' ')})"
        for name, m in (result.get("metrics") or {}).items()
        if m.get("category") in ("POOR", "NEEDS_IMPROVEMENT"))
    # DEGRADED only for POOR: these are what real visitors experienced over 28
    # days, so a poor result is a visitor being failed now, not a lab score to
    # chase. "Needs improvement" is a notice.
    yield Finding(DEGRADED if result["status"] == "degraded" else NOTICE,
                  f"Core Web Vitals ({result.get('scope')}): {detail}")


def delivery(r: GradingInputs) -> Iterator[Finding]:
    """Caching, compression, CORS, privacy policy, video formats -- NOTICE, but one.

    Including the CORS `fail`: none of these stops a visitor using the site,
    and spending DEGRADED on a missing ETag is precisely what made the whole
    fleet read degraded while four of five were serving perfectly.

    The one DEGRADED: the homepage HTML served uncompressed. Every visitor
    downloads it four to five times larger, it has a one-line fix, and the
    11/25/2026 assessment's "assets served uncompressed" notice sat unread
    while three sites shipped pages of 75-106 KB whole (11/29/2026).
    """
    result = r.delivery_res
    if not result or result.get("status") in (None, "pass", "skipped", "error"):
        return
    page = result.get("page_compression") or {}
    if page.get("finding"):
        yield Finding(DEGRADED, f"Page compression: {page['finding']}")
    asset = result.get("asset_delivery") or {}
    if asset.get("findings"):
        yield Finding(NOTICE, f"Asset delivery: {'; '.join(asset['findings'])}")
    cors = result.get("cors") or {}
    if cors.get("finding"):
        yield Finding(NOTICE, f"CORS: {cors['finding']}")
    privacy = result.get("privacy_policy") or {}
    if privacy.get("finding"):
        yield Finding(NOTICE, f"Privacy policy: {privacy['finding']}")
    video = result.get("video_formats") or {}
    if video.get("mp4_only"):
        yield Finding(NOTICE, f"{counted(video['mp4_only'], 'video')} offered as MP4 only, with no WebM or AV1 alternative")


def link_crawl(r: GradingInputs) -> Iterator[Finding]:
    crawl = r.crawl_res or {}
    if crawl.get("ad_pages_count"):
        # DEGRADED, like the home-page ad-request breach: a property whose policy
        # does not permit ads is serving the AdSense script, whatever the cause.
        shown = ", ".join(crawl.get("ad_pages") or [])[:200]
        yield Finding(DEGRADED, f"Advertising: {counted(crawl['ad_pages_count'], 'page')} {'carries' if crawl['ad_pages_count'] == 1 else 'carry'} the AdSense script "
                                f"and this property's policy does not permit ads ({shown})")
    broken_estate = crawl.get("broken_estate") or []
    if broken_estate:
        # Its own finding rather than folded in with the internal ones, because
        # the page to go and fix is on a different site of yours and the
        # message has to say which. Same severity: both ends are ours.
        first = broken_estate[0]
        # The crawl is cached for up to 24h (link_crawl.py), so this finding can
        # be older than the report carrying it; it names its own age.
        yield Finding(DEGRADED,
                      f"{counted(len(broken_estate), 'broken link')} to another site in this estate, first "
                      f"{first['url']} on {first.get('found_on')}",
                      crawl.get("checked_at"))

    broken_internal = crawl.get("broken_internal") or []
    unreadable = crawl.get("pages_unreadable") or []
    if broken_internal or unreadable:
        # DEGRADED, not CRITICAL: the site serves, and a visitor who never
        # follows the broken link never notices. It is still measurably wrong
        # for the one who does, and nothing else here can see it.
        found = broken_internal[0].get("found_on") if broken_internal else unreadable[0].get("url")
        # One dead link is in both lists (the link, and the page the crawl then failed to read): count addresses.
        addresses = {entry.get("url") for entry in (*broken_internal, *unreadable)}
        yield Finding(DEGRADED, f"{counted(len(addresses), 'broken internal link')}, "
                                f"first on {found}")

    broken_external = crawl.get("broken_external") or []
    if broken_external:
        # NOTICE and not DEGRADED because the fault is on somebody else's
        # server, and only counted when the far end said 404 or 410.
        yield Finding(NOTICE, f"{counted(len(broken_external), 'broken external link')}, first "
                              f"{broken_external[0]['url']} on {broken_external[0].get('found_on')}")

    if crawl.get("hit_page_cap") or crawl.get("hit_target_cap"):
        # Said out loud, because the alternative is a clean-looking verdict over
        # partial coverage: one site once reported no broken links
        # across 75 pages while having 187.
        yield Finding(NOTICE, f"Link crawl stopped at its limit after {counted(crawl.get('pages_crawled'), 'page')} "
                              f"and {counted(crawl.get('links_checked'), 'link')}; the rest of the site was not checked")

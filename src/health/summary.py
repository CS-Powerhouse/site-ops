"""One definition of the at-a-glance shape a stored health snapshot flattens to.

Two readers want the same handful of facts out of a full health report: the
fleet dashboard, via `GET /api/sites`, and the portfolio snapshot this app
publishes for the hub. Written twice they would drift, and the two
surfaces would then disagree about the same site's state -- which is the exact
failure this app's own MISSION warns about when two systems hold one record.
"""

from __future__ import annotations

from typing import Any, Dict


def build_health_summary(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """
    Flatten a stored health snapshot into the at-a-glance shape a dashboard row
    renders from.

    A row's job is to answer "what is wrong, and with what" without a second
    request, so the summary carries the *reasons* for the verdict and the
    handful of vitals worth reading at a glance -- not just the verdict. A
    status word with no reason beside it is what sent an operator hunting for
    an outage that was really a broken screenshot probe.
    """
    checks = snapshot.get("checks") or {}
    http = checks.get("http") or {}
    static = checks.get("static") or {}
    sitemap = checks.get("sitemap") or {}
    wp_core = checks.get("wp_core") or {}
    git = checks.get("git") or {}
    headers = checks.get("headers") or {}
    # sec_headers, not `security`: `security` is already the static site's
    # security-probe result a few lines below, and the second assignment wins.
    # The collision read as "headers all set" on three sites that send none.
    sec_headers = headers.get("security_headers") or {}
    routing = headers.get("canonical_host") or {}
    console_errors = http.get("console_errors") or []
    active_errors = [e for e in console_errors if e.get("severity") != "ignored"]
    certificate = static.get("certificate") or {}
    security = static.get("security_probes") or {}
    domain = checks.get("domain") or {}
    dns = checks.get("dns") or {}
    crawl = checks.get("link_crawl") or {}
    database = checks.get("database") or {}
    enforcement = checks.get("form_enforcement") or {}
    delivery = checks.get("delivery") or {}
    backup = checks.get("backup_verification") or {}
    design_system = checks.get("design_system") or {}
    downloads = checks.get("downloads") or {}
    # The page-level assertions that ride the browser session. Only the
    # accessibility verdict is worth a vital; the rest are reasons, and a row
    # that carried every one of them would be a report rather than a glance.
    audit = http.get("audit") or {}

    return {
        "id": snapshot.get("id"),
        "timestamp": snapshot.get("timestamp"),
        "overall_status": snapshot.get("overall_status"),
        "status_reasons": snapshot.get("status_reasons") or [],
        "error_summary": http.get("error_summary", {}),
        "latest_console_errors": active_errors[:3],
        "vitals": {
            "status_code": http.get("status_code"),
            "response_time_ms": http.get("response_time_ms"),
            # The median-of-3 plain-request reading, not the single Playwright
            # page-load figure above -- see http_check.check_response_time_median.
            # A dashboard row is exactly the "single unlucky sample read as a
            # fact about the site" this guards against; the vital should
            # prefer this whenever it's available, the same way the
            # slow-response finding already does.
            "response_time_median_ms": http.get("response_time_median_ms"),
            "response_time_samples_ms": http.get("response_time_samples_ms"),
            "probe_error": http.get("probe_error"),
            "has_screenshots": bool(http.get("screenshots")),
            "broken_images": len(http.get("broken_images") or []),
            "failed_assets": len(http.get("failed_asset_requests") or []),
            "cert_days_remaining": certificate.get("days_remaining"),
            "cert_status": certificate.get("status"),
            "sitemap_status": sitemap.get("status"),
            "static_status": static.get("status"),
            "security_status": security.get("status"),
            "exposed_paths": security.get("exposed_paths") or [],
            "wp_core_version": wp_core.get("version"),
            # None where this app tracks no repository for the site -- which
            # is not the same as a clean tree, and must not render as one.
            "git_branch": git.get("branch") if git.get("available") else None,
            "git_uncommitted": git.get("uncommitted_count") if git.get("available") else None,
            "headers_status": headers.get("status"),
            "headers_missing": sec_headers.get("missing") or [],
            "hsts_staged": bool((sec_headers.get("hsts") or {}).get("staged")),
            "routing_status": routing.get("status"),
            "routing_issues": routing.get("issues") or [],
            # Domain expiry sits beside the certificate on purpose: they are the
            # same shape of finding (a date that quietly approaches) and the
            # domain one is the worse of the two to miss, since an expired
            # certificate is a bad afternoon and an expired domain can be bought
            # by somebody else.
            "domain_status": domain.get("status"),
            "domain_days_remaining": domain.get("days_remaining"),
            "domain_registrar": domain.get("registrar"),
            # What the names underneath every other check resolve to. A
            # "skipped" here means the resolver could not answer, and must not
            # render as a name that is fine -- the same distinction the backup
            # fields below exist to preserve.
            "dns_status": dns.get("status"),
            "dns_dangling": [
                f"{e.get('name')} -> {e.get('dangling_target')}"
                for e in dns.get("names") or [] if e.get("dangling_target")
            ],
            "dns_drift": (dns.get("drift") or {}).get("details") or [],
            # The crawl's answer can be up to a day old -- it is interval-gated
            # because it is the most expensive check here. `crawl_reused` is what
            # keeps "crawled just now and found nothing" distinguishable from
            # "last crawled yesterday", which a bare status word would not be.
            "crawl_status": crawl.get("status"),
            "crawl_pages": crawl.get("pages_crawled"),
            "crawl_broken_internal": len(crawl.get("broken_internal") or []) + len(crawl.get("pages_unreadable") or []),
            # Counted apart from both neighbours: a broken link to another
            # property in this estate is as much ours to fix as an internal one,
            # but the page to fix is on a different site.
            "crawl_broken_estate": len(crawl.get("broken_estate") or []),
            "crawl_broken_external": len(crawl.get("broken_external") or []),
            "crawl_reused": bool(crawl.get("reused")),
            # Four values to keep apart, as with the backup fields below:
            # "pass", "fail", "skipped" (nobody asked) and "not_applicable" (the
            # site has no database). Only "pass" means the database answered.
            # Whether the contact form's spam defences were proven to still
            # fire. "skipped" here means the proof could not be anchored, not
            # that the defences are fine -- see form_relay_check.
            "form_enforcement_status": enforcement.get("status"),
            "database_status": database.get("status"),
            "database_name": database.get("database"),
            "delivery_status": delivery.get("status"),
            "accessibility_status": (audit.get("accessibility") or {}).get("status"),
            "accessibility_blocking": (audit.get("accessibility") or {}).get("blocking_count"),
            # Whether the backups this app takes would actually restore.
            #
            # Four values a row must keep apart, and none of them is a pass but
            # one: "pass", "fail", "skipped" (a WordPress site whose backups
            # could not be read) and "not_applicable" (a static site, whose
            # repository is its backup). Never render a non-"pass" value as
            # healthy -- "we did not look" and "we looked and it was fine" are
            # the distinction this whole module exists to preserve.
            "backup_status": backup.get("status"),
            "backup_age_days": backup.get("age_days"),
            # "pass", "fail" or "skipped" (the registry could not place this
            # property's repository) -- never rendered as fine except on
            # "pass", same rule as every other status field on this row.
            # The site's declared downloads, free and paid. "not_applicable" is a site with no
            # manifest yet (or none to list) and "skipped" a manifest that could not be checked:
            # neither renders as a pass. Counts say how many files and which tier is wrong.
            "downloads_status": downloads.get("status"),
            "downloads_counts": downloads.get("counts") or {},
            "design_system_status": design_system.get("status"),
            "design_system_missing": design_system.get("missing") or [],
        },
    }

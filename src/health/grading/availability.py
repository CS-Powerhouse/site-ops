"""Graders for whether visitors can reach the site, and what is exposed or expiring.

Each grader is a pure function of one run's GradingInputs that yields findings.
"""

from __future__ import annotations

from typing import Iterator

from src.health.grading.inputs import GradingInputs
from src.health.severity import CRITICAL, DEGRADED, EXCEPTION, NOTICE, Finding
from src.display.counts import counted, noun


def http_status(r: GradingInputs) -> Iterator[Finding]:
    status_code = r.browser_res.get("status_code", 0)
    if status_code >= 400:
        yield Finding(CRITICAL, f"HTTP response status error: {status_code}")
    elif status_code == 0:
        yield Finding(CRITICAL, f"Site unreachable: {r.browser_res.get('error', 'Connection failed')}")


def wordpress(r: GradingInputs) -> Iterator[Finding]:
    if not (r.has_wordpress and r.wp_res):
        return
    if r.wp_res.get("database_connection") == "fail":
        yield Finding(CRITICAL, "WordPress database connection failure")
    if r.wp_res.get("status") == "degraded":
        yield Finding(DEGRADED, "WordPress core/plugin health checks degraded")


def exposed_paths(r: GradingInputs) -> Iterator[Finding]:
    exposed = (r.static.get("security_probes") or {}).get("exposed_paths") or []
    if exposed:
        yield Finding(CRITICAL, f"Sensitive {noun(len(exposed), 'path')} exposed: {', '.join(exposed)}")


def certificate(r: GradingInputs) -> Iterator[Finding]:
    cert = r.static.get("certificate") or {}
    days = cert.get("days_remaining")
    if cert.get("status") == "critical":
        yield Finding(CRITICAL,
                      f"SSL certificate expired {counted(abs(days), 'day')} ago" if isinstance(days, int) and days < 0
                      else f"SSL certificate expires in {counted(days, 'day')}")
    elif cert.get("status") == "degraded":
        # Time-bound: this becomes CRITICAL on its own if nobody acts.
        yield Finding(DEGRADED, f"SSL certificate expires in {counted(days, 'day')}")


def domain(r: GradingInputs) -> Iterator[Finding]:
    result = r.domain_res or {}
    if result.get("status") == "not_covered":
        yield Finding(NOTICE, f"Domain expiry not checked for .{result.get('tld')}")
    registrar = f" at {result['registrar']}" if result.get("registrar") else ""
    if result.get("status") == "critical":
        remaining = result.get("days_remaining")
        # Above an expired certificate in consequence, not below it: a lapsed
        # certificate is a bad afternoon, and a lapsed domain can be bought
        # by somebody else while nobody is looking.
        yield Finding(CRITICAL,
                      f"Domain {result.get('domain')} expired {counted(abs(remaining), 'day')} ago{registrar}"
                      if isinstance(remaining, int) and remaining < 0
                      else f"Domain {result.get('domain')} expires in {counted(remaining, 'day')}{registrar}")
    elif result.get("status") == "notice":
        # Time-bound, like the certificate finding: this becomes CRITICAL on
        # its own if nobody acts, which is the whole reason for surfacing it
        # 45 days out rather than waiting for the registrar's last email.
        yield Finding(NOTICE,
                      f"Domain {result.get('domain')} expires in {counted(result.get('days_remaining'), 'day')}{registrar}")


def dns(r: GradingInputs) -> Iterator[Finding]:
    result = r.dns_res or {}
    if result.get("status") == "critical":
        dangling = [e for e in result.get("names") or [] if e.get("dangling_target")]
        if dangling:
            # Above "the site is down" in consequence: a name that is down is
            # this estate's problem, and a name pointing at a target somebody
            # else can claim is about to be somebody else's asset, serving
            # from this domain.
            yield Finding(CRITICAL,
                          f"Dangling DNS {noun(len(dangling), 'record')} -- takeover risk: "
                          + "; ".join(f"{e['name']} -> {e['dangling_target']}" for e in dangling))
        else:
            yield Finding(CRITICAL, f"{result.get('primary')} does not resolve to any address")

    drift = (result.get("drift") or {}).get("details") or []
    if drift:
        # NOTICE, and self-clearing: a host migration and a hijack look
        # identical from here, so this reports the movement rather than
        # judging it, and next run's comparison is against the new answer.
        # The value is knowing the day it moved -- the one fact nobody can
        # reconstruct afterwards.
        yield Finding(NOTICE, f"DNS changed since last check: {'; '.join(drift)}")


def probe(r: GradingInputs) -> Iterator[Finding]:
    # A probe that died after the page answered carries `error` (status_code
    # above 0); one that never got an answer is the unreachable finding above.
    incomplete = r.browser_res.get("probe_error") or (
        r.browser_res.get("error") if r.browser_res.get("status_code") else None)
    if incomplete:
        # The verdict is incomplete, so a clean one is not available -- and
        # neither is an outage.
        yield Finding(DEGRADED, f"Health probe incomplete -- {incomplete}")


def response_time(r: GradingInputs) -> Iterator[Finding]:
    timing = r.timing_res or {}
    median_ms = timing.get("median_ms")
    if median_ms is not None and median_ms > 5000:
        # Median of three plain requests, not the Playwright page-load
        # figure -- see http_check.check_response_time_median. A single slow
        # sample of a shared host is a coin toss, not a finding.
        samples = timing.get("samples_ms") or [median_ms]
        yield Finding(DEGRADED, f"Slow response time: {median_ms} ms median of {samples} (threshold > 5000 ms)")


def assets(r: GradingInputs) -> Iterator[Finding]:
    if r.has_asset_issues:
        broken = len(r.browser_res.get("broken_images", []))
        failed = len(r.browser_res.get("failed_asset_requests", []))
        yield Finding(DEGRADED, f"{counted(broken, 'broken image')} and {counted(failed, 'failed asset request')} on the live page")


def visual_diff(r: GradingInputs) -> Iterator[Finding]:
    if r.baseline_report and not r.screenshot_diffs.get("matched", True) and not r.diff_accepted:
        yield Finding(DEGRADED, "Visual layout differences detected between pre and post update")
    if r.diff_accepted:
        # Found, and a human has already accepted it.
        yield Finding(EXCEPTION, "Visual layout difference accepted by admin")


def console(r: GradingInputs) -> Iterator[Finding]:
    errors = r.console_errors
    if any(e.get("severity") != "ignored" for e in errors) or (r.baseline_report and not r.console_errors_matched):
        # Reported whatever else was found. This used to run only when
        # nothing else had, so a slow site with JavaScript errors mentioned
        # only the slowness.
        yield Finding(NOTICE, "Browser console emitted active JavaScript errors")
    if any(e.get("suppression_source") == "acknowledged" for e in errors):
        yield Finding(EXCEPTION, "Console errors acknowledged by admin")

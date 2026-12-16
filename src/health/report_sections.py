"""The parts of a health report built from the browser probe and WP-CLI, in the shape the dashboard and history read."""
from __future__ import annotations

from typing import Any, Dict, Optional

from src.health.acknowledgment_overlay import error_summary as summarise_errors


def http_section(browser_res: Dict[str, Any], timing_res: Dict[str, Any], phase_res: Any,
                 console_errors_matched: Any, screenshot_diffs: Dict[str, Any],
                 asset_issues_matched: Any) -> Dict[str, Any]:
    """The report's `checks.http`: the page load, its timings, its errors and its comparison to a baseline."""
    return {
        "status_code": browser_res["status_code"],
        "response_time_ms": browser_res["response_time_ms"],
        # The median-of-3 reading the slow-response finding is
        # actually graded on -- kept alongside the single
        # Playwright figure above rather than replacing it, since
        # that one still describes the page load itself.
        "response_time_median_ms": timing_res.get("median_ms"),
        "response_time_samples_ms": timing_res.get("samples_ms"),
        # Where one plain GET's time went: dns, connect, tls, first byte, total (phase_timing.py).
        "phase_timing": phase_res,
        "status": browser_res["status"],
        "console_errors": browser_res["console_errors"],
        "error_summary": summarise_errors(browser_res.get("console_errors", [])),
        "screenshots": browser_res.get("screenshots"),
        "console_errors_matched": console_errors_matched,
        "screenshot_diffs": screenshot_diffs,
        "broken_images": browser_res.get("broken_images", []),
        "failed_asset_requests": browser_res.get("failed_asset_requests", []),
        "asset_issues_matched": asset_issues_matched,
        "probe_error": browser_res.get("probe_error"),
        "error": browser_res.get("error"),
        # Carries each sub-check's own "skipped" and its reason, so
        # a row can distinguish a clean page from one nobody
        # managed to look at.
        "audit": browser_res.get("audit") or {},
    }


def wordpress_sections(wp_res: Optional[Dict[str, Any]], core_version: str) -> Dict[str, Any]:
    """The report's `checks.wp_core` and `checks.plugins`: None for a site with no WordPress result."""
    if not wp_res:
        return {"wp_core": None, "plugins": None}
    return {
        "wp_core": {"version": core_version, "status": wp_res["core_status"]["status"]},
        "plugins": {
            "active_count": wp_res["plugins"].get("active_count", 0),
            "updates_available": wp_res["plugins"].get("updates_available", 0),
            "status": wp_res["plugins"].get("status", "fail"),
        },
    }

"""Everything one health run hands to grading, as one typed record.

Grading used to take these as 33 untyped keyword arguments to one method.
Each grader now reads the fields it needs from this record.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, Optional, TypeVar

Result = Optional[Dict[str, Any]]
T = TypeVar("T")


@dataclass(frozen=True)
class GradingInputs:
    """One run's check results, plus the two facts about the site grading needs."""

    timestamp: str
    has_wordpress: bool
    browser_res: Dict[str, Any]
    timing_res: Result
    wp_res: Result
    static_res: Result
    server_log_res: Result
    deploy_manifest_res: Result
    redirect_res: Result
    server_health_res: Result
    sitemap_res: Dict[str, Any]
    video_ownership_res: Dict[str, Any]
    headers_res: Result
    delivery_res: Result
    page_lock_res: Result
    domain_res: Result
    dns_res: Result
    mail_auth_res: Result
    crawl_res: Result
    database_res: Result
    form_enforcement_res: Result
    captcha_res: Result
    canary_res: Result
    payment_res: Result
    questionnaire_res: Result
    backup_res: Result
    vitals_res: Result
    #: The site-fact checks' results by report key (site_facts.py): design_system,
    #: release_download, downloads, ads_txt, dependency_audit, adsense_status, adsense_fill, portal, guarded_booking, deploy_outcome, uncommitted_work, submit_forms.
    #: A key is absent when that check did not run in this edition; read it through `judge_fact`.
    facts: Dict[str, Dict[str, Any]]
    baseline_report: Result
    console_errors_matched: bool
    screenshot_diffs: Dict[str, Any]
    diff_accepted: bool
    has_asset_issues: bool
    #: The holds report (src/health/holds/report.py); None for a caller that has no holds to report.
    holds_res: Result = None

    def judge_fact(self, key: str, judge: Callable[[dict[str, Any]], Iterable[T]]) -> Iterable[T]:
        """`judge` applied to the fact check `key`'s result, or nothing when that check did not run.

        The public edition leaves the estate-only fact checks out of a run
        (site_facts.py), so their keys are absent: that is no finding, not a fault.
        """
        result = self.facts.get(key)
        return () if result is None else judge(result)

    @property
    def static(self) -> Dict[str, Any]:
        return self.static_res or {}

    @property
    def console_errors(self) -> list:
        return self.browser_res.get("console_errors") or []

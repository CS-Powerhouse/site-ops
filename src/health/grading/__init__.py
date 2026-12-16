"""Grading: every finding one health run produced, each with what it is worth.

HealthCheckManager runs the checks and assembles the report; grading decides
what each result means on the severity ladder (src/health/severity.py). It was
one 450-line method taking 33 untyped arguments. Now each check
has a small pure grader in a module for its family, and GRADERS is the one
place that lists them:

    availability.py  reachable, exposed, expiring, console, visual diff
    forms.py         contact forms, locked pages, checkout, questionnaires
    content.py       the page, links, sitemaps, headers, delivery, speed
    operations.py    logs, deploy manifest, redirects, server, backups, mail
    holds.py         locks declared as deliberate: unread, past their review date

A new check adds a grader and a line here, never a branch in a long method.
Order within a severity is the order below; the verdict and the reasons are
sorted by severity (severity.worst, severity.reasons), so order only decides
which of two same-severity findings is listed first.
"""

from __future__ import annotations

import dataclasses
from typing import Any, Callable, Iterable, List

from src.health.grading import availability, content, forms, holds, operations
from src.health.grading.inputs import GradingInputs
from src.health.severity import Finding

Grader = Callable[[GradingInputs], Iterable[Finding]]

GRADERS: List[Grader] = [
    availability.http_status,
    availability.wordpress,
    availability.exposed_paths,
    availability.certificate,
    availability.domain,
    availability.dns,
    forms.contact_form,
    forms.page_locks,
    forms.form_defences,
    forms.submit_forms,
    availability.probe,
    availability.response_time,
    content.soft_404,
    availability.assets,
    availability.visual_diff,
    content.page_audit,
    operations.server_logs,
    content.static_files,
    content.design_system,
    content.release_download,
    content.downloads,
    content.ads_txt,
    content.dependency_audit,
    content.portal,
    content.guarded_booking,
    content.adsense_status,
    content.adsense_fill,
    content.deploy_outcome,
    content.uncommitted_work,
    operations.crashed_checks,
    operations.deploy_manifest,
    operations.redirects,
    operations.server_health,
    content.sitemap,
    content.video_ownership,
    content.headers,
    content.vitals,
    content.delivery,
    operations.backup,
    content.link_crawl,
    forms.form_enforcement,
    forms.captcha,
    forms.payments,
    forms.questionnaire,
    forms.canary,
    forms.database,
    operations.mail_auth,
    availability.console,
    holds.holds,
]

__all__ = ["GRADERS", "GradingInputs", "HealthGrader"]


class HealthGrader:
    """Turns one run's check results into findings on the severity ladder."""

    def __init__(self, has_wordpress: bool) -> None:
        # The one fact about the site grading needs beyond the results:
        # WordPress findings are graded only for a site that has WordPress.
        self._has_wordpress = has_wordpress

    def grade(self, **results: Any) -> List[Finding]:
        """Every finding, each stamped with this run's time unless it carries its own."""
        inputs = GradingInputs(has_wordpress=self._has_wordpress, **results)
        return [dataclasses.replace(finding, checked_at=finding.checked_at or inputs.timestamp)
                for grader in GRADERS for finding in grader(inputs)]

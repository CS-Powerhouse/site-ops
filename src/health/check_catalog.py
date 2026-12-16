"""Every check a health run can hold, declared once: its report key, its lane, its guard name and its grading field.

The list used to be written three times -- the manager's lane plan, the keyword
arguments handed to grading, and the attributes each was read from -- so a new
check meant three edits that had to agree. The manager still builds each check
(they take different collaborators); this table is what it runs and grades.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional

from src.health.check_lanes import Lane

SERVER, WEB, LOCAL = Lane.SERVER, Lane.WEB, Lane.LOCAL


@dataclass(frozen=True)
class CatalogEntry:
    """One check: where it runs and where its result goes.

    `attribute` names the manager attribute holding the check (None there means
    this site does not run it); `name` is its guard and duration name;
    `grading_field` is its `GradingInputs` field, or None for a check grading
    does not read; `passes_previous` hands it the previous run's result.
    """

    key: str
    lane: Lane
    name: str
    attribute: str
    grading_field: Optional[str]
    passes_previous: bool = False


#: In run order within each lane. SERVER is every check handed the site's
#: connection (one paramiko client, not thread-safe); WEB is HTTP, DNS and
#: vendor APIs; LOCAL reads this machine. Reordering inside a lane is safe;
#: moving a check that uses the connection out of SERVER is not.
CHECK_CATALOG = (
    CatalogEntry("wp", SERVER, "wp_check", "wp_check", "wp_res"),
    CatalogEntry("static", SERVER, "static_check", "static_check", "static_res"),
    CatalogEntry("server_log", SERVER, "server_log_check", "server_log_check", "server_log_res"),
    # Is the live site the build that was deployed? Reports skipped, with a
    # reason, wherever there is no connection or no manifest yet.
    CatalogEntry("deploy_manifest", SERVER, "deploy_manifest_check", "deploy_manifest_check", "deploy_manifest_res"),
    CatalogEntry("redirects", SERVER, "redirect_check", "redirect_check", "redirect_res"),
    CatalogEntry("server_health", SERVER, "server_health_check", "server_health_check", "server_health_res"),
    # The site repository's working tree, over the connection already open:
    # read here, never on dashboard load, which opened one SSH session per row.
    CatalogEntry("git", SERVER, "git", "git_status", None),
    CatalogEntry("form_enforcement", SERVER, "form_enforcement", "form_enforcement", "form_enforcement_res"),
    CatalogEntry("captcha", SERVER, "captcha_check", "captcha_check", "captcha_res"),
    CatalogEntry("questionnaire", SERVER, "questionnaire_check", "questionnaire_check", "questionnaire_res"),
    CatalogEntry("form_canary", SERVER, "canary_check", "canary_check", "canary_res"),
    CatalogEntry("database", SERVER, "database_check", "database_check", "database_res"),
    CatalogEntry("sitemap", WEB, "sitemap_check", "sitemap_check", "sitemap_res"),
    CatalogEntry("video_ownership", WEB, "video_ownership_check", "video_ownership_check", "video_ownership_res"),
    CatalogEntry("headers", WEB, "headers_check", "headers_check", "headers_res"),
    CatalogEntry("delivery", WEB, "delivery_check", "delivery_check", "delivery_res"),
    # Before the crawl, so it reads the locked routes the last crawl remembered.
    CatalogEntry("page_lock", WEB, "page_lock_check", "page_lock_check", "page_lock_res"),
    CatalogEntry("domain", WEB, "domain_check", "domain_check", "domain_res"),
    CatalogEntry("dns", WEB, "dns_check", "dns_check", "dns_res", passes_previous=True),
    CatalogEntry("mail_auth", WEB, "mail_auth_check", "mail_auth_check", "mail_auth_res"),
    CatalogEntry("link_crawl", WEB, "link_crawl", "link_crawl", "crawl_res"),
    CatalogEntry("payments", WEB, "payment_check", "payment_check", "payment_res"),
    CatalogEntry("web_vitals", WEB, "vitals_check", "vitals_check", "vitals_res"),
    CatalogEntry("backup_verification", LOCAL, "backup_check", "backup_check", "backup_res"),
)


def grading_results(results: Mapping[str, Any]) -> Dict[str, Any]:
    """Each graded check's result under its `GradingInputs` field.

    `.get`: a check this edition does not run is absent from `results`
    (sweep_edition.py), and grading reads that as no result.
    """
    return {entry.grading_field: results.get(entry.key) for entry in CHECK_CATALOG if entry.grading_field}

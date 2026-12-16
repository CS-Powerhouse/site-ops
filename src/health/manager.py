import threading
import time
from functools import partial
from types import MappingProxyType
from typing import Any, Callable, Dict, List, Optional

from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.config.property_registry import advertising_policy
from src.config.runtime_paths import health_log_dir, screenshots_dir
from src.execution.base import BaseExecutor
from src.execution.read_only import ReadOnlyExecutor
from src.health.check_id import new_check_id
from src.health.check_catalog import CHECK_CATALOG, grading_results
from src.health.check_lanes import CheckLanes, Lane, LaneCheck
from src.health.http_check import HTTPHealthCheck
from src.health.probe_settings import ProbeSettings
from src.health.wp_check import WPHealthCheck
from src.health.static_check import StaticHealthCheck
from src.health.server_log_check import ServerLogHealthCheck
from src.health.deploy_manifest_check import DeployManifestCheck
from src.health.redirect_check import RedirectCheck
from src.health.server_health_check import ServerHealthCheck
from src.health.sitemap_check import SitemapHealthCheck
from src.health.video_ownership_check import VideoOwnershipCheck
from src.health.headers_check import HeaderHealthCheck
from src.health.delivery_check import DeliveryHealthCheck
from src.health.domain_check import DomainExpiryCheck
from src.health.dns_check import DNSHealthCheck
from src.health.mail_auth_check import MailAuthCheck
from src.health.database_check import DatabaseHealthCheck
from src.health.form_relay_check import FormRelayEnforcementCheck
from src.health.page_lock_check import PageLockEnforcementCheck
from src.health.link_crawl import LinkCrawlCheck
from src.health import backup_check as backup_check_module
from src.health.backup_check import BackupVerificationCheck
from src.health.daily_gate import DailyGatedCheck, PersistentState
from src.health.vitals_check import WebVitalsCheck
from src.health.edition_checks import edition_checks
from src.health.sweep_edition import SweepEdition
from src.health.holds import HoldsReport, SiteHolds
from src.health import severity
from src.git.status_report import GitStatusCheck, site_git_status
from src.health.acknowledgment_overlay import (
    ACCEPTED_VISUAL_DIFFS_KEY, ACKNOWLEDGED_ERRORS_KEY, AcknowledgmentOverlay, load_site_acknowledgments)
from src.health.report_sections import http_section, wordpress_sections
from src.health.baseline_comparison import BaselineComparison
from src.health.health_history import HealthHistory
from src.health.grading import HealthGrader
from src.wp.cli import WPCLI
from src.logging.logger import logger
from src.config.site_kind import is_static, is_wordpress

#: What each edition republishes once a site's report is recorded: in the estate, the
#: estate-wide snapshot another app reads (`estate_publishing.write_snapshot`); a buyer
#: has no such reader, so the public edition publishes nothing.
_AFTER_REPORT = MappingProxyType({
    Edition.PUBLIC: (),
    Edition.ESTATE: (EstateHook("src.health.estate_publishing", "write_snapshot"),),
})

_NOT_STATIC = {"status": "not_applicable", "reason": "not a static site"}
#: What a report carries for a check this site does not run: an explicit answer,
#: never a missing key. NOT_APPLICABLE for the backup check keeps "this question
#: does not apply" apart from "we could not look" (backup_check.NOT_APPLICABLE).
_NOT_RUN: Dict[str, Optional[Dict[str, Any]]] = {
    "wp": None, "static": None, "server_log": None,
    "captcha": _NOT_STATIC, "questionnaire": _NOT_STATIC, "form_canary": _NOT_STATIC,
    "database": {"status": "skipped", "reason": "no connection to this site's server"},
    "backup_verification": backup_check_module.NOT_APPLICABLE,
}


class HealthCheckManager:
    def __init__(self, site_config: Dict[str, Any], executor: Optional[BaseExecutor] = None, wp_cli: Optional[WPCLI] = None):
        self.site_config = site_config
        self.executor = executor
        self.wp_cli = wp_cli
        self.site_name = site_config["site_name"]

        policy = advertising_policy(self.site_name)
        # From the registry, the one list the deploy tool's build gates
        # read too -- no longer a hand-set sites.yaml flag, which nobody had set
        # for the one site actually serving ads.
        self.http_check = HTTPHealthCheck(
            site_config["health_check_url"],
            verify_ssl=ProbeSettings.for_site(site_config).verify_tls,
            advertising=policy,
            site_name=self.site_name,
        )
        self.wp_check = WPHealthCheck(wp_cli) if wp_cli else None
        # Read-only executor: StaticHealthCheck only ever needs it to read
        # data/forms-manifest.json (see forms_manifest.py), the same
        # SSH-read-a-manifest pattern as deploy_manifest_check and
        # redirect_check below.
        self.static_check = StaticHealthCheck(
            site_config, ReadOnlyExecutor(executor) if executor else None
        ) if is_static(site_config) else None
        # Server logs, for either kind, over whichever connection is available.
        #
        # A WordPress site reuses the SSH executor already open for WP-CLI. A
        # static site's connection comes from ITS OWN `credential_profile` in
        # sites.yaml -- Site Ops holds this natively now,
        # it is not borrowed from the deploy tool's .env at run time. See
        # `_build_server_log_check`'s own note for the full history. Gated on
        # `kind == wordpress` until 2026-09-06, which quietly meant "never"
        # once the last WordPress site converted.
        self.server_log_check = ServerLogHealthCheck.for_site(site_config, executor)
        # The only check that asks whether the live site is the thing somebody
        # shipped, rather than whether it is well. Reads the manifest the deploy
        # left on the server, so it can answer between deploys and with the
        # deploy tool absent -- see deploy_manifest_check.py.
        # Read-only for the same reason the log check is: a check that only
        # reads should not hold the ability to write.
        self.holds = SiteHolds.for_site(site_config)   # locks declared on purpose; read afresh each run
        self.deploy_manifest_check = DeployManifestCheck(
            site_config, ReadOnlyExecutor(executor) if executor else None, holds=self.holds)
        # Whether the addresses this site used to answer at still forward. The
        # one part of a site whose failure is invisible from the inside --
        # nothing links to an old URL, so no crawl finds it. Fed by a manifest
        # the deploy publishes, for the same reason as the one above.
        self.redirect_check = RedirectCheck(
            site_config, ReadOnlyExecutor(executor) if executor else None)
        # Mail queue, .htaccess drift and stray PHP on the box itself -- the
        # three questions nothing served over HTTP can answer. Read-only for
        # the same reason as the two above; the connection it is handed can
        # look at the server and cannot touch it.
        self.server_health_check = ServerHealthCheck(
            site_config, ReadOnlyExecutor(executor) if executor else None)
        # Kind-agnostic and HTTP-only, so it runs for every site regardless
        # of WP vs static or whether SSH access is configured at all.
        self.sitemap_check = SitemapHealthCheck(site_config, holds=self.holds)
        # Whether an embedded video the sitemap already claims as ours still
        # plays, and is still uploaded where it says -- the gap between
        # deploys that the deploy tool's own deploy-time gate cannot see.
        # Interval-gated inside the check for the same reason link_crawl is:
        # a dead or reassigned video does not heal itself, so this is about
        # traffic, not freshness.
        self.video_ownership_check = VideoOwnershipCheck(site_config)
        # Also kind-agnostic and HTTP-only: response headers and canonical
        # host routing are the same questions whatever serves the site.
        self.headers_check = HeaderHealthCheck(site_config)
        # Also kind-agnostic and HTTP-only: caching, compression, CORS and two
        # presence questions that need the homepage and nothing else.
        self.delivery_check = DeliveryHealthCheck(site_config)
        # The one check that is not about how the site is serving: whether the
        # address it serves at is still going to be the site's next year.
        self.domain_check = DomainExpiryCheck(site_config)
        # The layer underneath every other check here: what the site's names
        # resolve to, and whether that moved. Kind-agnostic, needs no SSH, and
        # is the only check that can see a dangling record -- which looks like
        # nothing at all from the site's own surface.
        # Daily (daily_gate.py): a DNS edit is what changes the answer, and it cost 10 s a run.
        self.dns_check = DailyGatedCheck("dns_check", self.site_name, DNSHealthCheck(site_config))
        # SPF, DKIM and DMARC in public DNS, kind-agnostic and credential-free
        # Missing records are a notice; a duplicated SPF or
        # DMARC record, which fails every message, is degraded.
        self.mail_auth_check = DailyGatedCheck("mail_auth_check", self.site_name, MailAuthCheck(site_config))
        # Every link on every page, for the pages nobody has requested yet.
        # Interval-gated inside the check rather than here: it is the most
        # expensive thing in a run (45.5s on the largest site in this fleet)
        # and its answer changes when somebody deploys, not minute to minute.
        self.link_crawl = LinkCrawlCheck(site_config, forbid_ads=bool(policy and not policy.permitted))
        # Whether each password lock still shows a visitor with no credentials
        # the login form rather than the page behind it -- the declared ones
        # (sites.yaml's static_checks.page_locks) and any the crawl has found
        # locked, which is why it is built after the crawl. HTTP-only.
        self.page_lock_check = PageLockEnforcementCheck(
            site_config, discovered_routes=self.link_crawl.remembered_locked_routes, holds=self.holds)
        # The database three of the contact forms write a backup copy of every
        # submission into. Static sites were assumed not to have one; they do,
        # and losing that insert is silent -- the visitor still sees the
        # thank-you page and the mail still arrives.
        self.database_check = (
            DatabaseHealthCheck(site_config, executor)
            if site_config.get("ssh_host") else None
        )
        # Whether the contact form's spam defences still fire. check_form_defences
        # confirms the trap is still rendered on the page; only this confirms the
        # relay still springs it, which needs reading the relay's own log.
        self.form_enforcement = FormRelayEnforcementCheck(site_config, executor)
        # The checks only the estate edition holds: the deploy tool's checkout,
        # questionnaire, reCAPTCHA and delivery canary, and the site-fact group.
        # None (and no facts) in the public edition -- see edition_checks.py.
        estate = edition_checks(site_config, executor)
        self.payment_check = estate.payment_check
        self.questionnaire_check = estate.questionnaire_check
        self.purchase_check = estate.purchase_check
        self.captcha_check = estate.captcha_check
        self.canary_check = estate.canary_check
        self.site_facts = estate.site_facts
        # Local, and about this app rather than about the site: whether the
        # backups Site Ops has been taking would actually restore.
        #
        # WordPress only. 2026-09-07: *"The repos are the backups now so
        # the manual backups were for wp."* A static site's source is a git
        # repository with a remote, so a clone already is the backup and there
        # is no local archive for this to have an opinion about. The check is
        # kept whole for a WordPress site arriving later -- gated, not deleted.
        #
        # `None` HERE DOES NOT MEAN A NULL RESULT. run_all_checks substitutes
        # `backup_check.NOT_APPLICABLE` when this attribute is None, so a static
        # site's report carries an explicit "not_applicable" with a reason. A
        # reviewer read this attribute, concluded the four-state fix had not
        # landed, and probed twice more before finding the substitution -- which
        # is why the pointer is here rather than only at the call site.
        # Field Core Web Vitals -- what real visitors experienced, not what a
        # synthetic run from this machine measured. Rate-limited per key and
        # slow, so it holds its own interval rather than running every check.
        # Its own 24 h / 7 day clock, kept in the admin state: with no state handed in, the
        # interval never engaged and every run made a PageSpeed request (13 s).
        self.vitals_check = WebVitalsCheck(site_config, state=PersistentState("web_vitals_state"))
        self.backup_check = (
            BackupVerificationCheck(site_config)
            if is_wordpress(site_config) else None
        )
        # The site repository's working tree (the catalog's "git" entry).
        self.git_status = GitStatusCheck(site_config, executor, site_git_status)
        # Which of the checks below this edition runs (sweep_edition.py).
        self.sweep_edition = SweepEdition()

        #: Seconds each guarded check took in the run in progress, stored with its report.
        self._durations: Dict[str, float] = {}
        self._durations_lock = threading.Lock()   # the lanes record from their own threads

        # Where this run is recorded (runtime_paths.py; a test session moves both).
        self.health_log_dir = health_log_dir()
        self.log_file = self.history.log_file(self.site_name)
        self.screenshots_dir = screenshots_dir()

    @property
    def history(self) -> HealthHistory:
        """The stored reports under health_log_dir -- read when asked, so a
        repointed directory (a test's temporary one) is always honored."""
        return HealthHistory(self.health_log_dir)

    def _guarded(self, name: str, run: Callable[..., Dict[str, Any]], *args, **kwargs) -> Dict[str, Any]:
        """One check's result, or "could not run" if it raised.

        Without this, one check that raised -- an IMAP timeout in the canary,
        a malformed forms manifest -- discarded the whole site's report: no
        snapshot, no history, and a sweep recording FAILED for a site whose
        other twenty checks had answered. A check that did not run is
        reported as that, never as a pass or as the site's fault.
        """
        started = time.monotonic()
        try:
            return run(*args, **kwargs)
        except Exception as e:
            logger.error(f"{self.site_name}: the {name} check raised: {e}", exc_info=True)
            # `crashed` is what grading reads: "skipped" alone is what a check says when it
            # has nothing to look at, and most graders pass over it, so a crash read as healthy.
            return {"status": "skipped", "crashed": True, "check": name,
                    "reason": f"the {name} check raised: {type(e).__name__}: {e}"[:300]}
        finally:
            self._record_duration(name, started)

    def _record_duration(self, name: str, started: float) -> None:
        with self._durations_lock:
            self._durations[name] = round(time.monotonic() - started, 2)

    def _run_browser_check(self, check_id: str) -> Dict[str, Any]:
        """The browser probe, timed like a guarded check but not guarded: a probe
        that cannot answer reports its own probe_error, and self_recovery.py reads it."""
        started = time.monotonic()
        try:
            return self.http_check.run_browser_check(self.site_name, check_id, self.screenshots_dir)
        finally:
            self._record_duration("browser_check", started)

    def _check_in(self, key: str, lane: Lane, name: str, check: Any, **kwargs: Any) -> Optional[LaneCheck]:
        """`check.run_full_check` under the guard, in `lane`; None for a check this site does not have."""
        if check is None:
            return None
        return LaneCheck(key, lane, partial(self._guarded, name, check.run_full_check, **kwargs))

    def _lane_checks(self, check_id: str, previous: Dict[str, Any]) -> List[LaneCheck]:
        """Every check this site runs, keyed by its report name, in the order its lane runs them
        (check_catalog.py declares which, where and in what order)."""
        previous_checks = previous.get("checks") or {}
        planned = [LaneCheck("browser", Lane.BROWSER, partial(self._run_browser_check, check_id))]
        for entry in CHECK_CATALOG:
            kwargs = {"previous": previous_checks.get(entry.key)} if entry.passes_previous else {}
            planned.append(self._check_in(entry.key, entry.lane, entry.name, getattr(self, entry.attribute), **kwargs))
        planned.extend(self.site_facts.lane_checks(self._guarded))
        return self.sweep_edition.keep(planned)

    def run_all_checks(self, baseline_check_id: Optional[str] = None) -> Dict[str, Any]:
        """Run every check for this site, grade them, and record the report.

        The checks run in lanes (check_lanes.py): the browser probe, the
        site's one SSH connection, plain web reads and reads of this machine
        each in order on their own thread, the four together.
        """
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        check_id = new_check_id()
        run_started = time.monotonic()
        self._durations = {}
        self.holds.refresh()
        # Drift is measured against the previous run, read before this run records its own.
        previous = self.history.latest_snapshot(self.site_name) or {}

        # 1. A lightweight timing read for the slow-response finding, taken
        # before the lanes start so none of this run's own requests are in it --
        # see check_response_time_median's docstring for why this isn't just
        # browser_res["response_time_ms"] three times over.
        timing_res = self.http_check.check_response_time_median()
        # The same page timed by phase, so a stall at connect can be told from a slow server.
        phase_res = self.http_check.check_phase_timing()

        # 2. Every other check, lanes together (check_lanes.py).
        results = CheckLanes().run(self._lane_checks(check_id, previous))
        for key, default in _NOT_RUN.items():
            if self.sweep_edition.runs(key):
                results.setdefault(key, dict(default) if default is not None else None)
        browser_res = results["browser"]
        wp_res = results["wp"]

        # 3. Merge per-site acknowledgments into the error list
        acknowledged_errors = self._load_acknowledged_errors()
        browser_res["console_errors"] = self._apply_acknowledgments(
            browser_res.get("console_errors", []), acknowledged_errors
        )

        # 4. Re-evaluate browser check status after acknowledgment merge
        active_errors = [
            e for e in browser_res["console_errors"] if e.get("severity") != "ignored"
        ]
        has_asset_issues = bool(browser_res.get("broken_images")) or bool(browser_res.get("failed_asset_requests"))
        if browser_res["status_code"] > 302 or browser_res["status_code"] == 0 or active_errors or has_asset_issues or browser_res.get("error"):
            browser_res["status"] = "fail"
        else:
            browser_res["status"] = "pass"

        facts = {key: results[key] for key in self.site_facts.keys}
        holds_res = HoldsReport(self.holds.snapshot, self.holds.today).build(
            results["page_lock"], results["deploy_manifest"])

        # 5. Against a baseline run, when one is named: is anything new?
        baseline_report = self.get_health_check_by_id(baseline_check_id) if baseline_check_id else None
        baseline = BaselineComparison(self.screenshots_dir, self.site_name).compare(
            baseline_report, browser_res, check_id)
        console_errors_matched = baseline.console_errors_matched
        asset_issues_matched = baseline.asset_issues_matched
        screenshot_diffs = dict(baseline.screenshot_diffs)

        # Load accepted visual diffs for this site
        accepted_diffs = self._load_accepted_visual_diffs()
        diff_accepted = any(d.get("check_id") == check_id for d in accepted_diffs)
        if screenshot_diffs:
            screenshot_diffs["accepted"] = diff_accepted

        # Each check contributes findings with a severity; the verdict is the
        # worst of them and every finding is reported. See src/health/severity.py
        # for the ladder and for what the DEGRADED/NOTICE line is drawn on.
        findings = HealthGrader(has_wordpress=self.wp_check is not None).grade(
            timestamp=timestamp,
            browser_res=browser_res,
            timing_res=timing_res,
            **grading_results(results),
            facts=facts,
            baseline_report=baseline_report,
            console_errors_matched=console_errors_matched,
            screenshot_diffs=screenshot_diffs,
            diff_accepted=diff_accepted,
            has_asset_issues=has_asset_issues,
            holds_res=holds_res,
        )
        overall_status = severity.worst(findings)
        status_reasons = severity.reasons(findings) or ["All health checks passed cleanly"]
        # Same findings, but each with its own severity and checked_at rather
        # than collapsed to text, so a cached finding shows its own age.
        # status_reasons stays as
        # it was so nothing already reading it breaks.
        detailed_findings = severity.detailed(findings)
        # Get core version
        core_version = "Unknown"
        if self.wp_check and wp_res and wp_res["database_connection"] == "pass":
            try:
                core_version = self.wp_cli.get_core_version()
            except Exception as e:
                logger.warning(f"Could not determine WP core version for '{self.site_name}': {e}. "
                                f"Reporting core version as 'Unknown' in this health check.")

        # Build aggregated report
        report = {
            "id": check_id,
            "timestamp": timestamp,
            "site_name": self.site_name,
            "overall_status": overall_status,
            "status_reasons": status_reasons,
            "findings": detailed_findings,
            # Where this run's time went, in seconds: the browser probe and every guarded check, slowest
            # first, so a slow site can be explained from its own report (site-ops, 10/05/2026).
            "durations_s": {**dict(sorted(self._durations.items(), key=lambda item: -item[1])),
                            "total": round(time.monotonic() - run_started, 2)},
            "checks": {
                "http": http_section(browser_res, timing_res, phase_res, console_errors_matched,
                                     screenshot_diffs, asset_issues_matched),
                **wordpress_sections(wp_res if self.wp_check else None, core_version),
                "holds": holds_res,
                # Every other check under its own report key. deploy_manifest is
                # always present, never None: it reports "could not look, and here
                # is why" as its own result, so omitting it would be the one thing
                # it exists to prevent.
                **{key: result for key, result in results.items() if key not in ("browser", "wp")},
            }
        }

        # The latest snapshot (what the homepage polls), then the history line.
        self.history.record(self.site_name, report)

        # In the estate, republish the estate-wide snapshot the hub reads. It
        # is regenerated from every site's cached snapshot, so it stays whole even
        # though only one site was just checked, and it never raises -- see
        # portfolio_snapshot.py.
        for publish in _AFTER_REPORT[Edition.from_environment()]:
            publish()

        return report

    def _load_accepted_visual_diffs(self) -> List[Dict[str, Any]]:
        return load_site_acknowledgments(ACCEPTED_VISUAL_DIFFS_KEY, self.site_name)

    def get_health_history(self, site_name: Optional[str] = None) -> List[Dict[str, Any]]:
        """A site's stored reports, newest first, re-graded under today's acknowledgments."""
        history = self.history.load(site_name or self.site_name)
        overlay = self.acknowledgment_overlay()
        for check in history:
            overlay.apply(check)
        return history

    def acknowledgment_overlay(self) -> AcknowledgmentOverlay:
        """This site's acknowledged console errors and accepted diffs, ready to re-grade a stored report."""
        return AcknowledgmentOverlay(self._load_acknowledged_errors(), self._load_accepted_visual_diffs(),
                                     self._apply_acknowledgments)

    def get_health_check_by_id(self, check_id: str) -> Optional[Dict[str, Any]]:
        """
        Retrieve a specific health check by its unique ID.
        """
        history = self.get_health_history()
        for check in history:
            if check.get("id") == check_id:
                return check
        return None

    def _load_acknowledged_errors(self) -> List[Dict[str, Any]]:
        return load_site_acknowledgments(ACKNOWLEDGED_ERRORS_KEY, self.site_name)

    def _apply_acknowledgments(
        self, errors: List[Dict[str, Any]], acknowledged: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Override severity to ``'ignored'`` for errors whose fingerprint is acknowledged.

        Acknowledged errors are still surfaced in the report — they just no longer
        contribute to the overall health status.

        Args:
            errors: Enriched console error list from ``ConsoleErrorClassifier.enrich()``.
            acknowledged: Per-site acknowledgment list loaded from admin_data.json.

        Returns:
            Updated error list with severity overridden where applicable.
        """
        ack_fingerprints: Dict[str, Dict[str, Any]] = {
            ack["fingerprint"]: ack for ack in acknowledged if "fingerprint" in ack
        }
        updated = []
        for err in errors:
            fingerprint = err.get("fingerprint", "")
            if fingerprint in ack_fingerprints and err.get("severity") != "ignored":
                err = dict(err)
                err["severity"] = "ignored"
                err["suppression_source"] = "acknowledged"
                err["suppression_reason"] = ack_fingerprints[fingerprint].get(
                    "reason", "Acknowledged by operator"
                )
                err["acknowledged_at"] = ack_fingerprints[fingerprint].get("acknowledged_at")
            updated.append(err)
        return updated

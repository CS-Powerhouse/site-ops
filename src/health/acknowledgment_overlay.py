"""Re-grades a stored health report under the acknowledgments in force now.

An operator can acknowledge a console error or accept a visual difference after
a check ran, so a stored report is re-read through what has been acknowledged
since. The two copies of that re-reading (the history and the latest-snapshot
route) replaced the stored verdict with "healthy with exception" whenever the
page answered and its console errors were acknowledged -- discarding whatever
the other checks had found, an exposed path or a lapsed domain included.

This keeps every finding it does not own, recomputes only the ones
acknowledgments decide -- active console errors, acknowledged ones, an accepted
or unaccepted visual difference -- and takes the verdict as the worst of all,
the same way grading does (src/health/severity.py). A report stored before
findings carried their own severity has nothing to re-grade from,
so its verdict is left as it was rather than guessed.

Not distinguishable here: a "console errors" finding raised by a WordPress
update's baseline comparison rather than by active errors. With no active
errors left it is dropped; that path is dormant (no site runs WordPress).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List

from src.config.loader import SiteConfigManager
from src.health import severity
from src.logging.logger import logger

CONSOLE_ACTIVE = "Browser console emitted active JavaScript errors"
CONSOLE_ACKNOWLEDGED = "Console errors acknowledged by admin"
DIFF_UNACCEPTED = "Visual layout differences detected between pre and post update"
DIFF_ACCEPTED = "Visual layout difference accepted by admin"
#: The findings whose truth depends on acknowledgments; every other finding is kept as stored.
OWNED_TEXTS = frozenset({CONSOLE_ACTIVE, CONSOLE_ACKNOWLEDGED, DIFF_UNACCEPTED, DIFF_ACCEPTED})

ERROR_LEVELS = ("critical", "warning", "ignored")
#: admin_data.json keys holding each site's acknowledgments.
ACKNOWLEDGED_ERRORS_KEY = "acknowledged_errors"
ACCEPTED_VISUAL_DIFFS_KEY = "accepted_visual_diffs"

Report = Dict[str, Any]
Acknowledger = Callable[[List[Dict[str, Any]], List[Dict[str, Any]]], List[Dict[str, Any]]]


class AcknowledgmentOverlay:
    """Re-grades stored reports under one site's current acknowledgments and accepted diffs."""

    def __init__(self, acknowledged_errors: List[Dict[str, Any]], accepted_diffs: List[Dict[str, Any]],
                 apply_acknowledgments: Acknowledger) -> None:
        self._acknowledged_errors = acknowledged_errors
        self._accepted_check_ids = {d.get("check_id") for d in accepted_diffs}
        self._apply_acknowledgments = apply_acknowledgments

    def apply(self, report: Report) -> Report:
        """Update `report` in place -- console errors, diff flag, verdict -- and return it."""
        http = report.get("checks", {}).get("http", {})
        errors = http.get("console_errors") or []
        if errors and self._acknowledged_errors:
            errors = self._apply_acknowledgments(errors, self._acknowledged_errors)
            http["console_errors"] = errors
        if errors:
            http["error_summary"] = error_summary(errors)

        diff = http.get("screenshot_diffs") or {}
        diff_accepted = report.get("id") in self._accepted_check_ids
        if diff:
            diff["accepted"] = diff_accepted

        if "findings" in report:
            self._regrade(report, errors, diff, diff_accepted)
        return report

    @staticmethod
    def _regrade(report: Report, errors: List[Dict[str, Any]], diff: Dict[str, Any], diff_accepted: bool) -> None:
        checked_at = report.get("timestamp")
        findings = [severity.Finding(f["severity"], f["text"], f.get("checked_at"))
                    for f in report["findings"] if f.get("text") not in OWNED_TEXTS]
        if any(e.get("severity") != "ignored" for e in errors):
            findings.append(severity.Finding(severity.NOTICE, CONSOLE_ACTIVE, checked_at))
        if any(e.get("suppression_source") == "acknowledged" for e in errors):
            findings.append(severity.Finding(severity.EXCEPTION, CONSOLE_ACKNOWLEDGED, checked_at))
        # As grading does it: an accepted difference is recorded whether or not
        # the screenshots still differ; an unaccepted one only when they do.
        if diff_accepted:
            findings.append(severity.Finding(severity.EXCEPTION, DIFF_ACCEPTED, checked_at))
        elif diff and not diff.get("matched", True):
            findings.append(severity.Finding(severity.DEGRADED, DIFF_UNACCEPTED, checked_at))

        report["overall_status"] = severity.worst(findings)
        report["status_reasons"] = severity.reasons(findings) or ["All health checks passed cleanly"]
        report["findings"] = severity.detailed(findings)


def error_summary(errors: List[Dict[str, Any]]) -> Dict[str, int]:
    """How many console errors sit at each level."""
    return {level: sum(1 for e in errors if e.get("severity") == level) for level in ERROR_LEVELS}


def load_site_acknowledgments(admin_key: str, site_name: str) -> List[Dict[str, Any]]:
    """One site's list under `admin_key` in admin_data.json, or [] (logged) when unreadable.

    An unreadable file makes earlier acknowledgments look withdrawn until it
    reads again, which the warning says, rather than failing the run.
    """
    try:
        entries = SiteConfigManager.load_admin_data().get(admin_key, {}).get(site_name, [])
    except (OSError, ValueError) as e:
        logger.warning(f"Could not load {admin_key} for '{site_name}': {e}. "
                       f"Earlier acknowledgments will look withdrawn until this resolves.")
        return []
    return entries if isinstance(entries, list) else []


def apply_acknowledgments(errors: List[Dict[str, Any]], acknowledged: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """`errors` with severity ``'ignored'`` on each one whose fingerprint is acknowledged.

    Acknowledged errors still appear in the report; they no longer count toward its verdict.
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

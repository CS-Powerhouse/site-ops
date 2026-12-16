"""Graders for the server and its records: logs, deploy manifest, redirects, server
health, backups, and the domain's mail authentication.

Each grader is a pure function of one run's GradingInputs that yields findings.
"""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, Iterator, List, Optional, Tuple

from src.health import deploy_manifest_check, redirect_check, server_health_check
from src.health.grading.inputs import GradingInputs
from src.health.mail_auth_check import MailAuthCheck
from src.health.severity import CRITICAL, DEGRADED, NOTICE, Finding
from src.display.counts import counted, noun


def server_logs(r: GradingInputs) -> Iterator[Finding]:
    degraded, notices = _server_log_texts(r.server_log_res)
    if degraded:
        yield Finding(DEGRADED, f"Server {noun(len(degraded), 'log')} flagged: {', '.join(degraded)}")
    if notices:
        yield Finding(NOTICE, f"Server {noun(len(notices), 'log')}: {', '.join(notices)}")


def _server_log_texts(result: Optional[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    if not result or result.get("status") not in ("degraded", "notice"):
        return [], []
    access = result.get("access_log") or {}
    error = result.get("error_log") or {}
    counts = access.get("counts") or {}
    degraded: List[str] = []
    notices: List[str] = []

    disk = result.get("disk") or {}
    if disk.get("status") in ("degraded", "notice"):
        text = f"disk {disk['use_percent']}% full" + (f", {disk['available']} free" if disk.get("available") else "")
        # Degraded rather than a notice past the higher threshold: a full disk
        # on shared hosting does not fail cleanly. Deploys write partial files
        # and backups truncate, while the site keeps serving.
        (degraded if disk["status"] == "degraded" else notices).append(text)

    # Recent or not decides which list it lands in, not whether it is said. A
    # stale finding stays visible until it rotates out of the log; it just
    # stops claiming a visitor is being failed right now.
    if counts.get("5xx"):
        text = _aged(counts["5xx"], "HTTP 5xx response", access.get("five_xx_age_minutes"))
        (degraded if access.get("five_xx_recent") else notices).append(text)
    if error.get("fatal_error_count"):
        text = _aged(error["fatal_error_count"], "PHP fatal error", error.get("fatal_age_minutes"))
        (degraded if error.get("fatal_recent") else notices).append(text)
    # The raw 404 count is deliberately absent: it stopped being a reason to
    # degrade once 404s were classified.
    for reason in (access.get("not_found") or {}).get("reasons", []):
        if "redirect candidates" not in reason:
            degraded.append(reason)
    if counts.get("403", 0) >= 20:
        # Nearly always a scanner being refused, which is the guard working.
        notices.append(f"{counted(counts['403'], 'HTTP 403 response')}")
    return degraded, notices


def _aged(count: int, singular: str, age_minutes: Optional[int]) -> str:
    """"4 HTTP 5xx responses, last 5h ago" -- the age or nothing.

    A count with no age behind it is what let a fixed fault keep reading as a
    live one: an operator saw the number, not that it stopped before lunch.
    """
    text = counted(count, singular)
    if age_minutes is None:
        return text
    if age_minutes < 60:
        return f"{text}, last {age_minutes}m ago"
    return f"{text}, last {age_minutes // 60}h ago"


def deploy_manifest(r: GradingInputs) -> Iterator[Finding]:
    result = r.deploy_manifest_res
    if not result:
        return
    status = result.get("status")
    if status == "fail":
        mismatched = result.get("mismatched") or []
        if mismatched:
            # DEGRADED, not NOTICE: this says the site is not the thing that was
            # released, which a visitor is receiving right now.
            detail = "; ".join(f"{m['path']} ({m.get('reason', 'differs')})" for m in mismatched[:5])
            more = f" and {len(mismatched) - 5} more" if len(mismatched) > 5 else ""
            yield Finding(DEGRADED, f"The live site does not match what was deployed: {detail}{more}")
        opened = result.get("held_open") or []
        if opened:
            # CRITICAL: a page declared locked on purpose is being served to
            # anyone who asks -- the gate failed open.
            yield Finding(CRITICAL, "Held page is not locked -- the lock gate failed open: "
                                    + ", ".join(m["path"] for m in opened))
    elif status == "skipped" and result.get("reason_code") in deploy_manifest_check.REPORTABLE_CODES:
        # Reported, never silent, never graded as a fault in the site: only the
        # codes meaning "we looked and there was no usable record" reach here.
        yield Finding(NOTICE, f"Deploy not verifiable: {result.get('reason') or 'no manifest'}")


def redirects(r: GradingInputs) -> Iterator[Finding]:
    result = r.redirect_res
    if not result:
        return
    status = result.get("status")
    if status == "fail":
        dead = result.get("dead") or []
        misdirected = result.get("misdirected") or []
        broken = dead + misdirected
        earned = [x for x in broken if x.get("earned")]
        detail = "; ".join(
            f"{x['url']} answered {x.get('status_code')}" if x in dead
            else f"{x['url']} went to {x.get('location')} not {x.get('target')}"
            for x in broken[:5])
        more = f" and {len(broken) - 5} more" if len(broken) > 5 else ""
        # DEGRADED when a broken address has earned search impressions:
        # somebody following a real result is getting a 404 right now. NOTICE
        # otherwise -- a rule nobody has ever requested is not an emergency.
        yield Finding(DEGRADED if earned else NOTICE,
                      f"{counted(len(broken), 'redirect')} not working"
                      f"{f' ({len(earned)} on addresses with search impressions)' if earned else ''}"
                      f": {detail}{more}")
    elif status == "skipped" and result.get("reason_code") in redirect_check.REPORTABLE_CODES:
        yield Finding(NOTICE, f"Redirects not verifiable: {result.get('reason') or 'no manifest'}")


def server_health(r: GradingInputs) -> Iterator[Finding]:
    # Graded per sub-check, because the three are not worth the same: PHP
    # nobody installed is CRITICAL, a stuck queue or edited .htaccess is
    # DEGRADED. The reasoning lives with the checks, in findings().
    for level, text in server_health_check.findings(r.server_health_res):
        yield Finding(level, text)


def backup(r: GradingInputs) -> Iterator[Finding]:
    result = r.backup_res or {}
    for finding in result.get("findings", []):
        # NOTICE even when the newest backup is unrestorable: no visitor is
        # affected, and it stays visible every run until it is fixed.
        yield Finding(NOTICE, f"Backup {result.get('backup_id') or ''}: {finding}".strip())


def mail_auth(r: GradingInputs) -> Iterator[Finding]:
    for level, text in MailAuthCheck.findings(r.mail_auth_res):
        yield Finding(level, text)


def crashed_checks(r: GradingInputs) -> Iterator[Finding]:
    """A check that raised is a NOTICE naming it: what it would have found is unknown, never a pass."""
    results = [getattr(r, field.name) for field in dataclasses.fields(r)] + list(r.facts.values())
    for result in results:
        if isinstance(result, dict) and result.get("crashed"):
            yield Finding(NOTICE, f"Could not run: {result.get('reason') or 'a check raised'}")

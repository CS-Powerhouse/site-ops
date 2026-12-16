"""Graders for what a visitor sends a site: forms, locked pages, checkout, questionnaires.

Each grader is a pure function of one run's GradingInputs that yields findings.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator

from src.config.estate_hook import EstateHook
from src.health.grading.inputs import GradingInputs
from src.health.page_lock_check import PageLockEnforcementCheck
from src.health.severity import CRITICAL, DEGRADED, NOTICE, Finding


def contact_form(r: GradingInputs) -> Iterator[Finding]:
    contact = r.static.get("contact_form") or {}
    if contact.get("status") == "fail":
        # Critical although the site still serves: a form that silently stops
        # submitting is a total failure of the one thing a static site does
        # interactively, and nothing else would reveal it.
        yield Finding(CRITICAL, f"Contact form check failed: {contact.get('error', 'submission was not accepted')}")


def page_locks(r: GradingInputs) -> Iterator[Finding]:
    for level, text in PageLockEnforcementCheck.findings(r.page_lock_res):
        yield Finding(level, text)


def form_defences(r: GradingInputs) -> Iterator[Finding]:
    defences = r.static.get("form_defences") or {}
    if defences.get("status") == "fail":
        # DEGRADED, not CRITICAL. The form still works for real visitors --
        # that is exactly the problem, because the spam that follows is
        # invisible until the inbox fills. A missing honeypot is not an
        # outage, but it is not a notice either: every hour it stays broken is
        # spam that got through, and nothing else in this app can see it.
        yield Finding(DEGRADED, f"Spam defences: {defences.get('reason')}")


def form_enforcement(r: GradingInputs) -> Iterator[Finding]:
    if (r.form_enforcement_res or {}).get("status") == "fail":
        # CRITICAL, unlike the page-side check's finding. This is not "the
        # trap might have stopped working" -- it is a submission that was
        # supposed to be dropped and was not, proven by finding it in the log.
        # Every bot on the internet can reach that form.
        yield Finding(CRITICAL,
                      "Contact form accepted a submission with the honeypot filled in -- "
                      "the relay's spam defences are not rejecting it")


def captcha(r: GradingInputs) -> Iterator[Finding]:
    result = r.captcha_res or {}
    if result.get("status") == "fail":
        # DEGRADED, not CRITICAL, the same tier as form_defences: the form
        # itself still works either way. What's wrong is a defense that
        # stopped existing, or one collecting a token nothing checks --
        # serious, but not an outage a visitor would notice.
        yield Finding(DEGRADED, _per_form_failure("reCAPTCHA presence check failed for", result))


def payments(r: GradingInputs) -> Iterator[Finding]:
    result = r.payment_res or {}
    if result.get("status") == "fail":
        # CRITICAL: money could reach another account, a test on the preview
        # slot could charge a real card, or buyers cannot pay.
        yield Finding(CRITICAL, f"Checkout is not pointed where it should be: {result.get('reason')}")
    elif result.get("status") == "skipped":
        yield Finding(NOTICE, f"Checkout environment not checked: {result.get('reason')}")


def questionnaire(r: GradingInputs) -> Iterator[Finding]:
    result = r.questionnaire_res or {}
    if result.get("status") == "fail":
        # DEGRADED: the site serves, and one thing a visitor came for does not
        # work -- or live hands out a sample Blueprint for free.
        yield Finding(DEGRADED, f"Questionnaire check failed: {result.get('reason')}")
    elif result.get("status") == "skipped":
        yield Finding(NOTICE, f"Questionnaire not checked: {result.get('reason')}")


def canary(r: GradingInputs) -> Iterator[Finding]:
    result = r.canary_res or {}
    if result.get("status") == "fail":
        # DEGRADED, not CRITICAL: the visitor who submitted this never noticed
        # anything wrong -- they got the same thank-you page a working form
        # gives. What failed is invisible to them and only visible here, but
        # the stakes are the ones that started this whole plan: a real enquiry
        # was accepted and its mail never arrived, exactly the 2026-08-30
        # failure on one live site.
        yield Finding(DEGRADED, _per_form_failure("Delivery canary failed for", result))


def database(r: GradingInputs) -> Iterator[Finding]:
    result = r.database_res or {}
    if result.get("status") == "fail":
        # DEGRADED rather than CRITICAL: the site serves, the contact form
        # still sends its mail, and a visitor notices nothing. What stops is
        # the durable copy of every submission -- which is exactly why it
        # needs a check rather than a complaint.
        yield Finding(DEGRADED,
                      f"Database {result.get('database') or result.get('db_host')} "
                      f"unreachable: {result.get('reason', 'no answer')}")


def submit_forms(r: GradingInputs) -> Iterator[Finding]:
    # Named, not imported: only the estate runs this fact check (site_facts.py).
    yield from r.judge_fact("submit_forms", EstateHook("src.health.submit_form_check", "findings"))


def _per_form_failure(lead: str, result: Dict[str, Any]) -> str:
    """"<lead> contact, quote: <first reason>" from a per-form result."""
    forms = result.get("forms") or {}
    failing = [name for name, form in forms.items() if form.get("status") == "fail"]
    first_reason = next((form.get("reason") for form in forms.values() if form.get("status") == "fail"), None)
    return f"{lead} {', '.join(failing) or 'a declared form'}{f': {first_reason}' if first_reason else ''}"

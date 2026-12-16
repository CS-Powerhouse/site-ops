"""Email alerts for a site's health checks, fired strictly on a state
transition -- healthy to failing, and once on recovery -- rather than on
every sweep a check happens to still be failing.

WHY THIS EXISTS. Site Ops has no outbound alerting at all until this: every
finding sits in the dashboard until someone opens it. forms-hardening
(2026-09-22) needs a failing honeypot or a broken reCAPTCHA to actually
reach the operator, and needs it built before the delivery canary lands so the
canary's first real failure is delivered rather than silently logged.

SCOPED NARROWLY ON PURPOSE. Only the checks this branch itself added or
made per-form: server-side honeypot enforcement, reCAPTCHA presence,
whether a form still delivers, whether its page-side defenses still
render, whether the delivery canary's proof mail arrived, and whether a
declared password lock still holds. Everything else in a health-check report already has its own place
(the dashboard, other tooling); widening this to more checks later is a
change to AlertKeyExtractor, not a redesign.

WIDENED 2026-09-27 (D2A: "email when something serious newly appears").
Every check in a report that states its own status now has a `check:<name>`
key too, so a broken link, an exposed path or a site that stops answering
reaches the inbox the sweep it first appears. Only "fail", "critical" and
"degraded" count as failing -- a notice never emails. The per-form keys above
stay, so one failing form still names which form; the checks they already
cover in full are not given a second, check-wide key.

CALLED FROM THE STANDING SWEEP ONLY (src/health/scheduler.py), not from
run_all_checks() itself. A check triggered from the dashboard or a deploy
already has someone watching in real time; the sweep is the unattended
path this exists to cover, so that is the only place alerting fires from.
"""

from __future__ import annotations

import smtplib
import ssl
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import EmailMessage
from enum import Enum
from types import MappingProxyType
from typing import Any, Protocol

from src.config.admin_data_updates import update_admin_data
from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.config.loader import SiteConfigManager
from src.config.mail_credentials import MailCredentialError, MailCredentials, MailCredentialStore
from src.config.mail_login import MailLoginRefused, MailServerUnreachable
from src.logging.logger import logger

SMTP_TIMEOUT_SECONDS = 20
#: The port that speaks TLS from the first byte (SMTPS); every other port starts plain and upgrades.
IMPLICIT_TLS_PORT = 465

class Health(Enum):
    """What a watched key's status says, for transition purposes."""

    HEALTHY = "healthy"
    FAILING = "failing"
    #: The check could not reach a verdict this sweep. It is neither a
    #: recovery nor a failure, so it changes nothing: counting "skipped" as
    #: healthy sent a false "recovered" email whenever a failing form's page
    #: stopped loading, and a "failing" email again when it came back.
    UNKNOWN = "unknown"

    @classmethod
    def of(cls, status: Any) -> "Health":
        if status in _HEALTHY_STATUSES:
            return cls.HEALTHY
        if status in _FAILING_STATUSES:
            return cls.FAILING
        return cls.UNKNOWN


_HEALTHY_STATUSES = frozenset({"pass", "not_applicable"})
_FAILING_STATUSES = frozenset({"fail", "critical", "degraded"})

#: Kept under its original name so the email state recorded before these
#: alerts covered every check still applies.
ALERT_STATE_KEY = "form_alert_state"
ISSUE_STATE_KEY = "issue_alert_state"

FAILING = "FAILING"
RECOVERED = "RECOVERED"


#: Checks whose every part already has a per-form or per-route key below, so
#: a check-wide key would only send a second email for the same fault.
_COVERED_BY_OWN_KEYS = frozenset({"form_enforcement", "captcha", "form_canary", "page_lock", "key_pages"})


class AlertKeyExtractor:
    """Flattens a health-check report to one status per named thing being watched."""

    @staticmethod
    def extract(report: dict[str, Any]) -> dict[str, str]:
        checks = report.get("checks") or {}
        static = checks.get("static") or {}
        out: dict[str, str] = {}

        enforcement = checks.get("form_enforcement") or {}
        status = enforcement.get("status")
        if status is not None:
            out["form_enforcement"] = status

        captcha = checks.get("captcha") or {}
        for name, result in (captcha.get("forms") or {}).items():
            out[f"captcha:{name}"] = result.get("status", "skipped")

        for name, result in (static.get("contact_forms") or {}).items():
            out[f"contact_form:{name}"] = result.get("status", "skipped")

        for name, result in (static.get("form_defences_by_form") or {}).items():
            out[f"form_defences:{name}"] = result.get("status", "skipped")

        for name, result in ((checks.get("form_canary") or {}).get("forms") or {}).items():
            out[f"form_canary:{name}"] = result.get("status", "skipped")

        for route, result in ((checks.get("page_lock") or {}).get("locks") or {}).items():
            out[f"page_lock:{route}"] = result.get("status", "skipped")

        # The 15-minute key-page check (src/health/key_pages.py) -- a page
        # reads "pending" after one miss, which is UNKNOWN here and so waits.
        for route, result in ((checks.get("key_pages") or {}).get("pages") or {}).items():
            out[f"key_page:{route}"] = result.get("status", "skipped")

        for name, result in checks.items():
            if name in _COVERED_BY_OWN_KEYS or not isinstance(result, dict) or "status" not in result:
                continue
            out[f"check:{name}"] = result["status"]

        return out


_SITE_LOCKS: dict[tuple[str, str], threading.Lock] = {}
_SITE_LOCKS_GUARD = threading.Lock()


class AlertStateStore:
    """Remembers each watched key's last-delivered health, per site, in
    admin_data.json -- the same file every other check's interval-gating
    and canary-marker state already lives in. One namespace per channel, so
    an email that could not be sent does not hold back an issue that could,
    or the reverse."""

    def __init__(self, namespace: str = ALERT_STATE_KEY) -> None:
        self._namespace = namespace

    def previous(self, site_name: str) -> dict[str, str]:
        admin_data = SiteConfigManager.load_admin_data()
        return (admin_data.get(self._namespace) or {}).get(site_name) or {}

    def remember(self, site_name: str, changes: dict[str, str]) -> None:
        """Record only `changes` over whatever is stored now.

        The stored dict is re-read inside the mutator and merged, never
        replaced by a copy read earlier: another thread's keys written while an
        alert was being sent (SMTP can take 20 s) must survive.
        """
        def record(admin_data: dict[str, Any]) -> None:
            per_site = admin_data.setdefault(self._namespace, {})
            per_site[site_name] = {**(per_site.get(site_name) or {}), **changes}
        update_admin_data(record)

    def site_lock(self, site_name: str) -> threading.Lock:
        """The one lock for this channel's state of this site, shared by every
        notifier in the process, so the sweep and the key-page check cannot
        both decide the same transition and both send it."""
        with _SITE_LOCKS_GUARD:
            return _SITE_LOCKS.setdefault((self._namespace, site_name), threading.Lock())


@dataclass(frozen=True)
class Alert:
    """One transition of one watched key on one site."""

    site_name: str
    key: str
    transition: str
    status: str
    reasons: tuple[str, ...] = ()

    @property
    def is_failure(self) -> bool:
        return self.transition == FAILING

    @property
    def subject(self) -> str:
        return f"[Site Ops] {self.site_name}: {self.key} {self.transition.lower()}"

    @property
    def body(self) -> str:
        body = f"{self.key} on {self.site_name} is now {self.transition}.\n\nCurrent status: {self.status}\n"
        if self.reasons:
            # What the whole report says right now, so the alert names the
            # fault and not only the check that found it.
            body += "\nThe site's findings this run:\n" + "".join(f"- {reason}\n" for reason in self.reasons)
        return body


class ChannelOff(Exception):
    """The channel is not set up, so no alert is owed through it and none is retried.

    Not an error: a fresh install has stored no mail login, and until 11/29/2026 every
    transition then logged a traceback on every sweep and every 15-minute key-page check.
    """


class AlertChannel(Protocol):
    """Somewhere an alert is delivered. `deliver` raises when it could not be, `ChannelOff` when it is not set up."""

    name: str

    def deliver(self, alert: Alert) -> None: ...


class Mailer:
    """Sends one plain-text email over the stored SMTP credentials.

    KNOWN LIMITATION, accepted rather than solved (forms-hardening plan):
    this shares fate with what it watches. Nothing stops the stored
    credentials from pointing at the same shared, already rate-limit-prone
    outbound host the sites' own contact forms and the eventual canary use
    -- an alert about that host failing could itself fail to send the same
    way. A fully independent channel (SMS, a webhook to a different
    provider) would remove this; out of scope for now.
    """

    def __init__(self, store: MailCredentialStore | None = None, connect=None) -> None:
        self._store = store or MailCredentialStore()
        # Resolved at use, not bound here, so a test patching smtplib.SMTP
        # still reaches a Mailer built before the patch.
        self._connect = connect

    def configured(self) -> bool:
        """True once `set-alert-email` has stored a login."""
        return self._store.load() is not None

    def send(self, subject: str, body: str) -> None:
        creds = self._credentials()
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = creds.mail_from
        message["To"] = creds.mail_to
        message.set_content(body)

        with self._session(creds) as smtp:
            smtp.send_message(message)

    def verify_login(self) -> str:
        """Connect, STARTTLS and log in exactly as send() does, then quit
        without sending anything. Returns who and where; raises
        MailLoginRefused or MailServerUnreachable (src/config/mail_login.py)."""
        creds = self._credentials()
        where = f"{creds.smtp_username or '(no login configured)'} on {creds.smtp_host}:{creds.smtp_port}"
        try:
            with self._session(creds):
                pass
        except (smtplib.SMTPException, ssl.SSLError) as refused:
            raise MailLoginRefused(f"{where}: {refused}") from refused
        except OSError as unreachable:
            raise MailServerUnreachable(f"{where}: {unreachable}") from unreachable
        return where

    def _credentials(self) -> MailCredentials:
        creds = self._store.load()
        if creds is None:
            raise MailCredentialError(
                "No alert email credentials are stored. Run: python manage.py set-alert-email"
            )
        return creds

    @contextmanager
    def _session(self, creds: MailCredentials) -> Iterator[smtplib.SMTP]:
        implicit_tls = self._connect is None and creds.smtp_port == IMPLICIT_TLS_PORT
        # Resolved here, not at import, so a test patching either class still reaches it.
        connect = self._connect or (smtplib.SMTP_SSL if implicit_tls else smtplib.SMTP)
        # Without a context, neither the certificate nor the hostname is checked,
        # so the password below could go to anyone in the path.
        context = ssl.create_default_context()
        extra = {"context": context} if implicit_tls else {}
        with connect(creds.smtp_host, creds.smtp_port, timeout=SMTP_TIMEOUT_SECONDS, **extra) as smtp:
            if creds.use_tls and not implicit_tls:
                smtp.starttls(context=context)
            if creds.smtp_username:
                smtp.login(creds.smtp_username, creds.smtp_password)
            yield smtp


class EmailChannel:
    """Delivers an alert as one plain-text email."""

    name = "email"

    def __init__(self, mailer: Mailer | None = None) -> None:
        self._mailer = mailer or Mailer()

    def deliver(self, alert: Alert) -> None:
        if not self._mailer.configured():
            raise ChannelOff("no alert email login is stored (manage.py set-alert-email)")
        self._mailer.send(alert.subject, alert.body)


class TransitionNotifier:
    """Compares a fresh report's watched check states against what was
    last recorded for that site, and delivers exactly one alert per
    transition through one channel. A key that stays failing across many
    sweeps sends nothing after the first; a key never seen before is
    recorded as a baseline rather than alerted on, so the first sweep after
    this ships no alert storm out of whatever already happened to be failing.

    The recorded state is the last *delivered* verdict for each key, which
    is what makes an alert survive the conditions that cause it:

    - A key this sweep could not judge (skipped, missing from the report)
      keeps its recorded state, so a failure followed by a sweep that could
      not run and then another failure is not a fresh baseline.
    - A transition whose alert could not be delivered is not recorded, so
      the next sweep sees the same transition and tries again. Recording it
      anyway lost the alert for good, and a send failing is exactly what
      happens when the shared mail host this watches is down.
    """

    def __init__(self, channel: AlertChannel, state: AlertStateStore) -> None:
        self._channel = channel
        self._state = state

    def notify(self, site_name: str, report: dict[str, Any]) -> list[str]:
        """Delivers whatever transitions this report reveals; returns the keys
        whose alert was delivered, for a caller (a test, a log line) that
        wants to know."""
        # Held across the read, the delivery and the write: the decision and its
        # record are one step, so two threads never both see the same
        # transition as new. Other sites, and other channels, are not held.
        with self._state.site_lock(site_name):
            return self._notify_locked(site_name, report)

    def _notify_locked(self, site_name: str, report: dict[str, Any]) -> list[str]:
        previous = self._state.previous(site_name)
        recorded = dict(previous)
        alerted: list[str] = []
        reasons = tuple(report.get("status_reasons") or ())

        for key, status in AlertKeyExtractor.extract(report).items():
            health = Health.of(status)
            if health is Health.UNKNOWN:
                continue
            if key not in previous or Health.of(previous[key]) is health:
                recorded[key] = status
                continue
            transition = FAILING if health is Health.FAILING else RECOVERED
            delivered = self._deliver(Alert(site_name, key, transition, status, reasons))
            if delivered is not False:  # sent, or nothing owed because the channel is off
                recorded[key] = status
            if delivered:
                alerted.append(key)

        # Written only when something moved: the key-page check calls this
        # every fifteen minutes, and admin_data.json has other writers.
        changes = {key: status for key, status in recorded.items() if previous.get(key) != status}
        if changes:
            self._state.remember(site_name, changes)
        return alerted

    def _deliver(self, alert: Alert) -> bool | None:
        """True sent, False failed (retried next run), None the channel is off."""
        try:
            self._channel.deliver(alert)
            return True
        except ChannelOff:
            return None
        except Exception as e:
            # An alert that cannot be delivered must not stop the others in
            # this report, and must not break the sweep it was triggered from
            # -- see Mailer's own note on why a send can fail in the first
            # place.
            logger.error(f"Could not deliver {self._channel.name} alert for {alert.site_name}/{alert.key}: {e}",
                         exc_info=True)
            return False


class HealthAlertDispatcher:
    """Hands each report to every alert channel: an email, and a GitHub issue
    in the site's own repository (2026-09-27, D2A and D2C). Each
    channel keeps its own delivery state, so one being down never holds
    back the other."""

    def __init__(self, notifiers: list[TransitionNotifier] | None = None) -> None:
        if notifiers is None:
            notifiers = [build() for build in _NOTIFIERS[Edition.from_environment()]]
        self._notifiers = notifiers

    def notify(self, site_name: str, report: dict[str, Any]) -> list[str]:
        """Every channel's delivered keys, in channel order."""
        return [key for notifier in self._notifiers for key in notifier.notify(site_name, report)]


def email_notifier() -> TransitionNotifier:
    """Alerts by email, in every edition; off until `set-alert-email` stores a login."""
    return TransitionNotifier(EmailChannel(), AlertStateStore(ALERT_STATE_KEY))


#: The alert channels each edition sends through. The GitHub issue channel finds a site's repository
#: through the registry's checkout, which the public edition has none of: there it failed on every
#: transition and logged a traceback each time (11/29/2026).
_NOTIFIERS = MappingProxyType({
    Edition.PUBLIC: (email_notifier,),
    Edition.ESTATE: (email_notifier, EstateHook("src.alerts.github_issues", "issue_notifier")),
})

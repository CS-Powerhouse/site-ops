"""SMTP credentials for Site Ops' own outbound alert email, held in this
app's encrypted credential store like every other credential on the estate
(see vendor_keys.py, which this reuses).

WHY THIS EXISTS. Site Ops has no outbound mail capability at all until this
-- confirmed by grep before writing it, not assumed. forms-hardening
(2026-09-22) needs it so a failing form check reaches the operator instead of
sitting in a dashboard nobody opened; see src/alerts/notifier.py for what
sends through it.

ONE ACCOUNT, EVERY SITE, the same shape as PayPal's keys (paypal_keys.py):
these are not per-site credentials, they live under `_vendors.mail_relay` in
credentials.enc. The operator sets them through a hidden prompt
(`manage.py set-alert-email`), never in a chat or on a command line -- the
password field is hidden the same way a vendor API key or a PayPal secret
already is; host, port, sender and recipient are not secrets and are read as
plain text.

KNOWN LIMITATION, not solved here (forms-hardening plan, "known
limitations"): whatever host these credentials point at is deliberately
allowed to be the SAME shared, already rate-limit-prone outbound path the
sites' own contact forms use -- an alert about that host failing could
itself fail to send the same way. A fully independent channel was
considered and rejected as out of scope for now.
"""
from __future__ import annotations

from dataclasses import dataclass

from src.config.vendor_keys import VendorKeyError, VendorSecretStore

_MAIL_RELAY = "mail_relay"
_DEFAULT_SMTP_PORT = 587


class MailCredentialError(VendorKeyError):
    """A refusal with a message fit to print to the operator."""


@dataclass(frozen=True)
class MailCredentials:
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    mail_from: str
    mail_to: str
    use_tls: bool = True

    def __post_init__(self) -> None:
        if not self.smtp_host.strip():
            raise MailCredentialError("An SMTP host is required. Nothing was saved.")
        if not self.mail_from.strip() or "@" not in self.mail_from:
            raise MailCredentialError("'From' does not look like an email address. Nothing was saved.")
        if not self.mail_to.strip() or "@" not in self.mail_to:
            raise MailCredentialError("'To' does not look like an email address. Nothing was saved.")


class MailCredentialStore:
    """The alert-email entry of the encrypted credential store."""

    def __init__(self, secrets: VendorSecretStore | None = None) -> None:
        self._secrets = secrets or VendorSecretStore()

    def save(self, creds: MailCredentials) -> None:
        try:
            self._secrets.write(_MAIL_RELAY, "smtp", {
                "smtp_host": creds.smtp_host,
                "smtp_port": creds.smtp_port,
                "smtp_username": creds.smtp_username,
                "smtp_password": creds.smtp_password,
                "mail_from": creds.mail_from,
                "mail_to": creds.mail_to,
                "use_tls": creds.use_tls,
            })
        except VendorKeyError as refusal:
            raise MailCredentialError(str(refusal)) from refusal

    def load(self) -> MailCredentials | None:
        entry = self._secrets.section(_MAIL_RELAY).get("smtp")
        if not entry:
            return None
        return MailCredentials(
            smtp_host=entry.get("smtp_host", ""),
            smtp_port=int(entry.get("smtp_port") or _DEFAULT_SMTP_PORT),
            smtp_username=entry.get("smtp_username", ""),
            smtp_password=entry.get("smtp_password", ""),
            mail_from=entry.get("mail_from", ""),
            mail_to=entry.get("mail_to", ""),
            use_tls=bool(entry.get("use_tls", True)),
        )

    def has_credentials(self) -> bool:
        return self.load() is not None

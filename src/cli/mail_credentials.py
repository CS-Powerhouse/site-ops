"""The CLI verb for Site Ops' own outbound alert-email credentials. Thin:
the store is src/config/mail_credentials.py.

    python manage.py set-alert-email
    python manage.py set-alert-email --check   # logs in once, sends nothing

The password is never an argument, never echoed and never printed back --
read with a hidden prompt, or from piped stdin, the same as a vendor API
key or a PayPal secret. Host, port, sender and recipient are not secrets
and are read as ordinary input.
"""
from __future__ import annotations

import argparse

from src.alerts.notifier import Mailer
from src.cli.commands import BaseCommand
from src.cli.mail_login_check import NOT_STORED_OR_REFUSED, LoginVerifier, MailLoginCheck
from src.cli.secret_prompt import read_value
from src.config.mail_credentials import MailCredentialError, MailCredentials, MailCredentialStore

NOT_STORED = NOT_STORED_OR_REFUSED
_LOGIN_CHECK = MailLoginCheck("Alert email", "set-alert-email")


class SetAlertEmailCommand(BaseCommand):
    """Store the SMTP credentials Site Ops sends form-check alerts through."""

    def __init__(self, store: MailCredentialStore | None = None, verifier: LoginVerifier | None = None) -> None:
        self._store = store
        self._verifier = verifier

    @property
    def store(self) -> MailCredentialStore:
        return self._store or MailCredentialStore()

    @property
    def verifier(self) -> LoginVerifier:
        return self._verifier or Mailer(store=self.store)

    def execute(self, args: argparse.Namespace) -> int:
        if args.check:
            return _LOGIN_CHECK.run(
                self.store.has_credentials(), self.verifier.verify_login)

        try:
            host = read_value("SMTP host: ", hidden=False)
            port_raw = read_value("SMTP port (blank for 587): ", hidden=False)
            username = read_value("SMTP username (blank if none): ", hidden=False)
            password = read_value("SMTP password (hidden; right-click to paste): ", hidden=True)
            mail_from = read_value("Alert 'From' address: ", hidden=False)
            mail_to = read_value("Alert 'To' address: ", hidden=False)

            creds = MailCredentials(
                smtp_host=host,
                smtp_port=int(port_raw) if port_raw else 587,
                smtp_username=username,
                smtp_password=password,
                mail_from=mail_from,
                mail_to=mail_to,
            )
            self.store.save(creds)
        except (MailCredentialError, ValueError) as refusal:
            print(f"[ERROR] {refusal}")
            return NOT_STORED
        print(f"[OK] Alert email credentials stored, encrypted. Alerts to {creds.mail_to}.")
        # A stored login that does not work is the failure --check exists for; say so now.
        return _LOGIN_CHECK.run(True, self.verifier.verify_login)

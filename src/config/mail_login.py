"""The two ways a stored mail login can fail a live check, shared by the alert
SMTP login (src/alerts/notifier.py) and the canary's IMAP login
(src/health/canary_mailbox.py).

WHY TWO. `set-alert-email --check` and `set-canary-mailbox --check` used to
say only that something was stored, which is how a host typed into the wrong
prompt could sit unnoticed until the first alert failed to send. Proving the
login means telling apart "the server answered and said no" -- a stored
setting is wrong, and re-running the verb fixes it -- from "could not reach
the server at all", which re-entering the password would not fix.
"""
from __future__ import annotations


class MailLoginRefused(Exception):
    """The server answered and the stored login did not get through:
    authentication refused, or TLS could not be established with that host."""


class MailServerUnreachable(Exception):
    """The server could not be reached, so nothing about the login is known."""

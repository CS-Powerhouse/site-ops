"""`--check` for a stored mail login: shared by set-alert-email and
set-canary-mailbox so both prove the same thing and exit the same way.

    0  stored, and the login works against the live server (nothing sent)
    1  not stored, or the server refused it -- re-run the verb
    2  the server could not be reached -- nothing about the login is known
"""
from __future__ import annotations

from typing import Callable, Protocol

from src.config.mail_login import MailLoginRefused, MailServerUnreachable

WORKS = 0
NOT_STORED_OR_REFUSED = 1
UNREACHABLE = 2


class LoginVerifier(Protocol):
    def verify_login(self) -> str: ...


class MailLoginCheck:
    """Reports whether one stored mail login works, by logging in once."""

    def __init__(self, label: str, set_verb: str) -> None:
        self._label = label
        self._fix = f"Run: python manage.py {set_verb}"

    def run(self, has_credentials: bool, verify_login: Callable[[], str]) -> int:
        """`verify_login` logs in and returns who and where, e.g.
        "alerts@example.com on smtp.dreamhost.com:587"; it raises
        MailLoginRefused or MailServerUnreachable."""
        if not has_credentials:
            print(f"[--] No {self._label} credentials are stored. {self._fix}")
            return NOT_STORED_OR_REFUSED
        try:
            where = verify_login()
        except MailLoginRefused as refused:
            print(f"[FAIL] {self._label} credentials are stored but did not log in: {refused}. {self._fix}")
            return NOT_STORED_OR_REFUSED
        except MailServerUnreachable as unreachable:
            print(f"[??] {self._label} credentials are stored; could not reach the server to test them: {unreachable}")
            return UNREACHABLE
        print(f"[OK] {self._label} login works: {where}.")
        return WORKS

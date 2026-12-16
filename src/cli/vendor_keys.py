"""The CLI verb for an account-level vendor API key. Thin: the store is
src/config/vendor_keys.py, the vendor's answer src/config/vendor_key_check.py.

    python manage.py set-vendor-key pagespeed            # hidden prompt, checked with Google, saved encrypted
    python manage.py set-vendor-key dreamhost --check    # is one stored, and does the vendor still take it?

The key is never an argument, never echoed and never printed back, not even in
part: a DreamHost key is short enough that a suffix would be a real fraction of
it. It is read with a hidden prompt, or from piped stdin.

The vendor is asked before anything is saved, so a mistyped key is refused
while it is still on the clipboard. Exit codes, the same as `set-alert-email`:
0 the vendor took the key, 1 refused or not stored, 2 the vendor could not be
asked (on a save, the key is kept and the message says to `--check` later).
"""
from __future__ import annotations

import argparse

from src.cli.commands import BaseCommand
from src.cli.secret_prompt import read_value
from src.config.vendor_key_check import KeyCheck, KeyVerdict, VendorKeyChecker
from src.config.vendor_keys import Vendor, VendorKeyError, VendorKeyStore

NOT_STORED = 1
UNREACHABLE = 2
_EXIT_CODES = {KeyVerdict.WORKS: 0, KeyVerdict.REJECTED: NOT_STORED, KeyVerdict.UNREACHABLE: UNREACHABLE}


class SetVendorKeyCommand(BaseCommand):
    """Store an account-level vendor API key (DreamHost, PageSpeed) once the vendor has accepted it."""

    def __init__(self, store: VendorKeyStore | None = None, checker: VendorKeyChecker | None = None) -> None:
        self._store = store
        self._checker = checker

    @property
    def store(self) -> VendorKeyStore:
        return self._store or VendorKeyStore()

    @property
    def checker(self) -> VendorKeyChecker:
        return self._checker or VendorKeyChecker()

    def execute(self, args: argparse.Namespace) -> int:
        vendor = Vendor(args.vendor)
        return self._check_stored(vendor) if args.check else self._store_new(vendor)

    def _check_stored(self, vendor: Vendor) -> int:
        api_key = self.store.load(vendor)
        if api_key is None:
            print(f"[--] No {vendor.value} API key is stored. Run: python manage.py set-vendor-key {vendor.value}")
            return NOT_STORED
        answer = self.checker.check(vendor, api_key)
        print(self._describe_stored(vendor, answer))
        return _EXIT_CODES[answer.verdict]

    def _store_new(self, vendor: Vendor) -> int:
        try:
            api_key = read_value(f"{vendor.value} API key (hidden: nothing shows as you paste; "
                                 "right-click to paste on Windows): ", hidden=True)
            self.store.refuse_malformed(vendor, api_key)
            answer = self.checker.check(vendor, api_key)
            if answer.verdict is KeyVerdict.REJECTED:
                print(f"[ERROR] {answer.detail} Nothing was saved.")
                return NOT_STORED
            self.store.save(vendor, api_key)
        except VendorKeyError as refusal:
            print(f"[ERROR] {refusal}")
            return NOT_STORED
        print(self._describe_saved(vendor, answer))
        return _EXIT_CODES[answer.verdict]

    @staticmethod
    def _describe_stored(vendor: Vendor, answer: KeyCheck) -> str:
        lines = {
            KeyVerdict.WORKS: f"[OK] A {vendor.value} API key is stored and {vendor.value} accepts it.",
            KeyVerdict.REJECTED: f"[ERROR] A {vendor.value} API key is stored, but {answer.detail} "
                                 f"Store a new one: python manage.py set-vendor-key {vendor.value}",
            KeyVerdict.UNREACHABLE: f"[??] A {vendor.value} API key is stored; could not ask {vendor.value} "
                                    f"whether it works: {answer.detail}",
        }
        return _with_note(lines[answer.verdict], answer)

    @staticmethod
    def _describe_saved(vendor: Vendor, answer: KeyCheck) -> str:
        if answer.verdict is KeyVerdict.UNREACHABLE:
            return (f"[??] {vendor.value} API key stored, encrypted, but {vendor.value} could not be asked "
                    f"whether it works: {answer.detail} Try --check once it is reachable.")
        return _with_note(f"[OK] {vendor.value} accepted the key; stored, encrypted. Check any time with --check.",
                          answer)


def _with_note(line: str, answer: KeyCheck) -> str:
    """A working key's verdict, plus the vendor's caveat when it gave one (a used-up quota)."""
    if answer.verdict is KeyVerdict.WORKS and answer.detail:
        return f"{line} ({answer.detail})"
    return line

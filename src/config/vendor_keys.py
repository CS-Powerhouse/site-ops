"""Account-level vendor secrets in this app's encrypted credential store.

A site's SSH password belongs to that site; a DreamHost API key or a PayPal app
belongs to the account every site shares. Those live under `_vendors.<vendor>`
in credentials.enc, beside `_profiles`, with the same Fernet encryption as every
other credential (loader.save_credentials). PayPal was the first
(src/config/paypal_keys.py); DreamHost is the second, and the store logic they
share is here so neither keeps its own copy of the unreadable-store guard.

It was decided 09/21/2026 that the operator stores the DreamHost key
through a hidden prompt (`manage.py set-vendor-key dreamhost`), never in
a chat or on a command line. Nothing here prints, logs or returns a key except
to the one caller that sends it to the vendor.

What this does not answer: what a key is used for. The DreamHost DNS client is
src/dns_records/dreamhost.py.
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Any

import src.config.loader as loader
from src.config.credential_store import CredentialStoreUnreadable

VENDORS_KEY = "_vendors"
_API_KEY_FIELD = "api_key"


class VendorKeyError(Exception):
    """A refusal with a message fit to print to the operator."""


class Vendor(str, Enum):
    """Vendors whose secret is one API key. PayPal's two-part app keys are paypal_keys.py."""

    DREAMHOST = "dreamhost"
    #: Google's PageSpeed Insights key, read by the Core Web Vitals check (src/health/vitals_check.py).
    PAGESPEED = "pagespeed"


#: What a key must look like before it is saved, per vendor, with the words a
#: refusal uses. DreamHost issues 16-character alphanumeric keys (a little slack
#: either way, never punctuation); a Google API key is "AIza" and 35 more of
#: letters, digits, "-" and "_". A pasted sentence or a stray quote is refused
#: rather than stored, and never sent to the vendor.
_KEY_PATTERNS = {
    Vendor.DREAMHOST: re.compile(r"^[A-Za-z0-9]{12,64}$"),
    Vendor.PAGESPEED: re.compile(r"^AIza[0-9A-Za-z_-]{35}$"),
}
_KEY_SHAPES = {
    Vendor.DREAMHOST: "letters and digits only",
    Vendor.PAGESPEED: 'a Google API key: 39 characters starting "AIza"',
}


class VendorSecretStore:
    """Reads and writes the `_vendors` section of the encrypted store."""

    def section(self, vendor: str) -> dict[str, Any]:
        return (loader.load_raw_credentials() or {}).get(VENDORS_KEY, {}).get(vendor, {}) or {}

    def write(self, vendor: str, field: str, value: Any) -> None:
        try:
            loader.update_credentials(lambda raw: raw.setdefault(VENDORS_KEY, {}).setdefault(vendor, {}).__setitem__(field, value))
        except CredentialStoreUnreadable as exc:
            # The store refuses to replace what it cannot read (credential_store.py);
            # this only puts the refusal on the key-storing commands' error path.
            raise VendorKeyError(str(exc)) from exc


class VendorKeyStore:
    """One API key per vendor, under `_vendors.<vendor>.api_key`."""

    def __init__(self, secrets: VendorSecretStore | None = None) -> None:
        self._secrets = secrets or VendorSecretStore()

    @staticmethod
    def refuse_malformed(vendor: Vendor, api_key: str) -> None:
        """Raise VendorKeyError unless `api_key` has the shape `vendor` issues (says what arrived, never the value)."""
        if not _KEY_PATTERNS[vendor].match(api_key):
            raise VendorKeyError(
                f"That does not look like a {vendor.value} API key ({_KEY_SHAPES[vendor]}; "
                f"{len(api_key)} characters arrived). Nothing was saved."
            )

    def save(self, vendor: Vendor, api_key: str) -> None:
        self.refuse_malformed(vendor, api_key)
        self._secrets.write(vendor.value, _API_KEY_FIELD, api_key)

    def load(self, vendor: Vendor) -> str | None:
        return self._secrets.section(vendor.value).get(_API_KEY_FIELD) or None

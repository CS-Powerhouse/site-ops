"""Asks a vendor whether an API key works, without printing or keeping it.

`set-vendor-key` asks before it saves, so a mistyped or wrongly scoped key is
refused at the one moment the person still has it on their clipboard, and
`set-vendor-key --check` asks again later. Three answers, kept apart because
they need different fixes: the vendor took the key, the vendor refused it (its
own reason is passed on), or the vendor could not be asked at all.

Each probe is the cheapest call that proves the key and nothing else:

- DreamHost: `dns-list_records`, read-only, the call `manage.py dns --list` makes.
- PageSpeed: `runPagespeed` with no page address. Google checks the key before
  the arguments, so a bad key answers `API_KEY_INVALID` (or a blocked-service
  reason) at once, and a good one answers "missing url" in under a second, with
  no page analyzed. Checked against Google with a made-up key on 11/27/2026; the
  good-key answer is inferred from that order, not observed.

The HTTP session is injected so tests never reach a vendor.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

import requests

from src.config.vendor_keys import Vendor
from src.dns_records.dreamhost import DreamHostDnsClient, DreamHostError, DreamHostUnreachable, HttpGetter, redact

PAGESPEED_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
PROBE_TIMEOUT_SECONDS = 20
_HTTP_QUOTA_EXHAUSTED = 429
_HTTP_SERVER_ERROR = 500
_HTTP_KEY_REFUSED = frozenset({401, 403})
#: `ErrorInfo.reason` values, besides every `API_KEY_*` one, that mean Google will not take this key here.
_GOOGLE_REFUSAL_REASONS = frozenset({"SERVICE_DISABLED", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"})


class KeyVerdict(str, Enum):
    WORKS = "works"
    REJECTED = "rejected"
    UNREACHABLE = "unreachable"


@dataclass(frozen=True)
class KeyCheck:
    """One answer from a vendor; `detail` is fit to print (the key is never in it)."""

    verdict: KeyVerdict
    detail: str = ""


class VendorKeyChecker:
    """Asks the vendor a key belongs to whether it accepts that key."""

    def __init__(self, session: HttpGetter | None = None) -> None:
        self._session = session or requests.Session()

    def check(self, vendor: Vendor, api_key: str) -> KeyCheck:
        probes = {Vendor.DREAMHOST: self._check_dreamhost, Vendor.PAGESPEED: self._check_pagespeed}
        return probes[vendor](api_key)

    def _check_dreamhost(self, api_key: str) -> KeyCheck:
        try:
            DreamHostDnsClient(api_key, session=self._session).list_records()
        except DreamHostUnreachable as failure:
            return KeyCheck(KeyVerdict.UNREACHABLE, str(failure))
        except DreamHostError as refusal:
            return KeyCheck(KeyVerdict.REJECTED, str(refusal))
        return KeyCheck(KeyVerdict.WORKS)

    def _check_pagespeed(self, api_key: str) -> KeyCheck:
        try:
            response = self._session.get(PAGESPEED_ENDPOINT, params={"key": api_key},
                                         timeout=PROBE_TIMEOUT_SECONDS)
        except requests.RequestException as failure:
            return KeyCheck(KeyVerdict.UNREACHABLE, redact(f"PageSpeed could not be reached: {failure}", api_key))
        return PageSpeedAnswer(response.status_code, _json_or_empty(response)).verdict()


@dataclass(frozen=True)
class PageSpeedAnswer:
    """Google's answer to a key-only PageSpeed call, read as a verdict on the key."""

    status: int
    body: dict[str, Any]

    def verdict(self) -> KeyCheck:
        if self.status >= _HTTP_SERVER_ERROR:
            return KeyCheck(KeyVerdict.UNREACHABLE, f"PageSpeed answered {self.status}: {self.message}")
        if self.refuses_key:
            return KeyCheck(KeyVerdict.REJECTED, f"Google refused the key: {self.message}")
        if self.status == _HTTP_QUOTA_EXHAUSTED:
            return KeyCheck(KeyVerdict.WORKS, "Google took the key, but today's quota is used up")
        return KeyCheck(KeyVerdict.WORKS)

    @property
    def message(self) -> str:
        return str(self._error.get("message") or "")[:200]

    @property
    def refuses_key(self) -> bool:
        if self.status in _HTTP_KEY_REFUSED:
            return True
        reasons = {str(item.get("reason") or "") for item in self._error.get("details") or []
                   if isinstance(item, dict)}
        return any(reason.startswith("API_KEY_") or reason in _GOOGLE_REFUSAL_REASONS for reason in reasons)

    @property
    def _error(self) -> dict[str, Any]:
        error = self.body.get("error")
        return error if isinstance(error, dict) else {}


def _json_or_empty(response: Any) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}

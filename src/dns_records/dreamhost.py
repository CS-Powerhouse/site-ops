"""DreamHost's DNS API: list records, add one. Nothing else, by construction.

    https://api.dreamhost.com/?key=<key>&cmd=dns-list_records&format=json
    https://api.dreamhost.com/?key=<key>&cmd=dns-add_record&record=<fqdn>&type=<T>&value=<v>&format=json

Read from DreamHost's help center on 09/21/2026 ("DNS API commands",
"Connecting to the DreamHost API"): the key travels as the `key` parameter,
`format=json` selects JSON, `unique_id` (max 64 chars) makes a retried add a
no-op, and dns-add_record accepts A, CNAME, NS, NAPTR, SRV, TXT and AAAA. Those
pages do not show the JSON response shape. This reads `{"result":
"success"|"error", "data": ...}` -- the envelope DreamHost's API is known to
return, NOT confirmed against a live call, since no key existed when this was
written -- and treats anything else as an error rather than as success. The
first `dns --list` with a real key settles it.

THE KEY NEEDS ONLY dns-list_records AND dns-add_record. This module never calls
dns-remove_record, so a key created without it cannot delete a record even if
this code were wrong.

THE KEY IS NEVER PRINTED. It goes into the request and nowhere else; every
message leaving this module passes through `redact` first, because a requests
exception carries the full URL -- key included -- in its text.
"""
from __future__ import annotations

import re
import uuid
from typing import Any, Protocol

import requests

from src.dns_records.records import DnsRecord, DnsRecordError

API_URL = "https://api.dreamhost.com/"
TIMEOUT_SECONDS = 30
LIST_COMMAND = "dns-list_records"
ADD_COMMAND = "dns-add_record"
REDACTED = "[redacted]"
_KEY_PARAM = re.compile(r"(key=)[^&\s'\"]+", re.IGNORECASE)


class DreamHostError(Exception):
    """A call that failed; the message has already been redacted."""


class DreamHostUnreachable(DreamHostError):
    """The call never got DreamHost's answer (network, HTTP status, or a body that is not JSON).

    Kept apart from a refusal so a key check can say "could not ask" rather than "the key is wrong".
    """


class HttpGetter(Protocol):
    def get(self, url: str, params: dict[str, str], timeout: float) -> Any: ...


def redact(text: str, api_key: str) -> str:
    if api_key:
        text = text.replace(api_key, REDACTED)
    return _KEY_PARAM.sub(r"\1" + REDACTED, text)


class DreamHostDnsClient:
    """The only object that holds the key. `session` is injected so tests never reach DreamHost."""

    def __init__(self, api_key: str, session: HttpGetter | None = None) -> None:
        self._api_key = api_key
        self._session = session or requests.Session()

    def list_records(self) -> list[DnsRecord]:
        rows = self._call(LIST_COMMAND)
        if not isinstance(rows, list):
            raise DreamHostError(f"{LIST_COMMAND} returned {type(rows).__name__}, not a list of records.")
        records = []
        for row in rows:
            try:
                records.append(DnsRecord(str(row["record"]), str(row["type"]), str(row["value"])))
            except (KeyError, TypeError, ValueError, DnsRecordError):
                continue  # a row this cannot read is not a record it can reason about
        return records

    def add_record(self, record: DnsRecord) -> None:
        self._call(ADD_COMMAND, record=record.name, type=record.type, value=record.value,
                   unique_id=uuid.uuid4().hex)

    def _call(self, command: str, **params: str) -> Any:
        query = {"key": self._api_key, "cmd": command, "format": "json", **params}
        try:
            response = self._session.get(API_URL, params=query, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as failure:
            raise DreamHostUnreachable(redact(f"{command} failed: {failure}", self._api_key)) from None
        if not isinstance(payload, dict) or payload.get("result") != "success":
            detail = payload.get("data") if isinstance(payload, dict) else payload
            raise DreamHostError(redact(f"{command} was refused by DreamHost: {detail}", self._api_key))
        return payload.get("data")

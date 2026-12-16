"""One hold: a password lock the deploy tool declared as deliberate, and the routes it covers.

A hold is the declaration beside a lock (the deploy tool's lock-holds table), never the
lock itself. This module only answers questions about one hold -- which routes
it covers, whether its review date has passed -- so the reader, the checks and
the published rows all ask the same object.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

#: Suffix that makes a stored lock URL cover a path and everything under it.
PREFIX_SUFFIX = "/*"

_QUERY_OR_FRAGMENT = re.compile(r"[?#].*$")
_INDEX_FILE = re.compile(r"/index\.[^/]*$", re.IGNORECASE)


def is_prefix_url(url: str) -> bool:
    return url.endswith(PREFIX_SUFFIX)


def path_is_locked(path: str, locked_urls: tuple[str, ...] | list[str]) -> bool:
    """Whether a site path is covered by one of the stored lock URLs.

    A faithful port of the deploy tool's `isLockedPath` (packages/deploy-kit/
    lock-routing.mjs): `/x/` locks exactly that path, `/x/*` locks the path and
    everything under it. Deliberately no more lenient than the original; the
    server's wider routing (`/x`, `/x/index.html`, case) is `canonical_path`'s
    job on the caller's side, not this function's.
    """
    return any(
        path.startswith(url[:-1]) if is_prefix_url(url) else path == url
        for url in locked_urls
    )


def canonical_path(address: str) -> str:
    """The form a lock URL is stored in, for an address a visitor or crawler used.

    Drops a query or fragment, reduces `/x/index.html` to `/x/`, and gives an
    extensionless path its trailing slash, so `/x` and `/x/index.html` are asked
    about as `/x/` -- the addresses the lock gate's routing also sends to the gate.
    """
    path = _QUERY_OR_FRAGMENT.sub("", address) or "/"
    if not path.startswith("/"):
        path = "/" + path
    path = _INDEX_FILE.sub("/", path)
    last_segment = path.rsplit("/", 1)[-1]
    if last_segment and "." not in last_segment:
        path += "/"
    return path


class HoldsUnreadable(RuntimeError):
    """The holds could not be read; the message says why. Never "there are none"."""


@dataclass(frozen=True)
class Hold:
    """A live lock declared on purpose: why it exists, who owns it, when to look again."""

    lock_id: str
    urls: tuple[str, ...]
    reason: str
    owner: str
    since: date
    review_by: date

    def covers(self, path: str) -> bool:
        """Exactly the deploy tool's `isLockedPath` over this hold's URLs."""
        return path_is_locked(path, self.urls)

    def covers_address(self, address: str) -> bool:
        """Whether an address a visitor could use is one this hold's lock gates."""
        return self.covers(canonical_path(address))

    def is_overdue(self, today: date) -> bool:
        """Past the review date. The day itself is still in date."""
        return today > self.review_by

    @property
    def check_routes(self) -> tuple[str, ...]:
        """The pages to request to prove this lock holds: `/x/*` is asked for as `/x/`."""
        return tuple(url[:-1] if is_prefix_url(url) else url for url in self.urls)

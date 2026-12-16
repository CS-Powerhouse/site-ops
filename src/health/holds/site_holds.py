"""The holds in force for one site, read once per health run and shared by its checks.

Checks ask `SiteHolds.is_held(address)` instead of each reading the database
(or each growing its own copy of the matching rule). The manager calls
`refresh()` at the start of a run so a long-lived manager never judges today's
page by last week's holds; a check run on its own reads lazily, once.

NEVER SUPPRESS ON A GUESS. Only a snapshot in the READ state holds anything.
When the read failed (UNREADABLE) or holds are not in use (NOT_USED), nothing
is held and every route is judged exactly as it was before holds existed. The
grader turns UNREADABLE into a visible notice, so the reader knows the
suppression was off.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timezone
from types import MappingProxyType
from typing import Any, Protocol

from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.health.holds.hold import Hold, HoldsUnreadable


class HoldSource(Protocol):
    """Where a site's in-force holds are read from (`reader.HoldReader`)."""

    def in_force(self, site_key: str) -> tuple[Hold, ...]: ...


def _no_hold_source() -> HoldSource | None:
    return None


#: Where each edition reads holds: the holds table its deploy tool writes, in the
#: shared database (loaded by name), or, in the public edition, nowhere -- a buyer
#: has no such table, and an unread one would put a notice on every report.
_HOLD_SOURCES = MappingProxyType({
    Edition.PUBLIC: _no_hold_source,
    Edition.ESTATE: EstateHook("src.health.holds.reader", "shared_hold_reader"),
})


class HoldsState(enum.Enum):
    READ = "read"
    UNREADABLE = "unreadable"
    #: Holds are not consulted: the public edition, the test/fixture data store, or a site the registry does not key.
    NOT_USED = "not_used"


@dataclass(frozen=True)
class HoldsSnapshot:
    """What one read of a site's holds found, or why it found nothing to trust."""

    state: HoldsState
    holds: tuple[Hold, ...] = ()
    reason: str | None = None

    @property
    def is_read(self) -> bool:
        return self.state is HoldsState.READ

    def covering(self, address: str) -> Hold | None:
        """The in-force hold that gates `address`, if holds were read and one does."""
        if not self.is_read:
            return None
        return next((hold for hold in self.holds if hold.covers_address(address)), None)

    def is_held(self, address: str) -> bool:
        return self.covering(address) is not None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SiteHolds:
    """One site's holds: reads on demand, remembers the answer until the next refresh."""

    def __init__(self, site_key: str | None, reader: HoldSource | None,
                 clock: Callable[[], datetime] = utc_now) -> None:
        self._site_key = site_key
        self._reader = reader
        self._clock = clock
        self._snapshot: HoldsSnapshot | None = None

    @classmethod
    def for_site(cls, site_config: Mapping[str, Any]) -> SiteHolds:
        """The edition's holds for a registered site; unused for fixtures and unkeyed sites."""
        # Imported here: the data-store mode pulls in the whole storage layer,
        # which a check module should not need to import.
        from src.site_data.backend import StoreMode

        site_key = site_config.get("property_key")
        if not site_key or StoreMode.from_environment() is StoreMode.FILES:
            return cls(site_key, None)
        return cls(site_key, _HOLD_SOURCES[Edition.from_environment()]())

    @property
    def today(self) -> date:
        return self._clock().astimezone(timezone.utc).date()

    @property
    def snapshot(self) -> HoldsSnapshot:
        return self._snapshot if self._snapshot is not None else self.refresh()

    def refresh(self) -> HoldsSnapshot:
        """Read the holds again; never raises -- an unreadable table is a state, not a crash."""
        self._snapshot = self._read()
        return self._snapshot

    def is_held(self, address: str) -> bool:
        return self.snapshot.is_held(address)

    def _read(self) -> HoldsSnapshot:
        if self._reader is None or not self._site_key:
            return HoldsSnapshot(HoldsState.NOT_USED)
        try:
            return HoldsSnapshot(HoldsState.READ, self._reader.in_force(self._site_key))
        except HoldsUnreadable as error:
            return HoldsSnapshot(HoldsState.UNREADABLE, reason=str(error))

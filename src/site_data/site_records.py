"""The site list in `site_ops.sites`, with every settings change kept in `site_ops.site_revisions`.

The production counterpart of `src/config/site_settings_file.py` (the
file-backed store the tests use): the same `load()`/`save()` contract, the same
settings/state split (`site_fields.py`).

`save()` takes the whole site list, as the file store does, and writes only
what changed: a new site is created, a site whose settings differ is updated, a
site missing from the list is deleted -- each with its revision -- and a site
whose settings are unchanged writes nothing, so saving the same list twice
leaves no trace. Recorded state is written beside the row without a revision.
The whole save is one transaction under one advisory lock, so two saves never
interleave. A save still carries whatever list its caller loaded, so a caller
that loads, changes and saves holds `locked()` across all three -- through
`src/config/site_list_updates.py`, never by hand -- or a site another writer
added in between is deleted by the stale list.
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Connection, Engine

from src.site_data.site_fields import SiteConfig, SiteMap, split_settings_and_state
from src.site_data.tables import site_revisions, site_state, sites
from src.site_data.transactions import locked_transaction, read_connection

class SiteStore(Protocol):
    """The site list: `load()` every site, `save()` the whole list back."""

    def load(self) -> SiteMap: ...

    def save(self, site_list: SiteMap) -> object: ...

    def locked(self) -> object: ...


#: The advisory lock every writer of the site list takes.
SITES_LOCK = "site_ops.sites"


@dataclass(frozen=True)
class SiteListChanges:
    """What one save wrote: site keys created, updated and deleted, and how many states changed."""

    created: tuple[str, ...] = ()
    updated: tuple[str, ...] = ()
    deleted: tuple[str, ...] = ()
    states_written: int = 0

    @property
    def revisions(self) -> int:
        return len(self.created) + len(self.updated) + len(self.deleted)


@dataclass(frozen=True)
class _StoredSite:
    row_id: int
    settings: SiteConfig
    state: SiteConfig


class PostgresSiteStore:
    """Reads and writes the site list in `site_ops`, recording who changed what."""

    def __init__(self, engine: Engine, property_key_of: Callable[[str], str | None], changed_by: str) -> None:
        self._engine = engine
        self._property_key_of = property_key_of
        self._changed_by = changed_by
        self._held = threading.local()

    def load(self) -> SiteMap:
        """Every site's settings with its recorded state laid over them, in the order they were added."""
        held = self._held_connection()
        if held is not None:
            stored = self._read(held)
        else:
            with read_connection(self._engine) as connection:
                stored = self._read(connection)
        return {key: {**site.settings, **site.state} for key, site in stored.items()}

    def save(self, site_list: SiteMap) -> SiteListChanges:
        held = self._held_connection()
        if held is not None:
            return self._write(held, site_list)
        with locked_transaction(self._engine, SITES_LOCK) as connection:
            return self._write(connection, site_list)

    @contextmanager
    def locked(self) -> Iterator[None]:
        """One transaction holding the lock for the block: every load and save in it uses it."""
        with locked_transaction(self._engine, SITES_LOCK) as connection:
            self._held.connection = connection
            try:
                yield
            finally:
                self._held.connection = None

    def _held_connection(self) -> Connection | None:
        return getattr(self._held, "connection", None)

    def _write(self, connection: Connection, site_list: SiteMap) -> SiteListChanges:
        return _SiteListWrite(connection, self._read(connection), self._property_key_of,
                              self._changed_by).apply(site_list)

    def revision_authors(self) -> set[str]:
        """Every distinct `changed_by` in the history -- how the importer tells whether the app has written yet."""
        with read_connection(self._engine) as connection:
            return set(connection.execute(select(site_revisions.c.changed_by).distinct()).scalars())

    @staticmethod
    def _read(connection: Connection) -> dict[str, _StoredSite]:
        query = (select(sites.c.id, sites.c.site_key, sites.c.settings, site_state.c.state)
                 .select_from(sites.outerjoin(site_state, site_state.c.site_id == sites.c.id))
                 .order_by(sites.c.id))
        return {key: _StoredSite(row_id, settings, state or {})
                for row_id, key, settings, state in connection.execute(query)}


class _SiteListWrite:
    """One save's changes, applied inside the caller's locked transaction."""

    def __init__(self, connection: Connection, stored: dict[str, _StoredSite],
                 property_key_of: Callable[[str], str | None], changed_by: str) -> None:
        self._connection = connection
        self._stored = stored
        self._property_key_of = property_key_of
        self._changed_by = changed_by

    def apply(self, site_list: SiteMap) -> SiteListChanges:
        created, updated, states_written = [], [], 0
        for key, config in site_list.items():
            settings, state = split_settings_and_state(config)
            existing = self._stored.get(key)
            if existing is None:
                row_id = self._create(key, settings)
                created.append(key)
                existing = _StoredSite(row_id, settings, {})
            elif existing.settings != settings:
                self._update(existing.row_id, key, settings)
                updated.append(key)
            if state != existing.state:
                self._write_state(existing.row_id, state, had_state=bool(existing.state))
                states_written += 1
        deleted = [key for key in self._stored if key not in site_list]
        for key in deleted:
            self._delete(key)
        return SiteListChanges(tuple(created), tuple(updated), tuple(deleted), states_written)

    def _create(self, key: str, settings: SiteConfig) -> int:
        property_key = self._property_key_of(key)
        row_id = self._connection.execute(
            insert(sites).values(site_key=key, property_key=property_key, settings=settings).returning(sites.c.id)
        ).scalar_one()
        self._revise(key, property_key, "create", settings)
        return row_id

    def _update(self, row_id: int, key: str, settings: SiteConfig) -> None:
        property_key = self._property_key_of(key)
        self._connection.execute(update(sites).where(sites.c.id == row_id).values(
            property_key=property_key, settings=settings, updated_at=func.now()))
        self._revise(key, property_key, "update", settings)

    def _delete(self, key: str) -> None:
        row_id = self._stored[key].row_id
        property_key = self._property_key_of(key)
        self._connection.execute(delete(site_state).where(site_state.c.site_id == row_id))
        self._connection.execute(delete(sites).where(sites.c.id == row_id))
        self._revise(key, property_key, "delete", None)

    def _write_state(self, row_id: int, state: SiteConfig, had_state: bool) -> None:
        if had_state:
            self._connection.execute(delete(site_state).where(site_state.c.site_id == row_id))
        if state:
            self._connection.execute(insert(site_state).values(site_id=row_id, state=state))

    def _revise(self, key: str, property_key: str | None, change: str, settings: SiteConfig | None) -> None:
        self._connection.execute(insert(site_revisions).values(
            site_key=key, property_key=property_key, change=change, settings=settings, changed_by=self._changed_by))

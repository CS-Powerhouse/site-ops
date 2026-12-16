"""Which stores hold Site Ops' data in this process: the shared database, or files.

THE DATABASE IS THE ESTATE EDITION'S DEFAULT, AND THE ONLY ONE IN THE OPERATOR'S
PRODUCTION. The public edition (`src/config/edition.py`) defaults to files,
since a stranger has no shared Postgres. Since 10/04/2026
the site list, each check's state and the discovery cache
live in the `site_ops` schema. There is deliberately no fallback to a file
when the database is down: a second copy that only gets read during an outage
is a copy nobody notices going stale. Site Ops starts without the database,
and every read or write then raises `SiteDataUnavailable`, which the API
answers with an error and a CLI verb reports as "could not run" -- while
the shared data folder's `site-health.json` keeps its last rows, whose `checked_at` shows
the hub how old they are.

`SITE_OPS_DATA_STORE=files` selects the file-backed stores instead, at the
paths `src/config/loader.py` names (`config/sites.yaml`, `admin_data.json`,
and `discovered_sites.json` in its CONFIG_DIR). That is for the test suite, which must never touch
the real database, and for running against fixture files. The portfolio
publish guard refuses to write the real shared data folder from a files-mode
process, because its site list is then by definition not the real one.
"""
from __future__ import annotations

import enum
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import ModuleType

from sqlalchemy.engine import Engine

from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.config.site_settings_file import SiteSettingsFile
from src.site_data.admin_state import AdminStateStore, JsonFileAdminStateStore, PostgresAdminStateStore
from src.site_data.discovery import DiscoveryStore, JsonFileDiscoveryStore, PostgresDiscoveryStore
from src.site_data.site_records import PostgresSiteStore, SiteStore

#: The environment variable that selects the stores.
DATA_STORE_ENV = "SITE_OPS_DATA_STORE"

#: The discovery cache's file in CONFIG_DIR, for the file-backed store.
DISCOVERY_FILE_NAME = "discovered_sites.json"

#: How a revision written by the running app is attributed.
APP_AUTHOR = "site-ops"


class StoreMode(enum.Enum):
    DATABASE = "database"
    FILES = "files"

    @classmethod
    def from_environment(cls) -> StoreMode:
        """SITE_OPS_DATA_STORE when set, else the edition's default (`src/config/edition.py`).

        Raises ValueError for a value that is no store, and for one the edition
        does not offer: the public edition has no shared database to keep data in.
        """
        edition = Edition.from_environment()
        value = os.environ.get(DATA_STORE_ENV, "").strip().lower() or edition.default_data_store
        try:
            mode = cls(value)
        except ValueError:
            choices = ", ".join(mode.value for mode in cls)
            raise ValueError(f"{DATA_STORE_ENV}={value!r} is not one of: {choices}") from None
        if mode.value not in edition.data_stores:
            offered = ", ".join(edition.data_stores)
            raise ValueError(f"{DATA_STORE_ENV}={value!r}: the {edition.value} edition keeps its data in "
                             f"{offered} only")
        return mode


class SiteDataBackend:
    """Hands out the store for each kind of data, for one store mode.

    Database stores share one engine, built on first use so the app starts with
    the database down. File stores are built from the loader's paths at call
    time, so a test that repoints a path is honored, and kept per path so each
    file has one lock object in this process.
    """

    def __init__(self, mode: StoreMode) -> None:
        self._mode = mode
        self._file_admin_stores: dict[str, JsonFileAdminStateStore] = {}

    @property
    def mode(self) -> StoreMode:
        return self._mode

    @property
    def uses_database(self) -> bool:
        return self._mode is StoreMode.DATABASE

    def admin_state(self) -> AdminStateStore:
        if self.uses_database:
            return _database_stores().admin_state
        path = _loader().ADMIN_DATA_JSON_PATH
        if path not in self._file_admin_stores:
            self._file_admin_stores[path] = JsonFileAdminStateStore(Path(path))
        return self._file_admin_stores[path]

    def sites(self) -> SiteStore:
        if self.uses_database:
            return _database_stores().sites
        return SiteSettingsFile(Path(_loader().SITES_YAML_PATH))

    def stores(self) -> StoreSet:
        """All three, for code that moves the whole data set (backups, the import)."""
        return StoreSet(self.admin_state(), self.sites(), self.discovery())

    def discovery(self) -> DiscoveryStore:
        if self.uses_database:
            return _database_stores().discovery
        # CONFIG_DIR read at call time: the scan route's tests repoint it.
        return JsonFileDiscoveryStore(Path(_loader().CONFIG_DIR) / DISCOVERY_FILE_NAME)


@dataclass(frozen=True)
class StoreSet:
    """One store for each kind of Site Ops data."""

    admin_state: AdminStateStore
    sites: SiteStore
    discovery: DiscoveryStore

    @classmethod
    def on_database(cls, engine: Engine, changed_by: str = APP_AUTHOR) -> StoreSet:
        """The three database stores over one engine, crediting site revisions to `changed_by`."""
        from src.config import property_registry

        return cls(PostgresAdminStateStore(engine),
                   PostgresSiteStore(engine, property_registry.canonical_key, changed_by),
                   PostgresDiscoveryStore(engine))


#: The shared server's stores, estate-only: the public edition never offers the database store.
_ESTATE_DATABASE_STORES = EstateHook("src.site_data.estate_database", "database_stores")


@lru_cache(maxsize=1)
def _database_stores() -> StoreSet:
    return _ESTATE_DATABASE_STORES()


@lru_cache(maxsize=1)
def active_backend() -> SiteDataBackend:
    """The backend for this process, chosen once from SITE_OPS_DATA_STORE."""
    return SiteDataBackend(StoreMode.from_environment())


def _loader() -> ModuleType:
    # Imported at call time: the loader imports this module.
    from src.config import loader

    return loader


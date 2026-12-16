"""The WordPress-install discovery cache: the last scan of each SSH login.

Formerly `config/discovered_sites.json`. WordPress-only, and dormant while no
registered site runs WordPress, but the Manage Sites page reads it on every open
of its Discovered tab. Both stores share one contract: `load()` returns a
`DiscoveryCache`, `save(cache)` replaces it whole.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import delete, insert, select
from sqlalchemy.engine import Connection, Engine

from src.config.atomic_file import write_text_atomically
from src.site_data.tables import discovery_scans
from src.site_data.transactions import locked_transaction, read_connection

#: The advisory lock every writer of the discovery cache takes.
DISCOVERY_LOCK = "site_ops.discovery_scans"

#: A scan's own fields beside its `discovered` list.
SCAN_FIELDS = ("ssh_user", "ssh_host", "credential_profile", "baseline_site_name", "last_scanned")


@dataclass(frozen=True)
class DiscoveryCache:
    """Each login's last scan, keyed as the scan route keys it, and when the newest ran."""

    scans: dict[str, dict[str, Any]] = field(default_factory=dict)
    last_scanned: str | None = None

    @property
    def discovered(self) -> list[dict[str, Any]]:
        """Every discovered install across all scans, in scan order."""
        return [item for scan in self.scans.values() for item in scan.get("discovered", [])]


class DiscoveryStore(Protocol):
    def load(self) -> DiscoveryCache: ...

    def save(self, cache: DiscoveryCache) -> None: ...


class JsonFileDiscoveryStore:
    """The cache as the JSON file it always was, for the test suite and fixture runs."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> DiscoveryCache:
        if not self._path.exists():
            return DiscoveryCache()
        return cache_from_document(json.loads(self._path.read_text(encoding="utf-8")))

    def save(self, cache: DiscoveryCache) -> None:
        document = {"last_scanned": cache.last_scanned, "scans": cache.scans, "discovered": cache.discovered}
        write_text_atomically(self._path, json.dumps(document, indent=2))


class PostgresDiscoveryStore:
    """The cache as `site_ops.discovery_scans`, one row per scanned login."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def load(self) -> DiscoveryCache:
        with read_connection(self._engine) as connection:
            rows = connection.execute(select(discovery_scans).order_by(discovery_scans.c.id)).mappings().all()
        scans = {row["scan_key"]: {**{name: row[name] for name in SCAN_FIELDS}, "discovered": row["discovered"]}
                 for row in rows}
        stamps = [row["last_scanned"] for row in rows if row["last_scanned"]]
        return DiscoveryCache(scans, max(stamps) if stamps else None)

    def save(self, cache: DiscoveryCache) -> None:
        with locked_transaction(self._engine, DISCOVERY_LOCK) as connection:
            self._replace(connection, cache)

    @staticmethod
    def _replace(connection: Connection, cache: DiscoveryCache) -> None:
        connection.execute(delete(discovery_scans))
        for scan_key, scan in cache.scans.items():
            connection.execute(insert(discovery_scans).values(
                scan_key=scan_key, discovered=list(scan.get("discovered") or []),
                **{name: scan.get(name) for name in SCAN_FIELDS}))


def cache_from_document(document: dict[str, Any]) -> DiscoveryCache:
    """Read the file's shape, including the one before scans were grouped by login.

    That older shape kept one flat `discovered` list; it is filed under the first
    item's SSH user, exactly as the scan route used to upgrade it on read.
    """
    last_scanned = document.get("last_scanned")
    scans = document.get("scans") or {}
    flat = document.get("discovered") or []
    if not scans and flat:
        first = flat[0]
        user = first.get("ssh_user") or "default"
        scans = {user: {"ssh_user": user, "ssh_host": first.get("ssh_host") or "localhost",
                        "credential_profile": first.get("credential_profile"),
                        "baseline_site_name": first.get("baseline_site_name"),
                        "last_scanned": last_scanned, "discovered": flat}}
    return DiscoveryCache(scans, last_scanned)

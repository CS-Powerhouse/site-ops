"""The whole of Site Ops' data at one moment, movable between files and stores.

Three jobs share it, so they cannot disagree about what "the data" is: the
one-time import from `config/` into the database (`scripts/data/import-site-data.py`),
the settings backup's archive, and restoring that archive.

The file shapes are the ones `config/` always held: `sites.yaml` (with
`site-state.yaml` beside it), `admin_data.json` and `discovered_sites.json`.

WHAT WRITING TO A STORE NORMALIZES, so a comparison afterwards is exact:

- A site's registry-owned fields (name, domain, and ownership where the
  registry publishes one) are removed, as every save through the loader removes
  them (property_registry.strip_registry_identity), and empty values are left out.
- `admin_data.json`'s `sites` key is not carried over. It held sites saved with
  the old "versioned" storage choice, which the site list absorbed; a file that
  still has one there is refused rather than silently dropping it.

Everything else is carried exactly. Writing replaces: a store ends up holding
the snapshot, not a merge with what it held before -- the last writer wins.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.config import property_registry
from src.config.site_settings_file import SiteSettingsFile
from src.site_data.admin_state import AdminDocument, JsonFileAdminStateStore
from src.site_data.backend import StoreSet
from src.site_data.discovery import DiscoveryCache, JsonFileDiscoveryStore
from src.site_data.site_fields import SiteMap, split_settings_and_state

SITES_FILE = "sites.yaml"
ADMIN_STATE_FILE = "admin_data.json"
DISCOVERY_FILE = "discovered_sites.json"

#: The admin state key that once held "versioned" sites.
LEGACY_SITES_SECTION = "sites"


class SnapshotRefused(ValueError):
    """The files hold something a store cannot take without losing it."""


@dataclass(frozen=True)
class Fingerprint:
    """How many of each thing a snapshot holds, and a hash of each part's exact content."""

    sites: int
    admin_sections: int
    discovery_scans: int
    sites_sha256: str
    admin_sha256: str
    discovery_sha256: str


@dataclass(frozen=True)
class SiteDataSnapshot:
    sites: SiteMap
    admin_state: AdminDocument
    discovery: DiscoveryCache

    @classmethod
    def read_files(cls, directory: Path) -> SiteDataSnapshot:
        """The data as `directory` holds it in files; an absent file reads as empty."""
        admin = JsonFileAdminStateStore(directory / ADMIN_STATE_FILE).load()
        legacy_sites = admin.pop(LEGACY_SITES_SECTION, None)
        if legacy_sites:
            raise SnapshotRefused(
                f"{directory / ADMIN_STATE_FILE} still holds sites under '{LEGACY_SITES_SECTION}' "
                f"({', '.join(sorted(legacy_sites))}); add them to sites.yaml first")
        return cls(SiteSettingsFile(directory / SITES_FILE).load(), admin,
                   JsonFileDiscoveryStore(directory / DISCOVERY_FILE).load())

    @classmethod
    def read_stores(cls, stores: StoreSet) -> SiteDataSnapshot:
        return cls(stores.sites.load(), stores.admin_state.load(), stores.discovery.load())

    def write_files(self, directory: Path) -> None:
        """The file shapes `config/` held, for an archive a person can read."""
        SiteSettingsFile(directory / SITES_FILE).save(self.sites)
        JsonFileAdminStateStore(directory / ADMIN_STATE_FILE).save(self.admin_state)
        JsonFileDiscoveryStore(directory / DISCOVERY_FILE).save(self.discovery)

    def write_stores(self, stores: StoreSet) -> object:
        """Make each store hold exactly this snapshot (normalized as the module docstring says).

        Returns what the site store's save reports -- a SiteListChanges for the database.
        """
        normalized = self.normalized()
        site_changes = stores.sites.save(normalized.sites)
        with stores.admin_state.locked():
            stores.admin_state.save(normalized.admin_state)
        stores.discovery.save(normalized.discovery)
        return site_changes

    def normalized(self) -> SiteDataSnapshot:
        """This snapshot as a store holds it after `write_stores`."""
        index = property_registry.alias_index()
        sites: SiteMap = {}
        for key, config in self.sites.items():
            cfg = dict(config)
            property_registry.strip_registry_identity(key, cfg, index)
            settings, state = split_settings_and_state(cfg)
            sites[key] = {**settings, **state}
        return SiteDataSnapshot(sites, dict(self.admin_state), self.discovery)

    def fingerprint(self) -> Fingerprint:
        return Fingerprint(
            sites=len(self.sites),
            admin_sections=len(self.admin_state),
            discovery_scans=len(self.discovery.scans),
            sites_sha256=_sha256({"order": list(self.sites), "sites": self.sites}),
            admin_sha256=_sha256(self.admin_state),
            discovery_sha256=_sha256({"last_scanned": self.discovery.last_scanned, "scans": self.discovery.scans}),
        )


def _sha256(value: Any) -> str:
    """A hash that ignores dict key order (jsonb does not keep it) but not list order."""
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

"""The site list as files: declared settings in one YAML file, recorded state in another beside it.

The file-backed counterpart of `src/site_data/site_records.py`, used by the test
suite and by fixture runs (`SITE_OPS_DATA_STORE=files`, src/site_data/backend.py).
In production the site list lives in the `site_ops` schema; until 10/04/2026 it
lived here, as the tracked `config/sites.yaml` and the ignored
`config/site-state.yaml`.

Reading merges the two files; saving splits them again with the same rule the
database store uses (src/site_data/site_fields.py). A settings file written
before the split still loads: its runtime fields are read from it as they
always were, and the first save moves them out.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import yaml
from filelock import FileLock

from src.config.atomic_file import write_text_atomically
from src.site_data.site_fields import SiteMap, split_settings_and_state

STATE_FILE_NAME = "site-state.yaml"
LOCK_TIMEOUT_SECONDS = 30


class SiteListUnreadable(ValueError):
    """The site list file is not valid YAML; a ValueError so existing callers still catch it."""


class SiteSettingsFile:
    """Reads and writes one site list stored as a settings file plus its state file."""

    def __init__(self, settings_path: Path, state_path: Path | None = None) -> None:
        self._settings_path = settings_path
        self._state_path = state_path or settings_path.with_name(STATE_FILE_NAME)

    @property
    def state_path(self) -> Path:
        return self._state_path

    def load(self) -> SiteMap:
        """Every site's settings with its recorded state laid over them.

        Recorded state wins over a runtime field still sitting in an
        unmigrated settings file: a save removes it from there, so the state
        file is the newer of the two whenever both carry one.
        """
        sites = self._read_sites(self._settings_path)
        for site_name, state in self._read_sites(self._state_path).items():
            if site_name in sites:
                sites[site_name] = {**sites[site_name], **state}
        return sites

    def save(self, sites: SiteMap) -> None:
        """Write settings and state to their own files."""
        settings: SiteMap = {}
        state: SiteMap = {}
        for site_name, config in sites.items():
            site_settings, site_state = self.split(config)
            settings[site_name] = site_settings
            if site_state:
                state[site_name] = site_state
        write_text_atomically(self._settings_path, self._dump(settings))
        write_text_atomically(self._state_path, self._dump(state))

    @contextmanager
    def locked(self) -> Iterator[None]:
        """A lock file beside the settings, so a load-change-save in another process waits."""
        os.makedirs(self._settings_path.parent, exist_ok=True)
        with FileLock(f"{self._settings_path}.lock", timeout=LOCK_TIMEOUT_SECONDS):
            yield

    split = staticmethod(split_settings_and_state)

    @staticmethod
    def _read_sites(path: Path) -> SiteMap:
        if not path.exists():
            return {}
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise SiteListUnreadable(f"Failed to parse YAML file {path}: {exc}") from exc
        return {name: dict(config or {}) for name, config in (data.get("sites") or {}).items()}

    @staticmethod
    def _dump(sites: SiteMap) -> str:
        return yaml.safe_dump({"sites": sites}, default_flow_style=False, sort_keys=False)

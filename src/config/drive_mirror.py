"""The off-machine copy of a settings backup: a folder Google Drive for Desktop syncs.

Same route as the hub's database backup, and for the same reason: writing
the archive into the synced Drive folder and letting Drive's own client upload
it needs no API client, no OAuth refresh token and no second auth step. Site
Ops gets its own subfolder beside the Hub's database and media backups, so the
three never prune or overwrite each other.

**Where the folder is.** Under the synced Google Drive root that the hub's
path file names (`google_drive`), read through the shared toolkit's `SyncedDrive`,
which refuses a missing root or a plain local folder Drive for Desktop does not
sync. Until 11/16/2026 this module spelled out `~\\My Drive (...)` itself; after
the 10/28/2026 move that was an unsynced local folder, and every backup "copied
off-machine" for weeks stayed on this disk (F74 of the 11/15 estate pass).

`GOOGLE_DRIVE_BACKUP_PATH` in `config/.env` (written by `setup-gdrive`) still
wins when it is set.

**Which edition looks for the synced root.** The estate does, through
`estate_drive.py`, reached by name. The public edition has no Hub path file to
find one from, so it copies off-machine only to the folder
`GOOGLE_DRIVE_BACKUP_PATH` names, and otherwise says that none is set
(`docs/active/public-edition.md`, Phase 3, slice E).

What this module does not answer: whether a backup is due, and what goes into
the archive. Those are `settings_backup.py` and `system_backup.py`.
"""
from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from src.config.edition import Edition
from src.config.estate_hook import EstateHook

#: Site Ops' own folder on the synced Drive, next to the
#: shared database's and the media app's backup folders.
MIRROR_FOLDER_NAME = "Site Ops Settings Backups"
MIRROR_FOLDER_ENV = "GOOGLE_DRIVE_BACKUP_PATH"


class DriveMirrorError(Exception):
    """The copy could not be made; the message is one sentence fit for stderr."""


@dataclass(frozen=True)
class MirrorFolder:
    """Where an edition found the off-machine folder: a path, or None with the reason."""

    folder: Path | None
    unavailable_because: str | None = None


def _no_synced_folder(name: str) -> MirrorFolder:
    return MirrorFolder(None, f"no off-machine folder is set; name one in {MIRROR_FOLDER_ENV}")


_SYNCED_FOLDERS: Mapping[Edition, Callable[[str], MirrorFolder]] = MappingProxyType({
    Edition.ESTATE: EstateHook("src.config.estate_drive", "synced_folder"),
    Edition.PUBLIC: _no_synced_folder,
})


class DriveMirror:
    """A folder that Drive for Desktop uploads from. Injected so tests use a temp dir.

    `folder` is None when no synced folder could be found; the mirror then holds
    nothing and every copy raises `DriveMirrorError` with the reason, so the
    local archive is still written and the failure is still reported.
    """

    def __init__(self, folder: Path | None, unavailable_because: str | None = None) -> None:
        self.folder = folder
        self._unavailable_because = unavailable_because

    @classmethod
    def from_environment(cls) -> DriveMirror:
        configured = os.getenv(MIRROR_FOLDER_ENV)
        if configured:
            return cls(Path(configured))
        found = _SYNCED_FOLDERS[Edition.from_environment()](MIRROR_FOLDER_NAME)
        return cls(found.folder, found.unavailable_because)

    @property
    def is_available(self) -> bool:
        """True when the synced root exists -- Drive for Desktop installed and signed in."""
        return self.folder is not None and self.folder.parent.is_dir()

    def holds(self, filename: str) -> bool:
        return self.folder is not None and (self.folder / filename).is_file()

    def copy(self, archive: Path) -> Path:
        if self.folder is None:
            raise DriveMirrorError(f"No synced Google Drive folder: {self._unavailable_because}")
        if not self.is_available:
            raise DriveMirrorError(
                f"{self.folder.parent} does not exist -- is Google Drive for Desktop running and synced?"
            )
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            target = self.folder / archive.name
            shutil.copy2(archive, target)
        except OSError as failure:
            raise DriveMirrorError(f"Copy to {self.folder} failed: {failure}") from failure
        return target

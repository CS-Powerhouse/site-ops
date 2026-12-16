import os
import json
import uuid
import time
import re
from typing import Dict, Any, List, Optional

from src.backup.database import DatabaseBackup
from src.backup.assets import AssetBackup
from src.backup.git_assets import GitAssetBackup
from src.execution.base import BaseExecutor
from src.api.tasks import set_task_progress

#: Manifests record component paths relative to this directory.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class UnsafeBackupComponent(ValueError):
    """A manifest names a component file outside its own site's backup directory."""


class BackupManager:
    def __init__(self, site_config: Dict[str, Any], credentials: Dict[str, Any], executor: BaseExecutor):
        self.site_config = site_config
        self.credentials = credentials
        self.executor = executor
        self.site_name = site_config["site_name"]

        self.project_root = _PROJECT_ROOT
        self.backups_base_dir = os.path.join(self.project_root, "backups", self.site_name)
        self.db_dir = os.path.join(self.backups_base_dir, "db")
        self.assets_dir = os.path.join(self.backups_base_dir, "assets")
        self.manifests_dir = os.path.join(self.backups_base_dir, "manifests")

        # Initialize component wrappers
        db_pass = self.credentials.get("db_password") or ""
        db_config = {
            "host": self.site_config.get("db_host", "localhost"),
            "name": self.site_config.get("db_name", ""),
            "user": self.site_config.get("db_user", ""),
            "password": db_pass
        }

        self.db_backup = DatabaseBackup(
            self.executor, db_config, self.db_dir, self.site_config.get("wp_path", "")
        )
        self.git_backup = GitAssetBackup(
            self.executor,
            self.site_config.get("wp_path", ""),
            self.site_config.get("git_remote_url"),
        )
        self.asset_backup = AssetBackup(
            self.executor,
            self.site_config.get("wp_path", ""),
            self.assets_dir,
            self.site_config.get("include_media", False)
        )

    @classmethod
    def for_backup_dir(cls, site_name: str, project_root: Optional[str] = None) -> "BackupManager":
        """
        Build a manager that can only inspect and prune an existing backup
        directory -- no site config, credentials or executor required.

        Backup directories outlive the sites that created them: a site removed
        from sites.yaml, or one that only ever existed for a test run, leaves a
        directory that the config-driven cleanup cannot see and so never prunes.
        Creating or restoring a backup still needs the full constructor.
        """
        mgr = object.__new__(cls)
        if project_root is None:
            project_root = _PROJECT_ROOT

        mgr.project_root = project_root
        mgr.site_name = site_name
        mgr.site_config = {"site_name": site_name}
        mgr.credentials = {}
        mgr.executor = None
        mgr.db_backup = None
        mgr.git_backup = None
        mgr.asset_backup = None
        mgr.backups_base_dir = os.path.join(project_root, "backups", site_name)
        mgr.db_dir = os.path.join(mgr.backups_base_dir, "db")
        mgr.assets_dir = os.path.join(mgr.backups_base_dir, "assets")
        mgr.manifests_dir = os.path.join(mgr.backups_base_dir, "manifests")
        return mgr

    @staticmethod
    def _validate_backup_id(backup_id: str) -> None:
        """Validate backup_id to prevent path traversal attacks."""
        if not backup_id or not isinstance(backup_id, str):
            raise ValueError("invalid backup_id")
        if "/" in backup_id or "\\" in backup_id or ".." in backup_id:
            raise ValueError("invalid backup_id")
        # fullmatch, not match with "$": "$" also matches before a trailing newline.
        if not re.fullmatch(r"[A-Za-z0-9_\-\.]+", backup_id):
            raise ValueError("invalid backup_id")

    def create_backup(self, description: Optional[str] = None, include_media: Optional[bool] = None, suffix: Optional[str] = None) -> Dict[str, Any]:
        """
        Orchestrate database and asset backup.
        Saves metadata to manifest JSON.
        """
        # Ensure directories exist
        os.makedirs(self.db_dir, exist_ok=True)
        os.makedirs(self.assets_dir, exist_ok=True)
        os.makedirs(self.manifests_dir, exist_ok=True)

        timestamp_str = time.strftime("%Y-%m-%d_%H-%M-%S")
        rand_id = uuid.uuid4().hex[:6]

        if suffix is None and description:
            desc_lower = description.lower()
            if "pre-core-update" in desc_lower:
                suffix = "core"
            elif "pre-plugin-update" in desc_lower:
                suffix = "plug"
            elif "pre-theme-update" in desc_lower:
                suffix = "themes"

        if suffix:
            clean_suffix = suffix.lstrip("-")
            if clean_suffix == "plugin":
                clean_suffix = "plug"
            elif clean_suffix == "theme":
                clean_suffix = "themes"
            backup_id = f"{self.site_name}_{timestamp_str}_{rand_id}-{clean_suffix}"
        else:
            backup_id = f"{self.site_name}_{timestamp_str}_{rand_id}"

        db_path = None
        asset_path = None

        include_media_val = include_media
        if include_media_val is None:
            include_media_val = self.site_config.get("include_media", False)

        self.asset_backup.include_media = include_media_val

        try:
            # 1. Database backup
            set_task_progress("Backing up remote WordPress database...")
            db_path = self.db_backup.dump()

            # 2. Asset backup. When the site's code is in git with a remote
            #    and no media is requested, a commit captures the same state
            #    without streaming the whole install down to this machine.
            use_git = GitAssetBackup.is_available(self.site_config, include_media_val)
            if use_git:
                set_task_progress("Snapshotting site code to git...")
                asset_component = self.git_backup.snapshot(description or "Backup snapshot")
            else:
                set_task_progress("Archiving remote WordPress asset files...")
                asset_path = self.asset_backup.archive()

            # Compute sizes. A git snapshot stores nothing locally, so it
            # contributes no bytes here - that saving is the entire point.
            db_size = os.path.getsize(db_path) if db_path else 0
            asset_size = os.path.getsize(asset_path) if asset_path else 0
            total_size = db_size + asset_size

            # Relativize paths for manifest portability (relative to project root)
            project_root = self.project_root

            try:
                relative_db_path = os.path.relpath(db_path, project_root).replace("\\", "/")
            except ValueError:
                relative_db_path = os.path.abspath(db_path).replace("\\", "/")

            if use_git:
                relative_asset_path = asset_component
            else:
                try:
                    relative_asset_path = os.path.relpath(asset_path, project_root).replace("\\", "/")
                except ValueError:
                    relative_asset_path = os.path.abspath(asset_path).replace("\\", "/")

            # Create manifest
            manifest = {
                "backup_id": backup_id,
                "site_name": self.site_name,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "description": description or "Manual backup",
                "include_media": include_media_val,
                "backup_type": "Full" if include_media_val else "Partial",
                "asset_strategy": "git" if use_git else "archive",
                "components": {
                    "database": relative_db_path,
                    "assets": relative_asset_path
                },
                "status": "completed",
                "size_bytes": total_size
            }

            manifest_path = os.path.join(self.manifests_dir, f"{backup_id}.json")
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2)

            set_task_progress("Backup completed successfully!")
            return manifest

        except Exception as e:
            # Cleanup any files created during failed attempt
            if db_path and os.path.exists(db_path):
                os.remove(db_path)
            if asset_path and os.path.exists(asset_path):
                os.remove(asset_path)
            raise RuntimeError(f"Backup creation failed: {e}") from e

    def _component_path(self, recorded: str) -> str:
        """The absolute path of a component file a manifest records, refused
        unless it lies inside this site's backup directory.

        A manifest is a file on disk, not something this app vouches for once
        written: delete removes what it names and restore streams it to the
        server, so a hand-edited or corrupted one must not reach past
        backups/<site>/.
        """
        if not isinstance(recorded, str) or not recorded:
            raise UnsafeBackupComponent(f"manifest component is not a path: {recorded!r}")
        absolute = os.path.normpath(os.path.join(self.project_root, recorded))
        base = os.path.normpath(os.path.abspath(self.backups_base_dir))
        try:
            inside = os.path.commonpath([os.path.normcase(absolute), os.path.normcase(base)]) == os.path.normcase(base)
        except ValueError:  # different drives
            inside = False
        if not inside or absolute == base:
            raise UnsafeBackupComponent(f"manifest names {recorded!r}, outside {self.backups_base_dir}")
        return absolute

    def restore_backup(self, backup_id: str) -> bool:
        """Restore both database and assets from specified backup manifest ID."""
        BackupManager._validate_backup_id(backup_id)
        manifest_path = os.path.join(self.manifests_dir, f"{backup_id}.json")
        if not os.path.exists(manifest_path):
            raise FileNotFoundError(f"Backup manifest not found: {backup_id}")

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        if manifest.get("status") != "completed":
            raise ValueError(f"Cannot restore backup '{backup_id}': status is '{manifest.get('status')}'")

        # Get absolute paths to backup files
        asset_component = manifest["components"]["assets"]
        db_abs = self._component_path(manifest["components"]["database"])
        is_git_assets = isinstance(asset_component, dict) and asset_component.get("strategy") == "git"
        asset_abs = None if is_git_assets else self._component_path(asset_component)

        # 1. Restore database
        set_task_progress("Restoring remote WordPress database dump...")
        self.db_backup.restore(db_abs)

        # 2. Restore assets. Manifests written before git snapshots existed
        #    carry a plain archive path here, so both shapes stay restorable.
        if is_git_assets:
            set_task_progress("Rolling site code back to its git snapshot...")
            self.git_backup.restore(asset_component["commit"])
        else:
            set_task_progress("Restoring remote WordPress asset files archive...")
            self.asset_backup.restore(asset_abs, self.site_config.get("wp_path", ""))

        set_task_progress("Restore completed successfully!")
        return True

    def list_backups(self) -> List[Dict[str, Any]]:
        """List all backups for this site, ordered by timestamp descending."""
        if not os.path.exists(self.manifests_dir):
            return []

        backups = []
        for f in os.listdir(self.manifests_dir):
            if f.endswith(".json"):
                path = os.path.join(self.manifests_dir, f)
                try:
                    with open(path, "r", encoding="utf-8") as file:
                        manifest = json.load(file)
                        # Basic schema verification
                        if "backup_id" in manifest:
                            if "backup_type" not in manifest:
                                # Infer backup_type for backward compatibility
                                if "include_media" in manifest:
                                    manifest["backup_type"] = "Full" if manifest["include_media"] else "Partial"
                                else:
                                    manifest["backup_type"] = "Full"
                            backups.append(manifest)
                except Exception:
                    # Silently skip corrupt or unreadable manifests; they're best-effort
                    # and should not block listing other valid backups.
                    pass

        # Sort descending by timestamp
        backups.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return backups

    def delete_backup(self, backup_id: str) -> bool:
        """Delete files and manifest of specified backup ID."""
        BackupManager._validate_backup_id(backup_id)
        manifest_path = os.path.join(self.manifests_dir, f"{backup_id}.json")
        if not os.path.exists(manifest_path):
            return False

        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)

            # Both paths are checked before either file is removed, so a manifest
            # with one bad path deletes nothing at all.
            db_abs = self._component_path(manifest["components"]["database"])
            asset_component = manifest["components"]["assets"]
            # A git-strategy backup records a commit rather than an archive
            # path, so there is no local asset file to remove -- treating that
            # dict as a path used to raise and abort the whole delete, which
            # meant git-strategy backups could never be pruned.
            asset_abs = self._component_path(asset_component) if isinstance(asset_component, str) else None

            if os.path.exists(db_abs):
                os.remove(db_abs)
            if asset_abs and os.path.exists(asset_abs):
                os.remove(asset_abs)

            # Delete manifest file
            os.remove(manifest_path)
            return True
        except Exception as e:
            raise RuntimeError(f"Failed to delete backup '{backup_id}': {e}") from e

    def enforce_backup_count(self, keep: int) -> int:
        """
        Delete all but the `keep` most recent backups for this site.

        Age-based retention alone cannot bound disk usage: nine full-site
        archives taken in a single week are all the same age, so nothing
        expires and the directory grows without limit. This caps the count
        regardless of age. Returns the number of backups deleted.
        """
        if keep < 1:
            return 0

        backups = self.list_backups()
        if len(backups) <= keep:
            return 0

        deleted_count = 0
        for backup in backups[keep:]:
            try:
                if self.delete_backup(backup["backup_id"]):
                    deleted_count += 1
            except Exception:
                # Best-effort: one undeletable backup must not stop the rest.
                pass

        return deleted_count

    def cleanup_old_backups(self, retention_days: int) -> int:
        """
        Delete backups older than configured retention period.
        Returns count of deleted backups.
        """
        if retention_days < 30:
            retention_days = 30
        backups = self.list_backups()
        now_epoch = time.time()
        retention_seconds = retention_days * 86400

        deleted_count = 0
        for backup in backups:
            ts_str = backup.get("timestamp", "")
            try:
                # Parse ISO timestamp (e.g. 2024-01-12T14:30:00Z)
                struct_time = time.strptime(ts_str, "%Y-%m-%dT%H:%M:%SZ")
                backup_epoch = time.mktime(struct_time) - time.timezone

                if (now_epoch - backup_epoch) > retention_seconds:
                    if self.delete_backup(backup["backup_id"]):
                        deleted_count += 1
            except Exception:
                # Skip backups with unparseable timestamps (corruption or format drift).
                # This is best-effort cleanup; one bad timestamp doesn't block cleanup of others.
                pass

        return deleted_count

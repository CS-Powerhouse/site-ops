import os
import re
import shutil
import tempfile
import zipfile
import time
from pathlib import Path
from typing import List, Dict, Any
from cryptography.fernet import InvalidToken
from src.config.crypto import CredentialEncryptor
from src.config.drive_mirror import DriveMirror, DriveMirrorError
from src.config.loader import CREDENTIALS_ENC_PATH, ADMIN_NOTES_TXT_PATH, SiteConfigManager
from src.config.site_settings_file import STATE_FILE_NAME
from src.site_data.backend import active_backend
from src.site_data.snapshot import ADMIN_STATE_FILE, DISCOVERY_FILE, SITES_FILE, SiteDataSnapshot
from src.logging.logger import logger

_BACKUP_README = """Site Ops - configuration backup
=============================================

This archive contains:
  sites.yaml              the site list, as Site Ops' database held it
  site-state.yaml         what the app last recorded per site, if anything
  admin_data.json         every check's state between runs
  discovered_sites.json   the WordPress discovery cache
  admin_notes.txt         operator notes
  credentials.enc         SSH passwords / private keys, ENCRYPTED

The first four are exported from Site Ops' database (the site_ops schema) in
the file shapes config/ held before 10/04/2026; restoring the archive imports
them back. The database's own backup (the shared database's own backup job) covers the
same data with its history.

It deliberately does NOT contain config/.env.

.env holds ENCRYPTION_KEY, which is the passphrase for credentials.enc. Shipping
both in one archive would mean anyone holding this file could decrypt every
stored SSH credential, so the key is excluded and the archive is only as
sensitive as the encryption protecting it.

To restore onto a new machine you need BOTH this archive and the original
ENCRYPTION_KEY. Back that key up separately, in a password manager or secret
store -- without it, credentials.enc cannot be decrypted.

Restoring this archive does not modify .env on the target install.
"""

#: Every archive this app writes or accepts: dot-separated plain segments ending
#: in .zip. No separator, no drive, no empty segment -- so no "..", either.
_BACKUP_NAME = re.compile(r"[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*\.zip")


class InvalidBackupName(ValueError):
    """A settings-backup filename that is not a plain .zip name inside backups/system/."""


class BackupCredentialsUnreadable(Exception):
    """The archive's credential store does not decrypt under this checkout's ENCRYPTION_KEY.

    Raised before anything is written, so a refused restore has changed nothing.
    """


class SystemBackupManager:
    @classmethod
    def resolve_backup_path(cls, filename: str) -> Path:
        """Where `filename` lives in backups/system/, or InvalidBackupName.

        Every caller that turns a name from a request into a path goes through
        here: restore once joined a JSON `filename` onto the
        folder unchecked, so `../anything.zip` restored an archive from anywhere.
        """
        if not isinstance(filename, str) or not _BACKUP_NAME.fullmatch(filename):
            raise InvalidBackupName(f"'{filename}' is not a settings-backup filename.")
        return cls.get_backup_dir() / filename

    @classmethod
    def get_backup_dir(cls) -> Path:
        """Retrieve and ensure the system backups directory path."""
        src_directory = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        backup_directory = Path(src_directory) / "backups" / "system"
        backup_directory.mkdir(parents=True, exist_ok=True)
        return backup_directory

    @classmethod
    def verify_gdrive_path(cls, gdrive_path_str: str) -> Dict[str, Any]:
        """Verify that a candidate Google Drive directory exists and is writable."""
        target_path = Path(gdrive_path_str)
        try:
            target_path.mkdir(parents=True, exist_ok=True)
            test_file = target_path / ".wp_manager_sync_test.tmp"
            test_file.write_text("verification_token_ok")
            test_content = test_file.read_text()
            test_file.unlink()
            if test_content == "verification_token_ok":
                return {"valid": True, "path": str(target_path), "message": "Google Drive folder verified and writable."}
            return {"valid": False, "path": str(target_path), "message": "Test verification token mismatch."}
        except Exception as err:
            return {"valid": False, "path": str(target_path), "message": f"Write permission failed: {str(err)}"}

    #: The data files an archive carries, exported from the stores rather than copied.
    DATA_FILES = (SITES_FILE, STATE_FILE_NAME, ADMIN_STATE_FILE, DISCOVERY_FILE)

    @classmethod
    def _archived_files(cls) -> Dict[str, str]:
        """The files a settings backup copies as they are: their name in the
        archive, and where they live on this install. Read at call time so a
        patched path is honored."""
        return {
            "credentials.enc": CREDENTIALS_ENC_PATH,
            "admin_notes.txt": ADMIN_NOTES_TXT_PATH,
        }

    @classmethod
    def create_archive(cls, suffix: str = "") -> Path:
        """Write a timestamped zip of the site data (exported from its store), admin_notes.txt and
        the ENCRYPTED credentials.enc into backups/system/, and nothing else.

        config/.env is deliberately left out -- see _BACKUP_README. Local only:
        the off-machine copy is the caller's decision (create_backup makes it
        best-effort for the button; settings_backup.py makes it required for the
        scheduled run).
        """
        backup_directory = cls.get_backup_dir()
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        zip_file_path = backup_directory / f"system_backup_{timestamp}{suffix}.zip"

        snapshot = SiteDataSnapshot.read_stores(active_backend().stores())
        with tempfile.TemporaryDirectory(prefix="site-ops-settings-") as export_dir, \
                zipfile.ZipFile(zip_file_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            snapshot.write_files(Path(export_dir))
            for archive_name in cls.DATA_FILES:
                exported = Path(export_dir) / archive_name
                if exported.exists():
                    zip_file.write(exported, archive_name)
            for archive_name, live_path in cls._archived_files().items():
                if os.path.exists(live_path):
                    zip_file.write(live_path, archive_name)
            zip_file.writestr("README.txt", _BACKUP_README)
        return zip_file_path

    @classmethod
    def create_backup(cls) -> str:
        """The dashboard button: write an archive, then copy it to the Drive mirror
        if one is available. The copy is best-effort here -- the local archive
        stands regardless.

        Returns:
            str: Absolute path to the created ZIP file.
        """
        zip_file_path = cls.create_archive()
        mirror = DriveMirror.from_environment()
        if mirror.is_available:
            try:
                mirror.copy(zip_file_path)
            except DriveMirrorError as sync_err:
                logger.warning(f"System backup {zip_file_path.name} was not copied off-machine: {sync_err}")
        return str(zip_file_path)

    @classmethod
    def list_backups(cls) -> List[Dict[str, Any]]:
        """List all available system backups on disk with metadata.

        Returns:
            List[Dict[str, Any]]: List of backups sorted descending by creation date.
        """
        backup_directory = cls.get_backup_dir()
        backups_list = []
        for file_path in backup_directory.glob("system_backup_*.zip"):
            file_stats = file_path.stat()
            backups_list.append({
                "filename": file_path.name,
                "size_bytes": file_stats.st_size,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(file_stats.st_mtime))
            })
        # Sort by creation time descending
        backups_list.sort(key=lambda x: x["created_at"], reverse=True)
        return backups_list

    @classmethod
    def restore_backup(cls, filename: str) -> None:
        """Restore configuration settings from a specific backup file.

        Args:
            filename (str): The filename of the backup zip file to restore.
        """
        zip_file_path = cls.resolve_backup_path(filename)
        backup_directory = zip_file_path.parent
        if not zip_file_path.exists():
            raise FileNotFoundError(f"Backup file '{filename}' does not exist.")

        # Create temporary directory to extract and validate
        # A folder of its own: a fixed name let two restores delete each other's files.
        temporary_extraction_directory = Path(tempfile.mkdtemp(prefix="temp_extract_", dir=backup_directory))

        try:
            with zipfile.ZipFile(zip_file_path, 'r') as zip_file:
                zip_file.extractall(temporary_extraction_directory)

            # Before any write: an archive's credential store that this checkout's
            # key cannot read would replace every stored login with something
            # nothing here can open (the live copy kept only as a .bak).
            cls._require_readable_credentials(temporary_extraction_directory / "credentials.enc", filename)

            # The site data goes back into its store. An archive of the state
            # being replaced is written first: the store keeps no copy of it.
            extracted_data = [name for name in cls.DATA_FILES if (temporary_extraction_directory / name).exists()]
            if extracted_data:
                snapshot = SiteDataSnapshot.read_files(temporary_extraction_directory)
                cls.create_archive(suffix="_before_restore")
                snapshot.write_stores(active_backend().stores())

            # `.env` is deliberately not among the archived files: restoring it
            # would overwrite API_TOKEN / ENCRYPTION_KEY on this install
            # (locking the operator out, or silently orphaning credentials.enc).
            # Legacy archives may still contain one; it is extracted to the
            # temp dir and discarded with it.
            for archive_name, live_path in cls._archived_files().items():
                extracted = temporary_extraction_directory / archive_name
                if not extracted.exists():
                    continue
                # Keep the current file beside it in case of rollback needs.
                if os.path.exists(live_path):
                    shutil.copy2(live_path, live_path + ".bak")
                os.makedirs(os.path.dirname(live_path), exist_ok=True)
                shutil.copy2(extracted, live_path)
        finally:
            if temporary_extraction_directory.exists():
                shutil.rmtree(temporary_extraction_directory)

    @staticmethod
    def _require_readable_credentials(extracted: Path, filename: str) -> None:
        """Raise BackupCredentialsUnreadable unless `extracted` is absent or decrypts under this key."""
        if not extracted.exists():
            return
        key = SiteConfigManager.get_encryption_key()
        try:
            CredentialEncryptor.decrypt_credentials(extracted.read_bytes(), key)
        except (InvalidToken, ValueError) as exc:  # a foreign key, a truncated or malformed file
            raise BackupCredentialsUnreadable(
                f"'{filename}' was not restored and nothing was changed: its credential store does not "
                f"decrypt with this checkout's ENCRYPTION_KEY ({str(exc) or type(exc).__name__}). Restore it "
                f"from the checkout whose config/.env holds the key it was made under, or put that key in "
                f"this checkout's config/.env first."
            ) from exc

    @classmethod
    def delete_backup(cls, filename: str) -> None:
        """Delete a specific backup file from the backup folder.

        Args:
            filename (str): The filename of the backup file to delete.
        """
        zip_file_path = cls.resolve_backup_path(filename)
        if zip_file_path.exists():
            zip_file_path.unlink()

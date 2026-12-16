"""The settings-backup endpoints under /api/system/backups: list, create, restore, delete, download and upload."""
import os
import uuid
import zipfile

from flask import Blueprint, request
from werkzeug.exceptions import RequestEntityTooLarge

from src.api.auth import require_api_key
from src.api.request_body import json_body
from src.api.response import ok, err, server_error
from src.config.system_backup import BackupCredentialsUnreadable, InvalidBackupName, SystemBackupManager
from src.logging.logger import logger

system_backups_bp = Blueprint("system_backups", __name__)


class SystemBackupsController:
    """The settings archives SystemBackupManager keeps, over HTTP."""

    @staticmethod
    @require_api_key
    def list_system_backups():
        """List all configuration backup files."""
        try:
            backups = SystemBackupManager.list_backups()
            return ok(backups)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def create_system_backup():
        """Create a new backup ZIP of the configurations."""
        try:
            path = SystemBackupManager.create_backup()
            filename = os.path.basename(path)
            logger.info(f"System settings configuration backup created: '{filename}'.")
            return ok({
                    "filename": filename,
                    "message": "System settings backup created successfully."
                })
        except Exception as e:
            return server_error(e, "System settings backup failed",
                                public="The backup could not be created; the reason is in the app log.")

    @staticmethod
    @require_api_key
    def restore_system_backup():
        """Restore configuration settings from a specific backup file."""
        try:
            body = json_body()
            filename = body.get("filename")
            if not filename:
                return err("Filename is required.", 400)

            SystemBackupManager.restore_backup(filename)
            logger.info(f"System settings configuration restored from backup: '{filename}'.")
            return ok({
                    "message": f"System settings restored successfully from '{filename}'."
                })
        except (InvalidBackupName, BackupCredentialsUnreadable) as e:
            return err(str(e), 400)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def delete_system_backup(filename: str):
        """Delete a specific configuration backup file."""
        try:
            SystemBackupManager.delete_backup(filename)
            logger.info(f"System settings configuration backup deleted: '{filename}'.")
            return ok({
                    "message": f"Backup '{filename}' deleted successfully."
                })
        except InvalidBackupName as e:
            return err(str(e), 400)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def download_system_backup(filename: str):
        """Download a specific configuration backup file."""
        try:
            path = SystemBackupManager.resolve_backup_path(filename)
            if not path.exists():
                return err("Backup file not found.", 404)
            from flask import send_from_directory
            return send_from_directory(str(path.parent), path.name, as_attachment=True)
        except InvalidBackupName as e:
            return err(str(e), 400)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def upload_system_backup():
        """Upload a backup ZIP file and restore configuration settings from it."""
        try:
            if 'file' not in request.files:
                return err("No file part in the request.", 400)
            file = request.files['file']
            if file.filename == '':
                return err("No file selected.", 400)

            if file and file.filename.endswith('.zip'):
                backup_dir = SystemBackupManager.get_backup_dir()
                temp_filename = f"upload_{uuid.uuid4().hex}.zip"
                temp_path = backup_dir / temp_filename
                file.save(str(temp_path))

                try:
                    SystemBackupManager.restore_backup(temp_filename)
                    logger.info(f"System settings configuration uploaded and restored successfully: '{file.filename}'.")
                    return ok({
                            "message": "System settings restored successfully from uploaded file."
                        })
                finally:
                    if temp_path.exists():
                        temp_path.unlink()
            else:
                return err("Only ZIP files are supported.", 400)
        except BackupCredentialsUnreadable as e:
            return err(str(e), 400)
        except zipfile.BadZipFile:
            return err("That file is not a valid settings backup (it is not a readable ZIP archive).", 400)
        except RequestEntityTooLarge:
            # Let Flask's own 413 handler serve the standard envelope instead
            # of this route's blanket except-Exception turning it into a 500.
            raise
        except Exception as e:
            return server_error(e)


system_backups_bp.route("/backups", methods=["GET"])(SystemBackupsController.list_system_backups)
system_backups_bp.route("/backups/create", methods=["POST"])(SystemBackupsController.create_system_backup)
system_backups_bp.route("/backups/restore", methods=["POST"])(SystemBackupsController.restore_system_backup)
system_backups_bp.route("/backups/<filename>", methods=["DELETE"])(SystemBackupsController.delete_system_backup)
system_backups_bp.route("/backups/<filename>/download", methods=["GET"])(SystemBackupsController.download_system_backup)
system_backups_bp.route("/backups/upload", methods=["POST"])(SystemBackupsController.upload_system_backup)

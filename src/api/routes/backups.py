from typing import Optional, Dict, Any
from flask import Blueprint
from src.config.loader import load_sites_config, load_credentials
from src.execution import get_executor
from src.backup.manager import BackupManager
from src.api.auth import require_api_key
from src.api.tasks import start_task, operation_in_progress_response
from src.api.request_body import json_body
from src.api.response import ok, err, server_error
from src.config.site_kind import is_wordpress

backups_bp = Blueprint("backups", __name__)

#: These backups are a WordPress database dump plus an asset archive, and
#: neither means anything for a static site: its source is a git repository with
#: a remote, so a clone already is the backup. 2026-09-07: *"The repos
#: are the backups now so the manual backups were for wp."*
#:
#: Gated rather than deleted, and gated in the same words the update routes
#: already use. The fleet has no WordPress site today, but the capability stays
#: whole so that one arriving later finds it working -- the interface simply
#: does not offer it to a static site.
_NOT_WORDPRESS = ("is not a WordPress site. Manual backups are a database dump "
                  "and an asset archive, neither of which a static site has -- "
                  "its repository is its backup.")


def _reject_if_static(site_config, site_name: str):
    """The refusal for a static site, or None when the site is WordPress."""
    if not is_wordpress(site_config):
        return err(f"Site '{site_name}' {_NOT_WORDPRESS}", 400)
    return None

class BackupTaskRunner:
    @staticmethod
    def run_backup_task(site_name: str, description: Optional[str] = None, include_media: Optional[bool] = None) -> Dict[str, Any]:
        sites = load_sites_config()
        site_config = sites[site_name]
        credentials = load_credentials()
        executor = get_executor(site_config, credentials)
        try:
            mgr = BackupManager(site_config, credentials, executor)
            return mgr.create_backup(description, include_media=include_media)
        finally:
            executor.disconnect()

    @staticmethod
    def run_restore_task(site_name: str, backup_id: str):
        sites = load_sites_config()
        site_config = sites[site_name]
        credentials = load_credentials()
        executor = get_executor(site_config, credentials)
        try:
            mgr = BackupManager(site_config, credentials, executor)
            mgr.restore_backup(backup_id)
            return {"backup_id": backup_id, "restored": True}
        finally:
            executor.disconnect()


class BackupsController:
    @staticmethod
    @require_api_key
    def get_backups(site_name: str):
        """Deliberately NOT gated on kind, unlike create and restore.

        Four sites carry WordPress-era archives taken before they went static,
        and a migrated site must still be able to list and delete them. Gating
        the read would strand roughly two gigabytes behind a 400. Only the two
        operations that cannot work for a static site are refused; the two that
        clean up after one are not.
        """
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            credentials = load_credentials()
            site_config = sites[site_name]
            executor = get_executor(site_config, credentials)

            try:
                mgr = BackupManager(site_config, credentials, executor)
                backups = mgr.list_backups()
                return ok(backups)
            finally:
                executor.disconnect()
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def create_backup(site_name: str):
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            site_config = sites[site_name]
            if site_config.get("status", "Ready") != "Ready":
                return err(f"Site '{site_name}' has status '{site_config.get('status', 'Ready')}'. Operations are only permitted on sites with 'Ready' status.", 400)
            refusal = _reject_if_static(site_config, site_name)
            if refusal:
                return refusal

            body = json_body()
            description = body.get("description", "Manual Web Backup")
            include_media = body.get("include_media", None)

            # Start backup task in background
            task_id = start_task(
                name=f"Backup: {site_name}",
                func=BackupTaskRunner.run_backup_task,
                site_name=site_name,
                description=description,
                include_media=include_media
            )

            if task_id is None:
                return operation_in_progress_response(site_name)

            return ok({"task_id": task_id, "status": "running"})
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def get_backup(site_name: str, backup_id: str):
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            # Validate backup_id format early; ValueError is caught by the
            # except ValueError block below.
            BackupManager._validate_backup_id(backup_id)

            credentials = load_credentials()
            site_config = sites[site_name]
            executor = get_executor(site_config, credentials)

            try:
                mgr = BackupManager(site_config, credentials, executor)
                backups = mgr.list_backups()
                backup = next((b for b in backups if b.get("backup_id") == backup_id), None)
                if not backup:
                    return err(f"Backup '{backup_id}' not found.", 404)
                return ok(backup)
            finally:
                executor.disconnect()
        except ValueError:
            return err("Invalid backup_id.", 400)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def restore_backup(site_name: str, backup_id: str):
        try:
            # Validate backup_id format early; ValueError is caught below.
            BackupManager._validate_backup_id(backup_id)

            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            site_config = sites[site_name]
            if site_config.get("status", "Ready") != "Ready":
                return err(f"Site '{site_name}' has status '{site_config.get('status', 'Ready')}'. Operations are only permitted on sites with 'Ready' status.", 400)
            refusal = _reject_if_static(site_config, site_name)
            if refusal:
                return refusal

            # Start restore task in background
            task_id = start_task(
                name=f"Restore: {site_name} (Backup ID: {backup_id})",
                func=BackupTaskRunner.run_restore_task,
                site_name=site_name,
                backup_id=backup_id
            )

            if task_id is None:
                return operation_in_progress_response(site_name)

            return ok({"task_id": task_id, "status": "running"})
        except ValueError:
            return err("Invalid backup_id.", 400)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def delete_backup(site_name: str, backup_id: str):
        try:
            # Validate backup_id format early; ValueError is caught below.
            BackupManager._validate_backup_id(backup_id)

            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            credentials = load_credentials()
            site_config = sites[site_name]
            executor = get_executor(site_config, credentials)

            try:
                mgr = BackupManager(site_config, credentials, executor)
                deleted = mgr.delete_backup(backup_id)
                if not deleted:
                    return err(f"Failed to delete backup '{backup_id}'. It may not exist.", 404)
                return ok({"message": f"Backup '{backup_id}' successfully deleted."})
            finally:
                executor.disconnect()
        except ValueError:
            return err("Invalid backup_id.", 400)
        except Exception as e:
            return server_error(e)

# Route mappings to BackupsController
backups_bp.route("/<site_name>/backups", methods=["GET"])(BackupsController.get_backups)
backups_bp.route("/<site_name>/backups", methods=["POST"])(BackupsController.create_backup)
backups_bp.route("/<site_name>/backups/<backup_id>", methods=["GET"])(BackupsController.get_backup)
backups_bp.route("/<site_name>/backups/<backup_id>/restore", methods=["POST"])(BackupsController.restore_backup)
backups_bp.route("/<site_name>/backups/<backup_id>", methods=["DELETE"])(BackupsController.delete_backup)

# Backward-compatible references for tests/mocking
run_backup_task = BackupTaskRunner.run_backup_task
run_restore_task = BackupTaskRunner.run_restore_task

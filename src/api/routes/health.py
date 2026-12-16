import time
import os
import json
from datetime import datetime, timezone
from flask import Blueprint, request
from src.config.admin_data_updates import update_admin_data
from src.config.loader import load_sites_config, load_credentials, SiteConfigManager
from src.execution import site_check_executor
from src.wp.cli import WPCLI
from src.health.manager import HealthCheckManager
from src.health import server_health
from src.api.auth import require_api_key
from src.api.tasks import start_task, running_task_id, operation_in_progress_response, site_operation
from src.api.request_body import json_body
from src.api.response import ok, err, server_error
from src.logging.logger import logger
from src.config.site_kind import is_static, is_wordpress

health_bp = Blueprint("health", __name__)


def _append_unique(section: str, site_name: str, field: str, entry: dict) -> bool:
    """Add `entry` to a site's list under `section` unless one with the same
    `field` is already there; whether it was added. Under the admin-data lock."""
    def add(admin_data: dict) -> bool:
        entries = admin_data.setdefault(section, {}).setdefault(site_name, [])
        if any(item.get(field) == entry[field] for item in entries):
            return False
        entries.append(entry)
        return True
    return update_admin_data(add)


def _remove_matching(section: str, site_name: str, field: str, value: str) -> bool:
    """Remove a site's entries under `section` whose `field` is `value`;
    whether any were. Under the admin-data lock."""
    def remove(admin_data: dict) -> bool:
        entries = (admin_data.get(section) or {}).get(site_name) or []
        kept = [item for item in entries if item.get(field) != value]
        if len(kept) == len(entries):
            return False
        admin_data[section][site_name] = kept
        return True
    return update_admin_data(remove)


class HealthTaskRunner:
    @staticmethod
    def run_health_check_task(site_name: str):
        # Logged on the way IN as well as on the way out. Until now only
        # completion was recorded, so an attempt that died mid-flight left no
        # trace at all and the log read as though the request had never
        # happened -- which is what made a dropped request hard to see: the API drops
        # the connection at ~10s, the server stays alive, and nothing anywhere
        # says an attempt was made. A started line with no matching finished
        # line is the evidence that was missing.
        started = time.perf_counter()
        logger.info(f"Health check starting for site '{site_name}'.")
        sites = load_sites_config()
        site_config = sites[site_name]

        # A CONNECTION IS OPENED FOR ANY SITE SITE OPS CAN REACH, not only for a
        # WordPress one. This used to be gated on `kind == "wordpress"`, and
        # every site became static during September 2026 -- so on this path the
        # whole fleet ran with `executor=None`, and the server-log, git and
        # database checks reported skipped or nothing at all for months, on
        # sites whose SSH details were sitting in `sites.yaml` the entire time.
        # The CLI path had already been corrected for the same reason and this
        # one had not, which is how it survived: the two paths disagreed and
        # only the one nobody watches was wrong. WP-CLI stays gated on kind,
        # because that genuinely is WordPress-only.
        executor = site_check_executor(site_config, load_credentials())

        try:
            wp_cli = None
            if executor and is_wordpress(site_config) and site_config.get("wp_path"):
                wp_cli = WPCLI(executor, site_config["wp_path"], site_config.get("wp_cli_path"))
            mgr = HealthCheckManager(site_config, executor, wp_cli)
            report = mgr.run_all_checks()
        finally:
            if executor:
                executor.disconnect()

        logger.info(
            f"Health check executed for site '{site_name}'. "
            f"Status: '{report.get('overall_status')}'. "
            f"Took {time.perf_counter() - started:.1f}s."
        )
        return report


class HealthController:
    @staticmethod
    @require_api_key
    def check_health(site_name: str):
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            is_async = request.args.get("async", "false").lower() == "true"
            if is_async:
                name = f"Health check for {site_name}"
                task_id = start_task(name, HealthTaskRunner.run_health_check_task, site_name=site_name)
                if task_id is None:
                    # A check is already running (a new site is checked as it is added), so asking
                    # for one more joins it: answering 409 made the first press of Check on a new
                    # site an error toast and a console error in the browser.
                    running = running_task_id(name, site_name)
                    if running is None:
                        return operation_in_progress_response(site_name)
                    return ok({"task_id": running, "status": "running", "joined": True})
                return ok({"task_id": task_id, "status": "running"})

            # The synchronous path does the same real work as the async one
            # (SSH + a headless browser), so it takes the same per-site lock.
            # Without it the dashboard could stack one live check per card on
            # the same site while a background task was already running.
            with site_operation(site_name) as acquired:
                if not acquired:
                    return operation_in_progress_response(site_name)
                report = HealthTaskRunner.run_health_check_task(site_name)
                return ok(report)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def get_health_history(site_name: str):
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            site_config = sites[site_name]
            mgr = HealthCheckManager(site_config, executor=None, wp_cli=None)
            history = mgr.get_health_history()
            return ok(history)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def get_health_check(site_name: str, check_id: str):
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            site_config = sites[site_name]
            mgr = HealthCheckManager(site_config, executor=None, wp_cli=None)
            check = mgr.get_health_check_by_id(check_id)
            if not check:
                return err(f"Health check '{check_id}' not found.", 404)

            return ok(check)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def get_health_screenshot(site_name: str, check_id: str, device: str):
        if device not in ["desktop", "mobile", "desktop_diff", "mobile_diff"]:
            return err("Invalid device/diff type. Must be 'desktop', 'mobile', 'desktop_diff', or 'mobile_diff'.", 400)

        try:
            from flask import send_from_directory
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            site_config = sites[site_name]
            mgr = HealthCheckManager(site_config, executor=None, wp_cli=None)
            check = mgr.get_health_check_by_id(check_id)
            if not check:
                return err(f"Health check '{check_id}' not found.", 404)

            screenshots_meta = check.get("checks", {}).get("http", {}).get("screenshots")
            if not screenshots_meta:
                return err("No screenshots found for this check.", 404)

            if device.endswith("_diff"):
                diffs_meta = check.get("checks", {}).get("http", {}).get("screenshot_diffs", {})
                filename = diffs_meta.get(device)
            else:
                filename = screenshots_meta.get(device)

            year_month = screenshots_meta.get("year_month")
            if not filename or not year_month:
                return err("Screenshot/diff metadata is incomplete.", 404)

            directory = os.path.join(mgr.screenshots_dir, site_name, year_month)
            return send_from_directory(directory, filename)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def get_latest_snapshot(site_name: str):
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            site_config = sites[site_name]
            mgr = HealthCheckManager(site_config, executor=None, wp_cli=None)

            path = os.path.join(mgr.health_log_dir, f"last_snapshot_{site_name}.json")
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError) as e:
                    # Said in the log: silently answering "no snapshot" made a
                    # corrupt file read as a site never checked.
                    logger.warning(f"Could not read the latest snapshot for '{site_name}' ({path}): {e}")
                    return ok(None)
                # Re-graded under the acknowledgments in force now (acknowledgment_overlay.py).
                return ok(mgr.acknowledgment_overlay().apply(data))

            return ok(None)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def purge_health_data(site_name: str):
        """Purge health check history logs and screenshot files for the given site."""
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            site_config = sites[site_name]
            mgr = HealthCheckManager(site_config, executor=None, wp_cli=None)

            # 1. Delete the health JSONL log file
            if os.path.exists(mgr.log_file):
                os.remove(mgr.log_file)

            # 2. Delete the latest cached snapshot
            latest_snapshot_path = os.path.join(mgr.health_log_dir, f"last_snapshot_{site_name}.json")
            if os.path.exists(latest_snapshot_path):
                os.remove(latest_snapshot_path)

            # 3. Delete the site's screenshots directory
            site_screenshots_directory = os.path.join(mgr.screenshots_dir, site_name)
            if os.path.exists(site_screenshots_directory):
                import shutil
                shutil.rmtree(site_screenshots_directory)

            return ok({
                    "message": f"Health history and screenshots purged for site '{site_name}'."
                })
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def get_acknowledged_errors(site_name: str):
        """List all operator-acknowledged console errors for a site."""
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            admin_data = SiteConfigManager.load_admin_data()
            acks = admin_data.get("acknowledged_errors", {}).get(site_name, [])
            return ok(acks)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def acknowledge_error(site_name: str):
        """Acknowledge a console error fingerprint so it no longer blocks site health.

        Expects JSON body: { "fingerprint": str, "reason": str (optional) }
        """
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            body = json_body(silent=True)
            fingerprint = (body.get("fingerprint") or "").strip()
            if not fingerprint:
                return err("'fingerprint' is required.", 400)

            reason = (body.get("reason") or "Acknowledged by operator").strip()

            added = _append_unique("acknowledged_errors", site_name, "fingerprint", {
                "fingerprint": fingerprint,
                "reason": reason,
                "acknowledged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
            if not added:
                return ok({"message": "Error already acknowledged."})
            logger.info(f"Console error '{fingerprint}' acknowledged for site '{site_name}'. Reason: {reason}")

            return ok({"message": f"Error '{fingerprint}' acknowledged for site '{site_name}'."})
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def unacknowledge_error(site_name: str, fingerprint: str):
        """Remove a previously acknowledged console error, restoring its original severity."""
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            if not _remove_matching("acknowledged_errors", site_name, "fingerprint", fingerprint):
                return err(f"Acknowledgment '{fingerprint}' not found for site '{site_name}'.", 404)
            return ok({"message": f"Acknowledgment '{fingerprint}' removed for site '{site_name}'."})
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def get_accepted_visual_diffs(site_name: str):
        """List all accepted visual diffs for a site."""
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            admin_data = SiteConfigManager.load_admin_data()
            diffs = admin_data.get("accepted_visual_diffs", {}).get(site_name, [])
            return ok(diffs)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def accept_visual_diff(site_name: str):
        """Accept a visual diff for a check_id so it no longer blocks status or updates."""
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            body = json_body(silent=True)
            check_id = (body.get("check_id") or "").strip()
            if not check_id:
                return err("'check_id' is required.", 400)

            reason = (body.get("reason") or "Accepted visual difference").strip()

            added = _append_unique("accepted_visual_diffs", site_name, "check_id", {
                "check_id": check_id,
                "reason": reason,
                "accepted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
            if not added:
                return ok({"message": "Visual diff already accepted."})
            logger.info(f"Visual diff for check '{check_id}' accepted for site '{site_name}'. Reason: {reason}")

            return ok({"message": f"Visual diff for check '{check_id}' accepted for site '{site_name}'."})
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def unaccept_visual_diff(site_name: str, check_id: str):
        """Remove a previously accepted visual diff, re-rejecting it."""
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            if not _remove_matching("accepted_visual_diffs", site_name, "check_id", check_id):
                return err(f"Accepted visual diff '{check_id}' not found for site '{site_name}'.", 404)
            logger.info(f"Visual diff acceptance for check '{check_id}' removed (re-rejected) for site '{site_name}'.")

            return ok({"message": f"Visual diff for check '{check_id}' re-rejected for site '{site_name}'."})
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def get_server_health_status(site_name: str):
        """Return the newest server health result (mail queue depth, .htaccess
        drift, unexpected .php) for a static site -- an on-request run or the
        standing sweep's, whichever is later -- plus whether
        it is stale and whether the checks can be run for this site at all."""
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)
            site_config = sites[site_name]
            if not is_static(site_config):
                return err(f"Site '{site_name}' is not a static site.", 400)

            stored = server_health.latest_result(site_name)
            return ok({
                "result": stored,
                "stale": server_health.is_stale(stored),
                "available": server_health.is_available(site_config),
            })
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def run_server_health_check(site_name: str):
        """Run the server health checks for a static site now. It opens an SSH
        connection to the deploy target and reads three things from it, so this
        always runs async."""
        try:
            sites = load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)
            site_config = sites[site_name]
            if not is_static(site_config):
                return err(f"Site '{site_name}' is not a static site.", 400)

            def _run_and_store(site_name: str, site_config: dict):
                result = server_health.run_server_health_check(site_config)
                server_health.store_result(site_name, result)
                return result

            task_id = start_task(
                f"Server health check for {site_name}",
                _run_and_store,
                site_name=site_name,
                site_config={**site_config, "site_name": site_name},
            )
            if task_id is None:
                return operation_in_progress_response(site_name)
            return ok({"task_id": task_id, "status": "running"})
        except Exception as e:
            return server_error(e)


# Route mappings to HealthController
health_bp.route("/<site_name>/health", methods=["GET"])(HealthController.check_health)
health_bp.route("/<site_name>/health/history", methods=["GET"])(HealthController.get_health_history)
health_bp.route("/<site_name>/health/latest", methods=["GET"])(HealthController.get_latest_snapshot)
health_bp.route("/<site_name>/health/<check_id>", methods=["GET"])(HealthController.get_health_check)
health_bp.route("/<site_name>/health/<check_id>/screenshot/<device>", methods=["GET"])(HealthController.get_health_screenshot)
health_bp.route("/<site_name>/health/purge", methods=["POST"])(HealthController.purge_health_data)
health_bp.route("/<site_name>/health/errors/acknowledged", methods=["GET"])(HealthController.get_acknowledged_errors)
health_bp.route("/<site_name>/health/errors/acknowledge", methods=["POST"])(HealthController.acknowledge_error)
health_bp.route("/<site_name>/health/errors/acknowledge/<fingerprint>", methods=["DELETE"])(HealthController.unacknowledge_error)
health_bp.route("/<site_name>/health/diffs/accepted", methods=["GET"])(HealthController.get_accepted_visual_diffs)
health_bp.route("/<site_name>/health/diffs/accept", methods=["POST"])(HealthController.accept_visual_diff)
health_bp.route("/<site_name>/health/diffs/accept/<check_id>", methods=["DELETE"])(HealthController.unaccept_visual_diff)
health_bp.route("/<site_name>/health/server-check/status", methods=["GET"])(HealthController.get_server_health_status)
health_bp.route("/<site_name>/health/server-check/run", methods=["POST"])(HealthController.run_server_health_check)



"""The /api/system endpoints for the backend's own state: status, tasks, logs, the admin state and notes.

The settings backups are `system_backups.py` and the SSH connection endpoints
`connections.py`, each its own blueprint under the same /api/system prefix.
"""
import os
from dataclasses import asdict
from types import MappingProxyType
from flask import Blueprint, current_app, request
from src.api.auth import require_api_key
from src.api.tasks import _manager as _task_manager
from src.api.request_body import json_body
from src.api.response import ok, err, server_error
from src.config.admin_data_updates import update_admin_data
from src.config.app_version import APP_VERSION
from src.config.design_system_switch import EXTENSION_KEY as DESIGN_SYSTEM_SWITCH
from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.config.loader import load_admin_data, load_admin_notes, load_sites_config, save_admin_notes
from src.config.process_view import process_view
from src.config.runtime_paths import health_log_dir
from src.logging.log_entries import legacy_lines, parse_log_lines
from src.logging.logger import logger

system_bp = Blueprint("system", __name__)

_coverage_report = EstateHook("src.health.coverage", "report")


def _estate_coverage() -> dict:
    return {"coverage": _coverage_report()}


#: What each edition's status adds about the estate. Coverage compares the sites
#: checked here with the estate's property registry, which the public edition does not have.
_EDITION_STATUS = MappingProxyType({
    Edition.PUBLIC: dict,
    Edition.ESTATE: _estate_coverage,
})

MAX_NOTES_BYTES = 1_000_000  # a notes box, not storage


class SystemController:
    @staticmethod
    @require_api_key
    def get_system_status():
        """Get backend status and list of active/completed background tasks."""
        _task_manager._purge_stale_tasks()
        # The standing health sweep reports here rather than only into the log,
        # so a process that is not sweeping -- or a sweep that skipped a site --
        # is visible instead of looking like a quiet week.
        from src.health.scheduler import scheduler_state
        # Each scheduled job's state, for the same reason: a job that stopped
        # must not read as a job with nothing to do (src/api/background_jobs.py).
        from src.api.background_jobs import BackgroundJobs
        # And whether this process is older than the code beside it: a
        # backend left running across a commit fails in ways that look like
        # the data is wrong (src/api/running_code.py).
        from src.api.running_code import running_code_watch
        # A copy under the manager's lock: a task finishing mid-iteration
        # raised "dictionary changed size during iteration".
        tasks = _task_manager.snapshot()
        return ok({
                "status": "online",
                "active_tasks_count": sum(1 for t in tasks if t["status"] == "running"),
                "total_tasks_tracked": len(tasks),
                "tasks": tasks,
                "health_sweep": scheduler_state(),
                **BackgroundJobs().states(),
                # In the estate, whether the site list the sweep works from is itself
                # complete. A sweep that checks every site it knows about says nothing
                # about a site it has never heard of, and those two read identically
                # from outside -- see src/health/coverage.py.
                **_EDITION_STATUS[Edition.from_environment()](),
                "running_code": running_code_watch().state().to_dict(),
            })

    @staticmethod
    @require_api_key
    def get_csp_browser_status():
        """The deploy tool's weekly live CSP browser check, read from its status file."""
        from src.health.csp_browser_status import csp_browser_status_reader
        return ok(csp_browser_status_reader().read())

    @staticmethod
    @require_api_key
    def get_open_problems():
        """What the latest checks report across every site, new problems apart from long-standing ones."""
        from src.health.open_problems import OpenProblems
        from src.health.stored_histories import StoredHistories
        histories = StoredHistories(health_log_dir(), load_admin_data()).of(load_sites_config())
        return ok(OpenProblems(histories).report())

    @staticmethod
    @require_api_key
    def get_mode():
        """Report what this process shows: the full app or the standalone health
        dashboard, and whether it serves the design-system page (DESIGN_SYSTEM_PAGE)."""
        switch = current_app.extensions[DESIGN_SYSTEM_SWITCH]
        return ok({"mode": os.environ.get("APP_MODE", "full"), "design_system_page": switch.enabled})

    @staticmethod
    @require_api_key
    def get_edition():
        """Which edition and version this is, the kinds of site it offers to add (its default first), and
        where this machine's running processes are listed (null when this edition has no such place)."""
        edition = Edition.from_environment()
        view = process_view(edition)
        return ok({"edition": edition.value, "site_kinds": list(edition.site_kinds), "version": APP_VERSION,
                   "process_view": asdict(view) if view else None})

    @staticmethod
    @require_api_key
    def get_task_status(task_id):
        """Retrieve status, error, and result of a background task."""
        # One locked read that returns a copy: checking, then reading, let a
        # purge in between turn a 404 into a KeyError and a 500.
        task = _task_manager.get_task(task_id)
        if task is None:
            return err(f"Task ID '{task_id}' not found.", 404)

        return ok(task)

    @staticmethod
    @require_api_key
    def get_logs():
        """Retrieve the recent lines of the main application log file after automatic pruning, with search and level filters."""
        # Reading deletes nothing: the backend's cleanup loop prunes the log
        # on its schedule (src/api/app.py). This GET pruned it on every visit.
        from src.logging.logger import current_month_dir
        log_path = os.path.join(current_month_dir(), "app.log")

        try:
            limit = int(request.args.get("limit", 100))
        except ValueError:
            return err("limit must be a whole number.", 400)
        if limit < 1:
            return err("limit must be at least 1.", 400)
        from src.logging.log_query import LogQuery
        log_query = LogQuery.from_args(request.args.get("level", ""), request.args.get("query", ""))

        if not os.path.exists(log_path):
            return ok({
                    "log_file_found": False,
                    "lines": [],
                    "entries": []
                })

        try:
            with open(log_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            parsed_entries = parse_log_lines(lines)

            # Filter entries
            filtered_entries = [entry for entry in parsed_entries if log_query.matches(entry)]

            # Slice to latest limits
            sliced_entries = filtered_entries[-limit:]

            return ok({
                    "log_file_found": True,
                    "lines": legacy_lines(sliced_entries),
                    "entries": sliced_entries,
                    "level_counts": log_query.level_counts(parsed_entries),
                })
        except Exception as e:
            return server_error(e, "Failed to read log file")

    @staticmethod
    @require_api_key
    def get_admin_data():
        """Every check's stored state between runs (site_ops.admin_state)."""
        try:
            data = load_admin_data()
            return ok(data)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def update_admin_data():
        """Replace top-level keys of the admin state. Sites are not among them: the
        site list is saved through /api/sites since the admin state stopped holding one."""
        try:
            body = json_body()
            if "sites" in body:
                return err("Sites are saved through /api/sites, not the admin state.", 400)

            def apply_body(existing: dict) -> dict:
                existing.update(body)
                return existing

            existing = update_admin_data(apply_body)
            logger.info("Admin state updated.")
            return ok(existing)
        except Exception as e:
            return err(str(e), 400)

    @staticmethod
    @require_api_key
    def get_notes():
        """Retrieve the admin notes plaintext content."""
        try:
            notes = load_admin_notes()
            return ok({
                    "notes": notes
                })
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def update_notes():
        """Update the admin notes plaintext content."""
        try:
            body = json_body()
            notes = body.get("notes", "")
            if not isinstance(notes, str):
                return err("'notes' must be text.", 400)
            if len(notes.encode("utf-8")) > MAX_NOTES_BYTES:
                return err("Notes are limited to 1 MB.", 413)
            save_admin_notes(notes)
            logger.info("Admin notes updated in admin_notes.txt.")
            return ok({
                    "notes": notes
                })
        except Exception as e:
            return server_error(e)

# Export module level get_task_status for app.py mapping
get_task_status = SystemController.get_task_status

# Route mappings to SystemController
system_bp.route("/status", methods=["GET"])(SystemController.get_system_status)
system_bp.route("/csp-browser-status", methods=["GET"])(SystemController.get_csp_browser_status)
system_bp.route("/open-problems", methods=["GET"])(SystemController.get_open_problems)
system_bp.route("/mode", methods=["GET"])(SystemController.get_mode)
system_bp.route("/edition", methods=["GET"])(SystemController.get_edition)
system_bp.route("/tasks/<task_id>", methods=["GET"])(SystemController.get_task_status)
system_bp.route("/logs", methods=["GET"])(SystemController.get_logs)
system_bp.route("/admin-data", methods=["GET"])(SystemController.get_admin_data)
system_bp.route("/admin-data", methods=["PUT"])(SystemController.update_admin_data)
system_bp.route("/notes", methods=["GET"])(SystemController.get_notes)
system_bp.route("/notes", methods=["PUT"])(SystemController.update_notes)

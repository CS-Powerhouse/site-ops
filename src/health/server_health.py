"""Running the server health checks on demand, and remembering the answer.

The checks themselves are in `server_health_check.py`. This is the part the
dashboard talks to: run them now for one site, keep the result, and say how old
the kept one is.

WHAT USED TO BE HERE. Until 2026-09-09 this module was the whole feature, and it
did not implement a single check. It located a per-site `server-health.sh` in the
deploy tool's checkout by slug, hunted for a usable `bash.exe` on Windows, ran the
script as a subprocess and read meaning out of its exit code. That worked only on
a machine holding both repositories, and everywhere else it reported "not
available from this machine" -- a check that never ran, dressed as a note about
configuration.

The checks moved here for that reason, so the subprocess, the
slug, the bash hunt and the exit-code contract are all gone. What survives is
this file's other half: the storage, which the dashboard has always used and
which the checks themselves have no business knowing about.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.config.admin_data_updates import update_admin_data
from src.config.loader import SiteConfigManager, load_credentials
from src.config.runtime_paths import health_log_dir
from src.execution import get_executor
from src.execution.read_only import ReadOnlyExecutor
from src.health.health_history import HealthHistory
from src.health.server_health_check import ServerHealthCheck
from src.logging.logger import logger
from src.config.site_kind import is_static

#: A kept result older than this is not evidence about today. The standing
#: sweep runs these checks every six hours, so two days without a fresh answer
#: means several sweeps in a row learned nothing -- worth a reminder.
DEFAULT_STALE_DAYS = 2


def is_available(site_config: Dict[str, Any]) -> bool:
    """Can these checks be run for this site at all?

    Only two things are needed now -- a static site, and somewhere to connect.
    Both come from `sites.yaml`, so the answer no longer depends on what happens
    to be checked out on the machine running this.
    """
    return bool(
        is_static(site_config)
        and site_config.get("ssh_host")
        and (site_config.get("static_root") or site_config.get("wp_path"))
    )


def run_server_health_check(site_config: Dict[str, Any]) -> Dict[str, Any]:
    """Run the three checks against one site and return the result.

    Never raises. This is advisory tooling reached from a request handler, and a
    server that will not answer must not be able to take the handler with it.
    """
    checked_at = datetime.now(timezone.utc).isoformat()
    executor = None
    try:
        if not is_available(site_config):
            return {
                "status": "skipped",
                "reason": "this site is not a static site with a recorded server and web root",
                "checked_at": checked_at,
            }
        executor = get_executor(site_config, load_credentials())
        result = ServerHealthCheck(site_config, ReadOnlyExecutor(executor)).run_full_check()
        return {**result, "checked_at": checked_at}
    except Exception as e:
        logger.warning(
            f"server health checks failed for '{site_config.get('site_name')}': {e}")
        # `skipped`, not `fail`: nothing was learned about the server, and
        # recording this as a failure would send somebody to look at a site that
        # may be perfectly well.
        return {"status": "skipped", "reason": str(e), "checked_at": checked_at}
    finally:
        if executor:
            executor.disconnect()


def get_stored_result(site_name: str) -> Optional[Dict[str, Any]]:
    admin_data = SiteConfigManager.load_admin_data()
    return admin_data.get("server_health", {}).get(site_name)


def _sweep_result(site_name: str) -> Optional[Dict[str, Any]]:
    """The server-health part of the standing sweep's latest report, dated by that report.

    A `skipped` answer learned nothing about the server, so it is not offered as
    evidence -- it must not quiet the reminder.
    """
    report = HealthHistory(health_log_dir()).latest_snapshot(site_name) or {}
    result = (report.get("checks") or {}).get("server_health")
    if not isinstance(result, dict) or result.get("status") in (None, "skipped"):
        return None
    checked_at = result.get("checked_at") or report.get("timestamp")
    return {**result, "checked_at": checked_at, "source": "sweep"} if checked_at else None


def _checked_at(result: Optional[Dict[str, Any]]) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(str((result or {}).get("checked_at", "")).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def latest_result(site_name: str) -> Optional[Dict[str, Any]]:
    """The newer of the last on-request run and the standing sweep's run.

    Both run the same three checks; the reminder used to read only the
    on-request one, so it called a site due that the sweep had checked hours ago.
    """
    candidates = [r for r in (get_stored_result(site_name), _sweep_result(site_name)) if _checked_at(r)]
    if not candidates:
        return get_stored_result(site_name)
    return max(candidates, key=_checked_at)


def store_result(site_name: str, result: Dict[str, Any]) -> None:
    def record(admin_data: Dict[str, Any]) -> None:
        admin_data.setdefault("server_health", {})[site_name] = result
    update_admin_data(record)


def is_stale(stored_result: Optional[Dict[str, Any]], stale_days: int = DEFAULT_STALE_DAYS) -> bool:
    """A site with no stored result at all, or one whose checked_at is older
    than stale_days, needs attention."""
    checked_at = _checked_at(stored_result)
    if checked_at is None:
        return True
    age_days = (datetime.now(timezone.utc) - checked_at).total_seconds() / 86400
    return age_days >= stale_days

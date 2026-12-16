"""The git section of a health report: branch and uncommitted-file count for a
site's own repository on its server. WordPress-era; dormant while no site runs
WordPress. Moved out of HealthCheckManager.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from src.logging.logger import logger
from src.config.site_kind import is_static


def site_git_status(site_config: Dict[str, Any], executor: Any) -> Optional[Dict[str, Any]]:
    """Branch and uncommitted count, or None when this app tracks no repository for the site.

    None is not a clean tree and must not be rendered as one. It is the normal
    answer for a static site: its source lives in the deploy tool's repository,
    which this app does not own (MISSION.md, non-goals). The static gate is
    explicit: a static site has a real SSH connection now, and
    would otherwise run `git status` against a `wp_path` it does not have.
    """
    if is_static(site_config):
        return None
    if not executor or not site_config.get("git_enabled"):
        return None
    try:
        from src.git.manager import GitManager
        status = GitManager(site_config, executor).get_repo_status()
    except Exception as e:  # reported as unavailable, never as a clean tree
        logger.warning(f"Could not read git status for '{site_config.get('site_name')}': {e}. "
                       f"Reporting it as unavailable rather than as a clean tree.")
        return {"available": False, "error": str(e)}

    if not status.get("initialized"):
        return {"available": False, "error": "No git repository at the site's path"}
    return {
        "available": True,
        "branch": status.get("branch"),
        "uncommitted_count": status.get("uncommitted_count", 0),
        "remote_url": status.get("remote_url"),
        "last_commit": status.get("last_commit"),
    }


class GitStatusCheck:
    """The site repository's git status, run like any other health check.

    `read` is handed in (the manager passes its own `site_git_status`), so a
    test patching the name where the manager looks it up still reaches it.
    """

    def __init__(self, site_config: Dict[str, Any], executor: Any, read: Callable[..., Dict[str, Any]]) -> None:
        self._site_config = site_config
        self._executor = executor
        self._read = read

    def run_full_check(self) -> Dict[str, Any]:
        return self._read(self._site_config, self._executor)

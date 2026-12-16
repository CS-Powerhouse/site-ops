from typing import Dict, Any, Optional
from src.execution.base import BaseExecutor, CommandResult
from src.execution.local import LocalExecutor
from src.execution.ssh import SSHExecutor
from src.execution.ssh_pool import PROCESS_POOL

__all__ = ["BaseExecutor", "CommandResult", "LocalExecutor", "PROCESS_POOL", "SSHExecutor", "get_executor"]

def get_executor(site_config: Optional[Dict[str, Any]] = None, credentials: Optional[Dict[str, Any]] = None) -> BaseExecutor:
    """
    Factory function to get the appropriate executor based on configuration.
    Returns LocalExecutor if host is localhost or 127.0.0.1, SSHExecutor otherwise.
    """
    site_config = site_config or {}
    credentials = credentials or {}
    # A site may carry an explicit `ssh_host: null` -- a present key with no
    # value -- which .get()'s default does not cover. Treat that as local.
    host = (site_config.get("ssh_host") or "localhost").strip().lower()

    if host in ["localhost", "127.0.0.1"]:
        return LocalExecutor()

    port = site_config.get("ssh_port", 22)
    user = site_config.get("ssh_user", "")

    # Extract credentials for this site
    site_name = site_config.get("site_name")
    site_creds = credentials.get(site_name, {}) if site_name else credentials

    # Every task that reaches the same host as the same user shares one login
    # (ssh_pool.py): six sites on one DreamHost server are one connection, not six.
    return SSHExecutor(
        host=host,
        port=port,
        user=user,
        credentials=site_creds,
        pool=PROCESS_POOL,
    )


def site_check_executor(site_config: Dict[str, Any], credentials: Optional[Dict[str, Any]] = None) -> Optional[BaseExecutor]:
    """The connection a site's health checks use, or None when Site Ops has no server to reach.

    Only a Ready site with an SSH host gets one. `get_executor` hands a site
    with no host a LocalExecutor, so a caller that skipped this rule ran the
    server checks against this PC: the CLI `health-check` did until
    11/28/2026, while the API path already had the rule (review 1.F).
    """
    if site_config.get("status", "Ready") != "Ready" or not site_config.get("ssh_host"):
        return None
    return get_executor(site_config, credentials or {})

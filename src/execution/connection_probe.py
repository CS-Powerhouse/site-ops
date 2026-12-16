"""Tries an SSH login from the add/edit site form before anything is saved.

The form sends no secret of its own: it names a credential profile or a site,
and the stored password or key is used. A stored secret only ever goes to the
host it was stored for -- until 11/28/2026 the form's host won, so a request
could hand a stored password to any machine it named.
"""
from __future__ import annotations

import logging
import shlex
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from src.config.credential_masks import MASKED_PASSWORD, MASKED_PRIVATE_KEY, is_kept_secret
from src.execution.base import BaseExecutor

logger = logging.getLogger(__name__)

DEFAULT_SSH_PORT = 22


class ConnectionProbeRefused(ValueError):
    """The request would send a stored secret somewhere it was not stored for."""


@dataclass(frozen=True)
class ProbeOutcome:
    message: str
    wp_path_status: str


class ConnectionProbe:
    """Resolves the login to try from the request and the store, then tries it once."""

    def __init__(
        self,
        raw_credentials: Mapping[str, Any],
        stored_sites: Mapping[str, Any],
        executor_factory: Callable[[dict, dict], BaseExecutor],
    ) -> None:
        self._credentials = raw_credentials
        self._sites = stored_sites
        self._executor_factory = executor_factory

    def run(self, site_config: Mapping[str, Any], credentials: Mapping[str, Any]) -> ProbeOutcome:
        config, secrets = self.resolve(site_config, credentials)
        executor = self._executor_factory(config, secrets)
        try:
            if not executor.connect():
                raise ConnectionError("Failed to connect. Please check host, port, username, password, or key path.")
            return ProbeOutcome("SSH Connection successful!", self._wp_path_status(executor, config.get("wp_path")))
        finally:
            executor.disconnect()

    def resolve(self, site_config: Mapping[str, Any], credentials: Mapping[str, Any]) -> tuple[dict, dict]:
        """The executor's site config and secrets: typed secrets as given, stored ones only with their own host."""
        config = dict(site_config)
        secrets = dict(credentials)
        stored = self._stored_login(config)

        uses_stored_secret = False
        for field, placeholder in (("ssh_password", MASKED_PASSWORD), ("ssh_private_key", MASKED_PRIVATE_KEY)):
            if is_kept_secret(secrets.get(field), placeholder):
                secrets.pop(field, None)
                if stored.get(field):
                    secrets[field] = stored[field]
                    uses_stored_secret = True

        if uses_stored_secret:
            self._pin_to_stored_endpoint(config, stored)
        else:
            config["ssh_port"] = config.get("ssh_port") or DEFAULT_SSH_PORT
        # No site name: get_executor then reads the secrets passed in, not the store.
        config["site_name"] = None
        return config, secrets

    def _stored_login(self, config: Mapping[str, Any]) -> dict:
        profile_id = config.get("credential_profile")
        if profile_id:
            return dict((self._credentials.get("_profiles") or {}).get(profile_id) or {})
        site_name = config.get("site_name")
        if not site_name:
            return {}
        login = dict(self._credentials.get(site_name) or {})
        # A site's host, port and user are in its settings, not beside its secret.
        settings = self._sites.get(site_name) or {}
        for field in ("ssh_host", "ssh_port", "ssh_user"):
            if settings.get(field) and not login.get(field):
                login[field] = settings[field]
        return login

    @staticmethod
    def _pin_to_stored_endpoint(config: dict, stored: Mapping[str, Any]) -> None:
        stored_host = stored.get("ssh_host")
        if not stored_host:
            raise ConnectionProbeRefused(
                "The stored login has no host of its own, so it is not sent anywhere. Enter the password to test."
            )
        asked_host = (config.get("ssh_host") or "").strip()
        if asked_host and asked_host.lower() != str(stored_host).lower():
            raise ConnectionProbeRefused(
                f"The stored login is only sent to {stored_host}. To test {asked_host}, save the new host first."
            )
        config["ssh_host"] = stored_host
        config["ssh_port"] = stored.get("ssh_port") or DEFAULT_SSH_PORT
        config["ssh_user"] = stored.get("ssh_user") or config.get("ssh_user")

    @staticmethod
    def _wp_path_status(executor: BaseExecutor, wp_path: str | None) -> str:
        if not wp_path:
            return "Not checked"
        result = executor.execute(f"test -d {shlex.quote(wp_path)}")
        return "Valid directory path" if result.success else "Path does not exist on target host."

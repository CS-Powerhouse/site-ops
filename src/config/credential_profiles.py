"""The shared SSH logins in the credential store's `_profiles`, and what a site inherits from the one it names.

A site that names a `credential_profile` takes its host, port and user from
that profile unless it sets its own, and its password or key unless it stores
its own. Before this, the loader wrote that rule out four times: resolving a
site's settings, resolving its secrets, stripping inherited values on save, and
again inside the model's "Ready" validation.
"""
from __future__ import annotations

from typing import Any, Mapping, MutableMapping, Optional

#: Where a site connects, inherited from its profile when the site leaves them unset.
CONNECTION_FIELDS = ("ssh_host", "ssh_port", "ssh_user")
#: How it signs in, inherited when the site's own store entry has none.
SECRET_FIELDS = ("ssh_password", "ssh_private_key")
#: The port a site carries when nobody chose one, so a profile's port still wins over it.
DEFAULT_SSH_PORT = 22
PROFILES_KEY = "_profiles"


class CredentialProfiles:
    """The store's shared logins, and the inheritance rule between a site and the profile it names."""

    def __init__(self, profiles: Mapping[str, Mapping[str, Any]]) -> None:
        self._profiles = profiles

    @classmethod
    def from_store(cls, raw_credentials: Mapping[str, Any]) -> CredentialProfiles:
        """The profiles held in a decrypted store (its `_profiles` entry)."""
        return cls(raw_credentials.get(PROFILES_KEY, {}))

    def profile_of(self, site_config: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
        """The profile a site names, or None when it names none or one that is not stored."""
        profile_id = site_config.get("credential_profile")
        if profile_id and profile_id in self._profiles:
            return self._profiles[profile_id]
        return None

    def inherit_connection(self, cfg: MutableMapping[str, Any]) -> None:
        """Fill the host, port and user a site leaves unset from its profile, in place."""
        profile = self.profile_of(cfg)
        if profile is None:
            return
        if not cfg.get("ssh_host") and "ssh_host" in profile:
            cfg["ssh_host"] = profile["ssh_host"]
        if cfg.get("ssh_port") in (None, DEFAULT_SSH_PORT) and "ssh_port" in profile:
            cfg["ssh_port"] = profile["ssh_port"]
        if not cfg.get("ssh_user") and "ssh_user" in profile:
            cfg["ssh_user"] = profile["ssh_user"]

    def strip_inherited(self, cfg: MutableMapping[str, Any]) -> None:
        """Drop, in place, each connection field equal to the profile's, so a save stores only overrides."""
        profile = self.profile_of(cfg)
        if profile is None:
            return
        for field in CONNECTION_FIELDS:
            if cfg.get(field) == profile.get(field):
                cfg.pop(field, None)

    def inherit_secrets(self, site_config: Mapping[str, Any], site_credentials: MutableMapping[str, Any]) -> None:
        """Fill the password and key a site's own store entry lacks from its profile, in place."""
        profile = self.profile_of(site_config)
        if profile is None:
            return
        for field in SECRET_FIELDS:
            if field not in site_credentials and field in profile:
                site_credentials[field] = profile[field]

    def host_of(self, site_config: Mapping[str, Any]) -> Optional[str]:
        """The host the site's profile connects to, or None."""
        profile = self.profile_of(site_config)
        return profile.get("ssh_host") if profile is not None else None

    def has_secret(self, site_config: Mapping[str, Any]) -> bool:
        """Whether the site's profile holds a password or a key."""
        profile = self.profile_of(site_config)
        return profile is not None and any(profile.get(field) for field in SECRET_FIELDS)

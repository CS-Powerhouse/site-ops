import os
import re
from pathlib import Path
from urllib.parse import urlparse
from typing import Callable, Dict, Any, Optional, TypeVar
from pydantic import BaseModel, Field, field_validator, model_validator, ValidationError
import dotenv

from src.config.credential_profiles import CredentialProfiles
from src.config.credential_store import CredentialStore
from src.config.edition import Edition
from src.config.site_kind import SiteKind
from src.site_data.backend import active_backend
from src.site_data.transactions import SiteDataUnavailable

# Determine standard directories relative to this file
SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(SRC_DIR)
CONFIG_DIR = os.getenv("SITE_MANAGER_CONFIG_DIR", os.path.join(PROJECT_ROOT, "config"))
SITES_YAML_PATH = os.path.join(CONFIG_DIR, "sites.yaml")
# SITES_YAML_PATH, ADMIN_DATA_JSON_PATH and the discovery cache in CONFIG_DIR
# are the file-backed stores, used only when SITE_OPS_DATA_STORE=files (the
# test suite, fixture runs); in production the same data is in the `site_ops`
# schema (src/site_data/backend.py).
ADMIN_DATA_JSON_PATH = os.path.join(CONFIG_DIR, "admin_data.json")
ADMIN_NOTES_TXT_PATH = os.path.join(CONFIG_DIR, "admin_notes.txt")
# Fixed at import, which is when a shipped tree's edition is already known
# (its default_edition.txt); a test patches this name rather than the edition.
CREDENTIALS_ENC_PATH = str(Edition.from_environment().secrets_dir / "credentials.enc")
ENV_PATH = os.path.join(os.getenv("SITE_MANAGER_CONFIG_DIR", os.path.join(PROJECT_ROOT, "config")), ".env")

# Load environment variables
if os.path.exists(ENV_PATH):
    dotenv.load_dotenv(ENV_PATH)

# Slug regex for site name validation: only lowercase letters, numbers, and hyphens
MAX_SITE_NAME_LENGTH = 100  # the name is a file name under logs/; Windows refuses a path far past this
SLUG_REGEX = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')

from src.config import property_registry
from src.config.credential_masks import MASKED_PRIVATE_KEY

T = TypeVar("T")


class SiteConfigModel(BaseModel):
    # None for a site the property registry lists: its name is the registry's,
    # set on load by property_registry.annotate() and never saved here.
    display_name: Optional[str] = None
    kind: str = "wordpress"  # "wordpress" or "static"
    ownership: str = "internal"  # "internal" (the operator's own) or "client" (hosted for someone else)
    status: str = "Ready"  # "Ready", "In Progress", "Archived"
    credential_profile: Optional[str] = None
    ssh_host: Optional[str] = None
    ssh_port: int = Field(22, ge=1, le=65535)
    ssh_user: Optional[str] = None
    wp_path: Optional[str] = None
    static_root: Optional[str] = None
    static_checks: Optional[Dict[str, Any]] = None
    # A site's own exception to TLS verification: False only for a host whose
    # certificate the operator has accepted the checks cannot verify. None (absent)
    # means the default, which verifies (src/health/probe_settings.py).
    ssl_verify: Optional[bool] = None
    db_host: str = "localhost"
    db_name: Optional[str] = None
    db_user: Optional[str] = None
    wp_cli_path: Optional[str] = None
    health_check_url: Optional[str] = None
    include_media: bool = False
    source: Optional[str] = "local"
    domain: Optional[str] = None
    creation_source: Optional[str] = "manual"
    created_at: Optional[str] = None
    created_by: Optional[str] = "Admin User"
    last_users_checked: Optional[str] = None
    last_vulnerability_scan: Optional[str] = None
    vulnerability_status: Optional[str] = None
    last_vulnerability_details: Optional[Dict[str, Any]] = None
    git_enabled: bool = True
    git_remote_url: Optional[str] = None
    git_auto_commit: bool = True
    git_auto_push: bool = True
    site_name: Optional[str] = Field(None, exclude=True)

    ssh_password: Optional[str] = Field(None, exclude=True)
    ssh_private_key: Optional[str] = Field(None, exclude=True)


    @field_validator('health_check_url')
    @classmethod
    def validate_health_check_url(cls, v: Optional[str]) -> Optional[str]:
        if v and not v.startswith(('http://', 'https://')):
            raise ValueError('health_check_url must start with http:// or https://')
        if v and not _has_usable_host(v):
            raise ValueError('health_check_url must name a host, such as https://example.com')
        return v

    @field_validator('kind')
    @classmethod
    def validate_kind(cls, v: str) -> str:
        if v not in {kind.value for kind in SiteKind}:
            raise ValueError("kind must be 'wordpress' or 'static'")
        return v

    @field_validator('ownership')
    @classmethod
    def validate_ownership(cls, v: str) -> str:
        if v not in property_registry.OWNERSHIP_VALUES:
            raise ValueError("ownership must be 'internal' or 'client'")
        return v

    @model_validator(mode='after')
    def validate_status_requirements(self) -> 'SiteConfigModel':
        if self.status == "Ready":
            # Determine if the host is local or remote
            host = self.ssh_host
            if not host and self.credential_profile:
                profiles = CredentialProfiles.from_store(SiteConfigManager.load_raw_credentials())
                host = profiles.host_of({"credential_profile": self.credential_profile})

            # Normalize host
            host_normalized = str(host).strip().lower() if host else ""
            is_local = host_normalized in ["localhost", "127.0.0.1"]

            if self.kind == SiteKind.STATIC.value:
                required_fields = {
                    "health_check_url": self.health_check_url
                }
                # static_root is only required once SSH-dependent static checks
                # apply, i.e. once ssh_host is set — a shell-less CDN-hosted
                # static site can stay Ready with HTTP-only checks and no
                # filesystem root.
                if self.ssh_host:
                    required_fields["static_root"] = self.static_root
            elif self.credential_profile:
                required_fields = {
                    "wp_path": self.wp_path,
                    "db_name": self.db_name,
                    "db_user": self.db_user,
                    "health_check_url": self.health_check_url
                }
            else:
                if is_local:
                    required_fields = {
                        "wp_path": self.wp_path,
                        "db_name": self.db_name,
                        "db_user": self.db_user,
                        "health_check_url": self.health_check_url
                    }
                else:
                    required_fields = {
                        "ssh_host": self.ssh_host,
                        "ssh_user": self.ssh_user,
                        "wp_path": self.wp_path,
                        "db_name": self.db_name,
                        "db_user": self.db_user,
                        "health_check_url": self.health_check_url
                    }
            missing = [k for k, v in required_fields.items() if not v]
            if missing:
                raise ValueError(f"For status 'Ready', the following fields are required: {', '.join(missing)}")

            # If the host is not local, we require credentials — except a static
            # site with no ssh_host at all (a shell-less/CDN-hosted site running
            # only HTTP-based checks), which needs no remote access whatsoever.
            if self.kind == SiteKind.STATIC.value and not self.ssh_host:
                pass
            elif not is_local:
                has_creds = False
                # Check if credentials are passed in the model
                if self.ssh_password or self.ssh_private_key:
                    has_creds = True
                else:
                    # Load existing raw credentials from file safely
                    raw_creds = SiteConfigManager.load_raw_credentials()

                    # Check site-specific credentials
                    if self.site_name and self.site_name in raw_creds:
                        site_creds = raw_creds[self.site_name]
                        if site_creds.get("ssh_password") or site_creds.get("ssh_private_key"):
                            has_creds = True

                    # Check credential profile
                    if not has_creds and self.credential_profile:
                        has_creds = CredentialProfiles.from_store(raw_creds).has_secret(
                            {"credential_profile": self.credential_profile})

                if not has_creds:
                    raise ValueError("For status 'Ready', SSH credentials (password or private key) are required.")
        return self

def _has_usable_host(url: str) -> bool:
    """True when ``url`` parses and names a host the checks can resolve: no spaces, labels of 1-63 characters."""
    try:
        host = urlparse(url).hostname
    except ValueError:
        return False
    if not host or len(host) > 253 or any(ch.isspace() for ch in url):
        return False
    return all(0 < len(label) <= 63 for label in host.rstrip(".").split("."))


class SiteConfigManager:
    @staticmethod
    def validate_site_name(site_name: str) -> bool:
        """Validate that the site name is a URL-friendly slug."""
        return len(site_name) <= MAX_SITE_NAME_LENGTH and bool(SLUG_REGEX.match(site_name))

    @staticmethod
    def get_encryption_key() -> str:
        """Retrieve the ENCRYPTION_KEY environment variable."""
        key = os.getenv("ENCRYPTION_KEY")
        if not key:
            raise ValueError(
                "ENCRYPTION_KEY environment variable is not set. "
                "Please check your .env file."
            )
        return key

    @staticmethod
    def get_site_domain(config: Dict[str, Any]) -> str:
        """Normalize and extract the domain name from config."""
        domain = ""
        if config.get("property_domain"):
            # The registry's domain, annotated on by property_registry.annotate().
            # It outranks everything for a site the registry lists: identity is
            # written there, not here.
            domain = str(config["property_domain"]).strip().lower()
        elif config.get("domain"):
            # A site the registry does not list may state its own domain.
            domain = str(config["domain"]).strip().lower()
        else:
            url = config.get("health_check_url")
            if url:
                try:
                    parsed = urlparse(url)
                    netloc = parsed.netloc or parsed.path
                    domain = netloc
                except Exception:
                    # URL parse failed; fall back to using ssh_host
                    pass
            if not domain:
                ssh_host = config.get("ssh_host")
                if ssh_host:
                    domain = ssh_host

        if domain:
            # Strip port
            domain = domain.split(':')[0]
            # Strip www.
            if domain.startswith("www."):
                domain = domain[4:]
            return domain.lower()

        return ""

    @staticmethod
    def mask_credential_keys(config_or_creds: Dict[str, Any]) -> Dict[str, Any]:
        """Format or mask sensitive SSH private key output for safe presentation."""
        updated = dict(config_or_creds)
        ssh_key = updated.get("ssh_private_key")
        if ssh_key:
            ssh_key = ssh_key.strip()
            if not ssh_key.startswith("-----BEGIN") and "\n" not in ssh_key:
                updated["ssh_private_key"] = ssh_key
            else:
                updated["ssh_private_key"] = MASKED_PRIVATE_KEY
        else:
            updated["ssh_private_key"] = ""
        return updated

    @classmethod
    def load_admin_data(cls) -> Dict[str, Any]:
        """The state every check keeps between runs (src/site_data/admin_state.py)."""
        return active_backend().admin_state().load()

    @classmethod
    def save_admin_data(cls, data: Dict[str, Any]) -> None:
        """Store the whole admin state document. Only update_admin_data calls this,
        inside its lock -- saving a copy loaded elsewhere loses other writers' changes."""
        active_backend().admin_state().save(data)

    @classmethod
    def load_admin_notes(cls) -> str:
        """Load the admin notes from admin_notes.txt, with one-time migration from admin_data.json if needed."""
        if os.path.exists(ADMIN_NOTES_TXT_PATH):
            with open(ADMIN_NOTES_TXT_PATH, "r", encoding="utf-8") as f:
                return f.read()

        # One-time migration: notes once lived in the admin state document.
        try:
            admin_notes = cls.load_admin_data().get("admin_notes")
        except (ValueError, SiteDataUnavailable) as e:
            import logging
            logging.getLogger("app").warning(f"Could not look for legacy admin notes: {e}")
            return ""
        if admin_notes:
            cls.save_admin_notes(admin_notes)
            # Removed under the lock (imported here: it imports this module).
            from src.config.admin_data_updates import update_admin_data
            update_admin_data(lambda data: data.pop("admin_notes", None))
            return admin_notes
        return ""

    @classmethod
    def save_admin_notes(cls, notes: str) -> None:
        """Save admin notes back to config/admin_notes.txt."""
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(ADMIN_NOTES_TXT_PATH, "w", encoding="utf-8") as f:
            f.write(notes)

    @classmethod
    def load_raw_sites_config(cls) -> Dict[str, Any]:
        """
        Parse and validate the site list without resolving profiles.
        """
        validated_sites = {}
        for site_name, config in active_backend().sites().load().items():
            if not cls.validate_site_name(site_name):
                raise ValueError(
                    f"Invalid site name '{site_name}'. "
                    f"Site name must be a slug containing only lowercase letters, numbers, and hyphens."
                )
            validated_sites[site_name] = cls._validated_site(site_name, config)
        return validated_sites

    @staticmethod
    def _validated_site(site_name: str, config: Dict[str, Any]) -> Dict[str, Any]:
        """One site through SiteConfigModel; a 'Ready' site that fails is loaded as 'In Progress'."""
        try:
            return SiteConfigManager._model_dump(site_name, config)
        except (ValidationError, ValueError) as e:
            if config.get("status") == "Ready":
                try:
                    coerced = SiteConfigManager._model_dump(site_name, {**config, "status": "In Progress"})
                except (ValidationError, ValueError):
                    raise ValueError(f"Configuration validation failed for site '{site_name}': {e}") from e
                import logging
                logging.getLogger("app").warning(
                    f"Site '{site_name}' failed validation as 'Ready' (error: {e}). "
                    f"Coercing status to 'In Progress'."
                )
                return coerced
            raise ValueError(f"Configuration validation failed for site '{site_name}': {e}") from e

    @staticmethod
    def _model_dump(site_name: str, config: Dict[str, Any]) -> Dict[str, Any]:
        config_dict = SiteConfigModel(**{**config, "site_name": site_name}).model_dump()
        config_dict["site_name"] = site_name
        config_dict["source"] = "local"
        return config_dict

    @classmethod
    def load_sites_config(cls) -> Dict[str, Any]:
        """
        Parse, validate, merge, and resolve credential profiles for site configs.
        """
        raw_sites = cls.load_raw_sites_config()

        profiles = CredentialProfiles.from_store(cls.load_raw_credentials())
        resolved_sites = {}
        for site_name, site_config in raw_sites.items():
            cfg = dict(site_config)
            profiles.inherit_connection(cfg)
            resolved_sites[site_name] = cfg

        # Each site the registry lists takes its name, key and domain from it,
        # so a row here matches the same property in the hub, the content app
        # and the deploy tool. The slugs in sites.yaml stay this app's own
        # identifiers, and a missing or unreadable registry annotates nothing
        # rather than failing a load. See property_registry.py.
        return property_registry.annotate(resolved_sites)

    # The store itself -- caching, decryption, and the guard that refuses to
    # write over a store this key cannot read -- is credential_store.py.

    @classmethod
    def invalidate_credentials_cache(cls) -> None:
        """Drop the cached plaintext credentials."""
        _credential_store.invalidate()

    @classmethod
    def load_raw_credentials(cls) -> Dict[str, Any]:
        """The decrypted store, or {} when there is none or it cannot be decrypted."""
        return _credential_store.load()

    @classmethod
    def credentials_readable(cls) -> bool:
        """Whether the store is absent, empty or decrypts -- False means `{}` above was a failure."""
        return _credential_store.is_readable()

    @classmethod
    def load_credentials(cls) -> Dict[str, Dict[str, Any]]:
        """
        Decrypt and load credentials.enc, resolving credential profiles for each site.
        """
        raw = cls.load_raw_credentials()
        profiles = CredentialProfiles.from_store(raw)

        # To avoid infinite recursion, we load the raw sites configuration
        sites = cls.load_raw_sites_config()

        resolved = {}
        # `_profiles` (shared SSH logins) and `_vendors` (accounts that span
        # sites, such as PayPal) are not sites, so they never resolve as one.
        for key, val in raw.items():
            if key not in ("_profiles", "_vendors"):
                resolved[key] = dict(val)

        for site_name, site_config in sites.items():
            if profiles.profile_of(site_config) is not None:
                profiles.inherit_secrets(site_config, resolved.setdefault(site_name, {}))
        return resolved

    @classmethod
    def save_credentials(cls, data: Dict[str, Dict[str, Any]]) -> None:
        """Encrypt and save; raises CredentialStoreUnreadable rather than
        replace a store this checkout's key cannot decrypt."""
        _credential_store.save(data)

    @classmethod
    def update_credentials(cls, mutator: Callable[[Dict[str, Any]], T]) -> T:
        """Load the raw store, let `mutator` change it in place, save it if changed, under
        a thread lock and a file lock; the one way to change one entry safely."""
        return _credential_store.update(mutator)

    @classmethod
    def save_sites_config(cls, sites: Dict[str, Any]) -> None:
        """
        Save the whole site list (src/site_data/backend.py says where it is kept).
        """
        site_list = {}

        # The profiles, so a value a site inherits is not saved as its own.
        profiles = CredentialProfiles.from_store(cls.load_raw_credentials())
        registry_index = property_registry.alias_index()

        for site_name, config in sites.items():
            cfg = dict(config)
            cfg.pop("site_name", None)
            cfg.pop("ssh_password", None)
            cfg.pop("ssh_private_key", None)
            property_registry.strip_registry_identity(site_name, cfg, registry_index)
            if cfg.get("domain") is None:
                cfg.pop("domain", None)

            profiles.strip_inherited(cfg)
            site_list[site_name] = cfg

        # Settings and recorded state are split by the store (site_fields.py).
        active_backend().sites().save(site_list)

        # Republish where each site deploys to, so the deploy tool never needs a
        # hand-copied duplicate in a per-site .env. Done here
        # because this is the one choke point through which the fact changes.
        # Imported late and failing quietly by design: a coordination file that
        # cannot be written is a missing nicety, while a site save that dies
        # because of it is this app not doing its job.
        try:
            from src.config.deploy_connectivity import write_connectivity
            write_connectivity()
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(
                f"The site list was saved, but deploy connectivity was not republished: {e}", exc_info=True)

# Paths and key are read on every call, so tests that repoint
# CREDENTIALS_ENC_PATH, and a changed ENCRYPTION_KEY, are honored.
_credential_store = CredentialStore(
    path=lambda: Path(CREDENTIALS_ENC_PATH),
    encryption_key=lambda: SiteConfigManager.get_encryption_key(),
)

# Backward-compatible module-level aliases
validate_site_name = SiteConfigManager.validate_site_name
get_encryption_key = SiteConfigManager.get_encryption_key
get_site_domain = SiteConfigManager.get_site_domain
load_admin_data = SiteConfigManager.load_admin_data
save_admin_data = SiteConfigManager.save_admin_data
load_admin_notes = SiteConfigManager.load_admin_notes
save_admin_notes = SiteConfigManager.save_admin_notes
load_raw_sites_config = SiteConfigManager.load_raw_sites_config
load_sites_config = SiteConfigManager.load_sites_config
save_sites_config = SiteConfigManager.save_sites_config
load_raw_credentials = SiteConfigManager.load_raw_credentials
credentials_readable = SiteConfigManager.credentials_readable
load_credentials = SiteConfigManager.load_credentials
save_credentials = SiteConfigManager.save_credentials
update_credentials = SiteConfigManager.update_credentials
mask_credential_keys = SiteConfigManager.mask_credential_keys
invalidate_credentials_cache = SiteConfigManager.invalidate_credentials_cache


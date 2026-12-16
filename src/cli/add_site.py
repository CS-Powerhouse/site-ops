"""`add-site`: the interactive wizard that adds a static (or, in the estate, WordPress) site and its secrets."""
import argparse
import getpass
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import dotenv

from src.cli.base_command import BaseCommand
from src.cli.connectivity import TestConnectionCommand
from src.config.edition import Edition
from src.config.loader import (
    ENV_PATH,
    load_sites_config,
    save_sites_config,
    update_credentials,
    validate_site_name,
)

SSH_PASSWORD_PROMPT = "Enter SSH Password (hidden: nothing shows as you type or paste; right-click to paste on Windows): "
#: The key files ssh-keygen writes by default, newest kind first; the first one present is offered.
_DEFAULT_SSH_KEYS = ("id_ed25519", "id_ecdsa", "id_rsa")


def _default_ssh_key() -> str:
    """The first of ssh-keygen's default private keys in this user's ~/.ssh, or "" (any OS)."""
    for name in _DEFAULT_SSH_KEYS:
        candidate = Path.home() / ".ssh" / name
        if candidate.is_file():
            return str(candidate)
    return ""


def merged_secrets(stored: dict | None, entered: dict) -> dict:
    """The site's stored secrets with what was just entered laid over them.

    Nothing entered keeps what is stored: pressing Enter at "SSH Host" on an
    overwrite replaced the whole entry with `{}`, deleting the login (and a
    database password set by another verb). A new password or key replaces both
    login fields together, so the old one cannot outlive the choice of the other.
    """
    result = dict(stored or {})
    if entered.get("ssh_password") or entered.get("ssh_private_key"):
        result["ssh_password"] = entered.get("ssh_password")
        result["ssh_private_key"] = entered.get("ssh_private_key")
    if entered.get("db_password"):
        result["db_password"] = entered["db_password"]
    return result


class AddSiteCommand(BaseCommand):
    """Interactive CLI command to add a new site configuration.

    A static site comes first and needs only its address; a server login is
    optional and adds the checks that read the server itself. WordPress is
    offered only where the edition offers it (the estate, for its dormant
    WordPress operations); the public edition asks no kind at all.
    """

    def execute(self, args: argparse.Namespace) -> int:
        print("--- Add a site ---")
        # Loaded before the first question: a list that cannot be read must
        # stop the wizard now, not after every answer (and password) is typed.
        try:
            dotenv.load_dotenv(ENV_PATH)
            sites = load_sites_config()
        except Exception as e:
            # Carrying on with an empty one would save a list holding only this
            # site, replacing every other site Site Ops holds.
            print(f"Could not load the existing site list ({e}); nothing was asked and nothing was saved.")
            return 1

        site_name = self._ask_site_name(sites)
        if self._asks_wordpress() and input("Kind (1: static site, 2: WordPress) [1]: ").strip() == "2":
            fields, secrets_ = self._wordpress_answers()
        else:
            fields, secrets_ = self._static_answers(site_name, sites.get(site_name) or {})

        sites[site_name] = fields

        try:
            # Credentials first: a store that refuses the write then leaves no
            # site behind without them.
            update_credentials(lambda credentials: credentials.__setitem__(
                site_name, merged_secrets(credentials.get(site_name), secrets_)))
            save_sites_config(sites)
            print(f"\nSuccessfully added/updated site '{site_name}'.")
        except Exception as e:
            print(f"\nFailed to save configuration: {e}")
            return 1
        return self._try_server_login(site_name, fields)

    @staticmethod
    def _try_server_login(site_name: str, fields: dict) -> int:
        """Try the server login just entered, so a wrong password shows now rather than in a later check.

        The site stays saved either way: the address-only checks need no login.
        Exit 1 when the login was refused, so a script running add-site sees it.
        """
        if fields.get("ssh_host") in (None, "", "localhost"):
            return 0
        print("\nTrying the server login now...")
        code = TestConnectionCommand().execute(SimpleNamespace(site=site_name, auto_install=False))
        if code != 0:
            print(f"The site is saved, but its server login did not work. Run `python manage.py add-site` "
                  f"again with '{site_name}' to replace it, then `python manage.py test-connection --site {site_name}`.")
        return code

    @staticmethod
    def _ask_site_name(existing_sites: dict) -> str:
        while True:
            site_name = input("Enter site identifier slug (e.g., my-site): ").strip()
            if not site_name:
                print("Site identifier is required.")
                continue
            if not validate_site_name(site_name):
                print("Invalid format. Site identifier must contain only lowercase letters, numbers, and hyphens.")
                continue

            if site_name in existing_sites:
                overwrite = input(f"Site '{site_name}' already exists. Overwrite? (y/N): ").strip().lower()
                if overwrite != 'y':
                    continue
            return site_name

    @staticmethod
    def _ask_port() -> int:
        """The SSH port, asked again until it is a number from 1 to 65535 (Enter is 22)."""
        while True:
            answer = input("SSH Port [22]: ").strip()
            if not answer:
                return 22
            if answer.isdigit() and 1 <= int(answer) <= 65535:
                return int(answer)
            print("The port is a number from 1 to 65535, such as 22.")

    @staticmethod
    def _asks_wordpress() -> bool:
        """Whether this edition offers a WordPress site, so the kind is worth asking."""
        return "wordpress" in Edition.from_environment().site_kinds

    def _static_answers(self, site_name: str, existing: dict) -> tuple[dict, dict]:
        display_name = input(f"Display Name [{site_name}]: ").strip() or site_name
        while True:
            health_check_url = input("Site address (e.g., https://www.example.com): ").strip()
            if urlsplit(health_check_url).scheme in ("http", "https") and urlsplit(health_check_url).hostname:
                break
            print("Give the full address, starting with https://")
        host = urlsplit(health_check_url).hostname or ""
        default_domain = host.removeprefix("www.")
        domain = input(f"Domain [{default_domain}]: ").strip() or default_domain
        fields: dict = {
            "display_name": display_name,
            "kind": "static",
            "status": "Ready",
            "health_check_url": health_check_url,
            "domain": domain,
        }
        print("\nA server login is optional: without one, every check that needs only the address still runs.")
        stored_host = existing.get("ssh_host")
        if stored_host:
            ssh_host = input(f"SSH Host [{stored_host}] (press Enter to keep the stored server login and folder): ").strip()
            if not ssh_host:
                fields.update({key: existing.get(key) for key in ("ssh_host", "ssh_port", "ssh_user", "static_root")})
                return fields, {}
        else:
            ssh_host = input("SSH Host (press Enter for none): ").strip()
            if not ssh_host:
                return fields, {}
        fields.update({
            "ssh_host": ssh_host,
            "ssh_port": self._ask_port(),
            "ssh_user": input("SSH User: ").strip(),
            "static_root": input("Folder the site is served from on the server (e.g., /home/you/example.com): ").strip(),
        })
        ssh_password, ssh_private_key = self._ssh_secret(ssh_host)
        return fields, {"ssh_password": ssh_password, "ssh_private_key": ssh_private_key}

    def _wordpress_answers(self) -> tuple[dict, dict]:
        display_name = input("Display Name [My WordPress Site]: ").strip() or "My WordPress Site"
        ssh_host = input("SSH Host (e.g., example.com or localhost): ").strip()
        if not ssh_host:
            ssh_host = "localhost"

        ssh_port = self._ask_port()

        ssh_user = input("SSH User: ").strip() if ssh_host != "localhost" else None
        wp_path = input("WordPress path on server [/home/username/public_html]: ").strip()
        db_host = input("Database Host [localhost]: ").strip() or "localhost"
        db_name = input("Database Name: ").strip()
        db_user = input("Database User: ").strip()
        wp_cli_path = input("WP-CLI path (press Enter to auto-detect): ").strip() or None
        health_check_url = input("Health Check URL (e.g., https://example.com): ").strip()
        include_media_str = input("Include uploads/media in backups? (y/N): ").strip().lower()
        include_media = include_media_str == 'y'

        ssh_password, ssh_private_key = self._ssh_secret(ssh_host)
        db_password = getpass.getpass("Enter Database Password: ")

        fields = {
            "display_name": display_name,
            "ssh_host": ssh_host,
            "ssh_port": ssh_port,
            "ssh_user": ssh_user,
            "wp_path": wp_path,
            "db_host": db_host,
            "db_name": db_name,
            "db_user": db_user,
            "wp_cli_path": wp_cli_path,
            "health_check_url": health_check_url,
            "include_media": include_media,
        }
        return fields, {
            "ssh_password": ssh_password,
            "ssh_private_key": ssh_private_key,
            "db_password": db_password,
        }

    @staticmethod
    def _ssh_secret(ssh_host: str) -> tuple[str | None, str | None]:
        """The SSH password or private key for `ssh_host`, read by hidden prompt or from a key file."""
        print("\n--- Sensitive Credentials (will be encrypted) ---")
        if ssh_host == "localhost":
            return None, None
        auth_type = input("SSH Authentication Type (1: Password, 2: Key File) [2]: ").strip()
        if auth_type == "1":
            return getpass.getpass(SSH_PASSWORD_PROMPT), None
        default_key = _default_ssh_key()
        offered = f" [{default_key}]" if default_key else ""
        # Quotes stripped: Windows' "Copy as path" puts them around the path.
        key_path = input(f"Enter local path to SSH private key{offered}: ").strip().strip('"') or default_key
        if not key_path:
            return None, None
        expanded_path = os.path.expanduser(key_path)
        if not os.path.exists(expanded_path):
            print(f"Key file not found at {expanded_path}. Key will not be stored.")
            return None, None
        try:
            with open(expanded_path, "r", encoding="utf-8") as key_file:
                ssh_private_key = key_file.read()
        except Exception as e:
            print(f"Error reading private key: {e}. Key will not be stored.")
            return None, None
        print("SSH Private Key loaded successfully.")
        return None, ssh_private_key

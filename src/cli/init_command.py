"""`init`: create the directories, `config/.env` with a generated key and token, and the empty stores."""
import argparse
import os
import secrets
import string
from pathlib import Path

import dotenv

from src.cli.base_command import BaseCommand
from src.config.atomic_file import write_text_atomically
from src.config.loader import (
    CONFIG_DIR,
    CREDENTIALS_ENC_PATH,
    ENV_PATH,
    PROJECT_ROOT,
    SITES_YAML_PATH,
    update_credentials,
)
from src.site_data.backend import active_backend


def _shown(path: str) -> str:
    """`path` as a person should read it: relative to the project folder, or in full when it lies outside it.

    Relative to the project, a store in the home folder printed as a chain of
    `..` steps, which names nothing a newcomer can find.
    """
    relative = os.path.relpath(path, PROJECT_ROOT)
    return str(path) if relative.startswith("..") else relative


class InitCommand(BaseCommand):
    """Run initial setup, create directories, and generate templates."""

    def execute(self, args: argparse.Namespace) -> int:
        print("Initializing Site Ops...")

        # Create directory structure: data folders only; the source folders ship with the code
        dirs = [
            CONFIG_DIR,
            os.path.join(PROJECT_ROOT, "backups"),
            os.path.join(PROJECT_ROOT, "logs"),
        ]

        for d in dirs:
            os.makedirs(d, exist_ok=True)

        # Create default .env template if not exists
        if not os.path.exists(ENV_PATH):
            # Generate a secure 32-character master key
            alphabet = string.ascii_letters + string.digits
            encryption_key = "".join(secrets.choice(alphabet) for _ in range(32))

            # Generated: the published default ("secret-change-me") is refused
            # by the API guard, so writing it left a fresh install answering
            # every request with 500 until someone edited .env by hand.
            # Written through a temporary file, which on macOS and Linux is
            # created readable by this user alone (tempfile.mkstemp), so the
            # encryption key is not left world-readable under the default umask.
            write_text_atomically(Path(ENV_PATH), "".join(f"{line}\n" for line in (
                f"ENCRYPTION_KEY={encryption_key}",
                "LOG_LEVEL=INFO",
                "BACKUP_RETENTION_DAYS=30",
                "BACKUP_KEEP_PER_SITE=5",
                f"API_TOKEN={secrets.token_urlsafe(32)}",
            )))
            print(f"Created {os.path.relpath(ENV_PATH, PROJECT_ROOT)} with a newly generated ENCRYPTION_KEY "
                  "and API_TOKEN. The dashboard asks for that token once: "
                  "`python manage.py dashboard-token` prints it.")
        else:
            print(".env already exists. Skipping.")

        # The site list is in the database unless this process runs on files.
        if active_backend().uses_database:
            print("Site list: in the site_ops schema -- run `python manage.py db-migrate` once to create it.")
        elif not os.path.exists(SITES_YAML_PATH):
            with open(SITES_YAML_PATH, "w", encoding="utf-8") as f:
                f.write("sites: {}\n")
            print(f"Created empty {os.path.relpath(SITES_YAML_PATH, PROJECT_ROOT)}.")
        else:
            print("sites.yaml already exists. Skipping.")

        # Create credentials.enc if not exists
        if not os.path.exists(CREDENTIALS_ENC_PATH):
            # Initialize with empty encrypted dict
            dotenv.load_dotenv(ENV_PATH)
            update_credentials(lambda credentials: None)  # creates the empty store
            print(f"Created empty {_shown(CREDENTIALS_ENC_PATH)}.")
        else:
            print("credentials.enc already exists. Skipping.")

        # Update .gitignore
        gitignore_path = os.path.join(PROJECT_ROOT, ".gitignore")
        required_ignores = {
            "backups/",
            "logs/",
            "config/.env",
            "config/credentials.enc",
            "__pycache__/",
            "*.pyc"
        }

        existing_ignores = set()
        if os.path.exists(gitignore_path):
            with open(gitignore_path, "r", encoding="utf-8") as f:
                existing_ignores = {line.strip() for line in f if line.strip()}

        missing_ignores = required_ignores - existing_ignores
        if missing_ignores:
            with open(gitignore_path, "a", encoding="utf-8") as f:
                if os.path.exists(gitignore_path) and os.path.getsize(gitignore_path) > 0:
                    f.write("\n")
                for ignore in sorted(missing_ignores):
                    f.write(f"{ignore}\n")
            print(f"Updated {os.path.relpath(gitignore_path, PROJECT_ROOT)}.")

        # The pre-push hook is installed, not offered.
        from src.predeploy import gate as predeploy
        if predeploy.predeploy_gate().install_hooks():
            print("Installed the pre-push hook (git config core.hooksPath .githooks).")

        print("Initialization completed successfully.")
        print("Next: python manage.py add-site")
        return 0

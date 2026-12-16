"""The setup verbs: `rotate-key` here, and the home of `BaseCommand` for every verb's import.

`init`, `add-site`, `list-sites` and `test-connection` each live in their own
module (`init_command.py`, `add_site.py`, `site_listing.py`, `connectivity.py`)
and are re-exported here, so `from src.cli.commands import ...` keeps working.
"""
import argparse
import getpass
import os
import secrets
import string
from pathlib import Path

import dotenv

import src.config.loader as loader
from src.cli.add_site import SSH_PASSWORD_PROMPT, AddSiteCommand
from src.cli.base_command import BaseCommand
from src.cli.connectivity import TestConnectionCommand
from src.cli.init_command import InitCommand
from src.cli.site_listing import ListSitesCommand
from src.config.key_rotation import KeyRotation, KeyRotationError

__all__ = [
    "AddSiteCommand",
    "BaseCommand",
    "InitCommand",
    "ListSitesCommand",
    "RotateKeyCommand",
    "SSH_PASSWORD_PROMPT",
    "TestConnectionCommand",
]


class RotateKeyCommand(BaseCommand):
    """Rotate the master encryption key and re-encrypt the credentials file."""

    #: Generated keys: letters and digits, so .env needs no quoting.
    GENERATED_KEY_LENGTH = 32

    def execute(self, args: argparse.Namespace) -> int:
        print("--- Rotate Encryption Key ---")
        # The loader's paths are read now, not bound at import, so a repointed
        # config directory (and the test suite's isolated store) is honored.
        dotenv.load_dotenv(loader.ENV_PATH)
        old_key = os.getenv("ENCRYPTION_KEY")
        if not old_key:
            print("No ENCRYPTION_KEY found in the environment. Run 'python manage.py init' first.")
            return 1

        new_key = self._choose_new_key()
        if not new_key:
            print("Operation aborted. Key cannot be empty.")
            return 1

        try:
            KeyRotation(Path(loader.CREDENTIALS_ENC_PATH), Path(loader.ENV_PATH)).rotate(old_key, new_key)
        except KeyRotationError as exc:
            print(f"Key not rotated: {exc}")
            return 1
        loader.SiteConfigManager.invalidate_credentials_cache()
        print("Successfully rotated master key and re-encrypted credentials.")
        return 0

    def _choose_new_key(self) -> str:
        if input("Generate a new secure key automatically? (Y/n): ").strip().lower() == "n":
            return getpass.getpass("Enter new Master Encryption Key: ").strip()
        alphabet = string.ascii_letters + string.digits
        new_key = "".join(secrets.choice(alphabet) for _ in range(self.GENERATED_KEY_LENGTH))
        # Shown once so the operator can store it apart from this machine:
        # without it, a settings backup's credentials.enc cannot be decrypted.
        print(f"Generated new key: {new_key}")
        return new_key

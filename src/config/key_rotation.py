"""Re-encrypt the credential store under a new key and record that key in .env, never leaving the two out of step.

The store and .env are two files with no transaction between them, so the
order is chosen so that every failure leaves a pair that still works:

1. Decrypt the store with the old key, strictly. The loader's own read
   answers `{}` for a store it cannot decrypt (expected in a worktree), and
   rotating that `{}` replaced every stored credential with nothing while
   reporting success.
2. Write the store under the new key, keeping the old bytes in memory.
3. Write .env with the new key. If that fails, the old store bytes go back.

Both writes are atomic renames, so neither file is ever seen half written.
"""
from __future__ import annotations

from pathlib import Path

from filelock import FileLock

from src.config.atomic_file import write_bytes_atomically, write_text_atomically
from src.config.credential_store import LOCK_TIMEOUT_SECONDS
from src.config.crypto import CredentialEncryptor

_KEY_PREFIX = "ENCRYPTION_KEY="


class KeyRotationError(Exception):
    """The key was not rotated; the store and .env are as they were."""


class KeyRotation:
    """Moves one credential store and its .env entry from one key to another."""

    def __init__(self, credentials_path: Path, env_path: Path) -> None:
        self._credentials_path = credentials_path
        self._env_path = env_path

    def rotate(self, old_key: str, new_key: str) -> None:
        # The store's own lock file: no other writer changes the store between the
        # strict read below and the rewrite.
        with FileLock(f"{self._credentials_path}.lock", timeout=LOCK_TIMEOUT_SECONDS):
            self._rotate_locked(old_key, new_key)

    def _rotate_locked(self, old_key: str, new_key: str) -> None:
        new_key = new_key.strip()
        if not new_key:
            raise KeyRotationError("The new key is empty.")
        if new_key == old_key:
            raise KeyRotationError("The new key is the current key.")

        old_store = self._read_store_bytes()
        credentials = self._decrypt(old_store, old_key)
        env_text = self._env_path.read_text(encoding="utf-8") if self._env_path.exists() else ""

        try:
            write_bytes_atomically(self._credentials_path, CredentialEncryptor.encrypt_credentials(credentials, new_key))
        except OSError as exc:
            raise KeyRotationError(f"Could not write {self._credentials_path}: {exc}") from exc

        try:
            write_text_atomically(self._env_path, self._with_key(env_text, new_key))
        except OSError as exc:
            self._put_back(old_store)
            raise KeyRotationError(
                f"Could not write {self._env_path} ({exc}); the credential store was put back under the old key."
            ) from exc

    def _read_store_bytes(self) -> bytes | None:
        if not self._credentials_path.exists():
            return None
        return self._credentials_path.read_bytes()

    def _decrypt(self, store: bytes | None, old_key: str) -> dict:
        if not store:
            return {}
        try:
            return CredentialEncryptor.decrypt_credentials(store, old_key)
        except Exception as exc:  # Fernet's InvalidToken, a malformed file: one answer
            raise KeyRotationError(
                f"{self._credentials_path} does not decrypt with the current ENCRYPTION_KEY "
                f"({str(exc) or type(exc).__name__}), so nothing was changed. Run rotate-key from the "
                f"checkout whose config/.env holds the real key."
            ) from exc

    def _put_back(self, old_store: bytes | None) -> None:
        if old_store is None:
            self._credentials_path.unlink(missing_ok=True)
        else:
            write_bytes_atomically(self._credentials_path, old_store)

    @staticmethod
    def _with_key(env_text: str, new_key: str) -> str:
        key_line = f"{_KEY_PREFIX}{new_key}\n"
        lines = env_text.splitlines(keepends=True)
        if any(line.startswith(_KEY_PREFIX) for line in lines):
            return "".join(key_line if line.startswith(_KEY_PREFIX) else line for line in lines)
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        return "".join(lines) + key_line

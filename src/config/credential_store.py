"""The encrypted credential store: reading it, and writing it without ever
replacing a store this process cannot read.

WHY THE WRITE GUARD. The store lives under the home directory, not in the
repository, so every checkout shares it -- worktrees included. A worktree's
bootstrapped `.env` carries a throwaway ENCRYPTION_KEY, which cannot decrypt
the real store, so a read there answers `{}`. Nearly every writer is
load-change-save, and a save of that `{}` plus one new field, encrypted under
the throwaway key, replaced every SSH password, key and vendor secret with it.
Only one writer guarded against it. The guard now lives here,
where every save passes: a store on disk that does not decrypt under the
current key is never written over.

WHY READS STAY LENIENT. Most callers only want to know whether a credential
exists, and a worktree is expected to see none. A read that cannot decrypt
logs why and answers `{}`; only a write refuses.

Decrypting costs one PBKDF2 derivation (100k iterations, ~120ms), and
load_sites_config() used to trigger 2N+1 of them -- a 5-site GET /api/sites
spent ~2.5s deriving the same key. The plaintext is cached in memory and
invalidated by the file's identity (mtime + size + the key in force), and explicitly on save.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple, TypeVar

from filelock import FileLock, Timeout

from src.config.atomic_file import write_bytes_atomically
from src.config.crypto import CredentialEncryptor

logger = logging.getLogger("app")

Credentials = Dict[str, Any]
FileStamp = Tuple[int, int, str]  # mtime, size, and a digest of the key the file was read under
T = TypeVar("T")
LOCK_TIMEOUT_SECONDS = 60


class NestedCredentialUpdateError(RuntimeError):
    """update() was called from inside another update's mutator."""


class CredentialStoreUnreadable(Exception):
    """The store on disk does not decrypt under the current key, so it was not written."""


class CredentialStore:
    """Reads and writes one encrypted credential file; see the module docstring."""

    def __init__(self, path: Callable[[], Path], encryption_key: Callable[[], str]) -> None:
        # Both are asked on every call, so a test (or a SITE_MANAGER_CONFIG_DIR
        # change) that repoints them is honored without rebuilding the store.
        self._path = path
        self._encryption_key = encryption_key
        self._lock = threading.Lock()
        self._update_lock = threading.Lock()
        self._inside = threading.local()
        self._cached_stamp: Optional[FileStamp] = None
        self._cached_data: Optional[Credentials] = None

    def load(self) -> Credentials:
        """The decrypted store, or `{}` when there is none or it cannot be decrypted.

        A deep copy: callers mutate the result in place, and must not corrupt the cache.
        """
        path = self._path()
        stamp = self._stamp(path)
        if stamp is None:
            return {}
        cached = self._cached(stamp)
        if cached is not None:
            return cached
        encrypted = path.read_bytes()
        if not encrypted:
            return {}
        try:
            decrypted = CredentialEncryptor.decrypt_credentials(encrypted, self._encryption_key())
        except Exception as exc:  # Fernet's InvalidToken, a malformed file, a wrong key: all one answer
            # `str(e)` on a Fernet InvalidToken is the empty string, so name the
            # type, the file and the likely cause.
            logger.warning(
                f"Could not decrypt {path} ({str(exc) or type(exc).__name__}); continuing with no "
                f"stored credentials. Expected in a bootstrapped worktree, whose ENCRYPTION_KEY "
                f"is a generated throwaway that decrypts nothing. Saves are refused until it decrypts."
            )
            return {}
        if CredentialEncryptor.is_legacy_format(encrypted):
            # Cached under the stamp of what was decrypted, unless the migration rewrote
            # the file: a stale stamp never matches a file someone else changed since.
            stamp = self._migrate_legacy(path, encrypted, decrypted) or stamp
        self._remember(stamp, decrypted)
        return copy.deepcopy(decrypted)

    def save(self, data: Credentials) -> None:
        """Encrypt and write `data`, atomically; refuse over a store this key cannot read."""
        path = self._path()
        self._refuse_if_unreadable(path)
        key = self._encryption_key()
        encrypted = CredentialEncryptor.encrypt_credentials(data, key)
        self._keep_backup(path)
        write_bytes_atomically(path, encrypted)
        self.invalidate()

    @staticmethod
    def _backup_path(path: Path) -> Path:
        return path.with_name(path.name + ".bak")

    def _keep_backup(self, path: Path) -> None:
        """Copy the store being replaced to `.bak`, so an empty file later is known to have lost data."""
        try:
            previous = path.read_bytes()
        except OSError:
            return
        if previous:
            try:
                write_bytes_atomically(self._backup_path(path), previous)
            except OSError as exc:
                logger.warning(f"Could not keep a backup of {path}: {exc}")

    def update(self, mutator: Callable[[Credentials], T]) -> T:
        """Load, let `mutator` change the dict in place, save if it changed, return its result.

        The thread lock serializes this process's threads and a lock file beside
        the store serializes processes (the backend, a deploy's `check`, a CLI
        verb, every worktree): without them two writers each load, change their
        own entry and save, and the second erases the first's. A store this key
        cannot read is refused up front, before the mutator runs; a mutator that
        raises leaves the store untouched. Calling update() from a mutator is
        refused (the outer save would undo the inner one).
        """
        if getattr(self._inside, "active", False):
            raise NestedCredentialUpdateError(
                "update_credentials called inside another update; the outer save would undo it")
        path = self._path()
        with self._update_lock, FileLock(f"{path}.lock", timeout=LOCK_TIMEOUT_SECONDS):
            self._inside.active = True
            try:
                self._refuse_if_unreadable(path)
                # The file may have changed under another process since this one cached it.
                self.invalidate()
                data = self.load()
                before = copy.deepcopy(data)
                result = mutator(data)
                if data != before or not path.exists():
                    self.save(data)
                return result
            finally:
                self._inside.active = False

    def invalidate(self) -> None:
        """Drop the cached plaintext (after every write, or when the path is repointed)."""
        with self._lock:
            self._cached_stamp = None
            self._cached_data = None

    def is_readable(self) -> bool:
        """Whether the store on disk is absent, empty, or decrypts under this key.

        `load()` answers `{}` for an unreadable store as well as an empty one, so a
        caller that would report "nothing stored" asks this first and says the
        truer thing when it is False.
        """
        return self._decrypt_error(self._path()) is None

    def _decrypt_error(self, path: Path) -> Optional[Exception]:
        """Why the file at `path` does not decrypt, or None when it does or there is none."""
        stamp = self._stamp(path)
        if stamp is None:
            return None
        if stamp[1] == 0:
            # An empty file is nothing to lose only when nothing was ever there. A
            # crash can leave one (before fsync was added, a power cut did), and
            # saving over it would make the loss permanent.
            if self._backup_has_data(path):
                return ValueError(
                    f"the file is empty but {self._backup_path(path)} holds the previous store; "
                    f"copy the backup over it to restore")
            return None
        with self._lock:
            if self._cached_stamp == stamp and self._cached_data is not None:
                return None  # this exact file decrypted a moment ago
        try:
            CredentialEncryptor.decrypt_credentials(path.read_bytes(), self._encryption_key())
        except Exception as exc:  # Fernet's InvalidToken, a malformed file, a wrong key: all one answer
            return exc
        return None

    def _backup_has_data(self, path: Path) -> bool:
        try:
            return self._backup_path(path).stat().st_size > 0
        except OSError:
            return False

    def _refuse_if_unreadable(self, path: Path) -> None:
        exc = self._decrypt_error(path)
        if exc is not None:
            raise CredentialStoreUnreadable(
                f"{path} exists but does not decrypt with this checkout's ENCRYPTION_KEY "
                f"({str(exc) or type(exc).__name__}), so nothing was saved -- saving would have "
                f"replaced every stored credential. Run this from the Site Ops checkout whose "
                f"config/.env holds the real key, or set SITE_MANAGER_CONFIG_DIR to that config directory."
            ) from exc

    def _migrate_legacy(self, path: Path, original: bytes, decrypted: Credentials) -> Optional[FileStamp]:
        """Re-encrypt a store written before the iteration count was embedded,
        so PBKDF2_ITERATIONS can be raised later without locking anyone out.

        It is a write, so it takes the same locks as update(): otherwise it could
        replace the file with the plaintext it read before another writer saved.
        Inside an update() on this thread the locks are already held and the
        update's own save would be undone by a nested one, so it is left for the
        next read outside an update. Under the locks the file is read again and
        left alone if it is no longer the one this read decrypted."""
        if getattr(self._inside, "active", False):
            return None
        try:
            with self._update_lock, FileLock(f"{path}.lock", timeout=LOCK_TIMEOUT_SECONDS):
                if path.read_bytes() != original:
                    return None
                self.save(decrypted)
                migrated = self._stamp(path)
            logger.info("Migrated credentials.enc to the current PBKDF2 iteration count.")
            return migrated
        except (OSError, CredentialStoreUnreadable, Timeout) as exc:
            logger.warning(f"Failed to migrate credentials.enc to the current format: {exc}")
            return None

    def _cached(self, stamp: FileStamp) -> Optional[Credentials]:
        with self._lock:
            if self._cached_stamp == stamp and self._cached_data is not None:
                return copy.deepcopy(self._cached_data)
        return None

    def _remember(self, stamp: Optional[FileStamp], data: Credentials) -> None:
        if stamp is None:
            return
        with self._lock:
            self._cached_stamp = stamp
            self._cached_data = copy.deepcopy(data)

    def _stamp(self, path: Path) -> Optional[FileStamp]:
        """The file's identity on disk plus the key in force, or None when it is not there.

        The key is part of it so a changed key never reuses plaintext decrypted under the old one."""
        try:
            st = os.stat(path)
        except OSError:
            return None
        key_digest = hashlib.sha256(self._encryption_key().encode("utf-8")).hexdigest()
        return (st.st_mtime_ns, st.st_size, key_digest)

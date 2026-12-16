"""The host-key policy every SSH login uses: trust on first use, refusing unknown hosts when the store cannot be read."""
from __future__ import annotations

import os
import tempfile

import paramiko
from filelock import FileLock

from src.config.edition import Edition
from src.logging.logger import logger

# Host keys are recorded on first connection and verified on every one
# after (trust on first use). Bare AutoAddPolicy without a known_hosts file
# accepted any key every time, so a machine-in-the-middle could take the
# session and collect the credentials being presented. With the store
# loaded, paramiko raises BadHostKeyException when a known host's key
# changes -- the signal that actually matters.
MANAGER_KNOWN_HOSTS = str(Edition.from_environment().secrets_dir / "known_hosts")


class LockedAutoAddPolicy(paramiko.MissingHostKeyPolicy):
    """Records a first-seen host key without ever losing another writer's.

    paramiko's `AutoAddPolicy` re-reads the file, then rewrites it in place
    with no lock, so two threads or processes recording different hosts at once
    could truncate each other's pinned keys. Here the read-merge-write runs
    under a lock file and lands through a temporary file and `os.replace`, so a
    reader never sees a half-written store.
    """

    def __init__(self, known_hosts: str) -> None:
        self._known_hosts = known_hosts

    def missing_host_key(self, client: paramiko.SSHClient, hostname: str, key: paramiko.PKey) -> None:
        client._host_keys.add(hostname, key.get_name(), key)
        with FileLock(self._known_hosts + ".lock", timeout=30):
            stored = paramiko.HostKeys()
            if os.path.exists(self._known_hosts):
                stored.load(self._known_hosts)
            pinned = stored.lookup(hostname)
            existing = pinned.get(key.get_name()) if pinned is not None else None
            if existing is not None and existing != key:
                # Another writer pinned a different key for this host since we looked.
                raise paramiko.BadHostKeyException(hostname, key, existing)
            stored.add(hostname, key.get_name(), key)
            self._replace(stored)

    def _replace(self, stored: paramiko.HostKeys) -> None:
        directory = os.path.dirname(os.path.abspath(self._known_hosts))
        fd, temporary = tempfile.mkstemp(dir=directory, prefix=".known_hosts.")
        os.close(fd)
        try:
            stored.save(temporary)
            os.replace(temporary, self._known_hosts)
        except BaseException:
            if os.path.exists(temporary):
                os.remove(temporary)
            raise


def configure_host_key_verification(client: paramiko.SSHClient, known_hosts: str) -> None:
    """Load the system's and the manager's known hosts into `client` and set its missing-host-key policy."""
    # Honour the operator's existing trusted hosts first.
    try:
        client.load_system_host_keys()
    except Exception:
        # System host keys may not exist; this is best-effort. Continue with manager's known_hosts.
        pass

    # Then the manager's own store, which is the one new keys are written
    # to (load_host_keys sets the file paramiko saves back into).
    store_loaded = True
    try:
        os.makedirs(os.path.dirname(known_hosts), exist_ok=True)
        if not os.path.exists(known_hosts):
            open(known_hosts, "a").close()
        client.load_host_keys(known_hosts)
    except (OSError, paramiko.SSHException, ValueError) as e:
        # With the store unread, every host looks new and AutoAddPolicy
        # would accept any key, every time -- host-key checking silently
        # off (review 1.G, 11/28/2026). Refuse unknown hosts instead.
        store_loaded = False
        logger.error(f"Could not read {known_hosts} ({e}); refusing hosts it does not already know.")

    # SSH_STRICT_HOST_KEYS=true refuses unknown hosts outright instead of
    # recording them.
    strict = not store_loaded or os.getenv("SSH_STRICT_HOST_KEYS", "false").strip().lower() in ("1", "true", "yes")
    client.set_missing_host_key_policy(
        paramiko.RejectPolicy() if strict else LockedAutoAddPolicy(known_hosts)
    )

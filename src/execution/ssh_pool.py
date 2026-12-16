"""One SSH login, shared by every task in this process that wants the same server and user.

Why this exists (11/17/2026 audit): all six registered sites log in to the same
host as the same user with the same credential profile, yet every task made its
own executor and so its own handshake -- a sweep opened one per site (six to the
one host, in a row), the checkout-order pass one per selling site every fifteen
minutes, the host-PHP refresh, the crawler census and the key-page manifest read
one each. Each handshake is one more chance for the shared host's stalls and
resets to hit (60 SSH failures since 11/8). SSH multiplexes many commands over one
login, so the handshakes are not needed.

How it works:

- `SSHConnectionPool.acquire` hands back the live connection for a (host, port,
  user, credentials) key, dialing only when there is none or it has died. Dialing
  for one key is serialized, so six tasks starting together make one handshake
  and five waits, not six handshakes.
- A connection is shared, not copied: `release` drops one holder, and when the
  last holder lets go the login stays open for `linger` seconds for the next task
  (the sweep goes site to site; the next site is the same login) and is then
  closed. Nothing stays open for good.
- A connection's `slots` cap how many commands run on it at once, so a burst of
  tasks cannot open more channels than a shared host's sshd allows (OpenSSH's
  default is 10 sessions per login).
- A connection found dead is `discard`ed: the next acquire dials a fresh one,
  while tasks still holding the dead one finish with their own errors.

Only SSHExecutors built by `get_executor` use the pool; one built directly is
alone, as before. The pool is per process: a deploy's `manage.py check` has its own.
"""
from __future__ import annotations

import hashlib
import threading
from typing import Any, Callable, Dict, Tuple

#: Seconds a login stays open after its last holder lets go.
LINGER_SECONDS = 30.0
#: Most commands in flight on one shared login at once.
MAX_CHANNELS = 4

ConnectionKey = Tuple[str, int, str, str]
TimerFactory = Callable[[float, Callable[[], None]], Any]


def credential_fingerprint(credentials: Dict[str, Any]) -> str:
    """A stable hash of the login secrets, so two different logins never share a connection.

    A hash, never the secret: it is only compared, and never printed.
    """
    material = "\0".join(str(credentials.get(name) or "")
                         for name in ("ssh_private_key", "ssh_password"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def connection_key(host: str, port: int, user: str, credentials: Dict[str, Any]) -> ConnectionKey:
    return (host.lower(), int(port), user, credential_fingerprint(credentials))


class SharedConnection:
    """One live login and the bookkeeping for who is using it."""

    def __init__(self, key: ConnectionKey, client: Any) -> None:
        self.key = key
        self.client = client
        self.holders = 0
        self.slots = threading.BoundedSemaphore(MAX_CHANNELS)
        self.idle_generation = 0
        self.discarded = False

    def is_alive(self) -> bool:
        if self.discarded:
            return False
        transport = self.client.get_transport()
        return bool(transport and transport.is_active())

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            # Already closed or half-open: closing is best-effort and the entry is gone either way.
            pass


def _daemon_timer(delay: float, action: Callable[[], None]) -> threading.Timer:
    timer = threading.Timer(delay, action)
    timer.daemon = True
    timer.start()
    return timer


class SSHConnectionPool:
    """Shares live logins between executors; see the module docstring."""

    def __init__(self, linger: float = LINGER_SECONDS, timer_factory: TimerFactory = _daemon_timer) -> None:
        self._linger = linger
        self._timer_factory = timer_factory
        self._lock = threading.Lock()
        self._entries: Dict[ConnectionKey, SharedConnection] = {}
        self._dial_locks: Dict[ConnectionKey, threading.Lock] = {}
        #: Logins actually dialed since this pool was made: "how many handshakes" as a
        #: number rather than an inference.
        self.dials = 0
        #: Acquires answered by a login already open.
        self.reuses = 0

    def acquire(self, key: ConnectionKey, dial: Callable[[], Any]) -> SharedConnection:
        """The live connection for `key`, dialed with `dial()` only if there is none.

        `dial` returns a connected paramiko-like client or raises; a failure
        leaves nothing in the pool.
        """
        with self._lock:
            dial_lock = self._dial_locks.setdefault(key, threading.Lock())
        with dial_lock:
            reused = self._take_live(key)
            if reused is not None:
                return reused
            entry = SharedConnection(key, dial())
            entry.holders = 1
            with self._lock:
                self._entries[key] = entry
                self.dials += 1
            return entry

    def release(self, entry: SharedConnection) -> None:
        """One holder is finished; the login closes after `linger` once nobody holds it."""
        with self._lock:
            entry.holders = max(0, entry.holders - 1)
            if entry.holders:
                return
            entry.idle_generation += 1
            generation = entry.idle_generation
            close_now = entry.discarded or self._linger <= 0
        if close_now:
            self._close_if_unused(entry, generation)
            return
        self._timer_factory(self._linger, lambda: self._close_if_unused(entry, generation))

    def discard(self, entry: SharedConnection) -> None:
        """This login is known dead: no later acquire may be handed it."""
        with self._lock:
            entry.discarded = True
            if self._entries.get(entry.key) is entry:
                del self._entries[entry.key]

    def close_all(self) -> None:
        """Close every pooled login now (shutdown and tests)."""
        with self._lock:
            entries = list(self._entries.values())
            self._entries.clear()
        for entry in entries:
            entry.discarded = True
            entry.close()

    def _take_live(self, key: ConnectionKey) -> SharedConnection | None:
        """Add a holder to the live login for `key`; None, with a dead one cleared away, if there is none."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.is_alive():
                entry.holders += 1
                entry.idle_generation += 1  # a pending idle close must not fire on a held login
                self.reuses += 1
                return entry
            del self._entries[key]
            entry.discarded = True
            unused = entry.holders == 0
        if unused:
            entry.close()
        return None

    def _close_if_unused(self, entry: SharedConnection, generation: int) -> None:
        with self._lock:
            if entry.holders or generation != entry.idle_generation:
                return
            if self._entries.get(entry.key) is entry:
                del self._entries[entry.key]
            entry.discarded = True
        entry.close()


#: The one pool every pooled executor in this process shares (as PROCESS_PACER is the one pacer).
PROCESS_POOL = SSHConnectionPool()

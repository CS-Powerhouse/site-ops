"""When an SSH connect is worth repeating, and how fast this process may start them.

Why this exists (11/16/2026 diagnosis): the shared host answered SSH slowly or
not at all for minutes at a time -- timeouts, `Connection reset`, `No existing
session` -- and every caller made ONE attempt, so one blip became a failed
Stage form check or a skipped checkout-order pass. Two parts:

- `is_transient` separates a blip (retry) from a refusal that repeating cannot
  fix (wrong credentials, a changed host key, a host the policy rejects).
- `ConnectionPacer` spaces connection STARTS to one host, so the backend's
  loops (checkout orders, key pages, sweeps) cannot open a burst of handshakes
  at the same instant. It limits the rate, never holds a lock across an attempt,
  so one hung host cannot queue the others behind it.

It cannot see other processes: a `manage.py check` run by a deploy has its own
pacer. Not established: that the host actually blocks by rate -- web requests to
the same host timed out in the same minutes, which reads as an overloaded host.
"""
from __future__ import annotations

import socket
import threading
import time
from typing import Callable, Dict, Tuple

import paramiko

#: Total tries per connect, the first included.
CONNECT_ATTEMPTS = 3
#: Seconds to wait before the 2nd and 3rd try.
RETRY_DELAYS = (3.0, 8.0)
#: Least gap between two connection starts to the same host from this process.
MIN_START_SPACING = 1.5

#: An SSHException is a blip only when it says the handshake was cut off.
_TRANSIENT_SSH_MESSAGES = (
    "no existing session",
    "error reading ssh protocol banner",
    "connection reset",
    "timed out",
    "eof",
)
#: Never repeated: the answer would be the same, and repeating hammers a host that said no.
_NEVER_RETRY = (
    paramiko.AuthenticationException,
    paramiko.BadHostKeyException,
    paramiko.PasswordRequiredException,
)


def is_transient(error: BaseException) -> bool:
    """True when trying the same connect again could succeed."""
    if isinstance(error, _NEVER_RETRY):
        return False
    if isinstance(error, paramiko.SSHException):
        text = str(error).lower()
        return any(marker in text for marker in _TRANSIENT_SSH_MESSAGES)
    return isinstance(error, (socket.timeout, TimeoutError, ConnectionError, EOFError,
                              socket.gaierror, OSError))


class ConnectionPacer:
    """Hands out start times at least `spacing` seconds apart per (host, port)."""

    def __init__(self, spacing: float = MIN_START_SPACING,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._spacing = spacing
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_start: Dict[Tuple[str, int], float] = {}

    def wait_turn(self, host: str, port: int) -> float:
        """Block until this connection may start; the seconds waited."""
        key = (host.lower(), int(port))
        with self._lock:
            now = self._clock()
            start = max(now, self._next_start.get(key, now))
            self._next_start[key] = start + self._spacing
        delay = start - now
        if delay > 0:
            self._sleep(delay)
        return max(delay, 0.0)


#: The one pacer every SSHExecutor in this process shares.
PROCESS_PACER = ConnectionPacer()

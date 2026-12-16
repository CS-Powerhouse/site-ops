"""The backend's listening socket, bound so that only one server can hold the port.

WHY. Waitress sets `SO_REUSEADDR` on every socket it listens on. On POSIX that
only lets a restart rebind past TIME_WAIT; on Windows it lets a second process
bind a port another process is already listening on. On 11/29/2026 that is what
happened: the watchdog's three-second `/health` probe found the backend slow,
launched a second one, and that second one bound the backend's port beside the first instead
of failing. Two backends then ran side by side for hours -- one serving requests
on code from 11/27, the other running the schedulers -- and a rotated API token
was ignored because the stale one kept answering.

So the socket is made here and handed to waitress: `SO_EXCLUSIVEADDRUSE` on
Windows, which no later `SO_REUSEADDR` can loosen (waitress's own attempt fails
and is swallowed by `wasyncore.set_reuse_addr`), and plain `SO_REUSEADDR` on
POSIX, where it means only what it should. A second server now fails to bind
and exits, which `ensure_running` reports as a failure rather than a start.
"""

from __future__ import annotations

import socket

#: Waitress's own default listen backlog.
LISTEN_BACKLOG = 1024


def exclusive_listener(host: str, port: int) -> socket.socket:
    """A bound, listening TCP socket no other process can share; raises OSError if the port is taken."""
    family, socktype, proto, _canon, address = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0]
    sock = socket.socket(family, socktype, proto)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(address)
        sock.listen(LISTEN_BACKLOG)
    except OSError:
        sock.close()
        raise
    return sock

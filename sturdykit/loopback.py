"""What counts as this machine, and the address of a local service.

Hand-written copies of "is this host this machine?" tend to differ slightly:
one misses the bracketed IPv6 form a `Host` header carries, another the
IPv4-mapped form a socket reports. One set here, accepting every spelling of the
same three hosts.
"""

from __future__ import annotations

#: The three hosts that are this machine, in their plain form.
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})

#: The host a local service is addressed by: an address, not a name, so no resolver is asked.
LOCAL_HOST = "127.0.0.1"

_IPV4_MAPPED = "::ffff:"


def is_loopback(host: str | None) -> bool:
    """Whether `host` names this machine.

    Accepts a hostname or address as a `Host` header, a URL or a socket gives
    it: any case, a bracketed IPv6 address (`[::1]`) and the IPv4-mapped form
    (`::ffff:127.0.0.1`). A port is not accepted; split it off first.
    """
    if not host:
        return False
    plain = host.strip().lower()
    if plain.startswith("[") and plain.endswith("]"):
        plain = plain[1:-1]
    plain = plain.removeprefix(_IPV4_MAPPED)
    return plain in LOOPBACK_HOSTS


def local_origin(port: int) -> str:
    """`http://127.0.0.1:<port>`: the origin of a service on this machine."""
    return f"http://{LOCAL_HOST}:{int(port)}"

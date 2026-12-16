"""One GET, timed phase by phase: DNS, TCP connect, TLS, first byte, total.

Why this exists (11/17/2026 diagnosis): Site Ops stored one number per request, so
a 3 s, 7 s or 13 s sample could not be told apart as a stalled TCP connect (a
dropped SYN is retried after 3 s, then 6 s more), a slow TLS handshake or a slow
server. A probe by hand showed the stall sits in the connect phase for the two
hits caught, but the stored history cannot say it for the other 30. This stores
the split with every sweep, so the next slow sample says which phase it was.

The `requests` library cannot report these without patching urllib3, so this
makes the request itself over a plain socket. It is a measurement beside the
graded samples (http_check.check_response_time_median), never in place of them:
it does not follow redirects, only reports the first answer's status.

The network is reached only through the three injected callables, so the
timing arithmetic and the failure phases are tested with fakes and a fake clock.
"""
from __future__ import annotations

import socket
import ssl
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

#: Most response bytes read after the first: the page is timed, not archived.
MAX_BODY_BYTES = 1_000_000
RECV_BYTES = 65536

Resolver = Callable[[str, int], list]
Connector = Callable[[Any, float], socket.socket]
TlsWrapper = Callable[[socket.socket, str], socket.socket]


@dataclass(frozen=True)
class PhaseTiming:
    """One timed GET. Each `*_ms` is that phase's own duration; None when the phase never finished."""

    url: str
    started_at: str
    ip: str | None = None
    status_code: int | None = None
    dns_ms: int | None = None
    connect_ms: int | None = None
    tls_ms: int | None = None
    first_byte_ms: int | None = None
    total_ms: int | None = None
    failed_phase: str | None = None
    error: str | None = None

    def as_record(self) -> dict[str, Any]:
        return asdict(self)


def resolve_address(host: str, port: int) -> list:
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


def connect_address(info: Any, timeout: float) -> socket.socket:
    family, socktype, proto, _canon, address = info
    sock = socket.socket(family, socktype, proto)
    sock.settimeout(timeout)
    try:
        sock.connect(address)
    except OSError:
        sock.close()
        raise
    return sock


def tls_wrapper(verify_tls: bool, timeout: float) -> TlsWrapper:
    context = ssl.create_default_context()
    if not verify_tls:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    def wrap(sock: socket.socket, host: str) -> socket.socket:
        sock.settimeout(timeout)
        return context.wrap_socket(sock, server_hostname=host)
    return wrap


class PhasedGetProbe:
    """Times one GET of a URL by phase; never raises for a network failure, records it."""

    def __init__(self, headers_for: Callable[[str], Mapping[str, str]], verify_tls: bool, timeout: float,
                 clock: Callable[[], float] = time.perf_counter,
                 resolver: Resolver = resolve_address, connector: Connector = connect_address,
                 tls: TlsWrapper | None = None) -> None:
        self._headers_for = headers_for
        self._timeout = timeout
        self._clock = clock
        self._resolver = resolver
        self._connector = connector
        self._tls = tls or tls_wrapper(verify_tls, timeout)

    def probe(self, url: str) -> PhaseTiming:
        parts = urlsplit(url)
        host = parts.hostname or ""
        secure = parts.scheme == "https"
        port = parts.port or (443 if secure else 80)
        record: dict[str, Any] = {"url": url, "started_at": datetime.now(timezone.utc).isoformat()}
        began = self._clock()
        phase = "dns"
        sock: socket.socket | None = None
        try:
            infos = self._resolver(host, port)
            mark = self._lap(record, "dns_ms", began)
            record["ip"] = infos[0][4][0]

            phase = "connect"
            sock = self._connect_first(infos)
            mark = self._lap(record, "connect_ms", mark)

            if secure:
                phase = "tls"
                sock = self._tls(sock, host)
                mark = self._lap(record, "tls_ms", mark)

            phase = "request"
            sock.sendall(self._request_bytes(parts, url))
            phase = "first byte"
            first = sock.recv(RECV_BYTES)
            if not first:
                raise ConnectionError("the server closed the connection without answering")
            self._lap(record, "first_byte_ms", mark)
            record["status_code"] = self._status_of(first)

            phase = "body"
            self._drain(sock, len(first))
        except (OSError, UnicodeError) as exc:  # timeouts, TLS errors and DNS failures are all OSErrors
            record["failed_phase"] = phase
            record["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if sock is not None:
                sock.close()
        record["total_ms"] = self._ms(self._clock() - began)
        return PhaseTiming(**record)

    def _connect_first(self, infos: list) -> socket.socket:
        """The first address that accepts a connection; the last refusal is raised if none does."""
        last: OSError | None = None
        for info in infos:
            try:
                return self._connector(info, self._timeout)
            except OSError as exc:
                last = exc
        raise last if last is not None else ConnectionError("the name resolved to no address")

    def _drain(self, sock: socket.socket, already_read: int) -> None:
        read = already_read
        while read < MAX_BODY_BYTES:
            chunk = sock.recv(RECV_BYTES)
            if not chunk:
                return
            read += len(chunk)

    def _request_bytes(self, parts: Any, url: str) -> bytes:
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        headers = {"Host": parts.netloc, "Accept": "*/*", "Accept-Encoding": "identity",
                   "Connection": "close", **self._headers_for(url)}
        lines = [f"GET {path} HTTP/1.1", *(f"{name}: {value}" for name, value in headers.items()), "", ""]
        return "\r\n".join(lines).encode("ascii", errors="replace")

    @staticmethod
    def _status_of(first_bytes: bytes) -> int | None:
        line = first_bytes.split(b"\r\n", 1)[0].decode("ascii", errors="replace").split()
        return int(line[1]) if len(line) > 1 and line[1].isdigit() else None

    def _lap(self, record: dict[str, Any], field: str, since: float) -> float:
        """Record the time from `since` to now as `field`, and return now."""
        now = self._clock()
        record[field] = self._ms(now - since)
        return now

    @staticmethod
    def _ms(seconds: float) -> int:
        return int(round(seconds * 1000))

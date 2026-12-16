"""Whether this machine's own internet connection is fit to judge the sites by.

WHY THIS EXISTS. On 11/11/2026 this machine's Wi-Fi lost most packets -- 66-80%
even to its own router -- for hours. Every sweep run through it reported sound
sites as unreachable, timing out and carrying stray PHP, and the last of those
results then stood on the dashboard for the six hours until the next sweep. A
check of a site says nothing about the site when the connection it travels over
is failing on this end.

So before a sweep (and before a sweep's re-checks) the sweep asks this module
first. It opens a few plain TCP connections to two large, independent anycast
services that are not the sites and not their host. When most of those fail or
crawl, the fault is here, and the sweep waits rather than recording it as the
sites'. Two independent services, so one of them having a bad minute is not
mistaken for this machine having one.

Only connections are opened -- nothing is sent, nothing is fetched -- and no
site, account or credential is involved.

`NETWORK_PROBE_TARGETS` in the environment (`config/.env`) names other
targets, `host:port` pairs separated by commas (the port defaults to 443), for
a network that blocks the two below; `off` opens no connection at all, so a
sweep never waits for the line and a connection fault reads as the sites'.
"""

from __future__ import annotations

import os
import socket
import statistics
import time
from dataclasses import dataclass
from typing import Callable, List, Mapping, Optional, Sequence, Tuple

from src.logging.logger import logger

#: Two independent anycast resolvers' HTTPS ports: reachable from anywhere a
#: site is, and owned by neither the sites nor their host.
PROBE_TARGETS: Tuple[Tuple[str, int], ...] = (("1.1.1.1", 443), ("8.8.8.8", 443))
TARGETS_ENV = "NETWORK_PROBE_TARGETS"
DEFAULT_PORT = 443
ATTEMPTS_PER_TARGET = 3
CONNECT_TIMEOUT_SECONDS = 3.0
#: A healthy line opens these in tens of milliseconds. A connection that needed
#: its first packet resent takes about a second, so a median past this means
#: packets are being lost on the way.
SLOW_MEDIAN_SECONDS = 1.0
#: At least this share of attempts must connect.
MIN_SUCCESS_SHARE = 0.8

Connector = Callable[[Tuple[str, int], float], None]


def parse_targets(value: str) -> Tuple[Tuple[str, int], ...]:
    """`host[:port],host[:port]` as targets; `off` as none. Raises ValueError
    naming the entry it cannot read."""
    if value.strip().lower() == "off":
        return ()
    targets = []
    for entry in (part.strip() for part in value.split(",")):
        if not entry:
            continue
        host, _, port = entry.rpartition(":") if ":" in entry else (entry, "", "")
        host = host.strip("[]").strip()
        try:
            number = int(port) if port else DEFAULT_PORT
        except ValueError:
            raise ValueError(f"{TARGETS_ENV}: '{entry}' has a port that is not a number") from None
        if not host or not 0 < number < 65536:
            raise ValueError(f"{TARGETS_ENV}: '{entry}' is not host:port")
        targets.append((host, number))
    if not targets:
        raise ValueError(f"{TARGETS_ENV} names no target; write 'off' to turn the probe off")
    return tuple(targets)


def configured_targets(environ: Mapping[str, str] = os.environ) -> Tuple[Tuple[str, int], ...]:
    """The targets `NETWORK_PROBE_TARGETS` names, or the two built in. A value
    it cannot read is logged and the built-in pair used, so a typo cannot stop
    the sweep."""
    value = environ.get(TARGETS_ENV)
    if value is None or not value.strip():
        return PROBE_TARGETS
    try:
        return parse_targets(value)
    except ValueError as problem:
        logger.error(f"{problem}; using {', '.join(f'{h}:{p}' for h, p in PROBE_TARGETS)} instead.")
        return PROBE_TARGETS


def open_connection(target: Tuple[str, int], timeout: float) -> None:
    """Open and close one TCP connection; raises OSError when it cannot."""
    with socket.create_connection(target, timeout=timeout):
        pass


@dataclass(frozen=True)
class NetworkVerdict:
    healthy: bool
    attempts: int
    connected: int
    median_seconds: Optional[float]

    @property
    def summary(self) -> str:
        median = f"{self.median_seconds:.2f}s" if self.median_seconds is not None else "n/a"
        return f"{self.connected}/{self.attempts} test connections opened, median {median}"


class NetworkHealth:
    """Probes this machine's connection; `connect` is injectable for tests."""

    def __init__(self, connect: Connector = open_connection,
                 targets: Optional[Sequence[Tuple[str, int]]] = None,
                 clock: Callable[[], float] = time.perf_counter) -> None:
        self._connect = connect
        self._targets = configured_targets() if targets is None else tuple(targets)
        self._clock = clock

    @property
    def targets(self) -> Tuple[Tuple[str, int], ...]:
        return self._targets

    def probe(self) -> NetworkVerdict:
        if not self._targets:
            # Turned off: nothing is opened, and the line is taken as sound.
            return NetworkVerdict(True, 0, 0, None)
        times: List[float] = []
        attempts = 0
        for target in self._targets:
            for _ in range(ATTEMPTS_PER_TARGET):
                attempts += 1
                started = self._clock()
                try:
                    self._connect(target, CONNECT_TIMEOUT_SECONDS)
                except OSError:
                    continue
                times.append(self._clock() - started)
        median = statistics.median(times) if times else None
        healthy = (attempts > 0 and len(times) / attempts >= MIN_SUCCESS_SHARE
                   and median is not None and median <= SLOW_MEDIAN_SECONDS)
        return NetworkVerdict(healthy, attempts, len(times), median)


def network_health() -> NetworkHealth:
    return NetworkHealth()


def wait_for_network(health: NetworkHealth, pause_seconds: int, max_waits: int,
                     sleep: Callable[[float], None], purpose: str) -> NetworkVerdict:
    """Probe, and while this machine's connection is failing wait `pause_seconds`
    and probe again, at most `max_waits` times. The last verdict either way --
    a caller that gave up waiting still knows the network was bad."""
    verdict = health.probe()
    waits = 0
    while not verdict.healthy and waits < max_waits:
        logger.warning(
            f"This machine's internet connection is failing ({verdict.summary}); "
            f"{purpose} waits {pause_seconds // 60} minutes rather than blaming the sites."
        )
        sleep(pause_seconds)
        waits += 1
        verdict = health.probe()
    return verdict

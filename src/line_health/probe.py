"""Measures this machine's line at two hops: its own router, then the internet.

Two hops so a failure can be placed. Losing connections to the router means
the Wi-Fi, cable or router (11/22/2026: 56% to the router itself). The router
answering while the internet does not means the provider or further. The
internet hop is `NetworkHealth`'s own probe (two anycast services); the router
hop is the same probe aimed at the gateway's web ports, where a refusal still
counts as an answer, because a router that says "nothing here" has proved the
link to it works.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timezone

from src.health.network_health import Connector, NetworkHealth, open_connection
from src.line_health.gateway import DefaultGatewayReader, GatewayNotMeasurable, GatewayUnknown
from src.line_health.sample import LineSample, RouterHop

#: Home routers serve their admin page here. Not 22: the router here drops it
#: silently (11/22/2026), which would read as loss on a sound link.
ROUTER_PORTS = (80, 443)

logger = logging.getLogger(__name__)

HealthFactory = Callable[[tuple[tuple[str, int], ...]], NetworkHealth]


def answering(connect: Connector) -> Connector:
    """`connect`, except that a refused connection counts as reached."""

    def reach(target: tuple[str, int], timeout: float) -> None:
        try:
            connect(target, timeout)
        except ConnectionRefusedError:
            return

    return reach


def router_health(targets: tuple[tuple[str, int], ...]) -> NetworkHealth:
    return NetworkHealth(connect=answering(open_connection), targets=targets)


class LineProbe:
    """Takes one `LineSample`; never raises for a failing line, only records it."""

    def __init__(self, internet: NetworkHealth | None = None,
                 gateway: DefaultGatewayReader | None = None,
                 router: HealthFactory = router_health,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._internet = internet or NetworkHealth()
        self._gateway = gateway or DefaultGatewayReader()
        self._router = router
        self._clock = clock
        #: Logged when it changes, not every minute it stays the same.
        self._gateway_problem: str | None = None

    def sample(self) -> LineSample:
        sampled_at = self._clock()
        router = self._router_hop()
        return LineSample(sampled_at=sampled_at, internet=self._internet.probe(), router=router)

    def _router_hop(self) -> RouterHop | None:
        try:
            address = self._gateway.read()
        except GatewayUnknown as unknown:
            if str(unknown) != self._gateway_problem:
                log = logger.debug if isinstance(unknown, GatewayNotMeasurable) else logger.warning
                log("line probe cannot measure the router hop: %s", unknown)
            self._gateway_problem = str(unknown)
            return None
        self._gateway_problem = None
        targets = tuple((address, port) for port in ROUTER_PORTS)
        return RouterHop(address=address, verdict=self._router(targets).probe())

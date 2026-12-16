"""One measurement of this machine's line, and which hop it blames."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from src.health.network_health import NetworkVerdict


class LineState(Enum):
    """Where a sample found the line failing, nearest hop first."""

    SOUND = "sound"
    #: This PC could not reliably reach its own router: Wi-Fi, cable or the router itself.
    LOCAL_LINK = "local_link"
    #: The router answered, the internet did not: the ISP or something past it.
    BEYOND_ROUTER = "beyond_router"
    #: The internet did not answer and the router could not be measured, so the hop is unknown.
    UNPLACED = "unplaced"

    @property
    def is_failing(self) -> bool:
        return self is not LineState.SOUND

    @property
    def where(self) -> str:
        """Plain words for the hop, for a person reading a failed deploy."""
        return _WHERE[self]


_WHERE = {
    LineState.SOUND: "nowhere",
    LineState.LOCAL_LINK: "between this PC and its own router (Wi-Fi, cable or router)",
    LineState.BEYOND_ROUTER: "past the router (the internet provider or further)",
    LineState.UNPLACED: "somewhere on this machine's line (the router could not be measured)",
}


@dataclass(frozen=True)
class RouterHop:
    """The first hop: the router's address and how connections to it went."""

    address: str
    verdict: NetworkVerdict


@dataclass(frozen=True)
class LineSample:
    """Both hops measured at one moment. `router` is None only when no default gateway was found."""

    sampled_at: datetime
    internet: NetworkVerdict
    router: RouterHop | None = None

    @property
    def state(self) -> LineState:
        if self.router is not None and not self.router.verdict.healthy:
            return LineState.LOCAL_LINK
        if self.internet.healthy:
            return LineState.SOUND
        return LineState.BEYOND_ROUTER if self.router is not None else LineState.UNPLACED

    @property
    def summary(self) -> str:
        router = (f"router {self.router.address}: {self.router.verdict.summary}"
                  if self.router is not None else "router not measured")
        return f"{router}; internet: {self.internet.summary}"

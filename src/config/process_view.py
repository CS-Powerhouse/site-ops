"""Where a person sees, and ends, what is running on this machine -- when this edition has such a place.

This app does not list or end processes itself. The estate edition's
header links to a program that does; the public edition has none, so it shows
no link.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from src.config.edition import Edition
from src.config.estate_hook import EstateHook


@dataclass(frozen=True)
class ProcessView:
    """The program that lists what is running, and the address of that list."""

    name: str
    url: str


def _no_process_view() -> None:
    return None


#: Named rather than imported, so the public edition never loads the estate's.
_PROCESS_VIEWS: Mapping[Edition, Callable[[], ProcessView | None]] = MappingProxyType({
    Edition.ESTATE: EstateHook("src.config.estate_process_view", "hub_process_view"),
    Edition.PUBLIC: _no_process_view,
})


def process_view(edition: Edition | None = None) -> ProcessView | None:
    """This edition's process view, or None when it has none."""
    return _PROCESS_VIEWS[edition or Edition.from_environment()]()

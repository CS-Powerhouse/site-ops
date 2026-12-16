"""Which port each of Site Ops' own servers answers on, for the edition running.

THE ESTATE EDITION READS THE ESTATE'S PORT REGISTRY, never a typed number.
The port registry decides every port on this machine and publishes the result
(ESTATE_LAYOUT.md, "Ports"); `estate_ports.EstatePortRegistry` reads it through
the shared toolkit, loaded by name so the public edition never imports it. Before this
module the backend's port was typed five times and the health dashboard's
once, so a reassignment in the registry would have left this app binding,
probing and relaunching on the old number.

NO GUESSED FALLBACK in the estate. When the assignments cannot be read, or
name no port for the service, this raises `ServicePortUnknown` with the
reason, as `port_of` itself does: a guessed port is how a probe ends up
trusting somebody else's server.

THE PUBLIC EDITION has no registry, so it uses fixed defaults
(`PublicDefaultPorts`). They sit outside both of the estate's bands, so the
shipped tree carries no estate port (the public-edition rule, the
scrub gate), and keep the estate's last two digits so the pairing still reads.

In both editions each command that takes `--port` honors it
(`port_or_registry`). Resolved at each use, never at import: a verb that never
needs a port (every CLI verb but three) must not fail because the registry is
missing.
"""
from __future__ import annotations

import enum
from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import ClassVar, Protocol

from src.config.edition import Edition
from src.config.estate_hook import EstateHook

PROJECT = "site-ops"


class SiteOpsServer(enum.Enum):
    """A server this repository runs, named as the port registry names it."""

    BACKEND = "backend"
    HEALTH_DASHBOARD = "health-dashboard"
    #: The frontend's Vite dev server, which asks `manage.py ports` for its port and the backend's.
    DEV_SERVER = "dev-server"
    #: The throwaway MySQL `portal-db` starts for rehearsing the portal; a container, not a server of this app
    #: (`manage.py ports` leaves it out: nothing reads it there).
    PORTAL_DB = "portal-db"


class ServicePortUnknown(RuntimeError):
    """No port is known for one of Site Ops' servers."""


class PortSource(Protocol):
    """Where one edition's server ports come from."""

    def port_for(self, server: SiteOpsServer) -> int: ...


class PublicDefaultPorts:
    """The public edition's fixed ports, outside both of the estate's port bands."""

    PORTS: ClassVar[Mapping[SiteOpsServer, int]] = MappingProxyType({
        SiteOpsServer.BACKEND: 8710,
        SiteOpsServer.HEALTH_DASHBOARD: 8716,
        SiteOpsServer.DEV_SERVER: 8714,
        SiteOpsServer.PORTAL_DB: 8718,
    })

    def port_for(self, server: SiteOpsServer) -> int:
        return self.PORTS[server]


#: Each edition's port source. The estate's is `src/config/estate_ports.py`, named rather than imported.
_PORT_SOURCES: Mapping[Edition, Callable[[], PortSource]] = MappingProxyType({
    Edition.ESTATE: EstateHook("src.config.estate_ports", "EstatePortRegistry"),
    Edition.PUBLIC: PublicDefaultPorts,
})


def port_source(edition: Edition | None = None) -> PortSource:
    """The port source for `edition`, or for the edition SITE_OPS_EDITION names."""
    return _PORT_SOURCES[edition or Edition.from_environment()]()


def port_for(server: SiteOpsServer) -> int:
    """This edition's port for `server`. In the estate, raises ServicePortUnknown rather than guess."""
    return port_source().port_for(server)


def port_or_registry(port: int | None, server: SiteOpsServer) -> int:
    """`port` when the caller named one, else this edition's."""
    return port if port is not None else port_for(server)

"""The `ports` verb: this edition's port for each of Site Ops' own servers, as JSON.

    python manage.py ports
    {"backend": 8710, "dev-server": 8714, "health-dashboard": 8716}

The frontend's Vite dev server runs this before it starts
(`frontend/config/serverPorts.js`), so its own port and the backend it proxies
`/api` to come from the same place as the Python servers' ports
(`src/config/service_ports.py`): the port registry in the estate, the fixed
public defaults elsewhere. Without it the Vite config typed both numbers, and
the shipped tree carried two estate ports.

Prints one JSON object on stdout and nothing else. Exit 0 printed; 1 a port is
not known (the estate's registry unreadable or missing a row), with the reason
on stderr -- never a guessed number, for the reason `service_ports` gives.
"""
from __future__ import annotations

import argparse
import json
import sys

from src.cli.commands import BaseCommand
from src.config.service_ports import (
    PortSource,
    ServicePortUnknown,
    SiteOpsServer,
    port_source,
)

PORT_UNKNOWN = 1


class PortsCommand(BaseCommand):
    """Print every Site Ops server's port for the edition running; see the module docstring."""

    def __init__(self, source: PortSource | None = None) -> None:
        self._source = source

    def execute(self, args: argparse.Namespace) -> int:
        source = self._source or port_source()
        try:
            ports = {server.value: source.port_for(server) for server in SiteOpsServer if server is not SiteOpsServer.PORTAL_DB}
        except ServicePortUnknown as error:
            print(error, file=sys.stderr)
            return PORT_UNKNOWN
        print(json.dumps(ports, sort_keys=True))
        return 0

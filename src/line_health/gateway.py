"""Finds this machine's router: the gateway of its default IPv4 route.

Read each time it is asked, so a laptop that moves between networks is
measured against the router it is on now: on Windows from its own `route
print`, run through `ProgramRunner` because subprocess lives in src/execution/
(AGENTS.md, "Subprocess and paramiko stay in src/execution/"); on Linux from
the kernel's `/proc/net/route`. Anywhere else (macOS) the router hop is not
measured, which is `GatewayNotMeasurable`, a fact about the machine rather
than a fault: a public install on Linux printed a `route print` failure on
every check until 11/27/2026.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import struct
from pathlib import Path

from src.execution.programs import ProgramRunner

#: `route print -4 0.0.0.0` lists only the default routes.
ROUTE_ARGUMENTS = ("print", "-4", "0.0.0.0")
ROUTE_TIMEOUT_SECONDS = 10

#: "0.0.0.0  0.0.0.0  192.168.22.1  192.168.22.52  30": destination, mask, gateway, interface, metric.
_DEFAULT_ROUTE = re.compile(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\S+)\s+\S+\s+(\d+)\s*$")


#: Linux's routing table: one route per line after the header, hex fields.
LINUX_ROUTE_TABLE = Path("/proc/net/route")
#: RTF_UP | RTF_GATEWAY: a route in use that goes through a router.
_ROUTE_THROUGH_GATEWAY = 0x0003


class GatewayUnknown(RuntimeError):
    """No default route with a gateway address, or `route` itself could not run."""


class GatewayNotMeasurable(GatewayUnknown):
    """This kind of machine offers no way to read the gateway here; not worth a warning."""


def default_gateway_in(route_output: str) -> str:
    """The gateway of the lowest-metric default route in `route print` output.

    A route whose gateway is not an address ("On-link", as a VPN adapter lists
    it) has no router to measure and is skipped.
    """
    candidates: list[tuple[int, str]] = []
    for line in route_output.splitlines():
        match = _DEFAULT_ROUTE.match(line)
        if match is None:
            continue
        gateway, metric = match.group(1), int(match.group(2))
        try:
            ipaddress.IPv4Address(gateway)
        except ValueError:
            continue
        candidates.append((metric, gateway))
    if not candidates:
        raise GatewayUnknown("no default IPv4 route with a gateway address in `route print`")
    return min(candidates)[1]


def default_gateway_in_linux_table(table: str) -> str:
    """The gateway of the lowest-metric default route in `/proc/net/route`'s text."""
    candidates: list[tuple[int, str]] = []
    for line in table.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 7 or fields[1] != "00000000":
            continue
        try:
            flags, metric = int(fields[3], 16), int(fields[6])
            gateway = socket.inet_ntoa(struct.pack("<L", int(fields[2], 16)))
        except (ValueError, struct.error):
            continue
        if flags & _ROUTE_THROUGH_GATEWAY == _ROUTE_THROUGH_GATEWAY and gateway != "0.0.0.0":
            candidates.append((metric, gateway))
    if not candidates:
        raise GatewayUnknown("no default IPv4 route with a gateway address in /proc/net/route")
    return min(candidates)[1]


class DefaultGatewayReader:
    """Asks this machine for its current default gateway."""

    def __init__(self, runner: ProgramRunner | None = None, *, is_windows: bool | None = None,
                 linux_table: Path = LINUX_ROUTE_TABLE) -> None:
        self._runner = runner or ProgramRunner("route")
        self._is_windows = os.name == "nt" if is_windows is None else is_windows
        self._linux_table = linux_table

    def read(self) -> str:
        if not self._is_windows:
            return self._read_linux_table()
        result = self._runner.run(ROUTE_ARGUMENTS, timeout=ROUTE_TIMEOUT_SECONDS)
        if not result.success:
            raise GatewayUnknown(f"`route print` failed: {(result.stderr or result.stdout).strip()[:200]}")
        return default_gateway_in(result.stdout)

    def _read_linux_table(self) -> str:
        try:
            table = self._linux_table.read_text(encoding="ascii", errors="replace")
        except FileNotFoundError:
            raise GatewayNotMeasurable("this machine has no route table to read the router from") from None
        except OSError as unreadable:
            raise GatewayUnknown(f"{self._linux_table} could not be read: {unreadable}") from None
        return default_gateway_in_linux_table(table)

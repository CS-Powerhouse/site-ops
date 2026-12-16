"""Runs one site's checks in a few lanes at once, each lane in its own order.

WHY LANES, NOT ONE POOL. The checks fall into groups that must not overlap
inside themselves, and nothing is shared between groups:

- every check handed the site's connection shares one paramiko client, whose
  lazy connect and reconnect-on-failure are not thread-safe
  (src/execution/ssh.py), so those run one after another (SERVER);
- the headless browser is one-at-a-time process-wide already
  (http_check._PLAYWRIGHT_LOCK), and it is the slowest single step (BROWSER);
- the plain HTTP, DNS and vendor-API reads hold nothing but their own request
  (WEB);
- the reads of this machine -- a checkout's git status, which costs 6-14 s on
  this PC's disk -- touch no site at all (LOCAL).

What the groups do share is the admin state, whose every writer goes through
`update_admin_data`'s locks (AGENTS.md), and the database engine, which is
thread-safe. So each lane runs serially on its own thread and the lanes run
together: a site's run takes as long as its slowest lane, not the sum of every
check (measured 11/09/2026: 44-85 s a site serially, the browser alone 17-45 s).

The pool is bounded by the number of lanes -- four threads at most -- so the
extra load on a site's host is one more request in flight from each of the WEB
and SERVER lanes beside the browser's page, not a burst.
"""
from __future__ import annotations

import enum
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List

Result = Dict[str, Any]


class Lane(enum.Enum):
    """Which group a check runs in; see the module docstring for why each exists."""

    BROWSER = "browser"
    SERVER = "server"
    WEB = "web"
    LOCAL = "local"


@dataclass(frozen=True)
class LaneCheck:
    """One check in a lane: the key its result is stored under, and how to run it."""

    key: str
    lane: Lane
    run: Callable[[], Any]


class CheckLanes:
    """Runs a set of checks, one thread per lane, and returns their results by key.

    A check's own failure is its guard's business (the manager's `_guarded`
    turns a raise into a "could not run" result); anything a check lets escape
    is re-raised here once every lane has finished, exactly as the serial run
    let it end the report.
    """

    def run(self, checks: Iterable[LaneCheck]) -> Dict[str, Any]:
        lanes: Dict[Lane, List[LaneCheck]] = {}
        for check in checks:
            lanes.setdefault(check.lane, []).append(check)
        if not lanes:
            return {}
        with ThreadPoolExecutor(max_workers=len(lanes), thread_name_prefix="health-lane") as pool:
            futures = [pool.submit(self._run_lane, lane_checks) for lane_checks in lanes.values()]
            results: Dict[str, Any] = {}
            for future in futures:
                results.update(future.result())
        return results

    @staticmethod
    def _run_lane(checks: List[LaneCheck]) -> Dict[str, Any]:
        return {check.key: check.run() for check in checks}

"""A check run on a timer inside the backend, every few minutes between sweeps.

Shared by the key-page check (src/health/key_page_scheduler.py) and the
checkout-order check (src/health/checkout_order_scheduler.py). Same three
reasons to decline as the crawler census's scheduler: the switch is off, this
is the health-dashboard process (which must never alert a second time for what
the backend already watches), or this is Flask's reloader monitor rather than
its worker. Its last run is readable from `/api/system/status`, so a stopped
loop is not a quiet one.
"""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from src.api.busy_registry import busy_registry
from src.config.job_switch import JobSwitch
from src.logging.logger import logger
from src.display.counts import counted

#: After the backend has settled, and well before the sweep's own start.
STARTUP_DELAY_SECONDS = 60


@dataclass(frozen=True)
class PeriodicCheck:
    """What one timed check is called, and the environment that switches and paces it."""

    label: str
    switch_env: str
    interval_env: str
    thread_name: str
    default_minutes: int = 15
    #: True when every pass needs the estate, so the public edition never starts it.
    estate_only: bool = False

    @property
    def switch(self) -> JobSwitch:
        return JobSwitch(self.switch_env, self.estate_only)

    def interval_seconds(self) -> int:
        raw = os.environ.get(self.interval_env, "")
        try:
            minutes = int(raw) if raw else self.default_minutes
        except ValueError:
            logger.warning(f"{self.interval_env} is not a number ({raw!r}); using {self.default_minutes}.")
            minutes = self.default_minutes
        return max(minutes, 1) * 60


class PeriodicCheckScheduler:
    """A daemon loop that runs one pass per interval and remembers how the last went.

    `run` returns each site's report; a site whose report carries
    `status_reasons` is named as failing in the recorded outcome.
    """

    def __init__(self, check: PeriodicCheck, run: Callable[[], Mapping[str, Any]],
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._check = check
        self._run = run
        self._sleep = sleep
        self._lock = threading.Lock()
        self._running = False
        self._reason = "not started"
        self._last: dict[str, str] | None = None

    def state(self) -> dict[str, Any]:
        with self._lock:
            return {"running": self._running, "reason": self._reason, "last_run": self._last}

    def run_once(self) -> dict[str, str]:
        """One pass, recorded as checked / could-not-run. Never raises."""
        try:
            with busy_registry.working(self._check.thread_name):
                reports = self._run()
            failing = sorted(site for site, report in reports.items() if report.get("status_reasons"))
            detail = f"{counted(len(reports), 'site')} checked" + (f"; failing on {', '.join(failing)}" if failing else "")
            record = {"finished_at": _now(), "outcome": "checked", "detail": detail}
        except Exception as exc:  # the loop must survive anything one pass does
            logger.error(f"{self._check.label} could not run: {exc}", exc_info=True)
            record = {"finished_at": _now(), "outcome": "could not run", "detail": f"{exc.__class__.__name__}: {exc}"}
        with self._lock:
            self._last = record
        return record

    def start(self, debug: bool = False) -> bool:
        """Start the loop in this process, or say in `state()` why not."""
        reason = self._check.switch.declined_reason()
        if reason:
            return self._decline(reason)
        if os.environ.get("APP_MODE") == "health-dashboard":
            return self._decline(f"the backend process runs the {self._check.label.lower()}, not the health dashboard")
        if debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
            return False
        threading.Thread(target=self._loop, name=self._check.thread_name, daemon=True).start()
        with self._lock:
            self._running, self._reason = True, "running"
        logger.info(f"{self._check.label} every {self._check.interval_seconds() // 60} minutes.")
        return True

    def _decline(self, reason: str) -> bool:
        with self._lock:
            self._running, self._reason = False, reason
        logger.info(f"{self._check.label} not scheduled: {reason}")
        return False

    def _loop(self) -> None:
        self._sleep(STARTUP_DELAY_SECONDS)
        while True:
            self.run_once()
            self._sleep(self._check.interval_seconds())


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

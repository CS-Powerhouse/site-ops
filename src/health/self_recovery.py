"""Restarting the backend on its own when the browser probe is stuck, not the site.

WHY THIS EXISTS. On 2026-09-14, a burst of concurrent checks corrupted
Playwright's driver inside this process (see `_PLAYWRIGHT_LOCK` in
`http_check.py`, added the same day this module was). Once that happens the
driver does not recover -- only a process restart does -- so every browser
check failed identically for the next ~44 hours, across every site, on every
sweep, until the operator noticed the dashboard and restarted the process by hand.
`http_check.py` had already done its job: each failure was reported as a
DEGRADED notice, never as a false outage. What was missing was anything
noticing that it was the *same* notice, sweep after sweep -- the signature of
a stuck process, not a stuck site.

WHY THE SIGNAL IS "EVERY SITE, SAME SWEEP" AND NOT "OVERALL_STATUS DEGRADED".
A real site fault -- a broken image, an expiring certificate, a slow response
-- also reads as degraded, and must never trigger a restart; restarting would
do nothing for that site and would needlessly drop every in-flight request on
the floor. What is specific to a stuck driver is `http_check.py`'s
`probe_error` -- set only when the browser could not even launch -- appearing
on every site the sweep actually ran. A per-site fault has no way to produce
that: five different domains failing at the identical step for the identical
reason on the identical run is not five coincidences.

WHY A RESTART IS SAFE TO DO UNPROMPTED. This mirrors exactly what
`manage.py runserver` already does every time the operator re-runs it by hand --
launch a fresh backend, which (in the estate; a public one waits for the
port instead) kills whatever still holds the port
(`RunServerCommand._kill_process_on_port`) before binding. Nothing here
invents a new way to restart the app; it only decides *when* to do the thing
the operator was already doing manually.
"""

from __future__ import annotations

import os
from typing import Any, Dict

from src.api.ensure_running import DEFAULT_HOST, LaunchInProgress, ensure_browser, launch_detached, launch_lock
from src.config.service_ports import SiteOpsServer, port_or_registry
from src.logging.logger import logger
from src.display.counts import counted

#: How many consecutive sweeps must be fully stuck before this restarts the
#: process. Override with HEALTH_SWEEP_STUCK_THRESHOLD. Two, not one: a
#: single fully-stuck sweep could still be a genuine one-off (a Windows
#: update, an antivirus scan holding every core) that would have cleared on
#: its own by the next sweep, and a restart is not free -- it drops whatever
#: this process was doing mid-flight.
_DEFAULT_THRESHOLD = 2

#: How long a restart waits for another launch in progress before giving up.
LAUNCH_LOCK_WAIT_SECONDS = 5


def _threshold() -> int:
    raw = os.environ.get("HEALTH_SWEEP_STUCK_THRESHOLD")
    if not raw:
        return _DEFAULT_THRESHOLD
    try:
        value = int(raw)
    except ValueError:
        logger.warning(
            f"HEALTH_SWEEP_STUCK_THRESHOLD is not a number ({raw!r}); "
            f"falling back to {_DEFAULT_THRESHOLD}."
        )
        return _DEFAULT_THRESHOLD
    if value <= 0:
        logger.warning(
            f"HEALTH_SWEEP_STUCK_THRESHOLD must be positive (got {value}); "
            f"falling back to {_DEFAULT_THRESHOLD}."
        )
        return _DEFAULT_THRESHOLD
    return value


class StuckSweepRecovery:
    """Counts consecutive fully-stuck sweeps and restarts the backend at the threshold.

    One instance lives for the life of the sweep loop (`scheduler.py`'s
    `_run_sweep_loop`), holding the only state that matters: how many sweeps
    in a row came back fully stuck. Any sweep that is not fully stuck --
    including one where nothing ran at all -- resets the count, so a single
    clean sweep is enough to stand down.
    """

    def __init__(self, project_root: str, host: str = DEFAULT_HOST, port: int | None = None):
        self._project_root = project_root
        self._host = host
        self._port = port
        self._consecutive_stuck = 0

    def observe(self, sweep: Dict[str, Any]) -> bool:
        """Record one sweep's outcome. Restarts and returns True at the threshold."""
        if self._is_fully_stuck(sweep):
            self._consecutive_stuck += 1
        else:
            self._consecutive_stuck = 0

        if self._consecutive_stuck < _threshold():
            return False

        logger.error(
            "Health sweep's browser probe has failed to launch on every site "
            f"for {counted(self._consecutive_stuck, 'consecutive sweep')} -- restarting the backend."
        )
        restarted = self._restart()
        if not restarted:
            # Stay up and try again at the next sweep rather than every minute.
            self._consecutive_stuck = 0
        return restarted

    @staticmethod
    def _is_fully_stuck(sweep: Dict[str, Any]) -> bool:
        # Imported here, not at module scope: this module is imported by
        # scheduler.py, so importing scheduler back at load time would be
        # circular. By the time a sweep exists to observe, scheduler.py has
        # already finished importing this module, so the import below just
        # looks up the already-loaded module -- see scheduler.py's own note
        # on why its heavier imports are deferred the same way.
        from src.health.scheduler import RAN

        ran = [result for result in sweep.get("sites", {}).values() if result.get("outcome") == RAN]
        return bool(ran) and all(result.get("probe_error") for result in ran)

    def _restart(self) -> bool:
        """Launch a successor and, only once it is on its way, exit. True when this process exits.

        The new process is checked first, in this process: the unit tier
        (`runserver` refuses to start when it fails, which would have left no
        backend at all after the exit below) and the browser (a missing
        Chromium restarts, fails the same probe and restarts again, forever).
        If either fails, or another launch is in progress, this process stays up.
        """
        port = port_or_registry(self._port, SiteOpsServer.BACKEND)
        try:
            with launch_lock(LAUNCH_LOCK_WAIT_SECONDS):
                from src.predeploy import gate as predeploy
                try:
                    predeploy.predeploy_gate().require("self-recovery")
                except predeploy.PredeployRefused as refused:
                    logger.error(f"Self-recovery restart skipped, staying up: {refused}")
                    return False
                if not ensure_browser(self._project_root):
                    logger.error("Self-recovery restart skipped, staying up: the headless browser could not be installed.")
                    return False
                launch_detached(self._project_root, self._host, port)
        except LaunchInProgress as e:
            logger.warning(f"Self-recovery restart skipped, staying up: {e}")
            return False
        except OSError as e:
            logger.error(f"Self-recovery could not launch the backend, staying up: {e}")
            return False
        # The successor waits for the port (`--no-takeover`) and this process
        # frees it by exiting, so two sweepers never overlap
        # (scheduler.py's "ONE SWEEPER PER MACHINE"). os._exit, not sys.exit:
        # this runs on the sweep's daemon thread.
        os._exit(0)
        return True

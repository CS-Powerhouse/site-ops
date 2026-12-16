"""Standing health sweeps, so a site is checked between deploys and not only at one.

WHY THIS EXISTS. Until now every health check in this app ran on demand: from
the health API route, from the CLI, or side-by-side with an update. That means a
site is checked when somebody is already looking at it, which is exactly when a
fault is least likely to be a surprise. A site that has not shipped in three
weeks had not been checked in three weeks -- and four of the five sites in
`config/sites.yaml` are static and finished, which is the kind nobody is
watching. Most of what the checks in this package look for is not caused by a
deploy at all: an expiring certificate, a DNS record, a hosting-panel setting, a
form relay that stopped relaying, a redirect target that went away.

WHAT A SWEEP IS. One pass over every site in `sites.yaml` that has something to
probe, running the same `run_all_checks` the dashboard button runs -- the same
implementation, not a second lighter copy of it, so a scheduled result and a
hand-triggered result can never disagree. Each site's report is written to that
site's health history by `run_all_checks` itself, so the sweep needs no storage
of its own.

THREE OUTCOMES, NOT TWO. A site that could not be swept must never read as one
that came back clean. `run_all_checks` records passes and failures; this module
records the third case -- a site skipped because something else held its lock, or
one that raised before it could produce a report -- in `last_sweep()`, with the
reason. Anything reporting on sweep coverage reads that rather than counting
reports and assuming the difference was fine.

A WORSE RESULT IS CONFIRMED BEFORE IT STANDS. On 11/11/2026 a sweep ran
while this machine was bogged down -- every check 4-10x slower, a local git
command timing out -- and four sites came back with connect timeouts and a
CRITICAL stray-PHP finding from one dropped read. Nothing was wrong with any
of them. So a site whose result is worse than its previous one is checked
again once, CONFIRM_DELAY_SECONDS after the rest of the sweep; the second
report is what stands and the only one offered to the alert dispatcher. A real
fault survives a second look; a bad minute on this end does not.

SWEEPS KEEP THEIR OWN CLOCK. The next sweep is due `interval_seconds()` after
the last one finished (kept in the admin state), not five minutes after every
start. The backend restarts itself onto each new commit, and timing sweeps
from the restart ran an extra one right after each -- while the restart's own
build and test run were still settling.

ONE SWEEPER PER MACHINE. A sweep opens SSH sessions and launches a headless
browser per site. The per-site lock in `src/api/tasks.py` is an in-process
singleton, so it cannot stop a second process from doing the same work at the
same moment -- and this app is routinely run twice, as the backend and as the
standalone health dashboard. The dashboard is the read-mostly one, so it does not
sweep; see `start_health_scheduler`.
"""

import os
import threading
import time
from types import MappingProxyType
from typing import Any, Dict, Optional

from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.config.job_switch import JobSwitch
from src.logging.logger import logger
from src.display.counts import counted

#: How long between sweeps. Six hours is a deliberate compromise rather than a
#: measured optimum: fast enough that a certificate, a dead form or a broken
#: redirect is found the same day, slow enough that five sites' worth of SSH and
#: headless-browser work is not running most of the time. Override with
#: HEALTH_SWEEP_INTERVAL_HOURS.
_DEFAULT_INTERVAL_HOURS = 6
#: The sweep runs in both editions; HEALTH_SWEEP=off stops it.
HEALTH_SWEEP_SWITCH = JobSwitch("HEALTH_SWEEP")

#: A sweep is heavy, and starting one inside the first seconds of boot competes
#: with whatever the operator came here to do. Wait a few minutes first.
_STARTUP_DELAY_SECONDS = 5 * 60

#: How long after the sweep a site whose result got worse is checked again.
#: Long enough for a passing stall on this end to clear, short enough that a
#: real fault is still reported within the sweep.
CONFIRM_DELAY_SECONDS = 2 * 60

#: While this machine's own connection is failing (network_health.py), a sweep
#: waits this long and asks again rather than run, up to NETWORK_MAX_WAITS
#: times (six hours) -- after that it runs anyway, so a network that never
#: recovers cannot stop the sites being looked at altogether.
NETWORK_WAIT_SECONDS = 15 * 60
NETWORK_MAX_WAITS = 24
#: A sweep whose connection was failing by the time it ended is run again this
#: soon, not a whole interval later: its results are suspect, and they would
#: otherwise stand on the dashboard for six hours. 11/11/2026.
NETWORK_RESWEEP_SECONDS = 30 * 60


def _network():
    """This machine's connection probe. A seam: the suite refuses outbound connections."""
    from src.health.network_health import network_health

    return network_health()

#: Where the last sweep's finish time is kept, in the admin state.
_SWEEP_STATE_KEY = "health_sweep"

#: No pause between sites (there was 10 s until 11/09/2026, 50 s a sweep). Sites
#: run one at a time and each one's SSH connection is closed before the next
#: opens (HealthTaskRunner.run_health_check_task), and the browser is one at a
#: time process-wide (http_check._PLAYWRIGHT_LOCK), so there was never a burst
#: of sessions or browsers for a pause to spread out.

RAN = "ran"
SKIPPED = "skipped"
FAILED = "failed"

_state_lock = threading.Lock()
_last_sweep: Optional[Dict[str, Any]] = None
#: Why this process is or is not sweeping. Held so a reader can tell "no sweep
#: has happened yet" from "nothing here will ever sweep", which look identical
#: from an empty last_sweep().
_scheduler_status: Dict[str, Any] = {"running": False, "reason": "not started"}
#: Set for the whole of a sweep, confirmation included, so the self-updater
#: does not restart the process halfway through one.
_sweep_running = threading.Event()


def sweep_in_progress() -> bool:
    """Whether a sweep is running in this process right now."""
    return _sweep_running.is_set()


def _worse(status: Optional[str], than: Optional[str]) -> bool:
    """Whether `status` is further down the severity ladder than `than`."""
    from src.health.severity import RANK

    return RANK.get(status or "", -1) > RANK.get(than or "", -1)


def _previous_status(site_name: str) -> Optional[str]:
    """The overall status of the site's latest stored report, or None."""
    from src.config.runtime_paths import health_log_dir
    from src.health.health_history import HealthHistory

    try:
        return (HealthHistory(health_log_dir()).latest_snapshot(site_name) or {}).get("overall_status")
    except Exception as e:
        logger.warning(f"Could not read the previous health report for '{site_name}': {e}")
        return None


def _record_sweep_finished(finished_epoch: float) -> None:
    from src.config.admin_data_updates import update_admin_data

    def record(admin_data: Dict[str, Any]) -> None:
        admin_data[_SWEEP_STATE_KEY] = {"finished_at_epoch": finished_epoch}
    try:
        update_admin_data(record)
    except Exception as e:
        logger.warning(f"Could not record when the health sweep finished: {e}")


def _last_sweep_finished_epoch() -> Optional[float]:
    from src.config.loader import SiteConfigManager

    try:
        value = (SiteConfigManager.load_admin_data().get(_SWEEP_STATE_KEY) or {}).get("finished_at_epoch")
        return float(value) if value is not None else None
    except Exception as e:
        logger.warning(f"Could not read when the last health sweep finished: {e}")
        return None


def first_sweep_delay(now: Optional[float] = None) -> int:
    """Seconds until this process's first sweep: when the last one makes the
    next due, and never sooner than the start-up delay."""
    last = _last_sweep_finished_epoch()
    if last is None:
        return _STARTUP_DELAY_SECONDS
    due_in = last + interval_seconds() - (time.time() if now is None else now)
    return int(max(_STARTUP_DELAY_SECONDS, due_in))


def interval_seconds() -> int:
    """Seconds between sweeps, from HEALTH_SWEEP_INTERVAL_HOURS or the default.

    An unparseable or non-positive value falls back to the default rather than
    raising: a typo in an environment variable should not be the reason nothing
    is ever checked again.
    """
    raw = os.environ.get("HEALTH_SWEEP_INTERVAL_HOURS")
    if not raw:
        return _DEFAULT_INTERVAL_HOURS * 60 * 60
    try:
        hours = float(raw)
    except ValueError:
        logger.warning(
            f"HEALTH_SWEEP_INTERVAL_HOURS is not a number ({raw!r}); "
            f"falling back to {_DEFAULT_INTERVAL_HOURS}h."
        )
        return _DEFAULT_INTERVAL_HOURS * 60 * 60
    if hours <= 0:
        logger.warning(
            f"HEALTH_SWEEP_INTERVAL_HOURS must be positive (got {hours}); "
            f"falling back to {_DEFAULT_INTERVAL_HOURS}h."
        )
        return _DEFAULT_INTERVAL_HOURS * 60 * 60
    return int(hours * 60 * 60)


def last_sweep() -> Optional[Dict[str, Any]]:
    """The most recent completed sweep, or None if none has finished yet.

    None means "no sweep has finished in this process", which on a freshly
    started server is the ordinary state and not a fault. It is deliberately
    distinguishable from a sweep that ran and skipped everything.
    """
    with _state_lock:
        return dict(_last_sweep) if _last_sweep is not None else None


def scheduler_state() -> Dict[str, Any]:
    """Whether this process sweeps, why not if it does not, and the last sweep."""
    with _state_lock:
        state = dict(_scheduler_status)
        state["last_sweep"] = dict(_last_sweep) if _last_sweep is not None else None
    if state["running"]:
        state["interval_seconds"] = interval_seconds()
    return state


def _set_scheduler_status(running: bool, reason: str) -> None:
    with _state_lock:
        _scheduler_status["running"] = running
        _scheduler_status["reason"] = reason


def _sweepable_sites(sites: Dict[str, Any]) -> Dict[str, Any]:
    """Sites with a URL to probe.

    A site with no `health_check_url` has nothing for these checks to look at,
    so sweeping it would produce a report whose every finding is "could not
    look". It is reported as skipped rather than silently omitted, because a
    site missing from a sweep for a configuration reason is worth seeing.
    """
    return {name: cfg for name, cfg in sites.items() if (cfg.get("health_check_url") or "").strip()}


def run_sweep() -> Dict[str, Any]:
    """Check every site once, in sequence, and record what happened to each.

    Never raises for a single site: one unreachable server must not stop the
    other four from being checked. The per-site failure is recorded and the
    sweep continues.
    """
    # Imported here rather than at module scope: this module is imported by
    # src/api/app.py at start-up, and the health stack pulls in the browser and
    # SSH layers behind it.
    from src.alerts.notifier import HealthAlertDispatcher
    from src.api.routes.health import HealthTaskRunner
    from src.api.tasks import site_operation
    from src.config.loader import load_sites_config

    dispatcher = HealthAlertDispatcher()

    global _last_sweep

    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    started = time.perf_counter()
    results: Dict[str, Dict[str, Any]] = {}

    try:
        sites = load_sites_config()
    except Exception as e:
        logger.error(f"Health sweep could not read the site list: {e}", exc_info=True)
        sweep = {
            "started_at": started_at,
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "duration_seconds": round(time.perf_counter() - started, 1),
            "sites": {},
            "error": f"could not read the site list: {e}",
        }
        with _state_lock:
            _last_sweep = sweep
        return sweep

    sweepable = _sweepable_sites(sites)
    for name in sites:
        if name not in sweepable:
            results[name] = {"outcome": SKIPPED, "reason": "no health_check_url configured"}

    logger.info(f"Health sweep starting over {counted(len(sweepable), 'site')}.")

    def check(name: str) -> Optional[Dict[str, Any]]:
        """Run one site's check into `results`; its report, or None when it did not run."""
        try:
            with site_operation(name) as acquired:
                if not acquired:
                    results[name] = {
                        "outcome": SKIPPED,
                        "reason": "another operation was already running for this site",
                    }
                    logger.info(f"Health sweep skipped '{name}': site busy.")
                    return None
                report = HealthTaskRunner.run_health_check_task(name)
        except Exception as e:
            # The sweep's own error handling, distinct from a check reporting a
            # fault: this is the case where the check could not reach a verdict
            # at all, and it must not be filed as a clean result.
            results[name] = {"outcome": FAILED, "reason": str(e)}
            logger.error(f"Health sweep failed for '{name}': {e}", exc_info=True)
            return None
        results[name] = {
            "outcome": RAN,
            "status": report.get("overall_status"),
            "check_id": report.get("id"),
            # Set only when the browser probe itself could not launch --
            # see self_recovery.py, which is the one consumer of this.
            "probe_error": report.get("checks", {}).get("http", {}).get("probe_error"),
        }
        return report

    def notify(name: str, report: Dict[str, Any]) -> None:
        # Alerting only runs from the standing sweep, never from a
        # dashboard-triggered or deploy-triggered check -- see notifier.py's own
        # note on why. A failure here must not cost the sweep its result for
        # this site: one thing going wrong must not read as the check failing.
        try:
            dispatcher.notify(name, report)
        except Exception as e:
            logger.error(f"Form alert dispatch failed for '{name}': {e}", exc_info=True)

    to_confirm: Dict[str, Optional[str]] = {}
    first_reports: Dict[str, Dict[str, Any]] = {}
    for name in sweepable:
        previous = _previous_status(name)
        report = check(name)
        if report is None:
            continue
        if _worse(report.get("overall_status"), previous):
            to_confirm[name] = report.get("overall_status")
            first_reports[name] = report
            continue
        notify(name, report)

    if to_confirm:
        logger.info(
            f"Health sweep: {', '.join(sorted(to_confirm))} came back worse than last time; "
            f"checking again in {CONFIRM_DELAY_SECONDS // 60} minutes before it stands."
        )
        time.sleep(CONFIRM_DELAY_SECONDS)
        from src.health.network_health import wait_for_network

        wait_for_network(_network(), NETWORK_WAIT_SECONDS // 3, 4, time.sleep, "the sweep's re-check")
        for name, first_status in to_confirm.items():
            first_result = dict(results[name])
            report = check(name)
            if report is None:
                # The re-check could not run: the first report stands, and is
                # the one alerted on -- an unconfirmed fault is still a fault.
                results[name] = {**first_result,
                                 "confirmation": f"re-check could not run: {results[name].get('reason')}"}
                notify(name, first_reports[name])
                continue
            results[name]["first_status"] = first_status
            logger.info(f"Health sweep re-check of '{name}': {first_status} -> {report.get('overall_status')}.")
            notify(name, report)

    counts = {
        outcome: sum(1 for r in results.values() if r["outcome"] == outcome)
        for outcome in (RAN, SKIPPED, FAILED)
    }
    sweep = {
        "started_at": started_at,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "duration_seconds": round(time.perf_counter() - started, 1),
        "counts": counts,
        "sites": results,
    }
    with _state_lock:
        _last_sweep = sweep

    _publish_after_sweep(sites)

    logger.info(
        f"Health sweep finished in {sweep['duration_seconds']}s: "
        f"{counts[RAN]} checked, {counts[SKIPPED]} skipped, {counts[FAILED]} failed."
    )
    return sweep


#: What each edition publishes once a sweep finishes: the estate's files for its other apps, or nothing.
_AFTER_SWEEP = MappingProxyType({
    Edition.PUBLIC: (),
    Edition.ESTATE: (EstateHook("src.health.estate_publishing", "refresh_published_files"),),
})


def _publish_after_sweep(sites: Dict[str, Any]) -> None:
    """Republish each file; one that fails is logged and never ends the sweep.

    A raise here used to escape run_sweep, so the loop never handed the
    sweep to the stuck-browser recovery and the results were never
    reported finished (review 1.H, 11/28/2026).
    """
    for publish in _AFTER_SWEEP[Edition.from_environment()]:
        try:
            publish(sites)
        except Exception as e:
            logger.error(f"Publishing after the health sweep failed ({e}); the sweep's results stand.", exc_info=True)


def _run_sweep_loop():
    # Imported here for the same reason HealthTaskRunner is imported inside
    # run_sweep(): this module is pulled in at start-up, and self_recovery
    # drags in ensure_running behind it.
    from src.health.self_recovery import StuckSweepRecovery

    # Project root, derived rather than passed in: `start_health_scheduler`
    # is called from `manage.py runserver` with only a debug flag, and
    # threading a project root and a host/port through it for this one
    # consumer is not worth the churn -- a self-restart only ever needs to
    # relaunch *this* checkout on the port this app always runs on
    # (the backend's own host and port), never an arbitrary one.
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    recovery = StuckSweepRecovery(project_root)

    from src.health.network_health import wait_for_network

    time.sleep(first_sweep_delay())
    while True:
        next_in = interval_seconds()
        try:
            wait_for_network(_network(), NETWORK_WAIT_SECONDS, NETWORK_MAX_WAITS, time.sleep, "the health sweep")
            _sweep_running.set()
            try:
                sweep = run_sweep()
            finally:
                _sweep_running.clear()
            after = _network().probe()
            if not after.healthy:
                next_in = NETWORK_RESWEEP_SECONDS
                logger.warning(
                    f"This machine's internet connection was failing as the sweep ended ({after.summary}); "
                    f"its results are suspect, so the next sweep runs in {next_in // 60} minutes."
                )
            else:
                _record_sweep_finished(time.time())
            recovery.observe(sweep)
            # Logs once if this process has fallen behind its checkout, so
            # the warning reaches the log even when nobody opens the dashboard.
            from src.api.running_code import running_code_watch
            running_code_watch().state()
        except Exception as e:
            # run_sweep already swallows per-site failures, so reaching here
            # means the sweep itself broke. Log and keep the loop alive: a
            # scheduler that exits on one bad pass is a scheduler that stops
            # silently and reports nothing ever again.
            logger.error(f"Health sweep thread encountered an error: {e}", exc_info=True)
        time.sleep(next_in)


def start_health_scheduler(debug: bool = False) -> bool:
    """Start the daemon thread that sweeps every site on a timer.

    Returns whether it was started, and says in the log why it was not, so a
    server running without standing checks is visible rather than assumed.

    Three reasons it declines, all deliberate:

    - HEALTH_SWEEP is set to off/0/false. The explicit switch.
    - This process is the standalone health dashboard. It shares the site list
      with the backend but not the per-site lock, so both sweeping would mean
      two SSH sessions and two browsers per site at the same moment.
    - Flask's debug reloader is running the monitor process rather than the
      worker, which is the same guard `start_cleanup_scheduler` uses.
    """
    if HEALTH_SWEEP_SWITCH.is_switched_off:
        logger.info("Health sweeps are disabled by HEALTH_SWEEP; sites will only be checked on demand.")
        _set_scheduler_status(False, "disabled by HEALTH_SWEEP")
        return False

    if os.environ.get("APP_MODE") == "health-dashboard":
        logger.info(
            "Health sweeps are not run by the health dashboard process -- the backend owns them, "
            "so the two cannot check the same site at the same moment."
        )
        _set_scheduler_status(False, "the backend process owns sweeps, not the health dashboard")
        return False

    if debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        # The reloader's monitor process, not the worker. Not recorded as a
        # reason: the worker process is the one anything reads this from.
        return False

    thread = threading.Thread(target=_run_sweep_loop, name="health-sweep-scheduler", daemon=True)
    thread.start()
    _set_scheduler_status(True, "running")
    logger.info(
        f"Health sweeps every {interval_seconds() / 3600:.1f}h, "
        f"next one in {first_sweep_delay() // 60} minutes."
    )
    return True

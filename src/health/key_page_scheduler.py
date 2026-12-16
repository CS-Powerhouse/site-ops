"""Runs the key-page check (src/health/key_pages.py) on a timer inside the backend.

The loop itself, and when it declines to start, is src/health/periodic_check.py,
shared with the checkout-order check.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from functools import lru_cache
from typing import Any

from src.health.periodic_check import PeriodicCheck, PeriodicCheckScheduler

SWITCH_ENV = "KEY_PAGE_CHECK"
INTERVAL_ENV = "KEY_PAGE_CHECK_MINUTES"
DEFAULT_INTERVAL_MINUTES = 15
KEY_PAGE_CHECK = PeriodicCheck("Key-page check", SWITCH_ENV, INTERVAL_ENV, "key-page-check", DEFAULT_INTERVAL_MINUTES)


def interval_seconds() -> int:
    return KEY_PAGE_CHECK.interval_seconds()


class KeyPageScheduler(PeriodicCheckScheduler):
    """The key-page check's loop: one pass per interval, the last one remembered."""

    def __init__(self, run: Callable[[], Mapping[str, Any]], sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__(KEY_PAGE_CHECK, run, sleep)


def _form_routes(site_config: Mapping[str, Any]) -> list[str]:
    """Every declared form's page, from the manifest the site's deploy publishes."""
    from src.config.loader import load_credentials
    from src.execution import get_executor
    from src.execution.read_only import ReadOnlyExecutor
    from src.health.forms_manifest import FormsManifest

    if not site_config.get("ssh_host"):
        return []
    executor = ReadOnlyExecutor(get_executor(dict(site_config), dict(load_credentials())))
    try:
        forms = FormsManifest(dict(site_config), executor).load_all()
    finally:
        executor.disconnect()
    return [form["route"] for form in forms if isinstance(form.get("route"), str) and form["route"]]


def _locked_routes(site_name: str, site_config: Mapping[str, Any]) -> list[str]:
    """The pages the link crawl last found behind the lock gate -- never visited here."""
    from src.health.link_crawl import LinkCrawlCheck

    return LinkCrawlCheck({**site_config, "site_name": site_name}, known_hosts=set()).remembered_locked_routes()


@lru_cache(maxsize=1)
def backend_key_page_scheduler() -> KeyPageScheduler:
    """The backend's one key-page loop, built on first use rather than at import."""
    from src.alerts.notifier import HealthAlertDispatcher
    from src.config.loader import load_sites_config
    from src.health.key_pages import KeyPageProbe, KeyPageWatch, KeyRouteResolver

    watch = KeyPageWatch(KeyPageProbe(), KeyRouteResolver(_form_routes, _locked_routes), HealthAlertDispatcher())
    return KeyPageScheduler(lambda: watch.run_once(load_sites_config()))

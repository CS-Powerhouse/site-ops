"""Checks whose facts change when someone edits DNS or a vendor setting, not by the minute.

A health run costs time on every site and every run: the standing sweep (every
six hours), each deploy's after-live pass and each dashboard-triggered check.
Measured 10/05/2026 on one site, 75 seconds per run, of which about 38 were
three checks that answer questions DNS edits and a vendor's data change:
`mail_auth_check` (SPF, DKIM and DMARC) 13.7 s, `vitals_check` (a PageSpeed API
request) 13.6 s and `dns_check` 10.3 s. VERIFICATION.md: "Match a check's
cadence to the failure it catches." A day is soon enough for all three.

`DailyGatedCheck` runs a check at most once a day per site and reuses its last
answer in between. It keeps only an answer that said all is well (`pass` or
`notice`): a failing answer, one that could not look (`skipped`) and an error are
asked again on the next run, so a fault is never hidden behind yesterday's pass
and a site is never left reading "could not check" for a day. A caller that
needs a fresh answer *now* (a check asked for by name after a DNS edit) passes
`force=True`.

`PersistentState` is the dict-shaped record `WebVitalsCheck` has always asked
its caller for to keep its own clock (24 hours with field data, a week
without). Nothing handed it one, so the interval never engaged and every run
made a PageSpeed request.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from src.config.admin_data_updates import update_admin_data
from src.config.loader import SiteConfigManager
from src.health.daily_record import DailyRecord
from src.logging.logger import logger

#: Answers worth keeping for the day: nothing is wrong, or only worth knowing.
KEPT_STATUSES = ("pass", "notice")


class DailyGatedCheck:
    """A check run at most once a day per site, its good answer reused between runs."""

    def __init__(self, admin_key: str, site_name: str, check: Any,
                 identity: Dict[str, Any] | None = None) -> None:
        # The check object, not its bound method: `run_full_check` is looked up when it is called.
        self._check = check
        self._identity = identity or {}
        self._record = DailyRecord(admin_key, site_name)

    def run_full_check(self, force: bool = False, **kwargs: Any) -> Dict[str, Any]:
        if not force:
            reused = self._record.reusable(self._identity)
            if reused is not None:
                return reused
        result = self._check.run_full_check(**kwargs)
        if result.get("status") in KEPT_STATUSES:
            self._record.remember({**result, **self._identity, "checked_at": datetime.now(timezone.utc).isoformat()})
        return result


class PersistentState:
    """`state.get(site)` and `state[site] = record`, kept in the admin state under one key."""

    def __init__(self, admin_key: str) -> None:
        self._key = admin_key

    def get(self, site: str) -> Dict[str, Any] | None:
        return (SiteConfigManager.load_admin_data().get(self._key) or {}).get(site)

    def __setitem__(self, site: str, record: Dict[str, Any]) -> None:
        def write(admin_data: Dict[str, Any]) -> None:
            admin_data.setdefault(self._key, {})[site] = record
        try:
            update_admin_data(write)
        except Exception as error:
            # Losing the marker costs one more request on the next run, not a wrong answer.
            logger.warning(f"Could not record the {self._key} marker for '{site}': {error}")

"""A check's last answer, kept in the admin state and reused until it is a day old.

`release_download_check` and `ads_txt_check` both
cost a real request and answer something that changes when someone edits a
server, not by the minute. Each asked the same question -- is the last answer
recent, and was it about the thing as it stands now -- and the first one
answered it inline. Storage stays here and the question stays one place
(`interval_gate.py` owns "is it due").
"""
from __future__ import annotations

from typing import Any, Dict

from src.config.admin_data_updates import update_admin_data
from src.config.loader import SiteConfigManager
from src.health.interval_gate import IntervalGate
from src.logging.logger import logger

DEFAULT_INTERVAL_HOURS = 24


class DailyRecord:
    """One site's last answer under one admin-state key."""

    def __init__(self, admin_key: str, site_name: str, interval_hours: float = DEFAULT_INTERVAL_HOURS) -> None:
        self._key = admin_key
        self._site = site_name
        self._gate = IntervalGate(interval_hours)

    def reusable(self, identity: Dict[str, Any]) -> Dict[str, Any] | None:
        """The last answer marked `reused`, while it is recent and was about this same `identity`.

        `identity` is the facts the answer depended on (an address, a hash, a
        publisher id): a changed one is a new question and is asked at once.
        """
        previous = (SiteConfigManager.load_admin_data().get(self._key) or {}).get(self._site) or {}
        if any(previous.get(name) != value for name, value in identity.items()):
            return None
        if self._gate.due(previous.get("checked_at")):
            return None
        return {**previous, "reused": True}

    def last(self) -> Dict[str, Any]:
        """The last answer whatever its age, or an empty dict: for a reader that needs yesterday's facts, not a gate."""
        return (SiteConfigManager.load_admin_data().get(self._key) or {}).get(self._site) or {}

    def remember(self, result: Dict[str, Any]) -> None:
        def record(admin_data: Dict[str, Any]) -> None:
            admin_data.setdefault(self._key, {})[self._site] = result
        try:
            update_admin_data(record)
        except Exception as error:
            # Losing the marker costs one more request tomorrow, not a wrong answer.
            logger.warning(f"Could not record the {self._key} answer for '{self._site}': {error}")

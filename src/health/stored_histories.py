"""Every configured site's stored health history, for a reader that compares across sites."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.health.acknowledgment_overlay import (
    ACCEPTED_VISUAL_DIFFS_KEY,
    ACKNOWLEDGED_ERRORS_KEY,
    AcknowledgmentOverlay,
    apply_acknowledgments,
)
from src.health.health_history import HealthHistory
from src.health.open_problems import SiteHistory


class StoredHistories:
    """Reads each site's reports as its own page shows them, today's acknowledgments applied. Reaches no site.

    The admin state is passed in, loaded once: asking the store again for each
    site made the dashboard wait six seconds for seven sites.
    """

    def __init__(self, health_log_dir: str, admin_data: Mapping[str, Any]) -> None:
        self._history = HealthHistory(health_log_dir)
        self._admin_data = admin_data

    def of(self, sites: Mapping[str, Mapping[str, Any]]) -> list[SiteHistory]:
        return [self._of_site(name, config.get("display_name") or name) for name, config in sites.items()]

    def _of_site(self, site_name: str, display_name: str) -> SiteHistory:
        overlay = AcknowledgmentOverlay(self._acknowledged(ACKNOWLEDGED_ERRORS_KEY, site_name),
                                        self._acknowledged(ACCEPTED_VISUAL_DIFFS_KEY, site_name), apply_acknowledgments)
        return SiteHistory(site_name, display_name, [overlay.apply(report) for report in self._history.load(site_name)])

    def _acknowledged(self, admin_key: str, site_name: str) -> list[dict[str, Any]]:
        return (self._admin_data.get(admin_key) or {}).get(site_name) or []

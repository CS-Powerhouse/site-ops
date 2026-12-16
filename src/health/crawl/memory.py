"""What the last crawl of a site found, read from and written to the admin state."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from src.config.admin_data_updates import update_admin_data
from src.config.loader import SiteConfigManager
from src.health.crawl.settings import EXTERNAL_INTERVAL_DAYS
from src.logging.logger import logger


class CrawlMemory:
    """The part of `LinkCrawlCheck` that remembers the last crawl's result.

    Relies on `site_name`.
    """

    site_name: str

    def remembered_locked_routes(self) -> List[str]:
        """Paths of the pages the last crawl found behind the lock gate."""
        entries = (self._previous() or {}).get("locked_internal") or []
        return [urlsplit(entry["url"]).path or "/" for entry in entries if entry.get("url")]

    def _previous(self) -> Optional[Dict[str, Any]]:
        admin_data = SiteConfigManager.load_admin_data()
        return (admin_data.get("link_crawl_check") or {}).get(self.site_name)

    def _remember(self, result: Dict[str, Any]) -> None:
        def record(admin_data: Dict[str, Any]) -> None:
            admin_data.setdefault("link_crawl_check", {})[self.site_name] = result
        try:
            update_admin_data(record)
        except Exception as e:
            # Losing the interval marker costs a redundant crawl next run, not
            # a wrong answer, so it must not fail the check.
            logger.warning(f"Could not record link-crawl time for '{self.site_name}': {e}")

    @staticmethod
    def _external_verdicts_still_good(previous: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """The last crawl's verdicts on external links, while younger than `EXTERNAL_INTERVAL_DAYS`.

        None when there are none, they are too old, or the stored result predates
        them -- every external link is then checked again, as it always was.
        """
        stamp = (previous or {}).get("external_checked_at")
        if not stamp or "external_verified" not in previous:
            return None
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(stamp)
        except ValueError:
            return None
        if age.total_seconds() >= EXTERNAL_INTERVAL_DAYS * 86400:
            return None
        return {"checked_at": stamp, "verified": previous.get("external_verified") or [],
                "broken": previous.get("broken_external") or [],
                "unverified": previous.get("external_unverified_urls") or []}

"""What a health run publishes about a site's holds: the `checks.holds` result and the snapshot rows.

Built after the checks that look at held routes have run, because each hold's
`verified` is what those checks saw: True when the lock gate's login form was
seen on every route the hold covers, False when anything else was, None when it
was not (or could not be) looked at.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from src.health.holds.hold import Hold
from src.health.holds.site_holds import HoldsSnapshot

#: The `source` page_lock_check gives a lock it learned from a hold.
HELD_SOURCE = "held"


class HoldsReport:
    """Turns one run's holds snapshot and the lock checks' results into the published shape."""

    def __init__(self, snapshot: HoldsSnapshot, today: date) -> None:
        self._snapshot = snapshot
        self._today = today

    def build(self, page_lock_res: dict[str, Any] | None,
              deploy_manifest_res: dict[str, Any] | None) -> dict[str, Any]:
        """JSON-serializable: `status`, `reason`, and one entry per hold in force."""
        return {
            "status": self._snapshot.state.value,
            "reason": self._snapshot.reason,
            "holds": [self._entry(hold, page_lock_res or {}, deploy_manifest_res or {})
                      for hold in self._snapshot.holds],
        }

    def _entry(self, hold: Hold, page_lock_res: dict[str, Any], manifest_res: dict[str, Any]) -> dict[str, Any]:
        return {
            "lock_id": hold.lock_id,
            "urls": list(hold.urls),
            "reason": hold.reason,
            "owner": hold.owner,
            "since": hold.since.isoformat(),
            "review_by": hold.review_by.isoformat(),
            "overdue": hold.is_overdue(self._today),
            "verified": self._verified(hold, page_lock_res, manifest_res),
        }

    @staticmethod
    def _verified(hold: Hold, page_lock_res: dict[str, Any], manifest_res: dict[str, Any]) -> bool | None:
        if any(hold.covers_address(item.get("path", "")) for item in manifest_res.get("held_open") or []):
            return False
        locks = [lock for lock in (page_lock_res.get("locks") or {}).values()
                 if lock.get("source") == HELD_SOURCE and lock.get("lock_id") == hold.lock_id]
        statuses = {lock.get("status") for lock in locks}
        if "fail" in statuses:
            return False
        if locks and statuses == {"pass"}:
            return True
        return None

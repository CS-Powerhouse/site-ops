"""The on-disk record of the last disk-capacity reading per host and account, so `df` runs at most hourly."""

import datetime
import json
import os
from typing import Any, Dict, Optional

from src.config.runtime_paths import health_log_dir

# ---------------------------------------------------------------------------
# 2026-09-07: disk capacity "no more frequent than once/hr".
#
# The cap has to live below the caller. `check_disk` runs inside every site's
# health check, so a fleet run is five `df` calls, and a fleet run happens far
# more often than hourly -- the limit would never have held where it was.
#
# Cached against host+account rather than against the site, because that is the
# thing being measured. All five sites deploy over one host as one account onto
# one volume (verified 2026-09-07: /dev/md10, 30 GB, mounted at /home), so five
# per-site readings are five copies of one number. Keying it this way also stays
# correct if a site later moves to its own host: a different key, its own
# reading, its own hour.
DISK_MIN_SECONDS_BETWEEN_CHECKS = 3600


def _disk_cache_path() -> str:
    return os.path.join(health_log_dir(), "disk-capacity.json")


def _load_disk_cache() -> Dict[str, Any]:
    try:
        with open(_disk_cache_path(), "r", encoding="utf-8") as fh:
            return json.load(fh) or {}
    except (OSError, ValueError):
        return {}


def _save_disk_cache(cache: Dict[str, Any]) -> None:
    path = _disk_cache_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cache, fh, indent=2)
        os.replace(tmp, path)
    except OSError:
        # Advisory only. A cache that cannot be written costs an extra
        # measurement, never a failed check.
        pass


def _disk_cache_age(entry: Dict[str, Any]) -> Optional[float]:
    stamp = entry.get("checked_at")
    if not stamp:
        return None
    try:
        when = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (datetime.datetime.now(datetime.timezone.utc) - when).total_seconds()

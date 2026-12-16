"""A health check's ID: when it started, to the millisecond.

The ID names the check in its history line, its report URL and its
screenshot files. At whole seconds, two checks of one site starting in the
same second -- two sweeps in lockstep, on 09/27/2026 -- shared an ID, and the
second check's screenshots overwrote the first's. Still sorts by start time,
old second-resolution IDs included.
"""
from __future__ import annotations

import datetime


def new_check_id(now: datetime.datetime | None = None) -> str:
    """`YYYYMMDD-HHMMSS-mmm` in UTC."""
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    return f"{moment:%Y%m%d-%H%M%S}-{moment.microsecond // 1000:03d}"

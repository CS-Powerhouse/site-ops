"""How a date or a time reads to a person: `12/04/2026`, `3:20 PM`, `12/04/2026 3:20 PM`.

The estate's date rule: mm/dd/YYYY, a 12-hour clock with the hour unpadded. Every sentence Site
Ops writes for a person formats a moment here; stored values, payloads and logs stay ISO 8601.

A zoned datetime is converted to this machine's clock. A naive one is taken as written: a server
log's wall time carries no zone that can be trusted to convert (server_log_times.py).
"""

from __future__ import annotations

from datetime import date, datetime


def _local(moment: datetime) -> datetime:
    return moment.astimezone() if moment.tzinfo is not None else moment


def date_text(day: date) -> str:
    """`12/04/2026`. A zoned datetime gives its local day."""
    if isinstance(day, datetime):
        day = _local(day)
    return f"{day:%m/%d/%Y}"


def time_text(moment: datetime) -> str:
    """`3:20 PM`, never `03:20 PM` or `15:20`."""
    return _local(moment).strftime("%I:%M %p").lstrip("0")


def moment_text(moment: datetime) -> str:
    """`12/04/2026 3:20 PM`."""
    return f"{date_text(moment)} {time_text(moment)}"

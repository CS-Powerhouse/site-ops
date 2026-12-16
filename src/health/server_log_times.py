"""When the lines in a site's access and error logs were written, and how recent a finding among them is."""

import datetime
import re
from typing import List, Optional, Tuple

from src.display.moments import moment_text

# How recently a fault must have happened to still be worth degrading a site
# for. Reading only the current, unrotated log bounds the evidence to today --
# but "today" still means a fault fixed at 09:45 keeps the row red until
# midnight, with nothing in the output to say the last occurrence was hours ago.
# One site sat degraded that way on 2026-09-06 for 5xx whose URLs had
# already started answering 404/410.
#
# Past this many minutes a finding drops to a notice: still reported, still
# visible until it rotates out, but no longer claiming a visitor is affected
# right now. That is the DEGRADED/NOTICE line severity.py draws.
RECENT_WINDOW_MINUTES = 180

# `[06/Sep/2026:09:39:55 -0700]` in the access log.
ACCESS_TIME_RE = re.compile(r"\[(\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2})\s")
# `[Sun Sep 06 09:14:48 2026]` in the error log.
ERROR_TIME_RE = re.compile(r"\[[A-Za-z]{3}\s+([A-Za-z]{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4})\]")


def _parse_access_time(line: str) -> Optional[datetime.datetime]:
    match = ACCESS_TIME_RE.search(line)
    if not match:
        return None
    try:
        return datetime.datetime.strptime(match.group(1), "%d/%b/%Y:%H:%M:%S")
    except ValueError:
        return None


def _parse_error_time(line: str) -> Optional[datetime.datetime]:
    match = ERROR_TIME_RE.search(line)
    if not match:
        return None
    try:
        return datetime.datetime.strptime(" ".join(match.group(1).split()), "%b %d %H:%M:%S %Y")
    except ValueError:
        return None


def _newest(times: List[datetime.datetime]) -> Optional[datetime.datetime]:
    return max(times) if times else None


def _recency(occurrences: List[datetime.datetime],
             reference: Optional[datetime.datetime],
             total: int = 0) -> Tuple[Optional[str], Optional[int], bool]:
    """(last occurrence, its age in minutes, whether that is recent).

    `total` is how many findings there were in all, dated or not. It exists to
    keep "there were none" apart from "there were some and none of them carried
    a timestamp we could read" -- the first is not recent, the second is, and
    with only the dated list to go on they look identical.

    Age is measured against the newest line the server itself logged, never
    against this machine's clock. The logs carry the server's local wall time
    with no zone we can trust to convert -- the access log's offset is the
    site's, the error log carries none at all -- and Site Ops runs on a
    different continent's clock from DreamHost often enough that subtracting
    one from the other would invent hours of drift. Comparing two lines from
    the same machine needs no zone at all.

    A log with no parseable timestamps returns unknown rather than guessing,
    and unknown is treated as recent by the caller: a finding we cannot date is
    not a finding we get to quietly discount.
    """
    last = _newest(occurrences)
    if last is None:
        return None, None, total > 0
    if reference is None:
        return last.isoformat(sep=" "), None, True
    age = int((reference - last).total_seconds() // 60)
    age = max(age, 0)
    return last.isoformat(sep=" "), age, age <= RECENT_WINDOW_MINUTES


def _describe_window(read: int, cap: int, times: List[datetime.datetime], unit: str) -> str:
    """What period the counts actually cover, in words.

    This used to read "last 3000 requests", which describes how much was read
    rather than what period it spans -- so a count could silently be a partial
    day whenever a site was busy enough to fill the tail, with nothing saying
    so. The file itself is one day (see server_log_check.py's header), so the
    honest answer is the span of what came back, plus a warning when the cap
    truncated it.
    """
    span = ""
    if times:
        first, last = min(times), max(times)
        span = f" ({moment_text(first)} to {moment_text(last)})"
    if read >= cap:
        return f"most recent {cap} {unit} of today's log{span} -- capped, so earlier {unit} today are not counted"
    return f"today's log so far, {read} {unit}{span}"

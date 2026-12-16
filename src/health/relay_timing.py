"""The page-load time Site Ops claims when it submits to a site's form relay.

The relay refuses, silently, any submission whose `rendered_at` is under its
10 s time floor -- measured on the *server's* clock, against a value stamped
from this machine's. A check that claimed exactly 11 s therefore had a 1 s
margin, and this machine running 2 s ahead of the DreamHost server (10/29/2026)
turned every accepted-submission check into a silent drop: a 303 as normal, no
line in the preview log, and the live-deploy form gate could never pass.
"""

from __future__ import annotations

#: How long ago the page "loaded". Far past the relay's floor so clock skew of
#: tens of seconds cannot bring it back under; the relay has no upper bound.
CLAIMED_PAGE_AGE_MS = 60_000


def rendered_at(now_ms: int) -> str:
    """The `rendered_at` form value for a submission sent at `now_ms`."""
    return str(now_ms - CLAIMED_PAGE_AGE_MS)

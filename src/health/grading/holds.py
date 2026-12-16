"""Graders for holds: password locks declared as deliberate (src/health/holds).

A hold that is working raises nothing here; the lock checks grade a held route
that is NOT locked (CRITICAL) where they see it. What is graded here is the
hold itself: whether it was read, and whether anyone has looked at it lately.

Each grader is a pure function of one run's GradingInputs that yields findings.
"""

from __future__ import annotations

from collections.abc import Iterator

from src.health.grading.inputs import GradingInputs
from src.health.holds import HoldsState
from src.health.severity import DEGRADED, NOTICE, Finding


def holds(r: GradingInputs) -> Iterator[Finding]:
    result = r.holds_res
    if not result:
        return
    if result.get("status") == HoldsState.UNREADABLE.value:
        # NOTICE: nothing was suppressed (routes were judged as if no hold
        # existed), but the reader should know the declarations were not seen.
        yield Finding(NOTICE, f"Holds unread: {result.get('reason') or 'no reason given'}")
    for hold in result.get("holds") or []:
        if hold.get("overdue"):
            # DEGRADED, not CRITICAL: the lock is doing what was asked, and
            # nothing unlocks itself. What has lapsed is somebody's promise to
            # look again, which must not stay silent forever.
            yield Finding(DEGRADED,
                          f"Hold past its review date: {', '.join(hold['urls'])} "
                          f"({hold['reason']}, owner {hold['owner']}, review was due {hold['review_by']})")

"""Which problems the latest health checks report, and how long each has been there.

A site's card says what is wrong now; it cannot say whether that started an hour
ago or a month ago, and one fault on five sites reads as five. `OpenProblems`
answers both from the stored check history: each problem in a site's latest
report is followed back through the earlier reports to where it began, and
problems of one kind are gathered into one `ProblemGroup` across sites.

WHAT COUNTS AS THE SAME PROBLEM. A finding's words carry numbers that move at
every check ("left over 2h", "oldest 2.1 days"), so two findings are one problem
when their text matches with counts, times and plurals taken out. A number that
is part of a name (`app-1.2.0-setup.exe`, `/post-1`, a version, HTTP 404) stays:
it says which thing is broken. Anything else that differs -- another file,
another package -- is a different problem: showing an old problem as new costs a
glance, hiding a new one as old costs the site.
Sharing between sites is looser (the words before the first colon), because
every site's own text is still shown under the group.

A GAP DOES NOT RESTART THE CLOCK. Some checks do not run in every sweep and some
faults flicker, so a problem missing from checks for less than `SAME_RUN_GAP` is
still the same one. A problem that got worse is new; one that eased is not.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from src.health import severity

#: A problem that began within this long is new. Two days, so an evening's fault is still marked the next day.
NEW_WITHIN = timedelta(days=2)
#: A problem absent for less than this between two sightings never went away.
SAME_RUN_GAP = timedelta(hours=24)

#: Rungs a person has already accepted, or that are no problem at all.
SETTLED = frozenset({severity.HEALTHY, severity.EXCEPTION})

_MOVING_PARTS = (
    # An object's address in a Python error, e.g. "object at 0x000001F2".
    (re.compile(r"0x[0-9a-f]+", re.IGNORECASE), "#"),
    (re.compile(r"\d{4}-\d{2}-\d{2}(?:T[\d:.]+(?:Z|[+-]\d{2}:\d{2})?)?(?![\w-])"), "<time>"),
    # A duration changes unit as it grows: "2h" becomes "2.1 days".
    (re.compile(r"\b\d+(?:\.\d+)?\s*(?:ms|minutes?|hours?|days?|[smhd])\b"), "<duration>"),
)
#: An answer's status code, or one word: what `_without_counts` looks at.
_WORD = re.compile(r"\b(?:HTTP|status|answered) \d{3}\b|(?:[^\s()\[\],;:\"']|,(?=\d))+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
#: "200px", "12MB": a number with its unit, which is a measurement and not a name.
_MEASUREMENT = re.compile(r"\d+(?:[.,]\d+)*[A-Za-z%]{1,3}\.?")
_NAMED_NUMBER = re.compile(r"[A-Za-z]|^/|\d+(?:\.\d+){2,}")
#: "file", "files" and "file(s)" are one word.
_PLURAL = re.compile(r"\(s\)|(?<=[a-z])s\b")
_TRAILING_ASIDE = re.compile(r"\s*\([^()]*\)\s*$")
#: Where a finding stops naming the problem and starts giving its particulars.
_PARTICULARS = re.compile(r": |, first ")

Report = Mapping[str, Any]


def problem_identity(text: str) -> str:
    """`text` with everything that moves from one check to the next taken out."""
    for pattern, replacement in _MOVING_PARTS:
        text = pattern.sub(replacement, text)
    return _PLURAL.sub("", _WORD.sub(_without_counts, text))


def _without_counts(word: re.Match[str]) -> str:
    """The word with its numbers blanked, unless they are part of a name, a version or a status code."""
    text = word.group()
    if _NAMED_NUMBER.search(text) and not _MEASUREMENT.fullmatch(text):
        return text
    return _NUMBER.sub("#", text)


def problem_kind(text: str) -> str:
    """The words that name the problem, without which file, page or count it is about."""
    return _TRAILING_ASIDE.sub("", _PARTICULARS.split(text, maxsplit=1)[0]).strip()


@dataclass(frozen=True)
class SiteHistory:
    """One site's stored reports, newest first."""

    site_name: str
    display_name: str
    reports: Sequence[Report]


@dataclass(frozen=True)
class OpenProblem:
    """One problem on one site, and when it began."""

    site_name: str
    display_name: str
    severity: str
    text: str
    since: datetime
    #: True when the oldest stored report already had it, so it began then or earlier.
    since_is_earliest_check: bool
    check_id: str | None

    def is_new(self, now: datetime) -> bool:
        """A site added today has no earlier check to compare with, so what its first check finds is new."""
        return now - self.since <= NEW_WITHIN

    def as_dict(self, now: datetime) -> dict[str, Any]:
        return {"site_name": self.site_name, "display_name": self.display_name, "severity": self.severity,
                "text": self.text, "since": self.since.isoformat(), "check_id": self.check_id,
                "since_is_earliest_check": self.since_is_earliest_check, "is_new": self.is_new(now)}


@dataclass(frozen=True)
class ProblemGroup:
    """One kind of problem and every site that has it."""

    title: str
    problems: tuple[OpenProblem, ...]

    @property
    def rank(self) -> int:
        return max(severity.RANK[problem.severity] for problem in self.problems)

    @property
    def latest_start(self) -> datetime:
        return max(problem.since for problem in self.problems)

    def is_new(self, now: datetime) -> bool:
        """New when any site's is: the group is shown once, and each site's own age is beside it."""
        return any(problem.is_new(now) for problem in self.problems)

    def as_dict(self, now: datetime) -> dict[str, Any]:
        return {"title": self.title, "severity": severity.LADDER[self.rank],
                "problems": [problem.as_dict(now) for problem in self.problems]}


class OpenProblems:
    """Every open problem across the sites, split into new and long-standing."""

    def __init__(self, histories: Iterable[SiteHistory],
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._histories = tuple(histories)
        self._clock = clock

    def report(self) -> dict[str, Any]:
        now = self._clock()
        groups = self._groups()
        return {
            "new": [group.as_dict(now) for group in groups if group.is_new(now)],
            "ongoing": [group.as_dict(now) for group in groups if not group.is_new(now)],
            "new_within_hours": int(NEW_WITHIN.total_seconds() // 3600),
            "sites_checked": sum(1 for history in self._histories if history.reports),
            "sites_not_checked": sum(1 for history in self._histories if not history.reports),
        }

    def _groups(self) -> list[ProblemGroup]:
        """One group per kind of problem, worst first, then the most recently started."""
        by_kind: dict[str, list[OpenProblem]] = {}
        for history in self._histories:
            for problem in SiteTimeline(history).open_problems():
                by_kind.setdefault(problem_identity(problem_kind(problem.text)), []).append(problem)
        groups = [ProblemGroup(problem_kind(problems[0].text), tuple(sorted(problems, key=lambda p: p.since, reverse=True)))
                  for problems in by_kind.values()]
        return sorted(groups, key=lambda group: (group.rank, group.latest_start), reverse=True)


class SiteTimeline:
    """Follows one site's current problems back through its stored reports."""

    def __init__(self, history: SiteHistory) -> None:
        self._history = history
        self._checks = [(_checked_at(report), _worst_by_identity(report)) for report in history.reports]

    def open_problems(self) -> list[OpenProblem]:
        if not self._history.reports:
            return []
        latest = self._history.reports[0]
        unique = {finding["text"]: finding for finding in reversed(_open_findings(latest))}
        return [self._followed_back(problem_identity(text), finding, latest.get("id")) for text, finding in unique.items()]

    def _followed_back(self, identity: str, finding: Mapping[str, Any], check_id: str | None) -> OpenProblem:
        rank = severity.RANK[finding["severity"]]
        since = self._checks[0][0]
        missing_since_then = False
        for checked_at, ranks in self._checks[1:]:
            if ranks.get(identity, -1) < rank:
                missing_since_then = True
                continue
            if missing_since_then and since - checked_at > SAME_RUN_GAP:
                break
            since, missing_since_then = checked_at, False
        return OpenProblem(self._history.site_name, self._history.display_name, finding["severity"], finding["text"],
                           since, since == self._checks[-1][0], check_id)


def _checked_at(report: Report) -> datetime:
    moment = datetime.fromisoformat(report["timestamp"].replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _open_findings(report: Report) -> list[Mapping[str, Any]]:
    """The report's unsettled findings; a report from before findings existed gives its reasons under its verdict."""
    findings = report.get("findings")
    if findings is None:
        verdict = report.get("overall_status")
        findings = [{"severity": verdict, "text": text} for text in report.get("status_reasons") or []]
    return [finding for finding in findings if finding["severity"] not in SETTLED]


def _worst_by_identity(report: Report) -> dict[str, int]:
    ranks: dict[str, int] = {}
    for finding in _open_findings(report):
        identity = problem_identity(finding["text"])
        ranks[identity] = max(ranks.get(identity, 0), severity.RANK[finding["severity"]])
    return ranks

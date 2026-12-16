"""What each kind of finding is worth, on one ladder.

The grades were previously assigned inline, at fifteen separate `if` statements
that each wrote `overall_status = "degraded"`. Two things went wrong with that
and both showed on the dashboard:

Everything landed on DEGRADED. A missing `Referrer-Policy` and a site returning
500s were the same word, so the word stopped meaning anything -- the fleet read
five degraded while four of the five were serving perfectly.

And findings were lost. The console-error branch ran only `if overall_status not
in ["critical", "degraded"]`, so a site with a slow response *and* JavaScript
errors reported only the first. A verdict is a maximum, but the reasons are a
list, and the old shape conflated them.

So: each check contributes findings with a severity, the verdict is the worst of
them, and every finding is reported whatever the verdict.

The ladder, and the question each rung answers:

  CRITICAL  visitors cannot use the site, or something unsafe is exposed
  DEGRADED  the site works, but something is measurably wrong for a visitor
  NOTICE    worth knowing and worth fixing; no visitor is affected right now
  EXCEPTION something was found and a human has already accepted it
  HEALTHY   nothing found

The line that matters most is DEGRADED / NOTICE. A missing security header is a
real finding and should be visible until it is fixed -- but the site is up,
fast, and correct, and calling that "degraded" spends the word that a real fault
needs. Anything an operator would not interrupt their evening for belongs on
NOTICE.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

CRITICAL = "critical"
DEGRADED = "degraded"
NOTICE = "notice"
EXCEPTION = "healthy with exception"
HEALTHY = "healthy"

#: Ascending. Index is the comparison; the strings are what gets stored and
#: rendered, and they are unchanged from before so no consumer has to learn a
#: new vocabulary.
LADDER = [HEALTHY, EXCEPTION, NOTICE, DEGRADED, CRITICAL]
RANK = {name: i for i, name in enumerate(LADDER)}


@dataclass(frozen=True)
class Finding:
    severity: str
    text: str
    #: When this specific finding was actually measured. Most checks run
    #: within the same second as the report they belong to, so this usually
    #: matches the report's own timestamp -- but a check with its own cache
    #: (the link crawl is good for 24h) can be reporting something measured
    #: well before the report that carries it, and that is what a
    #: finding with no age of its own looks like: indistinguishable from a
    #: fact true right now.
    checked_at: Optional[str] = None


def worst(findings: Iterable[Finding]) -> str:
    """The verdict: the highest rung anything reached, or healthy."""
    best = HEALTHY
    for finding in findings:
        if RANK[finding.severity] > RANK[best]:
            best = finding.severity
    return best


def reasons(findings: Iterable[Finding]) -> List[str]:
    """Every finding, worst first, order preserved within a severity.

    All of them, not only the ones matching the verdict: the verdict says how
    bad the worst thing is, and the reasons say what was found. Reporting only
    the reasons that match the verdict is how a slow site with JavaScript errors
    came to mention only the slowness.
    """
    ordered = sorted(findings, key=lambda f: -RANK[f.severity])
    return [f.text for f in ordered]


def detailed(findings: Iterable[Finding]) -> List[Dict[str, Optional[str]]]:
    """Every finding as a dict, same ordering as `reasons`, but carrying its
    own severity and `checked_at` instead of collapsing to bare text.

    `status_reasons` (built from `reasons`) stays a plain string list so
    nothing already reading it breaks; this is the field a consumer reads
    when it needs to tell a finding's age from the report's.
    """
    ordered = sorted(findings, key=lambda f: -RANK[f.severity])
    return [{"severity": f.severity, "text": f.text, "checked_at": f.checked_at} for f in ordered]

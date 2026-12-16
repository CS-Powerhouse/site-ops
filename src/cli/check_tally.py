"""Which of a report's checks passed, which need attention, and which did not run.

`health-check` used to print only the problems, so a newcomer could not tell a
check that passed from one that never ran (fresh-reviewer pass, 11/27/2026).
"""
from __future__ import annotations

from dataclasses import dataclass

#: What a person reads for a check's key; a key not named here is shown with
#: its underscores as spaces.
CHECK_NAMES = {
    "http": "page answers",
    "static": "page in a browser",
    "headers": "security headers and routing",
    "delivery": "what visitors are sent",
    "sitemap": "sitemap",
    "domain": "domain registration",
    "dns": "DNS records",
    "mail_auth": "mail authentication",
    "link_crawl": "links",
    "web_vitals": "page speed",
    "deploy_manifest": "deployed files",
    "redirects": "published redirects",
    "server_health": "server",
    "server_log": "server logs",
    "database": "database",
}

PASSED = frozenset({"pass", "healthy"})
#: A check that did not apply to this site says nothing worth a line.
NOT_APPLICABLE = frozenset({"not_applicable", "not_used"})
SKIPPED = frozenset({"skipped"})


@dataclass(frozen=True)
class CheckTally:
    """A report's checks sorted by outcome, each as the name a person reads."""

    passed: tuple[str, ...]
    attention: tuple[str, ...]
    skipped: tuple[str, ...]

    @classmethod
    def of(cls, report: dict) -> CheckTally:
        passed, attention, skipped = [], [], []
        for key, result in (report.get("checks") or {}).items():
            if not isinstance(result, dict):
                continue
            status = result.get("status")
            name = CHECK_NAMES.get(key, key.replace("_", " "))
            if status in NOT_APPLICABLE or status is None:
                continue
            if status in PASSED:
                passed.append(name)
            elif status in SKIPPED:
                reason = result.get("reason")
                skipped.append(f"{name} ({reason})" if reason else name)
            else:
                attention.append(f"{name} ({status})")
        return cls(tuple(passed), tuple(attention), tuple(skipped))

    def lines(self) -> list[str]:
        out = []
        for heading, names in (("Passed", self.passed), ("Needs attention", self.attention)):
            if names:
                out.append(f"{heading}: {', '.join(names)}")
        if self.skipped:
            out.append("Not run:")
            out.extend(f"  - {name}" for name in self.skipped)
        return out

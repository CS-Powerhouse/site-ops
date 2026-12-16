r"""Read the deploy tool's weekly live CSP browser check, the shared data folder's `csp-browser-status.json`.

The deploy tool's editor runs a read-only live browser check of every site for
Content-Security-Policy, Permissions-Policy and COOP problems once a week and
writes one status file. Site Ops is the health surface, so it shows that file.
This module only READS it: nothing here writes the file, runs a browser or
touches a site (the deploy tool's `docs/active/site-csp.md`, "Weekly live health check").

WHAT IS NEVER GUESSED. The file is only trusted when its `schema` is exactly
`csp-browser-status/2`; an older or different schema (`csp-browser-status/1`,
`csp-browser-local-status`) reads as MISSING, never as a result. A status older
than STALE_AFTER reads as STALE: a weekly check that stopped is not "all clear".
Per-site `outcome` of `findings`, `could-not-run` -- or anything unrecognised --
is "attention", never a pass. `notes` are informational and never change a verdict.

Verdict, worst first: `missing`, `stale`, `attention`, `ok`.

THE PUBLIC EDITION HAS NO SUCH FILE: nothing on a stranger's machine runs the
deploy tool's check. There `csp_browser_status_reader()` gives `NotOffered`, whose
one verdict, `not_offered`, tells the dashboard to leave the notice and the
CSP column out rather than report a file that can never arrive
(`docs/active/public-edition.md`, Phase 2).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Mapping, Protocol

from src.config.edition import Edition
from src.config.shared_folder import shared_data_folder
from src.display.counts import counted

PORTFOLIO_DIR = Path(os.environ.get("SITE_OPS_PORTFOLIO_DIR", str(shared_data_folder())))
CSP_BROWSER_STATUS_FILE = PORTFOLIO_DIR / "csp-browser-status.json"

SCHEMA = "csp-browser-status/2"
#: The check runs weekly; a day's grace before a silent miss is called out.
STALE_AFTER = timedelta(days=8)
OUTCOMES = ("passed", "findings", "could-not-run")
#: The verdict of an edition that has no CSP browser check at all.
NOT_OFFERED = "not_offered"


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _items(value: Any) -> list[dict[str, Any]]:
    """A list of `{page, text}` as given; anything else in it is dropped."""
    if not isinstance(value, list):
        return []
    return [{"page": item.get("page"), "text": str(item.get("text", ""))}
            for item in value if isinstance(item, dict)]


def _site_state(key: str, entry: Any) -> dict[str, Any]:
    entry = entry if isinstance(entry, Mapping) else {}
    outcome = entry.get("outcome") if entry.get("outcome") in OUTCOMES else "unreadable"
    return {
        "site": key,
        "origin": entry.get("origin"),
        "checked_at": entry.get("checkedAt"),
        "outcome": outcome,
        # Only an explicit pass is a pass; unreadable and anything else needs a look.
        "state": "passed" if outcome == "passed" and entry.get("passed") is True else "attention",
        "pages_checked": _count(entry.get("pagesChecked")),
        "violations": _count(entry.get("violations")),
        "refused_requests": _count(entry.get("refusedRequests")),
        "findings": _items(entry.get("findings")),
        "notes": _items(entry.get("notes")),
        "feature_conflicts": entry.get("featureConflicts") if isinstance(entry.get("featureConflicts"), list) else [],
        "could_not_run": entry.get("couldNotRun") if isinstance(entry.get("couldNotRun"), str) else None,
    }


class CspBrowserStatusReader:
    """Turns the status file into per-site states and one overall verdict."""

    def __init__(self, path: Path | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        # Resolved per call, not at import, so a test can point the module elsewhere.
        self._path = path
        self._clock = clock

    def read(self) -> dict[str, Any]:
        document, reason = self._load()
        if document is None:
            return self._missing(reason)
        generated = _parse_time(document.get("generatedAt"))
        if generated is None:
            return self._missing("the status file has no readable generatedAt time")
        sites = [_site_state(key, entry) for key, entry in sorted(document["sites"].items())]
        if not sites:
            return self._missing("the status file lists no sites")
        age = self._clock() - generated
        needing_attention = sum(1 for s in sites if s["state"] != "passed")
        if age > STALE_AFTER:
            verdict, reason = "stale", f"last written {age.days} days ago; the weekly check should have run since"
        elif needing_attention:
            verdict, reason = "attention", f"{needing_attention} of {counted(len(sites), 'site')} {'needs' if needing_attention == 1 else 'need'} attention"
        else:
            verdict, reason = "ok", None
        return {"verdict": verdict, "reason": reason, "generated_at": document["generatedAt"],
                "age_days": max(age.days, 0), "stale_after_days": STALE_AFTER.days,
                "attention_count": needing_attention, "sites": sites}

    def _load(self) -> tuple[dict[str, Any] | None, str]:
        try:
            document = json.loads((self._path or CSP_BROWSER_STATUS_FILE).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None, "no csp-browser-status.json yet; the deploy tool's weekly check has not written one"
        except (OSError, ValueError) as e:
            return None, f"csp-browser-status.json could not be read ({e.__class__.__name__})"
        if not isinstance(document, dict) or document.get("schema") != SCHEMA or not isinstance(document.get("sites"), dict):
            return None, f"csp-browser-status.json is not the {SCHEMA} schema, so it was not used"
        return document, ""

    @staticmethod
    def _missing(reason: str) -> dict[str, Any]:
        return {"verdict": "missing", "reason": reason, "generated_at": None, "age_days": None,
                "stale_after_days": STALE_AFTER.days, "attention_count": 0, "sites": []}


class CspBrowserStatusSource(Protocol):
    def read(self) -> dict[str, Any]: ...


class NotOffered:
    """The public edition's answer: there is no CSP browser check to show."""

    def read(self) -> dict[str, Any]:
        return {"verdict": NOT_OFFERED, "reason": "this edition has no CSP browser check", "generated_at": None,
                "age_days": None, "stale_after_days": STALE_AFTER.days, "attention_count": 0, "sites": []}


_SOURCES: Mapping[Edition, Callable[[], CspBrowserStatusSource]] = MappingProxyType({
    Edition.ESTATE: CspBrowserStatusReader,
    Edition.PUBLIC: NotOffered,
})


def csp_browser_status_reader(edition: Edition | None = None) -> CspBrowserStatusSource:
    """The CSP browser status source for `edition` (this process's by default)."""
    return _SOURCES[edition or Edition.from_environment()]()

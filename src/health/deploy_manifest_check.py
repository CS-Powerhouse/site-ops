"""Is the site serving what was actually deployed?

WHAT THIS ANSWERS THAT NOTHING ELSE DOES. Every other check here asks whether
the live site is *well* -- it responds, it is fast, it carries its headers, its
links resolve. None of them asks whether it is the thing somebody shipped. A
stale cache, a half-finished upload, a hand-edit on the server or a deploy that
swapped only some of its files leaves a site that passes all of them and is not
what was released.

WHY IT LIVES HERE AND NOT IN THE DEPLOY. The deploy tool's `verify-live.mjs` already
compares the served pages against `dist/`, and can only do so while `dist/` still
holds the build that went out -- which stops being true the moment anything
rebuilds, on any machine. So the one check that catches a bad deploy could run
only at deploy time, and a site that had not shipped in three weeks went three
weeks unverified, precisely where verification matters. It was ruled on
2026-09-06 that it moves here and Site Ops accepts a manifest written at the
moment of shipping.

WHAT IT READS. `<static_root>/data/deploy-manifest.json`, written by the
deploy tool's `deploy-manifest.mjs` as part of a successful deploy and uploaded over
the same SSH connection that shipped the build. `data/` is sealed from the web --
it holds the relay's credentials -- so this reads it over SSH rather than over
HTTPS, which also means the manifest cannot be served to a stranger as a map of
the site's internals.

The manifest is a record, never a regeneration: a manifest rebuilt later from
source describes a build nobody deployed, and comparing a live site against that
is a coincidence check rather than a verification.

A MISSING MANIFEST IS ITS OWN OUTCOME. Not a pass, and not a failure of the
site. It is reported as a NOTICE naming what is missing, and the check's own
status is `skipped` with the reason, so it can never be counted as a page that
matched. Every site deployed before this existed has none and gets one on its
next deploy, which is why the finding is a NOTICE rather than a fault: the site
is serving perfectly, and what is missing is the evidence.

BUT "COULD NOT LOOK" IS NOT THE SAME AS "LOOKED AND FOUND NO RECORD", and only
the second raises a finding. A server Site Ops cannot reach, a site with no web
root recorded, a site not answering at all -- each is already reported by the
check whose subject it is, and adding a fourth voice for one unplugged server is
how a reader learns to skim alarms. `reason_code` carries the distinction and
`REPORTABLE_CODES` draws the line, rather than the grader matching on prose.

WHAT A MISMATCH MEANS, AND WHAT IT DOES NOT. A page whose bytes differ from the
manifest is the finding this exists for. A page that 404s where the manifest
says a file was shipped is the same class and worth more. But a manifest is a
snapshot of one deploy, so a page edited through some other route is
indistinguishable from a bad deploy here, and this deliberately reports "the
live site does not match what was deployed" rather than guessing which.

A PAGE LOCKED ON PURPOSE IS NOT A MISMATCH (held on purpose, 10/15/2026). The
deploy tool's lock gate answers a locked page with 401 and a login form, so the page
a deploy shipped can never match its hash and used to make the site `degraded`.
A route covered by an in-force hold (src/health/holds) that answers 401 with the
gate's login form is counted under `held` instead. The same route answering
anything else is still reported: a 401 without the login form is a mismatch, and
a 200 with the real page is `held_open` -- the gate failed open, graded CRITICAL.
When the holds could not be read nothing is held and every route is judged as it
was before holds existed.
"""

from __future__ import annotations

from src.execution.base import CommandRunner
import hashlib
import json
import posixpath
from typing import Any, Dict, List, Optional, Tuple

import requests

from src.logging.logger import logger
from src.health.holds import SiteHolds
from src.health.page_lock_check import shows_login_form
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests

#: Where the deploy leaves the manifest, relative to the site's web root.
MANIFEST_RELATIVE_PATH = "data/deploy-manifest.json"

#: `deploy-manifest.mjs` records `sha256` truncated to 16 hex characters and
#: says so in its `algorithm` field. Both sides name the same constant so a
#: change on either is visible rather than silently producing mismatches for
#: every page at once.
DIGEST_ALGORITHM = "sha256-16"
DIGEST_LENGTH = 16

#: Manifests list every shipped file, assets included. Fetching all of them
#: every sweep would turn a health check into a crawl of the whole site, so
#: this verifies pages -- the thing a visitor actually receives, and the only
#: files whose content changes without their name changing. Assets are
#: content-hashed by the build, so a changed asset arrives at a new URL and a
#: stale one is caught by the page that stopped referencing it.
DEFAULT_PAGE_LIMIT = 12

#: The manifest is small, and `tail -n` is what the read-only executor permits.
#: Reusing that rather than widening its allow-list to `cat` keeps the check
#: unable to do anything but read.
MANIFEST_MAX_LINES = 200000

USER_AGENT = "site-ops-deploy-manifest-check/1.0"

#: Why the check could not reach a verdict, as a code rather than as prose to
#: match on. The split that matters is between the two groups below, because it
#: decides whether a finding is raised at all.
NO_CONNECTION = "no_connection"
NO_WEB_ROOT = "no_web_root"
NO_URL = "no_url"
NO_MANIFEST = "no_manifest"
UNREADABLE_MANIFEST = "unreadable_manifest"
UNKNOWN_ALGORITHM = "unknown_algorithm"
SITE_UNREACHABLE = "site_unreachable"
COMPARISON_FAILED = "comparison_failed"

#: What `_judge_held` answers for a route a hold covers.
HELD = "held"
OPEN = "open"

#: Codes that mean "this deploy left no usable record" -- a real finding, and
#: the thing to report rather than pass over.
#:
#: Everything NOT in this set means Site Ops could not get far enough to ask the
#: question: no connection to the server, no web root recorded, no URL, or the
#: site not answering at all. Those are already reported by the checks whose
#: subject they are -- the log check, the database check, the HTTP probe -- and
#: raising a fourth finding for the same root cause is how one unplugged server
#: turns into four alarms and a reader learns to skim them.
REPORTABLE_CODES = frozenset({NO_MANIFEST, UNREADABLE_MANIFEST, UNKNOWN_ALGORITHM})


def digest(payload: bytes) -> str:
    """The manifest's hash, computed the same way on both sides."""
    return hashlib.sha256(payload).hexdigest()[:DIGEST_LENGTH]


def route_to_path(route: str) -> str:
    """The URL a visitor uses for a file the build placed at `route`.

    Routes are file paths (`/about/index.html`), because that is what the build
    knows. A visitor asks for `/about/`, and that is what should be verified --
    fetching `/about/index.html` directly would test a URL nobody uses and would
    be defeated by any canonicalising rewrite the site happens to carry.
    """
    if route.endswith("/index.html"):
        return route[: -len("index.html")]
    if route == "/index.html":
        return "/"
    return route


def is_page(route: str) -> bool:
    return route.endswith(".html")


def choose_pages(routes: List[str], limit: int) -> List[str]:
    """Which pages to verify when the manifest lists more than the budget.

    Shallowest first, so the home page and the top-level sections -- the pages
    most visitors see and the ones a broken deploy is most visible on -- are
    always in the sample. Sorted rather than sampled at random on purpose: a
    check whose subject changes every run reports a different thing each time
    and cannot be compared with its own history.
    """
    pages = sorted(
        (r for r in routes if is_page(r)),
        key=lambda r: (r.count("/"), len(r), r),
    )
    return pages[:limit] if limit else pages


class DeployManifestCheck:
    """Compares the live site against the record of what was deployed."""

    def __init__(self, site_config: Dict[str, Any], executor: CommandRunner,
                 page_limit: int = DEFAULT_PAGE_LIMIT, holds: Optional[SiteHolds] = None):
        self.site_config = site_config
        self.executor = executor
        self.page_limit = page_limit
        self._holds = holds or SiteHolds(None, None)
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        self._http = SiteRequests(site_config, user_agent=USER_AGENT, settings=ProbeSettings.for_site(site_config))
        self.manifest_path = posixpath.join(
            (site_config.get("static_root") or site_config.get("wp_path") or "").rstrip("/"),
            MANIFEST_RELATIVE_PATH,
        )

    # -- reading the record ------------------------------------------------

    def read_manifest(self) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
        """The manifest, or None and a (code, reason) saying why not."""
        if not self.executor:
            return None, (NO_CONNECTION, "no connection to this site's server")
        if not (self.site_config.get("static_root") or self.site_config.get("wp_path")):
            return None, (NO_WEB_ROOT,
                          "no web root recorded for this site, so the manifest's path is unknown")

        result = self.executor.execute(f"tail -n {MANIFEST_MAX_LINES} {self.manifest_path}")
        if not result.success:
            # The server says "No such file or directory" for a site that has
            # not deployed since manifests existed. Named rather than dressed up
            # as a fault in the site.
            detail = (result.stderr or "").strip() or f"exit {result.exit_code}"
            return None, (NO_MANIFEST, f"no deploy manifest at {self.manifest_path} ({detail})")

        try:
            manifest = json.loads(result.stdout)
        except ValueError as e:
            return None, (UNREADABLE_MANIFEST,
                          f"deploy manifest at {self.manifest_path} is not readable JSON ({e})")

        if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
            return None, (UNREADABLE_MANIFEST,
                          f"deploy manifest at {self.manifest_path} has no file list")
        return manifest, None

    # -- comparing against the live site -----------------------------------

    def _fetch(self, path: str) -> Tuple[Optional[bytes], Optional[int], Optional[str]]:
        url = f"{self.base_url}{path}"
        try:
            res = self._http.get(
                url, timeout=PROBE_TIMEOUTS.patient,
                headers={"User-Agent": USER_AGENT}, allow_redirects=True,
            )
        except requests.RequestException as e:
            return None, None, str(e)
        return res.content, res.status_code, None

    def _judge_held(self, route: str, path: str, status_code: int,
                    body: bytes) -> Tuple[Optional[str], Optional[str]]:
        """("held" | "open" | None, reason) for a route a hold covers; (None, None) when no hold applies.

        "held" is the lock working: the gate's login form, answered 401 (or 200
        by an older gate). "open" is the gate failing open -- the real page
        served on a route declared locked. Anything else on a held route (a 401
        with no login form, a 404) is left to the ordinary comparison, with a
        reason when the hold makes the plain one misleading.
        """
        if not self._holds.is_held(path):
            return None, None
        if shows_login_form(body.decode("utf-8", errors="replace")):
            return (HELD, None) if status_code in (200, 401) else (None, None)
        if status_code == 200:
            return OPEN, f"answered 200 with the page itself, but {route} is held behind the lock gate"
        if status_code == 401:
            return None, "answered 401 without the lock gate's login form"
        return None, None

    def compare(self, manifest: Dict[str, Any]) -> Dict[str, Any]:
        files = manifest.get("files") or {}
        algorithm = manifest.get("algorithm", DIGEST_ALGORITHM)
        if algorithm != DIGEST_ALGORITHM:
            # Refusing beats comparing with the wrong function, which would
            # report every page as mismatched and read like a catastrophic
            # deploy rather than like two sides disagreeing about a hash.
            return {
                "status": "skipped",
                "reason_code": UNKNOWN_ALGORITHM,
                "reason": (f"manifest uses {algorithm!r}; this check computes "
                           f"{DIGEST_ALGORITHM!r} and will not guess"),
                "checked": 0, "matched": 0, "held": [], "held_open": [], "mismatched": [], "unreachable": [],
            }

        chosen = choose_pages(list(files), self.page_limit)
        matched, mismatched, unreachable, held, held_open = 0, [], [], [], []

        for route in chosen:
            path = route_to_path(route)
            body, status_code, error = self._fetch(path)
            if error is not None:
                unreachable.append({"route": route, "path": path, "error": error})
                continue
            judgement, reason = self._judge_held(route, path, status_code, body)
            if judgement == HELD:
                held.append({"route": route, "path": path, "status_code": status_code})
                continue
            if judgement == OPEN:
                held_open.append({"route": route, "path": path, "status_code": status_code, "reason": reason})
                continue
            if status_code != 200:
                # A page the deploy shipped that the site will not serve is a
                # stronger signal than a byte difference, and is reported as a
                # mismatch rather than as "could not look".
                mismatched.append({
                    "route": route, "path": path, "status_code": status_code,
                    "reason": reason or f"answered {status_code}",
                })
                continue
            live = digest(body)
            expected = (files[route] or {}).get("sha256")
            if live == expected:
                matched += 1
            else:
                mismatched.append({
                    "route": route, "path": path, "status_code": status_code,
                    "expected": expected, "live": live,
                    "reason": "content differs from what was deployed",
                })

        if chosen and not (matched or mismatched or held or held_open):
            # Everything was unreachable: the site or the network is the
            # problem, not the deploy, and other checks already report that.
            status = "skipped"
        elif mismatched or held_open:
            status = "fail"
        else:
            status = "pass"

        return {
            "status": status,
            "reason_code": None if status != "skipped" else SITE_UNREACHABLE,
            "reason": None if status != "skipped" else "no page could be fetched",
            "checked": len(chosen),
            "matched": matched,
            "held": held,
            "held_open": held_open,
            "mismatched": mismatched,
            "unreachable": unreachable,
            "pages_in_manifest": sum(1 for r in files if is_page(r)),
            "files_in_manifest": len(files),
        }

    # -- the whole check ---------------------------------------------------

    def run_full_check(self) -> Dict[str, Any]:
        if not self.base_url:
            return {"status": "skipped", "reason_code": NO_URL,
                    "reason": "no health_check_url configured", "manifest": None}

        manifest, failure = self.read_manifest()
        if manifest is None:
            code, reason = failure
            return {"status": "skipped", "reason_code": code, "reason": reason, "manifest": None}

        try:
            result = self.compare(manifest)
        except Exception as e:
            # A check that cannot reach a verdict says so; it never returns the
            # shape that means "everything matched".
            logger.warning(f"Deploy manifest comparison failed: {e}", exc_info=True)
            return {"status": "skipped", "reason_code": COMPARISON_FAILED,
                    "reason": f"comparison failed: {e}", "manifest": None}

        result["manifest"] = {
            "path": self.manifest_path,
            "generated_at": manifest.get("generatedAt"),
            "commit": manifest.get("commit"),
            "slot": manifest.get("slot"),
            "schema_version": manifest.get("schemaVersion"),
            "file_count": manifest.get("fileCount"),
            "page_count": manifest.get("pageCount"),
        }
        return result

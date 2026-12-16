"""Do this site's redirects still fire, and still land where they should?

WHY THIS MATTERS MORE THAN IT SOUNDS. On 2026-09-02, thirteen URLs carrying
3,459 impressions -- 48% of one site's entire search visibility --
were answering 404 in production. Every one had a rule sitting in the site's
`.htaccess`, and every one of those rules was malformed in a way that made it
unable to fire. The rules were present, plausible, and dead.

A redirect is the one piece of a site whose failure is invisible from the
inside: nothing on the site links to the old address, so no crawl finds it, and
the only people who notice are the ones arriving from a search result or someone
else's link -- who see a 404 and leave.

WHY IT IS CHECKED HERE AND NOT ONLY AT DEPLOY. The deploy tool's
`check-htaccess.mjs --live` already asks this question, at deploy time, from the
repository -- it needs the compiled rules and the Search Console baseline, both
of which live in the site's source. So a site that has not shipped in three
weeks has not had its redirects checked in three weeks, and a redirect stops
working for reasons that have nothing to do with a deploy: a page moves, a
target is deleted, an `.htaccess` on the server drifts from the repository's
copy. Asked for on 2026-09-09: it would catch "a 301 that stops
matching after a page moves or gets deleted -- the failure mode that sends an
inbound link to a 404 while looking handled."

HOW THE FACTS GET HERE. The same way the deploy manifest does, and for the same
reason: Site Ops cannot read the deploy tool's source tree, and should not learn
how to -- the location of a site's source is a fact with two homes already. So the deploy publishes what it compiled, as it ships it, to
`data/redirect-manifest.json` on the server, and this reads it over SSH. One
implementation of "what are this site's redirects", written by the thing that
knows.

WHAT "EARNED" MEANS AND WHY IT CHANGES THE GRADE. The manifest marks the URLs
that have actually earned search impressions. A dead redirect on one of those is
a real person getting a 404 today; a dead redirect on an address nobody has ever
requested is worth knowing and is not an emergency. Grading them the same would
either overstate the second or understate the first.
"""

from __future__ import annotations

from src.execution.base import CommandRunner
import json
import posixpath
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests

from src.logging.logger import logger
from src.health.daily_record import DailyRecord
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests

MANIFEST_RELATIVE_PATH = "data/redirect-manifest.json"
MANIFEST_MAX_LINES = 200000


#: Addresses probed at once; the same pace the preview-vs-live fetch uses.
PROBE_WORKERS = 4
USER_AGENT = "site-ops-redirect-check/1.0"

#: A redirect answers 301/302/307/308. Anything else is not a redirect, and a
#: 200 is the specific bad case: the old address is serving a page of its own.
REDIRECT_CODES = (301, 302, 303, 307, 308)

NO_CONNECTION = "no_connection"
NO_WEB_ROOT = "no_web_root"
NO_URL = "no_url"
NO_MANIFEST = "no_manifest"
UNREADABLE_MANIFEST = "unreadable_manifest"
NOTHING_TO_CHECK = "nothing_to_check"

#: Codes that mean "we looked and there is no record" -- worth reporting.
#: Everything else means we could not get far enough to ask, and is already
#: reported by the check whose subject it is.
REPORTABLE_CODES = frozenset({NO_MANIFEST, UNREADABLE_MANIFEST})


def _same_target(location: str, expected: str, base_url: str) -> bool:
    """Whether a Location header lands where the manifest says it should.

    Compared as absolute URLs, because a server may answer with either an
    absolute or a site-relative Location for the same rule and the two are the
    same redirect. The query string counts; the fragment cannot survive the trip
    and is ignored.
    """
    if not location:
        return False
    got = urlparse(urljoin(base_url, location))
    want = urlparse(urljoin(base_url, expected))
    return (got.netloc, got.path.rstrip("/"), got.query) == (want.netloc, want.path.rstrip("/"), want.query)


class RedirectCheck:
    """Fetches every redirect the last deploy published and reports the dead ones."""

    def __init__(self, site_config: Dict[str, Any], executor: CommandRunner, limit: Optional[int] = None):
        self.site_config = site_config
        self.executor = executor
        self.limit = limit
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        self._http = SiteRequests(site_config, user_agent=USER_AGENT, settings=ProbeSettings.for_site(site_config))
        self.manifest_path = posixpath.join(
            (site_config.get("static_root") or site_config.get("wp_path") or "").rstrip("/"),
            MANIFEST_RELATIVE_PATH,
        )

    def read_manifest(self) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
        if not self.executor:
            return None, (NO_CONNECTION, "no connection to this site's server")
        if not (self.site_config.get("static_root") or self.site_config.get("wp_path")):
            return None, (NO_WEB_ROOT,
                          "no web root recorded for this site, so the manifest's path is unknown")

        result = self.executor.execute(f"tail -n {MANIFEST_MAX_LINES} {self.manifest_path}")
        if not result.success:
            detail = (result.stderr or "").strip() or f"exit {result.exit_code}"
            return None, (NO_MANIFEST,
                          f"no redirect manifest at {self.manifest_path} ({detail})")
        try:
            manifest = json.loads(result.stdout)
        except ValueError as e:
            return None, (UNREADABLE_MANIFEST,
                          f"redirect manifest at {self.manifest_path} is not readable JSON ({e})")
        if not isinstance(manifest, dict) or not isinstance(manifest.get("redirects"), list):
            return None, (UNREADABLE_MANIFEST,
                          f"redirect manifest at {self.manifest_path} lists no redirects")
        return manifest, None

    def _probe(self, url: str) -> Tuple[Optional[int], Optional[str], Optional[str]]:
        """(status, location, error) for one address, following nothing."""
        try:
            res = self._http.get(
                urljoin(self.base_url + "/", url.lstrip("/")),
                timeout=PROBE_TIMEOUTS.patient,
                headers={"User-Agent": USER_AGENT}, allow_redirects=False,
            )
        except requests.RequestException as e:
            return None, None, str(e)
        return res.status_code, res.headers.get("Location"), None

    def compare(self, manifest: Dict[str, Any]) -> Dict[str, Any]:
        rows: List[Dict[str, Any]] = [r for r in manifest.get("redirects") or [] if r.get("url")]
        # Earned addresses first, so a limit that bites keeps the ones a person
        # is actually arriving on.
        rows.sort(key=lambda r: (not r.get("earned"), r.get("url") or ""))
        if self.limit:
            rows = rows[: self.limit]

        if not rows:
            return {"status": "skipped", "reason_code": NOTHING_TO_CHECK,
                    "reason": "the manifest lists no redirects", "checked": 0,
                    "working": 0, "dead": [], "misdirected": [], "unreachable": []}

        working, dead, misdirected, unreachable = 0, [], [], []
        # Probed a few at a time: one site's manifest can list hundreds of
        # addresses, and one after another they took 174 s of a 200 s run on
        # 10/05/2026. `map` keeps the manifest's order, so the report reads the same.
        with ThreadPoolExecutor(max_workers=PROBE_WORKERS) as pool:
            probed = list(pool.map(lambda row: self._probe(row["url"]), rows))
        for row, (status, location, error) in zip(rows, probed, strict=True):
            url, target, earned = row["url"], row.get("target"), bool(row.get("earned"))
            if error is not None:
                unreachable.append({"url": url, "error": error})
                continue
            if status not in REDIRECT_CODES:
                dead.append({"url": url, "target": target, "status_code": status, "earned": earned})
                continue
            if target and not _same_target(location or "", target, self.base_url):
                misdirected.append({"url": url, "target": target, "location": location,
                                    "status_code": status, "earned": earned})
                continue
            working += 1

        if not working and not dead and not misdirected:
            # Every address was unreachable: the site or the network, not the
            # redirects, and other checks report that.
            status = "skipped"
        elif dead or misdirected:
            status = "fail"
        else:
            status = "pass"

        return {
            "status": status,
            "reason_code": None if status != "skipped" else NOTHING_TO_CHECK,
            "reason": None if status != "skipped" else "no address could be fetched",
            "checked": len(rows),
            "working": working,
            "dead": dead,
            "misdirected": misdirected,
            "unreachable": unreachable,
            "earned_checked": sum(1 for r in rows if r.get("earned")),
            "redirects_in_manifest": len(manifest.get("redirects") or []),
        }

    def run_full_check(self, force: bool = False) -> Dict[str, Any]:
        if not self.base_url:
            return {"status": "skipped", "reason_code": NO_URL,
                    "reason": "no health_check_url configured", "manifest": None}

        manifest, failure = self.read_manifest()
        if manifest is None:
            code, reason = failure
            return {"status": "skipped", "reason_code": code, "reason": reason, "manifest": None}

        # A passing answer is reused for a day while the manifest is the same
        # deploy's: the redirects change when a deploy or a server edit changes
        # them, and one site's 1,116 addresses cost 81 s even probed four at a
        # time. A new deploy publishes a new manifest, which is asked at once;
        # a failure is never kept, so a dead redirect is found again every run.
        record = DailyRecord("redirect_check", self.site_config.get("site_name") or "")
        identity = {"manifest_commit": manifest.get("commit"),
                    "manifest_generated_at": manifest.get("generatedAt")}
        if not force:
            reused = record.reusable(identity)
            if reused is not None:
                return reused

        try:
            result = self.compare(manifest)
        except Exception as e:
            logger.warning(f"Redirect comparison failed: {e}", exc_info=True)
            return {"status": "skipped", "reason_code": UNREADABLE_MANIFEST,
                    "reason": f"comparison failed: {e}", "manifest": None}

        result["manifest"] = {
            "path": self.manifest_path,
            "generated_at": manifest.get("generatedAt"),
            "commit": manifest.get("commit"),
            "schema_version": manifest.get("schemaVersion"),
        }
        if result.get("status") == "pass":
            record.remember({**result, **identity, "checked_at": datetime.now(timezone.utc).isoformat()})
        return result

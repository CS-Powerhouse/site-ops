"""Is the box a static site is served from in good order?

Four questions that need a shell on the server and cannot be answered from
anything the site serves over HTTP:

  1. Is mail leaving the machine, or is it piling up in a queue? The
     2026-08-30 incident was Gmail rate-limiting the shared DreamHost box, and
     the first thing anybody noticed was an alert that never arrived.
  2. Is the `.htaccess` that is actually routing traffic the one somebody
     installed, or has it been hand-edited since?
  3. Is there an executable `.php` file under the web root that no deploy of
     this site put there?
  4. Is the sealed `data/` folder sealed in a way Apache can obey -- its deny
     rule readable, everything else owner-only? `data_guard.py` says why that
     needs saying (11/22/2026).

WHY THIS IS A REWRITE AND NOT A MOVE. These three checks existed as
`packages/deploy-kit/server-health.sh` in the deploy tool, with five per-site
wrapper scripts carrying each site's connection details and expectations, and
Site Ops reached across the disk to run one -- an environment variable naming
the deploy tool's checkout, a slug,
a `bash.exe` hunt on Windows, a subprocess, and an exit code scraped for
meaning. That arrangement had three faults a straight port would have carried
over:

  - It only worked on a machine with both repositories checked out. Everywhere
    else the check reported "not available", which is a check that does not run
    dressed as a configuration note.
  - A site was checked because scripts had been copied into it, not because it
    exists. It should be the opposite: coverage follows
    `sites.yaml`.
  - The result was an exit code and a page of prose. Nothing could say which of
    the three questions failed, so the standing sweep could not grade them
    separately or report one as unresolved.

So the mechanism lives here now, over the SSH connection Site Ops already owns,
and the deploy tool keeps none of it.

WHAT IT READS, AND WHY IT CANNOT WRITE. Everything goes through
`ReadOnlyExecutor`, which admits a short list of commands and refuses anything
that could chain a second one. `mailq` and `find` were added to that list for
this check; the argument for each is written where the list is.

THE INTENDED `.htaccess` COMES FROM THE SERVER, NOT FROM A REPOSITORY. Site Ops
has no copy of `server/htaccess.static` and should not grow one -- that is the
deploy tool's file, and reading it would put this check back on the same-machine
footing it was rewritten to escape. Instead `install-htaccess.sh` records the
hash of the file it just installed in `data/htaccess-manifest.json`, and this
compares the live file against that record. The record is written by the only
thing that is supposed to change the file, so a difference means somebody else
changed it -- which is the actual question. It also gets `--preview-only` right
for free: composing a preview block onto the routing is an install, it updates
the record, and the site does not spend its preview window reporting drift.

A SITE WITH NO RECORD IS NOT A SITE THAT PASSED. No manifest means this cannot
answer question 2, and it says so -- `unresolved`, with the reason, never a
quiet pass. Same for a server it could not reach at all. That distinction is the
one thing `VERIFICATION.md` asks for by name, and the old exit-code contract
could not express it.

THE MAIL QUEUE IS A PROPERTY OF THE BOX, NOT OF THE SITE. One machine sends for
every domain on the account, so five sites checked individually will report one
stuck queue five times. The finding names the host rather than the site so a
reader can see it is one problem, and `scope` on the result says `server`.
Deduplicating across sites belongs to whatever presents the sweep, not here.
"""

from __future__ import annotations

from src.execution.base import CommandRunner
import posixpath
from typing import Any, Dict, List, Optional, Tuple

from src.health import severity
from src.health.data_guard import DATA_DIRS, DataGuardListing
from src.health.htaccess_drift_check import (  # noqa: F401 -- re-exported: callers and tests read them here
    HTACCESS_DRIFT,
    HTACCESS_MANIFEST_PATH,
    HTACCESS_MAX_LINES,
    MANIFEST_MAX_LINES,
    NO_HTACCESS,
    NO_HTACCESS_MANIFEST,
    UNREADABLE_HTACCESS_MANIFEST,
    HtaccessDriftCheck,
    sha256_of,
)
from src.health.remote_file_reader import RemoteFileReader, is_absent
from src.health.server_health_subcheck import COMMAND_FAILED, unresolved
from src.health.stray_php_check import (  # noqa: F401 -- re-exported: callers and tests read them here
    STRAY_PHP,
    UNFETCHED,
    UNFETCHED_RECORD,
    StrayPhpCheck,
    expectations,
    unexpected_php,
)
from src.logging.logger import logger
from src.config.site_kind import is_static

#: `mailq` prints this and nothing else when there is nothing waiting. Matched
#: as a whole line rather than as a substring, so a queued message that happens
#: to quote the phrase cannot read as an empty queue.
EMPTY_QUEUE_LINE = "Mail queue is empty"

#: Sub-check names. Stable: a runbook and the dashboard both use them.
#: (HTACCESS_DRIFT and STRAY_PHP live with their checks, imported above.)
MAIL_QUEUE = "mail_queue"
DATA_GUARD = "data_guard"

#: Why a sub-check could not reach a verdict, as a code rather than as prose to
#: match on. The drift and stray-PHP codes, and COMMAND_FAILED, are imported above.
NO_CONNECTION = "no_connection"
NO_WEB_ROOT = "no_web_root"

#: Codes that mean the server left no usable record and somebody should do
#: something about it. Everything else means Site Ops could not get far enough
#: to ask -- no connection, no web root -- and those have their own checks
#: already reporting them. A second voice for one unplugged server is how a
#: reader learns to skim alarms.
REPORTABLE_CODES = frozenset({NO_HTACCESS_MANIFEST, UNREADABLE_HTACCESS_MANIFEST, NO_HTACCESS,
                              UNFETCHED_RECORD})


def findings(result: Optional[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """(severity, text) for each sub-check worth a line on the dashboard.

    Graded per sub-check, not as one "Server health" finding, because the
    questions are not worth the same:

      - stray PHP is CRITICAL. On a static site, executable code that no deploy
        and no installer record accounts for is the shape of a planted script,
        which is the ladder's "something unsafe is exposed". The operator's ruling,
        09/14/2026.
      - a stuck mail queue, an edited `.htaccess` or a `data/` seal Apache
        cannot obey is DEGRADED (the secrets stay owner-only, so nothing is
        served; the deny rule is just not doing its job): each is worth
        somebody's afternoon, none means the site is down, and if routing
        were actually broken the HTTP checks would already be shouting.
      - a sub-check that could not answer because a record is missing is a
        NOTICE, and only for the codes in REPORTABLE_CODES. A whole run that
        could not start (no connection, no web root) has no sub-checks and says
        nothing here: those have their own checks already reporting them.
    """
    out: List[Tuple[str, str]] = []
    for check in (result or {}).get("checks") or []:
        status = check.get("status")
        text = check.get("detail") or check.get("name")
        if status == "fail":
            grade = severity.CRITICAL if check.get("name") == STRAY_PHP else severity.DEGRADED
            out.append((grade, f"Server health: {text}"))
        elif status == "unresolved" and check.get("reason_code") in REPORTABLE_CODES:
            out.append((severity.NOTICE, f"Server health not fully checked: {text}"))
    return out


class ServerHealthCheck:
    """Mail queue, `.htaccess` drift, stray PHP and the `data/` seal, over a read-only connection."""

    def __init__(self, site_config: Dict[str, Any], executor: CommandRunner):
        self.site_config = site_config
        self.executor = executor
        self.host = site_config.get("ssh_host")
        self.root = (site_config.get("static_root") or site_config.get("wp_path") or "").rstrip("/")
        self._reader = RemoteFileReader(executor)

    # -- the four questions -------------------------------------------------

    def check_mail_queue(self) -> Dict[str, Any]:
        result = self._reader.execute_retrying("mailq")
        if not result.success:
            detail = (result.stderr or "").strip() or f"exit {result.exit_code}"
            return self._unresolved(MAIL_QUEUE, COMMAND_FAILED,
                                    f"could not read the mail queue ({detail})")

        lines = [line.rstrip() for line in (result.stdout or "").splitlines() if line.strip()]
        if any(line.strip() == EMPTY_QUEUE_LINE for line in lines):
            return {"name": MAIL_QUEUE, "status": "pass", "scope": "server", "host": self.host,
                    "detail": "the queue is empty"}
        return {
            "name": MAIL_QUEUE, "status": "fail", "scope": "server", "host": self.host,
            "detail": f"{self.host or 'this server'} has mail waiting in its queue",
            "queue": lines[:40],
        }

    def check_htaccess_drift(self) -> Dict[str, Any]:
        return HtaccessDriftCheck(self.executor, self.root).run()

    def check_data_guard(self) -> Dict[str, Any]:
        """Whether each sealed folder this site has can be obeyed by Apache (data_guard.py)."""
        problems: List[str] = []
        sealed: List[str] = []
        for folder in DATA_DIRS:
            path = posixpath.join(self.root, folder) + "/"
            listing = self._reader.execute_retrying(f"ls -la {path}")
            if not listing.success:
                if is_absent(listing):
                    continue
                detail = (listing.stderr or "").strip() or f"exit {listing.exit_code}"
                return self._unresolved(DATA_GUARD, COMMAND_FAILED, f"could not list {path} ({detail})")
            judged = DataGuardListing(folder, listing.stdout or "")
            if not judged.is_readable:
                return self._unresolved(DATA_GUARD, COMMAND_FAILED,
                                        f"the listing of {path} did not include the folder itself")
            sealed.append(folder)
            problems.extend(judged.problems())

        if problems:
            return {"name": DATA_GUARD, "status": "fail", "folders": sealed, "problems": problems,
                    "detail": "the sealed data folder is not sealed the way Apache can obey: "
                              + "; ".join(problems)}
        detail = (f"{', '.join(f + '/' for f in sealed)} sealed: deny rule readable, everything else owner-only"
                  if sealed else "no data folder on this site, so nothing to seal")
        return {"name": DATA_GUARD, "status": "pass", "folders": sealed, "detail": detail}

    def check_stray_php(self) -> Dict[str, Any]:
        return StrayPhpCheck(self.site_config, self.executor, self.root, self._reader).run()

    # -- putting the four together -----------------------------------------

    def run_full_check(self) -> Dict[str, Any]:
        if not is_static(self.site_config):
            # A WordPress site has its own server-side checks and a web root
            # full of legitimate PHP. "Does not apply here" is an answer.
            return {"status": "not_applicable",
                    "reason": "these checks are for a static site's deploy target"}
        if not self.executor:
            return self._skipped(NO_CONNECTION, "no connection to this site's server")
        if not self.root:
            return self._skipped(NO_WEB_ROOT, "no web root recorded for this site")

        try:
            checks = [self.check_mail_queue(), self.check_htaccess_drift(), self.check_stray_php(),
                      self.check_data_guard()]
        except Exception as e:
            logger.warning(
                f"server health checks raised for '{self.site_config.get('site_name')}': {e}")
            return self._skipped(COMMAND_FAILED, f"the server health checks raised: {e}")

        failed = [c for c in checks if c["status"] == "fail"]
        unresolved = [c for c in checks if c["status"] == "unresolved"]

        if failed:
            status = "fail"
        elif unresolved:
            # Two answers and one gap is not three answers. Reported as a check
            # that could not finish -- exit 2 to a caller, a notice on the sweep
            # -- rather than as a pass with a footnote nobody reads.
            status = "skipped"
        else:
            status = "pass"

        return {
            "status": status,
            "reason_code": unresolved[0].get("reason_code") if (status == "skipped" and unresolved) else None,
            "reason": "; ".join(c["detail"] for c in unresolved) if status == "skipped" else None,
            "checks": checks,
            "passed": [c["name"] for c in checks if c["status"] == "pass"],
            "failed": [c["name"] for c in failed],
            "unresolved": [c["name"] for c in unresolved],
            "host": self.host,
            "web_root": self.root,
        }

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _unresolved(name: str, code: str, detail: str) -> Dict[str, Any]:
        return unresolved(name, code, detail)

    @staticmethod
    def _skipped(code: str, reason: str) -> Dict[str, Any]:
        return {"status": "skipped", "reason_code": code, "reason": reason,
                "checks": [], "passed": [], "failed": [], "unresolved": []}

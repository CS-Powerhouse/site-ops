"""Whether the database a site's contact form writes to still answers.

Every site in this fleet is static, so the obvious assumption is that none of
them has a database and this check has nothing to do. That assumption is wrong,
and the way it is wrong is the reason this exists: `submit.php` -- the contact
form handler on three sites -- makes a **backup
insert into a `submissions` table** alongside sending the mail. Confirmed in the
source on 2026-09-07, and confirmed live: all three databases answer.

That insert is the quietest thing in the estate to lose. The visitor still sees
the thank-you page, the email still arrives, and the only sign that the durable
copy stopped being written is a table that quietly stops growing. Nothing looks
wrong from outside, which is the shape of failure this app exists for.

## Why the exit code is not the answer

`mysqladmin ping` **exits 0 when the connection is refused**. Measured against
the live server on 2026-09-07 with a deliberately wrong password and again with
a non-existent user: both printed `Access denied` on stderr and both returned
exit status 0.

So the obvious implementation -- run it, trust the exit code -- would report
every database healthy forever, including the morning after a credential
rotation. This repository has already paid for that lesson once in a different
costume: `mysqldump | gzip` reported *gzip's* status, and every database backup
taken before 2026-08-27 was an empty file recorded as a success. The verdict
here is read from the output, and the exit code is recorded but never trusted.

## Why there is no latency verdict

The health checklist asks for "response latency on database queries". This does
not report one, because it cannot measure one honestly. The command runs over
SSH, and the SSH round trip swamps the database entirely -- measured
2026-09-07, a `mysqladmin --version` that touches no database at all took 648ms
and 1284ms on two consecutive runs, while a real ping to the database took 435ms
to 622ms. The database's contribution is smaller than the noise in the transport
carrying the question.

The round trip is recorded for information and named for what it is. A number
labelled "database latency" that is really SSH variance is worse than no number,
because someone will eventually make a decision with it.
"""

from __future__ import annotations

from src.execution.base import CommandRunner
import shlex
import time
from typing import Any, Dict, Optional

from src.config.loader import SiteConfigManager
from src.logging.logger import logger

PING_TIMEOUT = 25

#: What a reachable server says. Checked in stdout rather than inferred from the
#: exit status, for the reason in the module docstring.
ALIVE = "mysqld is alive"

#: Phrases that mean the server was reached but would not let us in. Worth
#: separating from any other failure: a refused credential is a different job
#: from a server that is down, and the row should say which.
DENIED_MARKERS = ("access denied", "using password: no")


class DatabaseHealthCheck:
    """One `mysqladmin ping` for a site that has a database configured.

    Runs over the site's own SSH executor -- the same connection the backup
    subsystem already uses for `mysqldump` -- rather than the read-only wrapper
    the log check gets: the password travels as stdin, and the read-only
    wrapper's guarantee is better kept narrow than bent to fit this.

    The password is sent to the server as an option file on stdin, never in the
    command text. A password on the command line (`MYSQL_PWD=... mysqladmin`)
    shows in the server's process list and in any log of commands, and one
    reached a session's output that way on 10/05/2026.
    """

    def __init__(self, site_config: Dict[str, Any], executor: CommandRunner,
                 db_password: Optional[str] = None):
        self.site_config = site_config
        self.site_name = site_config.get("site_name") or ""
        self.executor = executor
        self.host = site_config.get("db_host")
        self.user = site_config.get("db_user")
        self.name = site_config.get("db_name")
        self.password = db_password if db_password is not None else self._stored_password()

    def _stored_password(self) -> str:
        try:
            credentials = SiteConfigManager.load_credentials()
        except Exception as e:
            logger.debug(f"Could not read credentials for '{self.site_name}': {e}")
            return ""
        return (credentials.get(self.site_name) or {}).get("db_password") or ""

    def _command(self) -> str:
        # No database name: `ping` asks the server whether it is answering, and
        # naming a schema would turn a missing database into an authentication
        # failure. The password is not here: it arrives on stdin as the option
        # file `--defaults-extra-file` reads, which must be the first option.
        return (
            f"mysqladmin --defaults-extra-file=/dev/stdin "
            f"-h {shlex.quote(self.host)} -u {shlex.quote(self.user)} ping"
        )

    def _option_file(self) -> bytes:
        """The `[client]` option file carrying the password, quoted the way MySQL reads it."""
        escaped = (self.password.replace("\\", "\\\\").replace('"', '\\"')
                   .replace("\n", "\\n").replace("\r", "\\r"))
        return f'[client]\npassword="{escaped}"\n'.encode("utf-8")

    def run_full_check(self) -> Dict[str, Any]:
        if not self.executor:
            return {"status": "skipped", "reason": "no connection to this site's server"}
        if not (self.host and self.user):
            # The honest answer for a site with no database at all. Two of the
            # five are in this state and it is not a finding.
            return {"status": "not_applicable",
                    "reason": "no database configured for this site"}
        if not self.password:
            # Distinguished from a failure on purpose: nobody asked the server
            # anything, so nothing is known about it.
            return {"status": "skipped", "database": self.name,
                    "reason": "no database password stored for this site"}

        if not hasattr(self.executor, "execute_input"):
            return {"status": "skipped", "database": self.name,
                    "reason": "this connection cannot pass the password on stdin"}

        started = time.time()
        try:
            res = self.executor.execute_input(self._command(), self._option_file(),
                                              timeout=PING_TIMEOUT)
        except Exception as e:
            return {"status": "skipped", "database": self.name,
                    "reason": f"could not run the check: {str(e)[:160]}"}
        round_trip_ms = int((time.time() - started) * 1000)

        output = f"{res.stdout or ''}\n{res.stderr or ''}"
        lowered = output.lower()

        out: Dict[str, Any] = {
            "database": self.name,
            "db_host": self.host,
            # Named for what it measures. See the module docstring: this is
            # dominated by SSH and is not a database latency figure.
            "ssh_round_trip_ms": round_trip_ms,
            # Recorded so a future reader can see it was considered and
            # deliberately not used as the verdict.
            "exit_code": res.exit_code,
        }

        if ALIVE in lowered:
            out["status"] = "pass"
            return out
        if any(marker in lowered for marker in DENIED_MARKERS):
            out["status"] = "fail"
            out["reason"] = "the server answered but refused the credentials"
            return out
        out["status"] = "fail"
        out["reason"] = (output.strip().replace("\n", " ")[:200]
                         or "no answer from mysqladmin")
        return out

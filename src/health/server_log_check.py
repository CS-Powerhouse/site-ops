from src.execution.base import CommandRunner
import datetime
import re
from types import MappingProxyType
from typing import Any, Callable, Dict, Optional, Protocol

from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.config.site_logs import SiteLogLocation
from src.execution.read_only import ReadOnlyExecutor
from src.health.disk_capacity_cache import (  # noqa: F401 -- re-exported for older importers
    DISK_MIN_SECONDS_BETWEEN_CHECKS,
    _disk_cache_age,
    _disk_cache_path,
    _load_disk_cache,
    _save_disk_cache,
)
from src.health.live_link_evidence import LiveLinkEvidence
from src.health.log_classify import ACCESS_LINE, classify, parse_404s, summarise
from src.health.server_log_times import (  # noqa: F401 -- re-exported for older importers
    ACCESS_TIME_RE,
    ERROR_TIME_RE,
    RECENT_WINDOW_MINUTES,
    _describe_window,
    _newest,
    _parse_access_time,
    _parse_error_time,
    _recency,
)

# DreamHost's default log rotation is daily, and the unsuffixed filename
# (access.log / error.log) is always the current, in-progress day -- rotated
# copies get a date suffix (access.log.2026-08-29) or become a symlink
# (access.log.0). That means the current file already covers "since
# midnight"; this deliberately reads only that file, not the rotated history.
#
# Bounding the file to one day is not the same as knowing when inside that day
# something happened, which is what RECENT_WINDOW_MINUTES below is for.
ACCESS_LOG_TAIL_LINES = 3000
ERROR_LOG_TAIL_LINES = 1000

# Apache combined log format: `... "METHOD /path HTTP/1.1" STATUS SIZE ...`
STATUS_CODE_RE = re.compile(r'"\s+(\d{3})\s+\d+')

# Some 403s are normal background noise. These thresholds are for "worth
# surfacing as degraded", not "any nonzero count is bad" -- the raw counts
# are always reported regardless of whether they cross this line.
ELEVATED_5XX_THRESHOLD = 5
ELEVATED_403_THRESHOLD = 20

# There is deliberately no 404 threshold any more. A single count mixes scanner
# probes, retired URLs and genuinely broken links, and measured across the fleet
# on 2026-09-06 the probes were only 9-24% of it -- so a threshold on the total
# alarmed mostly on the site's history. src/health/log_classify.py separates the
# three, and only the third degrades anything.

# How recent a fault must be to still degrade a site is RECENT_WINDOW_MINUTES,
# in server_log_times.py beside the code that dates each line.

#: Disk usage above this is worth saying out loud; above the second, it is
#: worth acting on today. DreamHost enforces a quota per plan, and the failure
#: when it is reached is not a clean error -- deploys write partial files,
#: backups truncate, and the site keeps serving so nothing looks wrong.
#: 2026-09-07: *"We just don't want to be hammering our server to the point it
#: degrades service."* A full disk is the quietest way that happens.
DISK_NOTICE_PERCENT = 85
DISK_DEGRADED_PERCENT = 93


class LockedPortal(Protocol):
    """A portal its site declares locked (`declared_portal.DeclaredPortal`)."""

    def is_under_portal(self, path: str) -> bool: ...


def _no_declared_portal(site_config: dict[str, Any]) -> LockedPortal | None:
    return None


#: Where each edition learns of a locked portal: the site's own checkout, which
#: only the estate has beside this app (`declared_portal.declared_locked_portal`).
_LOCKED_PORTAL = MappingProxyType({
    Edition.PUBLIC: _no_declared_portal,
    Edition.ESTATE: EstateHook("src.health.declared_portal", "declared_locked_portal"),
})


class ServerLogHealthCheck:
    """Server-side error/access log checks, run over whatever executor it is
    handed -- no new credentials or access, just a different command.

    Whatever it is handed is wrapped in `src/execution/read_only.py` first, so
    this check can read logs and a disk summary and can do nothing else.

    For a WordPress site the connection underneath is the SSH executor already
    open for WP-CLI. For a static site it is the same thing, resolved from that
    site's `credential_profile` in `sites.yaml`.

    Static sites were out of scope until 2026-09-06, on the reasoning that
    the deploy tool owns their server access. What changed is that the
    fleet has no WordPress sites left, so a WordPress-only check was running
    nowhere at all while the health checklist still called for error-log
    monitoring.

    The first fix for that borrowed the connection out of the site's `.env` in
    the deploy tool's tree at run time, on the reasoning above. That was wrong, and
    had been wrong for three days before it was written:
    a ruling in the hub had said that deploy connectivity comes *from*
    Site Ops and that those per-site `.env` copies are the thing being deleted.
    Corrected 2026-09-07.

    The PHP-fatal scan is not dead weight on a static site: the contact-form
    relay is PHP, and a fatal in it is a form silently not submitting.
    """

    @classmethod
    def for_site(cls, site_config: Dict[str, Any], executor: CommandRunner) -> Optional["ServerLogHealthCheck"]:
        """A log check for this site, or None when nothing can reach its logs.

        Only over a remote connection: a LocalExecutor would run `tail` against
        this Windows machine and report on files that are not the site's, which
        is worse than not looking. None is an ordinary answer -- a site with no
        SSH host -- and is reported as a skipped check, not a failure. The
        connection is wrapped read-only: a check that only reads should not hold
        the ability to write (src/execution/read_only.py).
        """
        if not executor or not site_config.get("ssh_host"):
            return None
        return cls(site_config, ReadOnlyExecutor(executor), locked_portal=_LOCKED_PORTAL[Edition.from_environment()](site_config))

    def __init__(self, site_config: Dict[str, Any], executor: CommandRunner,
                 fetch_referrers: Optional[Callable] = None,
                 fetch_status: Optional[Callable] = None,
                 locked_portal: Optional[LockedPortal] = None):
        self.site_config = site_config
        # A portal the site declares locked answers every request 503 on purpose, and this
        # app's own portal check asks it twice a run: those are the lock, not the server
        # failing. Counted apart, never as 5xx.
        self.locked_portal = locked_portal
        self.executor = executor
        # Injected so the classification can be tested without a network, and
        # so a caller that should not make outbound requests can pass one that
        # returns nothing.
        evidence = LiveLinkEvidence(site_config)
        self.fetch_referrers = fetch_referrers or evidence.referrer_pages
        # Injected for the same reason: a caller that must not reach the network
        # passes one that returns nothing, and the classifier then leaves every
        # candidate as broken rather than clearing it on no evidence.
        self.fetch_status = fetch_status or evidence.path_statuses
        self.log_location = SiteLogLocation.for_site(site_config)
        self.log_domain = self.log_location.domain if self.log_location else None

    def _tail(self, path: str, lines: int, timeout: int = 20):
        # No `2>&1`. Both callers already read stderr on failure, so folding it
        # into stdout bought nothing and cost two things: a warning printed to
        # stderr could be parsed as a log line, and the redirect made the
        # command indistinguishable from one chaining a second command, which
        # the read-only executor static sites borrow refuses outright.
        return self.executor.execute(f"tail -n {lines} {path}", timeout=timeout)

    def check_access_log(self) -> Dict[str, Any]:
        """Parse the current access log for 5xx/403/404 status codes."""
        if not self.log_domain:
            return {"status": "skipped", "reason": "could not determine domain from health_check_url"}

        path = self.log_location.access_log
        res = self._tail(path, ACCESS_LOG_TAIL_LINES)
        if not res.success:
            return {"status": "skipped", "reason": f"could not read {path}: {(res.stderr or res.stdout or '').strip()[:300]}"}

        lines = res.stdout.splitlines()

        counts = {"5xx": 0, "403": 0, "404": 0}
        lock_answers = 0
        samples = {"5xx": [], "403": [], "404": []}
        times = {"5xx": [], "403": [], "404": []}
        all_times = []
        for line in lines:
            stamp = _parse_access_time(line)
            if stamp is not None:
                all_times.append(stamp)
            match = STATUS_CODE_RE.search(line)
            if not match:
                continue
            code = match.group(1)
            bucket = "5xx" if code.startswith("5") else code if code in ("403", "404") else None
            if bucket is None:
                continue
            if code == "503" and self._is_lock_answer(line):
                lock_answers += 1
                continue
            counts[bucket] += 1
            if stamp is not None:
                times[bucket].append(stamp)
            if len(samples[bucket]) < 5:
                samples[bucket].append(line[:300])

        # The newest request in the file is what "now" means to the server.
        latest = _newest(all_times)
        last_5xx, age_5xx, recent_5xx = _recency(times["5xx"], latest, counts["5xx"])

        # The 404s get taken apart rather than counted: a probe, a retired URL
        # and a live page linking to a dead one are three different facts.
        labelled, kinds = classify(
            parse_404s(lines), self.log_domain,
            fetch_referrers=self.fetch_referrers,
            fetch_status=self.fetch_status,
        )
        not_found = summarise(labelled, kinds)

        elevated = (
            counts["5xx"] >= ELEVATED_5XX_THRESHOLD
            or counts["403"] >= ELEVATED_403_THRESHOLD
        )
        # A 5xx only degrades while it is still recent. An old one is still
        # reported and still counted -- it just stops claiming that a visitor is
        # being failed right now, which is the claim that was wrong once the
        # fault was fixed and the lines stayed in the file.
        degraded = (
            (counts["5xx"] > 0 and recent_5xx)
            or elevated
            or not_found["status"] == "degraded"
        )
        if degraded:
            status = "degraded"
        elif counts["5xx"] > 0:
            status = "notice"
        else:
            status = "pass"
        return {
            "status": status,
            "counts": counts,
            "portal_lock_answers": lock_answers,
            "samples": samples,
            "not_found": not_found,
            "five_xx_last_seen": last_5xx,
            "five_xx_age_minutes": age_5xx,
            "five_xx_recent": recent_5xx,
            "log_latest": latest.isoformat(sep=" ") if latest else None,
            "window": _describe_window(len(lines), ACCESS_LOG_TAIL_LINES, all_times, "requests"),
        }

    def _is_lock_answer(self, line: str) -> bool:
        if self.locked_portal is None:
            return False
        match = ACCESS_LINE.match(line)
        return bool(match) and self.locked_portal.is_under_portal(match.group(3))

    def check_error_log(self, reference: Optional[datetime.datetime] = None) -> Dict[str, Any]:
        """Scan the current error log for PHP fatal errors.

        `reference` is the newest timestamp the access log carries, used as the
        server's idea of "now" when deciding whether a fatal is still recent.
        """
        if not self.log_domain:
            return {"status": "skipped", "reason": "could not determine domain from health_check_url"}

        path = self.log_location.error_log
        res = self._tail(path, ERROR_LOG_TAIL_LINES)
        if not res.success:
            return {"status": "skipped", "reason": f"could not read {path}: {(res.stderr or res.stdout or '').strip()[:300]}"}

        lines = res.stdout.splitlines()
        all_times = [t for t in (_parse_error_time(line) for line in lines) if t is not None]
        fatal_times = [
            t for t in (_parse_error_time(line) for line in lines if "PHP Fatal error" in line)
            if t is not None
        ]
        fatal_lines = [line[:300] for line in lines if "PHP Fatal error" in line]

        # `reference` prefers the access log's clock, passed in by run_full_check.
        # The error log is sparse by nature -- a site with no errors writes
        # nothing to it for days -- so its own newest line is a poor stand-in for
        # "now" and would make every fatal look recent by comparison with itself.
        latest = reference or _newest(all_times)
        last_fatal, age_fatal, recent_fatal = _recency(fatal_times, latest, len(fatal_lines))

        if fatal_lines and recent_fatal:
            status = "degraded"
        elif fatal_lines:
            # Still found, still shown -- but dated, so it no longer asserts
            # that the contact form is failing for someone right now.
            status = "notice"
        else:
            status = "pass"
        return {
            "status": status,
            "fatal_error_count": len(fatal_lines),
            "samples": fatal_lines[:5],
            "fatal_last_seen": last_fatal,
            "fatal_age_minutes": age_fatal,
            "fatal_recent": recent_fatal,
            "window": _describe_window(len(lines), ERROR_LOG_TAIL_LINES, all_times, "lines"),
        }

    def check_disk(self) -> Dict[str, Any]:
        """How full the filesystem holding this site is.

        One `df -h` over the connection already open for the log tails, so it
        adds a single command per site per run and no new connection. That
        matters here more than usual: the point of the check is to notice
        resource pressure, and a check that itself loaded the server would be
        contributing to the thing it reports.

        Reported for the home directory rather than for `/`, because on shared
        hosting `/` is the provider's problem and the quota that actually stops
        a deploy is the account's.
        """
        # One volume, one hour. See DISK_MIN_SECONDS_BETWEEN_CHECKS above:
        # the key is the host and account, not the site, because that is what
        # `df` is actually measuring and what five sites here share.
        key = f"{getattr(self.executor, 'user', '?')}@{getattr(self.executor, 'host', '?')}"
        cache = _load_disk_cache()
        entry = cache.get(key)
        if entry:
            age = _disk_cache_age(entry)
            if age is not None and age < DISK_MIN_SECONDS_BETWEEN_CHECKS:
                cached = dict(entry)
                cached["from_cache"] = True
                cached["age_seconds"] = int(age)
                return cached

        res = self.executor.execute("df -h ~", timeout=20)
        if not res.success:
            return {"status": "skipped",
                    "reason": f"could not read disk usage: {(res.stderr or res.stdout or '').strip()[:200]}"}

        lines = [line for line in res.stdout.splitlines() if line.strip()]
        if len(lines) < 2:
            return {"status": "skipped", "reason": "df returned no usable rows"}

        # `Filesystem Size Used Avail Use% Mounted` -- take the last row, since
        # a long device name makes df wrap onto a second line.
        fields = lines[-1].split()
        percent = None
        for field in fields:
            if field.endswith("%"):
                try:
                    percent = int(field.rstrip("%"))
                except ValueError:
                    pass
        if percent is None:
            return {"status": "skipped", "reason": f"could not parse a use% from {lines[-1][:120]!r}"}

        if percent >= DISK_DEGRADED_PERCENT:
            status = "degraded"
        elif percent >= DISK_NOTICE_PERCENT:
            status = "notice"
        else:
            status = "pass"

        result = {
            "status": status,
            "use_percent": percent,
            "size": fields[1] if len(fields) > 1 else None,
            "available": fields[3] if len(fields) > 3 else None,
            "raw": lines[-1][:200],
            # Said out loud because the same number appears on every site's row.
            # Without this, five identical percentages read as five independent
            # measurements of five separate disks.
            "shared_scope": "One volume shared by every site on this account.",
            "checked_at": datetime.datetime.now(datetime.timezone.utc)
                                  .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "from_cache": False,
        }
        cache[key] = result
        _save_disk_cache(cache)
        return result

    def run_full_check(self) -> Dict[str, Any]:
        access_log = self.check_access_log()
        # The access log's newest line is the server's own "now", and it is far
        # better evidence of it than the error log's, which on a healthy site
        # may not have been written to since yesterday.
        reference = None
        if access_log.get("log_latest"):
            reference = datetime.datetime.fromisoformat(access_log["log_latest"])
        error_log = self.check_error_log(reference=reference)

        disk = self.check_disk()

        statuses = [access_log.get("status"), error_log.get("status"), disk.get("status")]
        if "degraded" in statuses:
            status = "degraded"
        elif all(s == "skipped" for s in statuses):
            # Nothing was read, so "pass" would be a claim about logs nobody
            # looked at -- the same lie as reporting a failed browser probe as a
            # site outage, pointing the other way.
            status = "skipped"
        elif "notice" in statuses:
            # Something was found and dated to earlier than the recent window.
            # Reported, not alarmed on.
            status = "notice"
        else:
            status = "pass"
        return {"status": status, "access_log": access_log, "error_log": error_log,
                "disk": disk}

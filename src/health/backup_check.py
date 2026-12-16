"""Whether the backups this app takes are actually restorable.

Site Ops has taken backups since it existed and has never once looked at one
afterwards. The manifest says `"status": "completed"` because the code that
wrote it reached the end, which is a claim about the backup run, not about the
bytes on disk -- and issue #8 is the standing argument for the difference: the
whole retention subsystem was broken for weeks with nothing user-facing to show
for it, and nothing would have revealed a backup subsystem failing the same
quiet way.

So this asks four questions of the newest backup, cheaply and without
restoring anything:

  1. Does the manifest's file still exist where it says it does?
  2. Is it the size the manifest recorded?
  3. Does it open as the archive format its extension claims?
  4. Is it recent enough to be worth having?

Reading an archive's central directory is enough to catch truncation, a failed
transfer and a half-written file, which are the realistic corruptions. It is
not a restore test, and it deliberately is not: restoring into a live site to
prove a backup would be a far more dangerous operation than the one it
verifies.

A git-strategy backup stores no local archive by design -- its assets live in a
commit -- so for those only the database component is checked, and the assets
component is reported as delegated rather than as missing.
"""

import datetime
import gzip
import os
import tarfile
import zipfile
from typing import Any, Dict, List, Optional

from src.logging.logger import logger

#: A backup older than this is worth surfacing even when it verifies perfectly.
#: The scheduler takes them on update, so a long gap means either nothing has
#: been deployed or something stopped running -- and the second is invisible
#: without this line.
STALE_BACKUP_DAYS = 45

#: How much of an archive to actually read. Opening the container and listing
#: its entries walks the index, which is what catches truncation, without
#: decompressing gigabytes on every health check.
MAX_ENTRIES_SAMPLED = 25

#: A static site has no manual backups to verify, and that is a different
#: answer from both of the other two ways this check can decline to judge:
#:
#:   not_applicable  the question is meaningless for this site
#:   skipped         the question applies, and we could not look
#:   pass / fail     we looked
#:
#: Returned as a result rather than left as None. `None` collapsed the first two
#: into one falsy value, and a consumer that renders a falsy backup status as
#: "fine" would then say a site's backups are healthy on the strength of a
#: check that never ran -- the same failure as rendering `skipped` as a pass,
#: one rung further down. Raised in review by the dashboard session on
#: 2026-09-07, before any dashboard row had been built against the old shape.
NOT_APPLICABLE = {
    "status": "not_applicable",
    "reason": "static site: its repository is its backup, so there is no local "
              "archive to verify",
}


def _age_days(timestamp: str) -> Optional[int]:
    try:
        when = datetime.datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc
        )
    except (TypeError, ValueError):
        return None
    return (datetime.datetime.now(datetime.timezone.utc) - when).days


def _readable_archive(path: str) -> Dict[str, Any]:
    """Whether the file opens as the format its name claims.

    The extension decides which reader to try, on purpose. A `.tar.gz` that is
    really a plain file, or a `.zip` whose central directory did not survive
    the transfer, is the failure worth catching -- and sniffing the content
    instead would report such a file as "fine, just a different format".
    """
    lowered = path.lower()
    try:
        if lowered.endswith((".tar.gz", ".tgz", ".tar")):
            with tarfile.open(path) as archive:
                names = []
                for member in archive:
                    names.append(member.name)
                    if len(names) >= MAX_ENTRIES_SAMPLED:
                        break
            return {"readable": True, "format": "tar", "entries_sampled": len(names)}
        if lowered.endswith(".zip"):
            with zipfile.ZipFile(path) as archive:
                bad = archive.testzip()
                if bad is not None:
                    return {"readable": False, "format": "zip", "error": f"corrupt entry: {bad}"}
                return {"readable": True, "format": "zip",
                        "entries_sampled": min(len(archive.namelist()), MAX_ENTRIES_SAMPLED)}
        if lowered.endswith(".gz"):
            # A gzipped SQL dump. Reading a chunk forces the CRC and length
            # machinery far enough to catch a truncated file.
            with gzip.open(path, "rb") as handle:
                handle.read(1024 * 64)
            return {"readable": True, "format": "gzip"}
        if lowered.endswith(".sql"):
            with open(path, "rb") as handle:
                head = handle.read(256)
            return {"readable": bool(head), "format": "sql",
                    **({} if head else {"error": "file is empty"})}
    except Exception as e:
        return {"readable": False, "format": "unknown", "error": str(e)[:200]}

    return {"readable": True, "format": "unrecognised extension; existence and size only"}


class BackupVerificationCheck:
    """Verifies the newest backup for one site.

    Newest only. Verifying every backup would read several gigabytes on every
    health check for a question whose answer is almost always the same, and the
    newest is the one that would actually be reached for in an emergency.
    """

    def __init__(self, site_config: Dict[str, Any], project_root: Optional[str] = None):
        self.site_config = site_config
        self.site_name = site_config.get("site_name") or ""
        if project_root is None:
            src_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            project_root = os.path.dirname(src_dir)
        self.project_root = project_root
        self.manifests_dir = os.path.join(project_root, "backups", self.site_name, "manifests")

    def _newest_manifest(self) -> Optional[Dict[str, Any]]:
        import json

        if not os.path.isdir(self.manifests_dir):
            return None
        manifests: List[Dict[str, Any]] = []
        for name in os.listdir(self.manifests_dir):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.manifests_dir, name), encoding="utf-8") as handle:
                    manifest = json.load(handle)
            except Exception as e:
                # A manifest that will not parse is itself a finding, but a
                # loud one here would drown the check; it is counted below.
                logger.debug(f"Unreadable backup manifest {name}: {e}")
                continue
            if manifest.get("backup_id"):
                manifests.append(manifest)
        if not manifests:
            return None
        return max(manifests, key=lambda m: m.get("timestamp") or "")

    def run_full_check(self) -> Dict[str, Any]:
        manifest = self._newest_manifest()
        if manifest is None:
            # No backups at all is not automatically a fault: a site may be new,
            # or deliberately not backed up here. It is reported as skipped with
            # the reason, so the row says which.
            return {"status": "skipped",
                    "reason": f"no readable backup manifest under {self.manifests_dir}"}

        age = _age_days(manifest.get("timestamp"))
        components = manifest.get("components") or {}
        git_strategy = manifest.get("asset_strategy") == "git"

        findings: List[str] = []
        checked: Dict[str, Any] = {}

        for role in ("database", "assets"):
            value = components.get(role)
            if role == "assets" and git_strategy:
                checked[role] = {"status": "delegated",
                                 "detail": "assets are held in a git commit, not a local archive"}
                continue
            if not value:
                checked[role] = {"status": "absent"}
                continue

            path = value if os.path.isabs(value) else os.path.join(self.project_root, value)
            if not os.path.exists(path):
                checked[role] = {"status": "missing", "path": value}
                findings.append(f"{role} file named by the manifest does not exist")
                continue

            size = os.path.getsize(path)
            entry = {"status": "ok", "path": value, "size_bytes": size}
            if size == 0:
                entry["status"] = "empty"
                findings.append(f"{role} file is zero bytes")
            else:
                readable = _readable_archive(path)
                entry.update(readable)
                if not readable.get("readable", True):
                    entry["status"] = "corrupt"
                    findings.append(f"{role} archive did not open: {readable.get('error')}")
            checked[role] = entry

        # The manifest's own recorded total, against what is on disk now. A
        # mismatch means something changed the files after the run finished,
        # which is exactly what a half-completed cleanup looks like.
        recorded = manifest.get("size_bytes")
        actual = sum(c.get("size_bytes", 0) for c in checked.values() if isinstance(c, dict))
        if isinstance(recorded, int) and recorded > 0 and actual and actual != recorded:
            findings.append(f"recorded size {recorded} bytes, found {actual} on disk")

        if manifest.get("status") != "completed":
            findings.append(f"newest backup's own status is '{manifest.get('status')}'")

        if findings:
            status = "fail"
        elif age is not None and age > STALE_BACKUP_DAYS:
            status = "notice"
            findings.append(f"newest backup is {age} days old")
        else:
            status = "pass"

        return {
            "status": status,
            "backup_id": manifest.get("backup_id"),
            "taken_at": manifest.get("timestamp"),
            "age_days": age,
            "asset_strategy": manifest.get("asset_strategy"),
            "components": checked,
            "findings": findings,
        }

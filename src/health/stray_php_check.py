"""Whether a static site's web root holds a `.php` file no deploy or installer accounts for (server_health_check.py, question 3)."""

from __future__ import annotations

import json
import posixpath
from typing import Any, Dict, List, Tuple

from src.config.install_records import INSTALL_RECORDS_DIR, InstallRecord
from src.health.remote_file_reader import RemoteFileReader
from src.health.server_health_subcheck import COMMAND_FAILED, unresolved
from src.display.counts import counted

#: The sub-check's name. Stable: a runbook and the dashboard both use it.
STRAY_PHP = "stray_php"

#: A file's install record or deploy manifest is there but could not be read
#: this run, so whether the file is expected is unknown.
UNFETCHED_RECORD = "unfetched_record"

#: What `_manifest_php_routes` returns for a manifest that is there but could
#: not be read -- distinct from None, which means there is no manifest.
UNFETCHED = object()


def expectations(site_config: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Which `.php` files this site is supposed to have, and what is not its business.

    Declared in `sites.yaml` under `static_checks.server_health`, because
    a site should be checked for existing rather than
    for having had scripts copied into it. A site that declares nothing expects
    no PHP at all -- which is the truth for two of the five, and for the rest a
    missing declaration produces a false alarm rather than a false pass.
    """
    static_checks = site_config.get("static_checks") or {}
    config = static_checks.get("server_health") or {}
    expect = [str(p).strip("/") for p in (config.get("expect_php") or [])]
    ignore = [str(p).strip("/") + "/" for p in (config.get("ignore_prefixes") or [])]
    return expect, ignore


def unexpected_php(found: List[str], expect: List[str], ignore_prefixes: List[str]) -> List[str]:
    """The `.php` files nobody accounted for.

    Filtering happens here, in one language, against plain strings. The script
    this replaces made the same choice and wrote down why: an exclusion built
    into the remote command has to survive two layers of shell quoting, and one
    that silently stops matching defeats a check whose only job is to notice a
    surprise.
    """
    unexpected = []
    for path in found:
        if path in expect:
            continue
        if any(path.startswith(prefix) for prefix in ignore_prefixes):
            continue
        unexpected.append(path)
    return sorted(unexpected)


class StrayPhpCheck:
    """Lists the `.php` files under a web root and fails the ones no deploy manifest, install record or declaration names."""

    def __init__(self, site_config: Dict[str, Any], executor: Any, root: str,
                 reader: RemoteFileReader) -> None:
        self.site_config = site_config
        self.executor = executor
        self.root = root
        self._reader = reader

    def _manifest_php_routes(self, manifest_filename: str) -> Any:
        """The `.php` routes a deploy actually shipped, read from the manifest
        that deploy wrote (`deploy-manifest.mjs`) -- rather than a hand-typed
        copy in `sites.yaml` that drifts the moment a site's dependencies
        change. Returns None if there is no manifest to read (never deployed
        since manifests started, or not one this can parse), which the caller
        treats as "nothing extra to add" -- the static `expect_php` list still
        covers a site with no manifest yet. Returns UNFETCHED when the manifest
        is there and the read failed: its slot's files are then undecided.
        """
        text, missing = self._reader.fetch(posixpath.join(self.root, "data", manifest_filename))
        if text is None:
            return None if missing else UNFETCHED
        try:
            manifest = json.loads(text)
        except ValueError:
            return None
        entries = manifest.get("files") if isinstance(manifest, dict) else None
        if not isinstance(entries, dict):
            return None
        return [route.lstrip("/") for route in entries if route.lower().endswith(".php")]

    def _install_records(self) -> Tuple[List[InstallRecord], List[str], List[str]]:
        """Every install record on the server, the names of any read and found
        untrustworthy (install_records.py says why those excuse nothing), and
        the names of any whose read itself failed.

        The last two are kept apart because they mean opposite things. A record
        that came back malformed is evidence; a read that failed is a dropped
        round trip -- on 11/11/2026 one did, mid-sweep on a busy machine, and a
        reCAPTCHA file installed on 09/29 was reported CRITICAL as a planted
        script. No records directory is an ordinary answer -- nothing installed
        outside a deploy yet -- not a failure of this check.
        """
        directory = posixpath.join(self.root, INSTALL_RECORDS_DIR)
        listing = self.executor.execute(f"find {directory} -maxdepth 1 -name '*.json'")
        if not listing.success:
            return [], [], []
        records: List[InstallRecord] = []
        malformed: List[str] = []
        unfetched: List[str] = []
        for line in (listing.stdout or "").splitlines():
            path = line.strip()
            if not path:
                continue
            text = self._reader.read_whole_file(path)
            if text is None:
                unfetched.append(posixpath.basename(path))
                continue
            record = InstallRecord.from_json(text)
            if record is None:
                malformed.append(posixpath.basename(path))
            else:
                records.append(record)
        return records, malformed, unfetched

    def run(self) -> Dict[str, Any]:
        result = self.executor.execute(f"find {self.root} -iname '*.php'")
        if not result.success:
            detail = (result.stderr or "").strip() or f"exit {result.exit_code}"
            return unresolved(STRAY_PHP, COMMAND_FAILED,
                              f"could not list the .php files under {self.root} ({detail})")

        prefix = self.root + "/"
        found = []
        for line in (result.stdout or "").splitlines():
            path = line.strip()
            if not path:
                continue
            found.append(path[len(prefix):] if path.startswith(prefix) else path)

        expect, ignore = expectations(self.site_config)
        # What any installer placed outside a deploy -- this app's own secrets
        # installers and the deploy tool's lock-gate installer alike -- read from
        # the records they leave on the server rather than from a hand-kept
        # list here (install_records.py).
        records, unreadable_records, unfetched_records = self._install_records()
        for record in records:
            expect = expect + record.expected_paths
            ignore = ignore + record.ignored_prefixes

        # Self-deriving for the two slots that redeploy: whatever the live and
        # green manifests actually shipped is expected by definition, so a new
        # package (the plan-builder today, whatever is next) or a new site never needs
        # a matching hand-edit here to stay green.
        # A manifest that is there but could not be read leaves its slot's
        # files undecided below, never strays: on 11/11/2026 one unread green
        # manifest made 27 files one site's deploy shipped read as CRITICAL.
        unfetched_slots: List[str] = []
        for slot, manifest_name in (("_site", "deploy-manifest.json"),
                                    ("_site.green", "deploy-manifest.green.json")):
            routes = self._manifest_php_routes(manifest_name)
            if routes is UNFETCHED:
                unfetched_slots.append(slot)
            elif routes is not None:
                expect = expect + [f"{slot}/{route}" for route in routes]

        # _site.old has no manifest of its own once rotated -- the deploy that
        # produced it overwrote deploy-manifest.json with the NEW _site's copy.
        # It is one deploy from being pruned and not what a visitor is served,
        # so it is ignored outright rather than hand-mirrored forever.
        #
        # _site.failed is the same kind of thing for the opposite outcome:
        # remote_rollback_script (the deploy tool's deploy-kit/remote-ops.sh) moves
        # a build aside under this name, on purpose, when its own
        # live-verification fails and it has to restore the previous one --
        # kept rather than deleted so the rejected build can still be
        # inspected, the same "never delete what was not first captured" rule
        # _site.old already gets. Neither slot is ever served to a visitor, so
        # a .php file sitting in either is not a stray -- it is the diagnostic
        # record doing its job.
        ignore = ignore + ["_site.old/", "_site.failed/"]

        unexpected = unexpected_php(found, expect, ignore)
        # A file whose own record exists but could not be fetched this run is
        # not known to be a stray: say so as a gap. Every other unexpected file
        # still fails -- a dropped read never excuses a path its record does
        # not name.
        unfetched_paths = [name[:-len(".json")].replace("__", "/") for name in unfetched_records] + unfetched_slots
        undecided = [p for p in unexpected
                     if any(p == u or p.startswith(u + "/") for u in unfetched_paths)]
        unexpected = [p for p in unexpected if p not in undecided]
        if undecided and not unexpected:
            return {**unresolved(
                STRAY_PHP, UNFETCHED_RECORD,
                f"{counted(len(undecided), '.php file')} {'is' if len(undecided) == 1 else 'are'} named by an install record or deploy manifest "
                f"that could not be read this run, so whether they are expected is unknown: "
                f"{', '.join(undecided[:10])}"),
                "found": len(found), "undecided": undecided[:40],
                "install_records": len(records), "unfetched_install_records": unfetched_records,
                "unfetched_manifests": unfetched_slots}
        if not unexpected:
            return {"name": STRAY_PHP, "status": "pass",
                    "detail": f"{'the one .php file' if len(found) == 1 else f'all {len(found)} .php files'} under the web root {'is' if len(found) == 1 else 'are'} accounted for",
                    "found": len(found), "install_records": len(records)}
        detail = f"{counted(len(unexpected), '.php file')} under the web root that no deploy or installer of this site put there"
        if unreadable_records:
            detail += f" ({counted(len(unreadable_records), 'install record')} could not be read and excused nothing)"
        return {
            "name": STRAY_PHP, "status": "fail", "detail": detail,
            "found": len(found), "unexpected": unexpected[:40],
            "install_records": len(records), "unreadable_install_records": unreadable_records,
            "undecided": undecided[:40], "unfetched_install_records": unfetched_records,
            "unfetched_manifests": unfetched_slots,
        }

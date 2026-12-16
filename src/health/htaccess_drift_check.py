"""Whether a static site's live `.htaccess` is still the one its installer recorded (server_health_check.py, question 2)."""

from __future__ import annotations

import hashlib
import json
import posixpath
from typing import Any, Dict

from src.health.server_health_subcheck import unresolved

#: Where `install-htaccess.sh` records what it installed, relative to the web
#: root. Sealed with the rest of `data/`, so it is read over SSH and cannot be
#: served to a stranger.
HTACCESS_MANIFEST_PATH = "data/htaccess-manifest.json"

#: `.htaccess` is a few hundred lines at most and the manifest is four. Both
#: are read with `tail -n`, which is what the read-only executor already
#: permits -- reusing it rather than widening the allow-list for `cat` keeps
#: this unable to do anything but look.
HTACCESS_MAX_LINES = 20000
MANIFEST_MAX_LINES = 400

#: The sub-check's name. Stable: a runbook and the dashboard both use it.
HTACCESS_DRIFT = "htaccess_drift"

#: Why it could not reach a verdict, as a code rather than as prose to match on.
NO_HTACCESS_MANIFEST = "no_htaccess_manifest"
UNREADABLE_HTACCESS_MANIFEST = "unreadable_htaccess_manifest"
NO_HTACCESS = "no_htaccess"


def sha256_of(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class HtaccessDriftCheck:
    """Compares the live `.htaccess` under a web root with the hash its install recorded."""

    def __init__(self, executor: Any, root: str) -> None:
        self.executor = executor
        self.root = root

    def run(self) -> Dict[str, Any]:
        manifest_path = posixpath.join(self.root, HTACCESS_MANIFEST_PATH)
        manifest = self.executor.execute(f"tail -n {MANIFEST_MAX_LINES} {manifest_path}")
        if not manifest.success:
            return unresolved(
                HTACCESS_DRIFT, NO_HTACCESS_MANIFEST,
                f"no record of what was installed at {manifest_path} -- "
                "install-htaccess.sh writes one every time it runs, so this site has "
                "not had its routing installed since that started",
            )

        try:
            record = json.loads(manifest.stdout)
        except ValueError as e:
            return unresolved(HTACCESS_DRIFT, UNREADABLE_HTACCESS_MANIFEST,
                              f"{manifest_path} is not readable JSON ({e})")
        expected = record.get("sha256") if isinstance(record, dict) else None
        if not expected:
            return unresolved(HTACCESS_DRIFT, UNREADABLE_HTACCESS_MANIFEST,
                              f"{manifest_path} records no hash")

        live_path = posixpath.join(self.root, ".htaccess")
        live = self.executor.execute(f"tail -n {HTACCESS_MAX_LINES} {live_path}")
        if not live.success:
            # The routing file is gone from a site that has one recorded. Every
            # request to this domain is being handled by whatever Apache does
            # without it, so this is worth reporting rather than passing over.
            detail = (live.stderr or "").strip() or f"exit {live.exit_code}"
            return unresolved(HTACCESS_DRIFT, NO_HTACCESS,
                              f"no .htaccess at {live_path}, though one was installed ({detail})")

        actual = sha256_of(live.stdout.encode("utf-8"))
        if actual == expected:
            return {"name": HTACCESS_DRIFT, "status": "pass",
                    "detail": f"the installed .htaccess is the one recorded on {record.get('installed_at')}",
                    "installed_at": record.get("installed_at"), "source": record.get("source")}
        return {
            "name": HTACCESS_DRIFT, "status": "fail",
            "detail": ".htaccess has changed since it was installed -- find out who edited it "
                      "before reinstalling over the change",
            "installed_at": record.get("installed_at"), "source": record.get("source"),
            "expected_sha256": expected, "live_sha256": actual,
        }

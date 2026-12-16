r"""Publish where each site deploys to, as the shared data folder's `deploy-connectivity.json`.

WHY. Deploy connectivity -- the host, the user, the remote web root -- lives in
every static site's own `.env` in the deploy tool's tree, hand-copied per site out
of a system that already holds it authoritatively. 2026-09-06: *"You have
always asked Site Ops for the creds -- it's all in there."* A green deploy of
one site stopped at `DEPLOY_SSH_HOST is not set` because that site's `.env`
had none of it, which is where onboarding a new site stalls every time. Copying
those four values between `.env` files drifts exactly the way copying
`server-health.sh` between sites did.

NOTHING PUBLISHED HERE IS A SECRET, and that is a finding rather than a
restriction worked around. The deploy runs the OpenSSH client with
`BatchMode=yes` and an optional `-i <keyfile>`, so what it needs is a host, a
user, a path on the server, and at most the *path* to a key file the operator
already has. The password and any stored key material stay in
`~/.wp_site_manager/credentials.enc` and never enter this file. `_key_path`
publishes a key location only when the stored value is unambiguously a path to
an existing file, using the same test `src/execution/ssh.py` already applies
before deciding whether it is holding a filename or PEM content.

WHY A FILE RATHER THAN AN API. The same reasoning as
`src/health/portfolio_snapshot.py`, which this module deliberately mirrors: an
HTTP read would need this app's API token copied into another repository, which
`PREFERENCES.md` forbids outright, and would fail whenever this app is not
running -- and a deploy has to work when it is not. A file answers either way and
stamps how old the answer is.

THE JOIN IS DECLARED, NEVER INFERRED. Site Ops calls a site `example-site`,
the deploy tool's directory is `examplesite`, and the property registry says
`examplesite`. Rather than leave each consumer to guess a normalisation, every
row carries an explicit `aliases` list holding every name this site is known by.
The standing argument for this: a heuristic that infers which
tree or which name is the live one was wrong for two days and nearly repointed a
correct row at a stale one.

This is a derived read-model, not a second source of truth. `config/sites.yaml`
and the credential store remain the writable copies, and this app never reads
the published file back.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from src.config.shared_folder import permit_shared_write, shared_data_folder
from src.logging.logger import logger
from src.config.site_kind import kind_of

# Shares the portfolio directory -- and the override -- with the health
# snapshot, so a test suite pointed at a scratch directory cannot overwrite the
# real coordination files. A write into the real directory is further gated by
# portfolio_publish_guard: only the real site list may be published there
# (src/config/shared_folder.py; the public edition writes nothing).
PORTFOLIO_DIR = Path(os.environ.get("SITE_OPS_PORTFOLIO_DIR", str(shared_data_folder())))
CONNECTIVITY_FILE = PORTFOLIO_DIR / "deploy-connectivity.json"

NOTE = (
    "Where each site registered in Site Ops deploys to. Written by Site Ops "
    "(site-ops) whenever the site list is saved, and on "
    "demand via `python manage.py publish-deploy-config`; read-only for everyone else. "
    "Contains no secret: the SSH password and any stored key material stay in Site Ops' "
    "encrypted store, and `ssh_key_path` is a path on the operator's own machine, never "
    "key content. Join a row by any entry in its `aliases` list rather than by "
    "normalising `site` yourself. Site Ops' site list (its database) and the credential store are the "
    "writable copies; read `generated_at_iso` before trusting a row."
)

#: Field names that must never appear in a published row. Asserted rather than
#: merely avoided -- a future field added to sites.yaml would otherwise reach
#: this file the first time somebody widened the row builder.
FORBIDDEN_FIELDS = ("ssh_password", "ssh_private_key", "password", "db_password")


def _key_path(profile: Dict[str, Any]) -> Optional[str]:
    """The key file's location, when the stored value is a location at all.

    `ssh_private_key` holds either a path or PEM content -- `src/execution/ssh.py`
    branches on the same two conditions, and this must agree with it. Content is
    a secret and is never published; a path that does not resolve is not
    published either, since a consumer cannot use it and printing it only
    invites someone to create a file there.
    """
    raw = (profile.get("ssh_private_key") or "").strip()
    if not raw or raw.startswith("-----BEGIN") or "\n" in raw:
        return None
    expanded = os.path.expanduser(raw)
    if os.path.exists(expanded) and os.path.isfile(expanded):
        return raw
    return None


def _aliases(site_name: str, cfg: Dict[str, Any], remote_root: Optional[str]) -> List[str]:
    """Every name this site is known by, so a consumer joins rather than guesses."""
    candidates = [site_name, cfg.get("property_key")]

    for value in (site_name, cfg.get("property_key")):
        if value:
            candidates.append(value.replace("_", "-"))
            candidates.append(value.replace("-", "_"))

    # The web root's last segment is the domain on this hosting
    # (/home/example_user/example.com), and the site's own URL host is the
    # same name from the other direction. Both are how a deploy script sitting
    # in a site directory is most likely to know itself.
    if remote_root:
        candidates.append(Path(remote_root).name)
    url = cfg.get("health_check_url")
    if url:
        host = urlparse(url).hostname
        if host:
            candidates.append(host)
            if host.startswith("www."):
                candidates.append(host[4:])

    seen, out = set(), []
    for value in candidates:
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out


def build_row(site_name: str, cfg: Dict[str, Any], profiles: Dict[str, Any]) -> Dict[str, Any]:
    """One site's connectivity, with nothing secret in it."""
    profile = profiles.get(cfg.get("credential_profile") or "", {})
    # static_root for a static site, wp_path for a WordPress one: the same
    # question -- where on the server does this site live -- asked of two kinds.
    remote_root = cfg.get("static_root") or cfg.get("wp_path")
    key_path = _key_path(profile)

    return {
        "site": site_name,
        "property_key": cfg.get("property_key"),
        "aliases": _aliases(site_name, cfg, remote_root),
        "display_name": cfg.get("display_name") or site_name,
        # "internal" (the operator's own) or "client"; see portfolio_snapshot.build_rows.
        # A row field only: `counts` below is pinned to total/complete/incomplete.
        "ownership": cfg.get("ownership") or "internal",
        "kind": kind_of(cfg),
        "status": cfg.get("status", "Ready"),
        "site_url": cfg.get("health_check_url"),
        "ssh_host": cfg.get("ssh_host"),
        "ssh_port": cfg.get("ssh_port") or 22,
        "ssh_user": cfg.get("ssh_user"),
        "remote_root": remote_root,
        "ssh_key_path": key_path,
        # What a consumer should expect to authenticate with. "agent" is not a
        # gap: the operator's own ssh-agent or default key is how these deploys
        # have always authenticated, and Site Ops holding a password does not
        # help a script it cannot hand the password to.
        "auth": "key-file" if key_path else "agent",
        # Whether this row can drive a deploy at all. False is reported rather
        # than the row being dropped, so a site missing its host is visible as
        # incomplete instead of absent.
        "complete": bool(cfg.get("ssh_host") and cfg.get("ssh_user") and remote_root),
    }


def build_payload(sites: Dict[str, Dict[str, Any]], profiles: Dict[str, Any]) -> Dict[str, Any]:
    rows = [build_row(name, cfg, profiles) for name, cfg in sites.items()]
    rows.sort(key=lambda r: r["site"])

    leaked = sorted({
        field for row in rows for field in FORBIDDEN_FIELDS if field in row
    })
    if leaked:
        # Refusing to write is the only safe answer: this file is world-readable
        # to every project on the drive, and a secret written once has to be
        # assumed read.
        raise ValueError(f"refusing to publish deploy connectivity: secret field(s) present: {leaked}")

    return {
        "generated_at": time.time(),
        "generated_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": NOTE,
        "source": "site-ops",
        "counts": {
            "total": len(rows),
            "complete": sum(1 for r in rows if r["complete"]),
            "incomplete": sum(1 for r in rows if not r["complete"]),
        },
        "sites": rows,
    }


def find_site(payload: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    """The row this name refers to, matched against its declared aliases."""
    wanted = (name or "").strip().lower()
    if not wanted:
        return None
    for row in payload.get("sites", []):
        if any(alias.lower() == wanted for alias in row.get("aliases", [])):
            return row
    return None


def write_connectivity(
    sites: Optional[Dict[str, Dict[str, Any]]] = None,
    profiles: Optional[Dict[str, Any]] = None,
) -> bool:
    """Regenerate the published file. Returns whether it was written.

    Written to a temporary file beside the target and moved into place, so a
    deploy reading it never sees a half-written file. Refused -- and the
    existing file left alone -- when the target is the real portfolio
    directory and this is not the real site list (portfolio_publish_guard).
    """
    if sites is None or profiles is None:
        # Imported here rather than at module scope: the loader pulls in the
        # credential store, and this module is imported from it.
        from src.config.loader import load_raw_credentials, load_sites_config
        try:
            if sites is None:
                sites = load_sites_config()
            if profiles is None:
                profiles = (load_raw_credentials() or {}).get("_profiles", {})
        except Exception as e:
            logger.debug(f"Deploy connectivity not published; config unreadable: {e}")
            return False

    if not permit_shared_write(CONNECTIVITY_FILE, sites):
        return False

    try:
        CONNECTIVITY_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = build_payload(sites, profiles)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(CONNECTIVITY_FILE.parent), prefix=".deploy-connectivity-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, CONNECTIVITY_FILE)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return True
    except Exception as e:
        # An unmounted drive or a read-only coordination directory must never
        # take a site save down with it.
        logger.debug(f"Could not publish deploy connectivity to {CONNECTIVITY_FILE}: {e}")
        return False

"""Where a site's forms come from, for the checks that submit to one and
verify it server-side: the manifest the deploy publishes once a site has
shipped it, or -- until then -- the single entry still hand-maintained in
sites.yaml under static_checks.contact_form.

WHY BOTH SOURCES. The deploy tool's forms-hardening work makes `forms` in each
site's deploy.checks.mjs the one declaration of what forms a site has,
published at deploy time to data/forms-manifest.json on the server -- the
same place, same mechanism, as the deploy and redirect manifests this repo
already reads (see redirect_check.py, RedirectCheck.read_manifest). Until a
site actually redeploys with that declaration, its forms are still exactly
what sites.yaml has always said: one contact_form dict, hand-maintained
here. Falling back to it is what keeps every site's checks running
unchanged on the day this module ships, rather than going blank until the
next deploy.

WHAT load() RETURNS. A list of dicts, one per checkable form, normalized to
the fields StaticHealthCheck and FormRelayEnforcementCheck already expect:
`name`, `submit_url`, `thanks_path`, `preview_header_name`,
`preview_header_value`, and optionally `interval_hours` and `form_page_url`.
Only `kind: relay` forms with a submitPath are included -- an embed form (a
provider-hosted iframe, e.g. a Brevo newsletter signup) has no
endpoint of this site's own to submit to or a log to read; checking THAT
kind of form's own defenses is a different, presence-only question, left
for captcha_check.py.

THE LEGACY NAME IS LOAD-BEARING. A site's existing admin_data state --
interval-gating, the accepted-submission marker the enforcement check
anchors on -- is keyed by this module's LEGACY_FORM_NAME. Keeping it fixed
is what lets that state survive the day a site's manifest finally
supersedes the sites.yaml entry, rather than resetting every site's history
the moment it redeploys. migrate_legacy_state() does the one-time upgrade
of admin_data written before forms became a list: the old shape kept one
result directly under a site's name, the new shape keys it by form name
underneath that.
"""

from __future__ import annotations

import json
import posixpath
from typing import Any
from urllib.parse import urljoin

from src.logging.logger import logger

MANIFEST_RELATIVE_PATH = "data/forms-manifest.json"
MANIFEST_MAX_LINES = 20000

#: The name every legacy, sites.yaml-only contact form is given.
LEGACY_FORM_NAME = "contact_form"

#: The slot name a live deploy records in the manifest (forms-manifest.mjs).
LIVE_SLOT = "_site"

#: The preview slot. Each slot publishes its own file,
#: and the preview's is `data/forms-manifest.green.json`.
PREVIEW_SLOT = "_site.green"
PREVIEW_MANIFEST_RELATIVE_PATH = "data/forms-manifest.green.json"

#: What a preview header carries when its declaration gives no usable value.
DEFAULT_PREVIEW_HEADER_VALUE = "1"

#: Present at the top level of an old, single-form admin_data entry. Any of
#: these means "this is a result itself", not "this is a dict of results by
#: form name" -- the two shapes never share a key.
_RESULT_SHAPE_KEYS = frozenset({"checked_at", "marker", "status", "reused", "reason"})


class FormsManifest:
    """Resolves the list of checkable relay forms for one site.

    A thin class rather than a bare function because it has a real
    dependency (the executor a manifest read goes over) that a test needs to
    fake -- the same shape as RedirectCheck and DeployManifestCheck, which
    read the sibling manifests this one is modeled on.
    """

    #: Distinguishes "never read" from "read, and the answer was None" so a
    #: second call in the same run (load() and load_all() both want it) does
    #: not cost a second SSH round trip.
    _UNREAD = object()

    def __init__(self, site_config: dict[str, Any], executor: Any, slot: str = LIVE_SLOT) -> None:
        """`slot` picks which deploy's list is read: the live one by default,
        or PREVIEW_SLOT for what the last Stage published."""
        self.site_config = site_config
        self.executor = executor
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        self.manifest_path = posixpath.join(
            (site_config.get("static_root") or site_config.get("wp_path") or "").rstrip("/"),
            PREVIEW_MANIFEST_RELATIVE_PATH if slot == PREVIEW_SLOT else MANIFEST_RELATIVE_PATH,
        )
        self._manifest_cache: dict[str, Any] | None | object = self._UNREAD

    def load(self) -> list[dict[str, Any]]:
        """Every checkable relay form this site declares, regardless of
        source.

        A manifest that was read successfully is authoritative even when it
        declares zero relay forms -- forms-hardening's own rule is that
        absence must be a visible declaration, never indistinguishable from
        nobody having said anything. Only a manifest that could not be read
        at all (not yet deployed, no connection, unreadable) falls back to
        sites.yaml.
        """
        manifest = self._read_manifest()
        if manifest is not None:
            return self._from_manifest(manifest)
        return self._from_legacy_config()

    @classmethod
    def load_for_preview(cls, site_config: dict[str, Any], executor: Any) -> list[dict[str, Any]]:
        """The relay forms a submission to the preview slot should exercise.

        Those submissions always carry the preview header, so they reach the
        preview slot, and the forms to test are the ones the last Stage
        published there. Reading live's list instead made a site's FIRST form
        untestable: live declared none, that answer is authoritative, and the
        check a Stage gates on reported `not_applicable`, which a deploy reads
        as passing (one live site, 09/29/2026). With no preview list
        published yet, live's list is used, then sites.yaml, as before.
        """
        preview = cls(site_config, executor, slot=PREVIEW_SLOT)
        if preview._read_manifest() is not None:
            return preview.load()
        return cls(site_config, executor).load()

    def published_slot(self) -> str | None:
        """Which slot's deploy last wrote the manifest -- `_site` for live --
        or None when there is no manifest (sites.yaml is the source).

        Both slots publish to the same path, so after a preview deploy the
        manifest describes the preview, not what visitors are served.
        """
        manifest = self._read_manifest()
        slot = manifest.get("slot") if manifest else None
        return slot if isinstance(slot, str) else None

    def load_all(self) -> list[dict[str, Any]]:
        """Every declared form, unfiltered, in the manifest's own field names
        (`kind`, `defenses`, `route`, `recaptchaSiteKey`) rather than load()'s
        normalized `submit_url`/`thanks_path`.

        load() exists for the checks that submit to a form and so only ever
        need `kind: relay` ones; a presence check like captcha_check.py needs
        to reason about what EVERY form -- embed included -- declares about
        its own defenses, so it needs the raw shape instead.
        """
        manifest = self._read_manifest()
        if manifest is not None:
            return _entries(manifest)
        cfg = (self.site_config.get("static_checks") or {}).get("contact_form")
        if not cfg:
            return []
        return [{
            "name": LEGACY_FORM_NAME,
            "kind": "relay",
            "route": cfg.get("form_page_url"),
            "submitPath": cfg.get("submit_url"),
            "thanksPath": cfg.get("thanks_path"),
            "defenses": [],
        }]

    def _read_manifest(self) -> dict[str, Any] | None:
        """The manifest the deploy published, or None -- never raises. No
        connection, a missing file, and an unreadable one are all the same
        answer here: fall back to sites.yaml. Only load()'s caller needs the
        distinction, and today none of it changes what happens next.

        Cached per instance: a caller that wants both load() and load_all()
        in the same run (static_check.py's run_full_check does) gets one SSH
        read, not two.
        """
        if self._manifest_cache is not self._UNREAD:
            return self._manifest_cache
        self._manifest_cache = self._read_manifest_uncached()
        return self._manifest_cache

    def _read_manifest_uncached(self) -> dict[str, Any] | None:
        if not self.executor:
            return None
        if not (self.site_config.get("static_root") or self.site_config.get("wp_path")):
            return None
        try:
            result = self.executor.execute(f"tail -n {MANIFEST_MAX_LINES} {self.manifest_path}")
        except Exception as e:
            logger.debug(f"Could not read forms manifest at {self.manifest_path}: {e}")
            return None
        if not result.success:
            return None
        try:
            manifest = json.loads(result.stdout)
        except ValueError:
            logger.warning(f"Forms manifest at {self.manifest_path} is not readable JSON")
            return None
        if not isinstance(manifest, dict) or not isinstance(manifest.get("forms"), list):
            return None
        return manifest

    def _from_manifest(self, manifest: dict[str, Any]) -> list[dict[str, Any]]:
        forms: list[dict[str, Any]] = []
        for entry in _entries(manifest):
            submit_path = entry.get("submitPath")
            if entry.get("kind") != "relay" or not isinstance(submit_path, str) or not submit_path:
                continue
            canary = entry.get("canary") or {}
            preview = entry.get("previewHeader") or {}
            if not isinstance(preview, dict):
                preview = {}
            form: dict[str, Any] = {
                "name": name_of(entry),
                "submit_url": urljoin(self.base_url + "/", submit_path.lstrip("/")),
                "thanks_path": entry.get("thanksPath"),
                "preview_header_name": preview.get("name"),
                "preview_header_value": preview.get("value"),
            }
            route = entry.get("route")
            if isinstance(route, str) and route:
                form["form_page_url"] = urljoin(self.base_url + "/", route.lstrip("/"))
            if isinstance(canary, dict) and canary.get("enabled") and canary.get("intervalHours"):
                form["interval_hours"] = canary["intervalHours"]
            forms.append(form)
        return forms

    def _from_legacy_config(self) -> list[dict[str, Any]]:
        cfg = (self.site_config.get("static_checks") or {}).get("contact_form")
        if not cfg:
            return []
        form = dict(cfg)
        form["name"] = LEGACY_FORM_NAME
        return [form]


def _entries(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """The manifest's form entries that are objects at all.

    A string or number where a form belongs is dropped here rather than met
    later as an AttributeError that took the whole site's health run with it.
    """
    return [entry for entry in manifest.get("forms") or [] if isinstance(entry, dict)]


def name_of(entry: dict[str, Any]) -> str:
    """The name a form's results are filed under, everywhere.

    One rule for every check: the forms panel, the reCAPTCHA check and the
    submission checks each used their own fallback for an unnamed form
    ("form" in two, "contact_form" in the rest), so one form showed up as
    two cards, each missing half its results.
    """
    return entry.get("name") or LEGACY_FORM_NAME


def preview_header(form: dict[str, Any]) -> dict[str, str]:
    """The header that routes a submission to the preview slot.

    An explicit null or empty value reads as the default. `requests` silently
    drops a header whose value is None, so `.get("value", "1")` on
    `value: null` sent the test submission to the LIVE relay -- a real email
    and a real lead row, the one thing the preview header exists to prevent.
    """
    value = form.get("preview_header_value")
    if value is None or value == "":
        value = DEFAULT_PREVIEW_HEADER_VALUE
    return {form["preview_header_name"]: str(value)}


def migrate_legacy_state(entry: dict[str, Any] | None) -> dict[str, Any]:
    """A per-site admin_data entry, upgraded to the by-form-name shape.

    Before N-forms-per-site, `contact_form_check` and `form_enforcement_check`
    each kept one result directly under the site's name. Wrapping that old
    shape under LEGACY_FORM_NAME preserves a site's existing interval-gating
    and canary anchor instead of resetting them the first time this code
    runs against real, already-written admin_data.json.
    """
    if not entry:
        return {}
    if _RESULT_SHAPE_KEYS & entry.keys():
        return {LEGACY_FORM_NAME: entry}
    return entry

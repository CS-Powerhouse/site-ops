"""Proof that the contact-form relay's spam defences still fire.

Two questions nothing could answer until today, both for the same reason: the
relay deliberately returns the identical `303` to the thanks page whether it
accepted a submission or silently threw it away. Never revealing detection to
the caller is correct anti-spam design, and it means the response says nothing
about what happened to the message.

`check_contact_form` says so in its own docstring, and named what would settle
it -- *"read the preview log on the deploy server itself, which needs the SSH
access this repo deliberately doesn't hold for static sites"*. That sentence
stopped being true on 2026-09-07, when Site Ops stopped borrowing static sites'
connections and started holding its own. The
access is here now, so the follow-up that check asked for is this module.

## What it proves, and how

**That an accepted submission is really accepted.** `check_contact_form` already
posts one with a unique marker in its body and records that marker. This reads
the preview log and looks for it. Finding it upgrades that check's "the endpoint
answered in the right shape" into "the message was written down". No second
submission is sent to establish this -- the marker is already there to look for.

**That a rejected submission is really rejected.** One submission is sent with
the honeypot field filled in, carrying its own marker. A bot is exactly what
that looks like. If the relay is still enforcing, that marker must be **absent**
from the log. If it appears, the trap has stopped catching anything -- and
nothing else in this app could have told you, because the relay answered `303`
either way.

The second is the reason this exists. The page-side check (`check_form_defences`)
confirms the trap is still *rendered*; only this confirms it is still *sprung*.

## Why a missing marker is not automatically good news

An absent marker proves rejection only if the log is being read at all. A wrong
path, a log that has rotated, a relay that is not in preview mode -- each
produces an empty read, and each would render as "rejection confirmed" under a
naive check. So the accepted marker is the control: **the honeypot verdict is
only reported when the accepted marker was found in the same read.** Without
that anchor the result is `skipped`, never a pass.

## Cost, and why it is interval-gated

One real submission per run, appended to the preview log -- the same cost and
the same reason `check_contact_form` is held to once a day. It also needs the
preview header that routes to the preview slot; without one, submitting would
reach the live path and email a real person, so the check refuses rather than
guesses.
"""

from __future__ import annotations

from src.execution.base import CommandRunner
import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import requests

from src.config.canary_secret import CanarySecretStore
from src.config.admin_data_updates import update_admin_data
from src.config.loader import SiteConfigManager
from src.health.forms_manifest import FormsManifest, migrate_legacy_state, preview_header
from src.health.interval_gate import IntervalGate
from src.health.relay_timing import rendered_at
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests
from src.logging.logger import logger

DEFAULT_INTERVAL_HOURS = 24

#: How much of the preview log to read back. Generous: the log is appended to a
#: handful of times a day at most, and reading too little would lose the
#: accepted marker and turn a real answer into a skip.
LOG_TAIL_LINES = 200

#: When the accepted marker is not in the first read, wait this long and read
#: this many lines once more before giving up (11/17/2026: one COULD NOT RUN on
#: one site that passed on retry).
LOG_RETRY_WAIT_SECONDS = 5
LOG_RETRY_TAIL_LINES = 1000

#: Where the relay writes in preview mode. `submit.php` computes it as
#: `dirname(__DIR__) . '/data.preview'` -- the parent of the slot directory,
#: which is the site's remote root, the same value `static_root` holds.
PREVIEW_LOG_SUFFIX = "data.preview/submissions.log"

#: Where a live and a green deploy each record what they shipped --
#: `deploy-manifest.mjs`, written by `deploy-site.sh` on every deploy to
#: either slot. Read here for a narrower question than `deploy_manifest_check.py`
#: asks: not "does the live site match its manifest", but "is the green slot's
#: own deploy at least as recent as live's".
GREEN_DEPLOY_MANIFEST_SUFFIX = "data/deploy-manifest.green.json"
LIVE_DEPLOY_MANIFEST_SUFFIX = "data/deploy-manifest.json"
MANIFEST_READ_LINES = 200000

#: The relay's honeypot. Hidden from people, filled in by bots; anything
#: arriving with it non-empty is meant to be dropped.
HONEYPOT_FIELD = "company_website"

LOG_READ_TIMEOUT = 25


class FormRelayEnforcementCheck:
    #: Worse (higher) ranks win when several forms' results are collapsed
    #: into one top-level status. `not_applicable` only ever occurs on an
    #: individual form here in principle -- FormsManifest never hands back a
    #: form with no submit_url -- so it ranks beside `skipped` rather than
    #: needing its own tier.
    _STATUS_RANK = {"fail": 2, "skipped": 1, "not_applicable": 1, "pass": 0}

    def __init__(self, site_config: Dict[str, Any], executor: CommandRunner,
                 interval_hours: int = DEFAULT_INTERVAL_HOURS,
                 canary_secrets: Optional[CanarySecretStore] = None):
        self.site_config = site_config
        self._http = SiteRequests(site_config, canary_secrets, settings=ProbeSettings.for_site(site_config))
        self.site_name = site_config.get("site_name") or ""
        self.executor = executor
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        self.static_root = site_config.get("static_root")
        # Per-form interval overrides come from the form itself (canary.
        # intervalHours in the manifest, or interval_hours in sites.yaml's
        # legacy contact_form dict); this is only the fallback when a form
        # declares none.
        self.interval_hours = interval_hours

    # ------------------------------------------------------------- internals

    def _log_path(self) -> Optional[str]:
        if not self.static_root:
            return None
        return f"{self.static_root.rstrip('/')}/{PREVIEW_LOG_SUFFIX}"

    def _read_manifest(self, path: str) -> Optional[Dict[str, Any]]:
        """A deploy manifest at `path`, or None if it can't be read as one."""
        try:
            res = self.executor.execute(f"tail -n {MANIFEST_READ_LINES} {path}",
                                        timeout=LOG_READ_TIMEOUT)
        except Exception:
            return None
        if not res.success or not res.stdout:
            return None
        try:
            manifest = json.loads(res.stdout)
        except ValueError:
            return None
        return manifest if isinstance(manifest, dict) else None

    def _green_slot_staleness(self) -> Optional[str]:
        """None if a submission test against the green slot is trustworthy;
        otherwise the reason it is not.

        RESTORES A GUARD LOST WHEN `check-form.mjs` WAS DELETED. This check
        always submits to the green (preview) slot -- the right place, since
        it runs every guard the live path runs and touches neither the real
        inbox nor the live throttle. But green is redeployed far less often
        than live, and on 2026-09-04 that produced a false alarm with real
        weight: one site's `wants_call` came back `undefined`, which reads as
        "a lead asking to be called is not flagged" on a lead-generation
        site. The live relay was fine and always had been -- its green copy
        was three days older than live and simply predated the field.

        `check-form.mjs` caught this by comparing a freshly-built local
        `submit.php`'s checksum against the deployed green copy, which has no
        equivalent here: Site Ops never holds a local build. What it does
        already hold, on every deploy to either slot, is a deploy manifest
        recording when that slot last shipped (`deploy-manifest.mjs`, written
        by `deploy-site.sh`). Comparing the two `generatedAt` timestamps asks
        the same question without needing a local build: if live has shipped
        more recently than green, whatever is deployed to green may predate
        the behavior a submission test would be asserting, and a failure
        there would say nothing about the live form.
        """
        if not self.static_root:
            return None  # log_path() already refuses without static_root.
        root = self.static_root.rstrip('/')
        green = self._read_manifest(f"{root}/{GREEN_DEPLOY_MANIFEST_SUFFIX}")
        if green is None:
            return ("could not read the green slot's deploy manifest -- green has not been "
                    "deployed yet, or the read failed")

        live = self._read_manifest(f"{root}/{LIVE_DEPLOY_MANIFEST_SUFFIX}")
        if live is None:
            # Nothing live to be behind -- an unpublished site
            # has no live manifest at all, and that is not evidence of
            # anything wrong with green.
            return None

        try:
            green_at = datetime.fromisoformat(green["generatedAt"])
            live_at = datetime.fromisoformat(live["generatedAt"])
        except (KeyError, TypeError, ValueError):
            return None  # A malformed manifest is not this guard's finding.

        if green_at < live_at:
            return ("the green slot's relay predates the live one -- deploy green first, "
                    "or a stale slot and a broken form will look identical")
        return None

    def _accepted_marker(self, form_name: str) -> Optional[str]:
        """The marker `check_contact_form` used on its most recent submission
        of this form.

        Read from the same admin-data slot that check writes, rather than sent
        again here: one submission a day is enough, and the message that proves
        acceptance has already been posted.
        """
        try:
            admin_data = SiteConfigManager.load_admin_data()
        except Exception as e:
            logger.debug(f"Could not read admin data for '{self.site_name}': {e}")
            return None
        site_entry = migrate_legacy_state((admin_data.get("contact_form_check") or {}).get(self.site_name))
        return (site_entry.get(form_name) or {}).get("marker")

    def _state(self, form_name: str) -> Dict[str, Any]:
        try:
            admin_data = SiteConfigManager.load_admin_data()
        except Exception:
            return {}
        site_entry = migrate_legacy_state((admin_data.get("form_enforcement_check") or {}).get(self.site_name))
        return site_entry.get(form_name) or {}

    def _remember(self, form_name: str, result: Dict[str, Any]) -> None:
        try:
            def record(admin_data: Dict[str, Any]) -> None:
                state_root = admin_data.setdefault("form_enforcement_check", {})
                site_state = migrate_legacy_state(state_root.get(self.site_name))
                site_state[form_name] = result
                state_root[self.site_name] = site_state
            update_admin_data(record)
        except Exception as e:
            logger.warning(f"Could not record form-enforcement time for '{self.site_name}': {e}")

    def _due(self, form_name: str, interval_hours: float) -> bool:
        return IntervalGate(interval_hours).due(self._state(form_name).get("checked_at"))

    def _read_log(self, log_path: str, lines: int):
        """Tail the preview log. Returns (text, None) or (None, skipped result)."""
        try:
            res = self.executor.execute(f"tail -n {lines} {log_path}", timeout=LOG_READ_TIMEOUT)
        except Exception as e:
            return None, {"status": "skipped", "reason": f"could not read the preview log: {str(e)[:160]}"}
        if not res.success:
            return None, {"status": "skipped", "log_path": log_path,
                          "reason": f"could not read the preview log: "
                                    f"{(res.stderr or res.stdout or '').strip()[:160]}"}
        return res.stdout or "", None

    def _send_honeypot_submission(self, form: Dict[str, Any], marker: str) -> Optional[str]:
        """Post a submission a bot would send. Returns an error, or None."""
        now_ms = int(time.time() * 1000)
        payload = {
            "name": "Site Manager Health Check",
            "email": "healthcheck@example.invalid",
            "message": (
                f"Automated honeypot probe ({marker}). This submission fills the honeypot "
                f"deliberately and MUST be rejected. If it reaches a person, the relay's "
                f"spam defences have stopped working."
            ),
            "rendered_at": rendered_at(now_ms),
            # The whole point: a value here is what a bot leaves behind.
            HONEYPOT_FIELD: "https://example.invalid/bot",
        }
        # Trusted, so this deliberate rejection is not a strike against this
        # machine's IP: three a day throttled Site Ops out of every preview
        # relay. The honeypot still refuses it.
        try:
            self._http.post(form["submit_url"], data=payload, headers=preview_header(form),
                          allow_redirects=False, timeout=PROBE_TIMEOUTS.standard)
        except requests.RequestException as e:
            return str(e)
        # The response is deliberately not asserted on. The relay answers the
        # same 303 either way -- that indistinguishability is the reason this
        # module reads a log instead.
        return None

    # ------------------------------------------------------------------ main

    def run_full_check(self, force: bool = False) -> Dict[str, Any]:
        forms = FormsManifest.load_for_preview(self.site_config, self.executor)
        if not forms:
            return {"status": "not_applicable", "reason": "no contact-form relay configured"}

        enforcements = {f["name"]: self._check_form(f, force) for f in forms}

        # Collapsed into the exact top-level shape a single-form site has
        # always returned -- every real site has one relay form today, so
        # `result` below is identical to what this method returned before
        # forms became a list. `status` is the worst of any declared form's
        # result rather than only the first, and `forms` carries every one
        # by name, so a second relay form landing later is covered with no
        # change needed by whatever reads this.
        primary = next(iter(enforcements.values()))
        result = dict(primary)
        result["status"] = self._worst(enforcements.values())
        result["forms"] = enforcements
        return result

    def _worst(self, results) -> str:
        ranked = sorted(results, key=lambda r: self._STATUS_RANK.get(r.get("status"), 1), reverse=True)
        return ranked[0]["status"] if ranked else "not_applicable"

    def _check_form(self, form: Dict[str, Any], force: bool) -> Dict[str, Any]:
        if not form.get("submit_url"):
            return {"status": "not_applicable", "reason": "no contact-form relay configured"}
        if not form.get("preview_header_name"):
            # Refused rather than guessed. A submission with no preview signal
            # reaches the live path and emails a real person.
            return {"status": "skipped",
                    "reason": "no preview_header_name configured -- refusing to risk the live path"}
        if not self.executor:
            return {"status": "skipped", "reason": "no connection to this site's server"}
        log_path = self._log_path()
        if not log_path:
            return {"status": "skipped",
                    "reason": "no static_root configured, so the preview log cannot be located"}

        form_name = form["name"]
        interval_hours = IntervalGate.hours(form.get("interval_hours"), self.interval_hours)
        if not force and not self._due(form_name, interval_hours):
            previous = dict(self._state(form_name))
            previous["reused"] = True
            previous["reason"] = f"checked within the last {interval_hours}h"
            return previous

        # A forced run is the deploy tool's deploy, and it runs this after
        # uploading the new green build but BEFORE writing green's deploy
        # manifest (deploy-site.sh writes it only once the checks pass). The
        # manifest comparison would then always see the previous green deploy,
        # and after any live deploy call green stale -- skipping the form test
        # on every ordinary preview deploy. Green has just shipped, so the
        # guard is for the sweep only.
        staleness_reason = None if force else self._green_slot_staleness()
        if staleness_reason:
            # Not remembered: recording a checked_at here held the skip for a
            # full interval after green had been redeployed.
            return {"status": "skipped", "reason": staleness_reason, "reused": False}

        marker = f"honeypot-{uuid.uuid4().hex[:12]}"
        send_error = self._send_honeypot_submission(form, marker)
        if send_error:
            return {"status": "skipped", "reason": f"could not reach the relay: {send_error[:160]}"}

        accepted_marker = self._accepted_marker(form_name)
        log, read_error = self._read_log(log_path, LOG_TAIL_LINES)
        if read_error:
            return read_error
        lines_read = LOG_TAIL_LINES
        retried = False
        if accepted_marker and accepted_marker not in log:
            # The anchor can be absent for a harmless reason (the relay had not
            # flushed yet, or traffic pushed it past a short tail). Wait and read
            # once more, wider. The anchor must still be found in the SAME read
            # as the honeypot verdict -- nothing below changes that.
            time.sleep(LOG_RETRY_WAIT_SECONDS)
            retried = True
            log, read_error = self._read_log(log_path, LOG_RETRY_TAIL_LINES)
            if read_error:
                return read_error
            lines_read = LOG_RETRY_TAIL_LINES
        checked_at = datetime.now(timezone.utc).isoformat()

        result: Dict[str, Any] = {
            "checked_at": checked_at,
            "log_path": log_path,
            "honeypot_marker": marker,
            "accepted_marker": accepted_marker,
            "reused": False,
        }

        # The control. Without a marker known to have been accepted, an empty
        # read and a working defence are indistinguishable, and reporting a
        # pass would be reporting that nothing was found -- which is not the
        # same claim at all.
        if not accepted_marker:
            result["status"] = "skipped"
            result["reason"] = ("no accepted submission on record to anchor the read -- "
                                "run the contact-form check first")
            self._remember(form_name, result)
            return result
        if accepted_marker not in log:
            result["status"] = "skipped"
            result["reason"] = ("the last accepted submission is not in this log, so an absent "
                                "honeypot marker would prove nothing about the defences "
                                f"(read the last {LOG_TAIL_LINES} lines, waited "
                                f"{LOG_RETRY_WAIT_SECONDS}s, reread the last {lines_read})")
            self._remember(form_name, result)
            return result

        result["accepted_submission_found"] = True
        if retried:
            result["log_lines_read"] = lines_read
            result["log_reread"] = True
        if marker in log:
            # The trap is rendered on the page and the relay took the message
            # anyway. Nothing else here could have seen this.
            result["status"] = "fail"
            result["reason"] = ("a submission with the honeypot filled in was accepted -- "
                                "the relay's spam defences are not rejecting it")
        else:
            result["status"] = "pass"
        self._remember(form_name, result)
        return result

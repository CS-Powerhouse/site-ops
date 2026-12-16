"""The contact-form relay checks of a static site: its page-side anti-spam fields and a synthetic preview submission."""
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional
from urllib.parse import urljoin

import requests

from src.config.admin_data_updates import update_admin_data
from src.config.loader import SiteConfigManager
from src.health.forms_manifest import FormsManifest, migrate_legacy_state, preview_header
from src.health.interval_gate import IntervalGate
from src.health.relay_timing import rendered_at
from src.health.probe_settings import PROBE_TIMEOUTS
from src.health.site_requests import SiteRequests
from src.display.counts import noun

CONTACT_FORM_DEFAULT_INTERVAL_HOURS = 24
CONTACT_FORM_DEFAULT_THANKS_PATH = "/contact-us/thanks/"

#: The page-side half of the relay's anti-spam defences. `company_website` is
#: the honeypot -- hidden from people, filled in by bots. `rendered_at` is the
#: timestamp the relay measures its ten-second time floor from. Neither is
#: optional: without them on the page the server-side checks can never fire,
#: and nothing else would report it, because the relay answers a rejected
#: submission exactly as it answers an accepted one.
FORM_DEFENCE_FIELDS = ("company_website", "rendered_at")


class ContactFormChecks:
    """Checks one site's relay forms; `fetch` is the owning check's signed GET and `http` its signed client."""

    def __init__(self, site_config: Dict[str, Any], executor: Any, http: SiteRequests,
                 fetch: Callable[..., Any], base_url: str) -> None:
        self.site_config = site_config
        self.executor = executor
        self._http = http
        self._get = fetch
        self.base_url = base_url
        self.site_name = site_config.get("site_name")

    def check_form_defences(self, form: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Are the anti-spam fields still rendered into the form's page?

        The relay's defences have two halves. The server half -- the honeypot
        test, the ten-second time floor, the repeat-offender throttle -- lives
        in submit.php and this check cannot see it. The page half is a hidden
        input a bot fills in, and a timestamp the floor is measured from.
        Without those two fields on the page, the server half can never fire.

        That is the half worth watching, because it is the half a routine
        change breaks. A form rebuild that drops a hidden input leaves a site
        looking perfect: the form still submits, the relay still answers 303,
        and `check_contact_form` still passes -- it says so in its own
        docstring, since the relay deliberately returns the same response for
        an accepted submission and a silently-rejected one. Nothing anywhere
        would notice the trap had stopped catching anything.

        One GET of a page that is already public, and only for a site with a
        relay configured. No submission, so it writes nothing, trips no
        throttle and adds no measurable load -- unlike `check_contact_form`,
        which posts a real line to the preview log and is held to once a day
        for exactly that reason.

        What this deliberately does NOT claim: that the server still enforces
        anything. Proving that needs a submission whose fate can be read back,
        which means reading the relay's log over SSH -- access this repo does
        not hold for static sites by design.
        """
        if form is None:
            forms = FormsManifest(self.site_config, self.executor).load()
            form = forms[0] if forms else None
        if not form or not form.get("submit_url"):
            return {"status": "skipped", "reason": "no contact-form relay configured"}

        page_url = form.get("form_page_url")
        if not page_url:
            thanks = (form.get("thanks_path") or CONTACT_FORM_DEFAULT_THANKS_PATH).rstrip("/")
            # The thanks page lives under the form's own page, so its parent is
            # the form. Derived rather than required in config, so this starts
            # working with no sites.yaml change.
            parent = thanks.rsplit("/", 1)[0] or "/"
            page_url = urljoin(self.base_url + "/", parent.lstrip("/") + "/")

        try:
            res = self._get(page_url, timeout=PROBE_TIMEOUTS.standard)
        except requests.RequestException as e:
            return {"status": "skipped", "reason": f"could not fetch {page_url}: {e}"}
        if res.status_code != 200:
            return {"status": "skipped", "reason": f"{page_url} answered {res.status_code}"}

        html = res.text
        present = {
            name: bool(re.search(r'name=["\']' + re.escape(name) + r'["\']', html))
            for name in FORM_DEFENCE_FIELDS
        }
        missing = [name for name, ok in present.items() if not ok]

        # The honeypot must also still be hidden. A trap a human can see is a
        # field a human fills in, which turns every real enquiry into a
        # rejection -- the opposite failure, and the worse one.
        hidden = bool(re.search(r"visually-hidden|display\s*:\s*none|type=[\"']hidden[\"']", html))

        if missing:
            status = "fail"
            reason = f"anti-spam {noun(len(missing), 'field')} missing from {page_url}: {', '.join(missing)}"
        elif not hidden:
            status = "fail"
            reason = f"the honeypot field on {page_url} is not hidden from real visitors"
        else:
            status, reason = "pass", None

        return {
            "status": status,
            "reason": reason,
            "page": page_url,
            "fields_present": present,
            "honeypot_hidden": hidden,
        }

    def check_contact_form(self, form: Optional[Dict[str, Any]] = None, force: bool = False) -> Dict[str, Any]:
        """Submit a synthetic entry to the site's contact-form relay,
        targeting the PREVIEW slot only, and confirm it's accepted.

        Requires `static_checks.contact_form` to be configured — a site with
        no contact-form relay (e.g. a site that has no
        server-side app at all) is skipped by construction. Requires a
        `preview_header_name`/`preview_header_value` pair that routes the
        request to the relay's preview mode (see the relay's own docs) —
        the check refuses to run without one, since submitting with no
        preview signal would hit the live path: a real mail alert and a
        real row in the leads database.

        Known limitation, not a gap in this check specifically: the relay
        deliberately returns the identical redirect for an accepted
        submission and a silently-rejected one (honeypot tripped, too fast,
        etc) — "never reveal detection to the caller" is correct anti-spam
        design, but it means a 303-to-thanks response only proves the
        endpoint is alive and responding in the expected shape, not that
        this specific submission was logged as accepted. Confirming that
        needs reading the preview log on the deploy server itself --
        FormRelayEnforcementCheck does exactly that, over the same
        `credential_profile` connection this check's own site now resolves
        (see HealthCheckManager's note). The two checks are
        deliberately separate rather than one doing both: this one proves
        the relay accepted a submission, the other proves it was actually
        logged, and each answers "no" on its own terms rather than one
        broad check hiding which half failed.

        Runs at most once per `interval_hours` (default 24) — it writes a
        real line to the site's preview log every time, so it must not run
        on every routine health check the way the HTTP-only checks do.
        `force` skips that interval, for a deploy that needs an answer now.
        """
        if form is None:
            forms = FormsManifest.load_for_preview(self.site_config, self.executor)
            form = forms[0] if forms else None
        if not form or not form.get("submit_url"):
            return {"status": "skipped", "reason": "not configured"}
        if not form.get("preview_header_name"):
            return {"status": "skipped", "reason": "no preview_header_name configured — refusing to risk hitting the live path"}

        form_name = form["name"]
        interval_hours = IntervalGate.hours(form.get("interval_hours"), CONTACT_FORM_DEFAULT_INTERVAL_HOURS)
        # A site's history is scoped to it by name, then to the form within
        # it -- migrate_legacy_state upgrades a result written before a site
        # could have more than one, so an existing interval clock and marker
        # survive rather than resetting the first time this runs.
        previous = migrate_legacy_state(
            (SiteConfigManager.load_admin_data().get("contact_form_check") or {}).get(self.site_name)
        ).get(form_name)
        if not force and previous and not IntervalGate(interval_hours).due(previous.get("checked_at")):
            age_hours = IntervalGate.age(previous["checked_at"]).total_seconds() / 3600
            return {
                "status": previous.get("status", "skipped"),
                "reason": f"last checked {age_hours:.1f}h ago (interval is {interval_hours}h) — reusing previous result",
                "checked_at": previous["checked_at"],
                "reused": True,
            }

        marker = f"healthcheck-{uuid.uuid4().hex[:12]}"
        now_ms = int(time.time() * 1000)
        payload = {
            "name": "Site Manager Health Check",
            "email": "healthcheck@example.invalid",
            "message": f"Automated synthetic submission ({marker}). Please ignore — this should only ever appear in a preview log, never a real inbox.",
            "rendered_at": rendered_at(now_ms),
            "company_website": "",  # honeypot — must stay empty
        }
        # Signed, so a site with reCAPTCHA does not drop this check's own
        # submission before logging it (site_requests.py).
        headers = preview_header(form)
        thanks_path = (form.get("thanks_path") or CONTACT_FORM_DEFAULT_THANKS_PATH).rstrip("/")

        status = "fail"
        error = None
        try:
            response = self._http.post(
                form["submit_url"], data=payload, headers=headers,
                allow_redirects=False, timeout=PROBE_TIMEOUTS.standard,
            )
            location = (response.headers.get("Location") or "").rstrip("/")
            if response.status_code == 303 and location == thanks_path:
                status = "pass"
            else:
                error = f"Expected 303 redirect to {thanks_path}, got {response.status_code} -> {location!r}"
        except requests.exceptions.RequestException as e:
            error = str(e)

        checked_at = datetime.now(timezone.utc).isoformat()

        # Written under the admin-data lock, re-read at that moment: the
        # submission above can take fifteen seconds, and saving the copy read
        # before it would put back whatever any other writer changed meanwhile.
        def record(admin_data: Dict[str, Any]) -> None:
            state_root = admin_data.setdefault("contact_form_check", {})
            site_state = migrate_legacy_state(state_root.get(self.site_name))
            site_state[form_name] = {"checked_at": checked_at, "status": status, "marker": marker}
            state_root[self.site_name] = site_state
        update_admin_data(record)

        result = {"status": status, "checked_at": checked_at, "marker": marker, "reused": False}
        if error:
            result["error"] = error
        return result

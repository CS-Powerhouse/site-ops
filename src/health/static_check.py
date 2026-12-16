import random
import socket
import ssl
import string
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlparse

import requests

from src.health.forms_manifest import FormsManifest, name_of
from src.config.canary_secret import CanarySecretStore
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests
# Moved beside this module; re-exported so existing imports keep working.
from src.health.contact_form_checks import (  # noqa: F401
    CONTACT_FORM_DEFAULT_INTERVAL_HOURS, CONTACT_FORM_DEFAULT_THANKS_PATH, FORM_DEFENCE_FIELDS, ContactFormChecks,
)
from src.health.discovery_files import (  # noqa: F401
    DEFAULT_ANCILLARY_FILES, DEFAULT_FEED_PATHS, DEFAULT_SITEMAP_PATH, REQUIRED_ANCILLARY_FILES, DiscoveryFileChecks,
)

DEFAULT_SECURITY_PROBE_PATHS = ["/data/", "/.git/config"]

CERT_EXPIRY_DEGRADED_DAYS = 14
CERT_EXPIRY_CRITICAL_DAYS = 3


class StaticHealthCheck:
    """HTTP-only health checks for a static (non-WordPress) site.

    Everything here — including certificate expiry, which only needs a direct
    TLS handshake, not shell/SSH access — works for a site with no ssh_host
    configured at all. Checks that genuinely need server-side shell access
    (mail queue depth, file-integrity hashing against a deploy repo,
    unexpected-.php scanning) are intentionally NOT part of this class — those
    were judged to belong to the deploy tool instead, since it owns deploy/server access for these sites.
    """

    def __init__(self, site_config: Dict[str, Any], executor: Any = None,
                 canary_secrets: Optional[CanarySecretStore] = None):
        self.site_config = site_config
        self._http = SiteRequests(site_config, canary_secrets, settings=ProbeSettings.for_site(site_config))
        # Only needed to read data/forms-manifest.json (see forms_manifest.py)
        # -- every other check in this class is plain HTTP. None is a valid,
        # common value: it just means a manifest can never be read, so forms
        # resolve from sites.yaml's static_checks.contact_form instead.
        self.executor = executor
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        static_checks_cfg = site_config.get("static_checks") or {}
        # An explicit config value always wins. Otherwise the actual sitemap
        # URL is resolved from robots.txt's `Sitemap:` directive at check time
        # (see _resolve_sitemap_url) — many static-site generators (e.g.
        # Astro's sitemap integration) never produce a literal /sitemap.xml,
        # only a declared sitemap-index.xml, so guessing the filename produces
        # false-positive 404s.
        self.sitemap_url_override = static_checks_cfg.get("sitemap_url")
        self.video_sitemap_url = static_checks_cfg.get("video_sitemap_url")
        self.feed_url = static_checks_cfg.get("feed_url")
        self.json_ld_pages = static_checks_cfg.get("json_ld_pages") or [self.base_url]
        self.security_probe_paths = static_checks_cfg.get("security_probe_paths") or DEFAULT_SECURITY_PROBE_PATHS
        self.ancillary_files = static_checks_cfg.get("ancillary_files") or DEFAULT_ANCILLARY_FILES
        self.site_name = site_config.get("site_name")

    def _get(self, url: str, timeout: int = PROBE_TIMEOUTS.quick):
        # Signed when it is this site's own page: a form page can sit behind
        # the password lock, and an unsigned fetch of Program Blueprint's
        # emailed the operator on every sweep (09/27/2026). See site_requests.py.
        return self._http.get(url, timeout=timeout)

    # The two collaborators are built per call, not once in __init__, so
    # they always fetch through this instance's current `_get` (a test
    # patches it on the class after construction).
    def _discovery_files(self) -> DiscoveryFileChecks:
        return DiscoveryFileChecks(
            self._get, self.base_url,
            sitemap_url_override=self.sitemap_url_override, feed_url=self.feed_url,
            json_ld_pages=self.json_ld_pages, ancillary_files=self.ancillary_files,
        )

    def _contact_forms(self) -> ContactFormChecks:
        return ContactFormChecks(self.site_config, self.executor, self._http, self._get, self.base_url)

    def _resolve_sitemap_url(self) -> str:
        return self._discovery_files()._resolve_sitemap_url()

    def check_sitemap(self, url: Optional[str] = None, required: bool = True) -> Dict[str, Any]:
        return self._discovery_files().check_sitemap(url, required)

    def check_feed(self) -> Dict[str, Any]:
        return self._discovery_files().check_feed()

    def check_json_ld(self) -> Dict[str, Any]:
        return self._discovery_files().check_json_ld()

    def check_ancillary_files(self) -> Dict[str, Any]:
        return self._discovery_files().check_ancillary_files()

    def check_security_probes(self) -> Dict[str, Any]:
        """Confirm known-sensitive paths never return 200."""
        results = {}
        exposed = []
        for path in self.security_probe_paths:
            target = urljoin(self.base_url + "/", path.lstrip("/"))
            try:
                response = self._get(target)
                status_code = response.status_code
            except requests.exceptions.RequestException as e:
                results[path] = {"status": "skipped", "note": f"unreachable ({e})"}
                continue
            if status_code == 200:
                exposed.append(path)
                results[path] = {"status": "fail", "status_code": status_code}
            else:
                results[path] = {"status": "pass", "status_code": status_code}
        if exposed:
            return {"status": "fail", "exposed_paths": exposed, "details": results}
        if results and all(r["status"] == "skipped" for r in results.values()):
            # Nothing answered, so nothing was shown to be unexposed.
            return {"status": "skipped", "reason": "the site could not be reached to probe it",
                    "exposed_paths": [], "details": results}
        return {"status": "pass", "exposed_paths": [], "details": results}

    def check_soft_404(self) -> Dict[str, Any]:
        """A random, guaranteed-nonexistent path must return a real 404, not a
        200 (a rewrite-to-the-404-page-that-answers-200 trap)."""
        random_slug = "".join(random.choices(string.ascii_lowercase + string.digits, k=24))
        target = urljoin(self.base_url + "/", f"__healthcheck-nonexistent-{random_slug}__")
        try:
            response = self._get(target)
        except requests.exceptions.RequestException as e:
            return {"status": "skipped", "reason": f"the site could not be reached: {e}"}
        if response.status_code == 404:
            return {"status": "pass", "status_code": 404}
        return {
            "status": "fail",
            "status_code": response.status_code,
            "error": f"Nonexistent page returned {response.status_code} instead of 404 (soft-404 trap)",
        }

    def check_certificate_expiry(self, timeout: int = PROBE_TIMEOUTS.quick) -> Dict[str, Any]:
        """Open a direct TLS handshake against the site's host:443 and check
        how many days remain before the certificate expires. No shell/SSH
        access needed — this is a client-side TLS connection, same as any
        browser visiting the site."""
        parsed = urlparse(self.base_url)
        host = parsed.hostname
        port = parsed.port or 443
        if not host:
            return {"status": "fail", "error": f"Could not determine hostname from {self.base_url!r}"}

        try:
            context = ssl.create_default_context()
            with socket.create_connection((host, port), timeout=timeout) as sock:
                with context.wrap_socket(sock, server_hostname=host) as tls_sock:
                    cert = tls_sock.getpeercert()
        except Exception as e:
            return {"status": "fail", "error": f"Could not retrieve certificate: {e}"}

        not_after = cert.get("notAfter")
        if not not_after:
            return {"status": "fail", "error": "Certificate has no notAfter field"}

        try:
            expiry = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        except ValueError as e:
            return {"status": "fail", "error": f"Could not parse certificate expiry date {not_after!r}: {e}"}

        days_remaining = (expiry - datetime.now(timezone.utc)).days

        if days_remaining < 0:
            status = "critical"
        elif days_remaining <= CERT_EXPIRY_CRITICAL_DAYS:
            status = "critical"
        elif days_remaining <= CERT_EXPIRY_DEGRADED_DAYS:
            status = "degraded"
        else:
            status = "pass"

        return {"status": status, "days_remaining": days_remaining, "expires_at": expiry.isoformat()}

    def check_form_defences(self, form: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._contact_forms().check_form_defences(form)

    def check_contact_form(self, form: Optional[Dict[str, Any]] = None, force: bool = False) -> Dict[str, Any]:
        return self._contact_forms().check_contact_form(form, force)

    def submit_contact_forms(self) -> Dict[str, Dict[str, Any]]:
        """A fresh accepted submission to every declared relay form, now.

        FormRelayEnforcementCheck anchors on the marker of the last accepted
        submission, and reads for it in the preview log. Right after a green
        deploy that marker can be a day old, or was never logged, so the
        form check a deploy gates on could not run (09/22/2026).
        """
        forms = FormsManifest.load_for_preview(self.site_config, self.executor)
        return {f["name"]: self.check_contact_form(f, force=True) for f in forms}

    def run_full_check(self) -> Dict[str, Any]:
        """Run every static check and return an aggregated result with the
        same status/message shape WPHealthCheck.run_full_check() uses."""
        sitemap = self.check_sitemap()
        video_sitemap = self.check_sitemap(self.video_sitemap_url, required=False) if self.video_sitemap_url else {"status": "skipped", "reason": "not configured"}
        feed = self.check_feed()
        json_ld = self.check_json_ld()
        ancillary_files = self.check_ancillary_files()
        security_probes = self.check_security_probes()
        soft_404 = self.check_soft_404()
        certificate = self.check_certificate_expiry()

        # Every relay form this site declares (0, 1, or -- once a site
        # declares more than one -- several), each checked in full. Resolved
        # once here rather than inside check_contact_form/check_form_defences
        # so a manifest read and a real submission never happen twice in one
        # run. `contact_form`/`form_defences` stay the exact single-result
        # shape every existing caller (this class's own severity grading,
        # HealthCheckManager, the dashboard) already reads -- the first
        # declared form's result, which is every site's whole answer today,
        # since none has shipped a second relay form yet. `contact_forms`/
        # `form_defences_by_form` carry every form's own result by name, for
        # a caller that has been updated to look.
        manifest = FormsManifest(self.site_config, self.executor)
        forms = manifest.load()
        contact_forms = {f["name"]: self.check_contact_form(f) for f in forms}
        form_defences_by_form = {f["name"]: self.check_form_defences(f) for f in forms}
        no_relay_configured = {"status": "skipped", "reason": "not configured"}
        no_defences_to_check = {"status": "skipped", "reason": "no contact-form relay configured"}
        contact_form = next(iter(contact_forms.values()), no_relay_configured)
        form_defences = next(iter(form_defences_by_form.values()), no_defences_to_check)

        # What every declared form IS, not whether it currently passes --
        # kind, active defenses, and where a relay form's mail goes. The
        # dashboard's Forms panel reads this for "which ones relay to Brevo,
        # which ones forward to which emails" (the original ask); this
        # class's own checks above never needed it because they submit to a
        # form rather than describe it. Uses the same FormsManifest instance
        # as `forms` above so this costs no second manifest read.
        forms_declared = {
            name_of(entry): {
                "kind": entry.get("kind"),
                "route": entry.get("route"),
                "defenses": entry.get("defenses") or [],
                "alert_to": entry.get("alertTo"),
                "alert_from": entry.get("alertFrom"),
            }
            for entry in manifest.load_all()
        }

        # Security exposure, an expired/near-expired certificate, and a
        # contact-form submission that isn't going through are the
        # critical-tier findings in this batch — a broken lead-capture path
        # is exactly the failure mode this repo's checks exist to catch, so
        # it gets the same weight as a security exposure, not folded in with
        # generic content-quality issues below. Everything else is
        # degraded-tier. Any declared form failing counts, not only the
        # first, so a second relay form landing later is covered with no
        # change needed here.
        critical = (
            security_probes["status"] == "fail"
            or certificate["status"] == "critical"
            or any(result.get("status") == "fail" for result in contact_forms.values())
        )

        degraded_checks = [sitemap, feed, json_ld, soft_404] + list(ancillary_files.values())
        degraded = any(c.get("status") == "fail" for c in degraded_checks)
        if video_sitemap.get("status") == "fail":
            degraded = True
        if certificate["status"] == "degraded":
            degraded = True

        if critical:
            status = "critical"
        elif degraded:
            status = "degraded"
        else:
            status = "pass"

        return {
            "status": status,
            "sitemap": sitemap,
            "video_sitemap": video_sitemap,
            "feed": feed,
            "json_ld": json_ld,
            "ancillary_files": ancillary_files,
            "security_probes": security_probes,
            "soft_404": soft_404,
            "certificate": certificate,
            "contact_form": contact_form,
            "form_defences": form_defences,
            "contact_forms": contact_forms,
            "form_defences_by_form": form_defences_by_form,
            "forms_declared": forms_declared,
        }


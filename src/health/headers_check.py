"""Response headers and canonical host routing -- HTTP-only, so every site.

Both answer questions nothing else here was asking, and both caught real
failures the first time they were run against the fleet: three sites serving no
security headers at all, one still carrying the five-minute HSTS value it was
staged with months earlier, and two sending `www` traffic through plain HTTP on
its way to the apex.

Deliberately NOT yet required: Content-Security-Policy, Permissions-Policy and
Cross-Origin-Opener-Policy. Their absence is reported so the gap stays visible
and does not affect the verdict. A check that cannot pass is one people learn
to route around, so CSP becomes required only once every site declares one
(`REQUIRE_CSP` below). A CSP may arrive as Content-Security-Policy or as
Content-Security-Policy-Report-Only; either counts as present, and the result
says which (`csp`).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlsplit

import requests

from src.logging.logger import logger
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests

#: Missing any of these degrades the site. All four are single-line directives
#: with no authoring cost, and the estate's own .htaccess template sets them.
REQUIRED_HEADERS = [
    "strict-transport-security",
    "x-content-type-options",
    "x-frame-options",
    "referrer-policy",
]

#: Reported, never required. See the module docstring. CSP is handled apart
#: (`CSP_HEADERS`) because it has two spellings.
ADVISORY_HEADERS = ["permissions-policy", "cross-origin-opener-policy"]

CSP_ENFORCED = "content-security-policy"
CSP_REPORT_ONLY = "content-security-policy-report-only"
CSP_HEADER_NAME = CSP_ENFORCED  # what is named when CSP is reported missing

#: THE SWITCH. Flip to True to make a missing CSP fail the check. Do this only
#: once all six sites declare a CSP (the deploy tool's CSP rollout plan);
#: until then it would fail sites that have nothing to fix yet. A report-only
#: policy counts as present even when this is True.
REQUIRE_CSP = False

#: Below this, HSTS is a staging value rather than a protection. The estate
#: ships `max-age=300` deliberately during a cutover and raises it after
#: verifying; a site still at that value weeks later has simply been forgotten.
HSTS_MIN_SECONDS = 86400


class HeaderHealthCheck:
    def __init__(self, site_config: Dict[str, Any]):
        self.site_config = site_config
        self.url = site_config.get("health_check_url") or ""
        self._http = SiteRequests(site_config, settings=ProbeSettings.for_site(site_config))
        self.host = urlsplit(self.url).netloc

    # ------------------------------------------------------------------ utils

    def _head(self, url: str, allow_redirects: bool = False):
        return self._http.head(
            url,
            timeout=PROBE_TIMEOUTS.standard,
            allow_redirects=allow_redirects,
            headers={"User-Agent": "site-ops-health-check"},
        )

    # --------------------------------------------------------------- headers

    def check_security_headers(self) -> Dict[str, Any]:
        try:
            res = self._head(self.url, allow_redirects=True)
        except requests.RequestException as e:
            # Unreachable is the HTTP check's finding to report, not this one's.
            # Saying "headers missing" about a site that did not answer would be
            # a second alarm for one fault, pointing somewhere unhelpful.
            return {"status": "skipped", "reason": f"could not fetch: {e}"}

        present = {k.lower(): v for k, v in res.headers.items()}
        if CSP_ENFORCED in present:
            csp = "enforced"
        elif CSP_REPORT_ONLY in present:
            csp = "report-only"
        else:
            csp = None

        missing = [h for h in REQUIRED_HEADERS if h not in present]
        advisory_missing = [h for h in ADVISORY_HEADERS if h not in present]
        if csp is None:
            (missing if REQUIRE_CSP else advisory_missing).insert(0, CSP_HEADER_NAME)

        out = {
            "status": "pass" if not missing else "fail",
            "present": [h for h in REQUIRED_HEADERS if h in present],
            "missing": missing,
            "advisory_missing": advisory_missing,
            "csp": csp,
            "server_signature": present.get("server"),
            "powered_by": present.get("x-powered-by"),
        }

        hsts = present.get("strict-transport-security")
        if hsts:
            match = re.search(r"max-age\s*=\s*(\d+)", hsts, re.IGNORECASE)
            max_age = int(match.group(1)) if match else 0
            out["hsts"] = {
                "value": hsts,
                "max_age": max_age,
                "staged": max_age < HSTS_MIN_SECONDS,
            }
            if out["hsts"]["staged"] and out["status"] == "pass":
                out["status"] = "degraded"
        return out

    # ------------------------------------------------------- canonical routing

    def check_canonical_host(self) -> Dict[str, Any]:
        """Every way in should reach the canonical origin, in one hop, over TLS.

        A chain that dips through plain HTTP on the way is the failure worth
        catching: it is invisible from the browser, and every hop in it is a
        request an attacker on the path can see and rewrite.
        """
        if not self.host:
            return {"status": "skipped", "reason": "no health_check_url configured"}

        bare = self.host[4:] if self.host.startswith("www.") else self.host
        canonical = f"https://{bare}"
        variants = [
            f"http://{bare}/",
            f"https://{bare}/",
            f"http://www.{bare}/",
            f"https://www.{bare}/",
        ]

        hops: List[Dict[str, Any]] = []
        issues: List[str] = []
        # Issues the manager should grade above NOTICE. Carried as a separate
        # list rather than left for the manager to recognise by wording: a
        # verdict that depends on matching a sentence breaks the moment someone
        # improves the sentence, and this one is a security finding.
        serious: List[str] = []

        for start in variants:
            chain, current = [], start
            for _ in range(5):
                try:
                    res = self._head(current)
                except requests.RequestException as e:
                    chain.append({"url": current, "error": str(e)[:120]})
                    break
                location = res.headers.get("Location")
                chain.append({"url": current, "status": res.status_code, "location": location})
                if res.status_code in (301, 302, 307, 308) and location:
                    current = urljoin(current, location)
                    continue
                break

            final = chain[-1] if chain else {}
            hops.append({"from": start, "chain": chain, "final": final.get("url"),
                         "final_status": final.get("status"), "redirects": len(chain) - 1})

            if final.get("error"):
                issues.append(f"{start} could not be reached")
                continue
            if final.get("status") != 200:
                issues.append(f"{start} ends at {final.get('status')} rather than 200")

            # Where the journey ENDS, checked before where it passes through.
            # These are different faults and the worse one was invisible: the
            # loop below starts at chain[1], because the first hop of an
            # `http://` variant is plain HTTP by definition and that is the
            # test, not a finding. But that also meant a variant which never
            # redirects at all -- serving 200 over plain HTTP directly -- had no
            # chain[1] and so produced nothing.
            #
            # One live site was in exactly that state on 2026-09-07:
            # its `http://` address returned the real homepage, 200, over
            # plain HTTP, with no redirect to TLS anywhere. Every other site in
            # the fleet 301s. It was reported only incidentally, through the
            # `www` variant that happened to route via the apex, and worded as
            # a redirect-chain nit. HSTS covers a returning visitor and does
            # nothing for a first arrival.
            final_url = final.get("url") or ""
            if final_url.startswith("http://") and final.get("status") == 200:
                text = (f"{start} is served over plain HTTP and never redirects to HTTPS -- "
                        f"a first-time visitor gets the whole site unencrypted")
                issues.append(text)
                # The one routing finding that outranks the rest.
                # 2026-09-07. A missing Referrer-Policy and a site readable in
                # the clear had been the same word, and NOTICE is defined as
                # "no visitor is affected right now" -- which is false here:
                # every first-time visitor is affected, right now.
                serious.append(text)
            else:
                # A hop landing on plain HTTP part-way. Real, and less bad: the
                # journey does end on TLS.
                for step in chain[1:]:
                    if step["url"].startswith("http://"):
                        issues.append(f"{start} passes through plain HTTP at {step['url']}")
                        break
            if len(chain) - 1 > 2:
                issues.append(f"{start} takes {len(chain) - 1} redirects to resolve")

        return {
            "status": "pass" if not issues else "fail",
            "canonical": canonical,
            "issues": issues,
            "serious_issues": serious,
            "variants": hops,
        }

    # ------------------------------------------------------------------- run

    def run_full_check(self) -> Optional[Dict[str, Any]]:
        try:
            headers = self.check_security_headers()
            canonical = self.check_canonical_host()
        except Exception as e:
            logger.warning(
                f"Header/routing check failed for '{self.site_config.get('site_name')}': {e}. "
                f"Reporting it as unavailable rather than as a pass."
            )
            return {"status": "error", "error": str(e)}

        statuses = [headers.get("status"), canonical.get("status")]
        if "fail" in statuses:
            status = "fail"
        elif "degraded" in statuses:
            status = "degraded"
        elif all(s == "skipped" for s in statuses):
            status = "skipped"
        else:
            status = "pass"

        return {
            "status": status,
            "security_headers": headers,
            "canonical_host": canonical,
        }

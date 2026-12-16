"""Whether a declared password lock is still actually enforcing -- an
unauthenticated request to a locked route must get the login form, never
the real page behind it.

WHY THIS EXISTS. forms-hardening (2026-09-22), on the operator's own question: "Is
the password lock form part of the inventory? It is a form as well."
The deploy tool's lock gate (`lock-gate.php`, the one lock system)
already defends a locked route well (a PBKDF2-hashed
password, a per-IP attempt limit) -- what was missing was visibility:
nothing declared which routes are locked, and nothing checked the gate was
still doing its job. The deploy tool's `docs/FORMS.md` now covers the first, by
hand rather than generated -- which pages are locked lives only in each
site's `data/lock-config.json` on the server, set through the editor, with
nothing about it committed to git. This covers the second.

WHAT IT PROVES, AND HOW. A plain, unauthenticated GET against a route from
`static_checks.page_locks`. `GateController::handle()` (the deploy tool's
`packages/deploy-kit/php/lock-gate-lib/`) answers with `LoginForm::render()`
whether the gate is holding or not -- what changes if it has failed open is
that the REAL page's content is served instead. So this asserts on the
login form's own field names being present in the body, never on a status
code: a locked route answers 200 either way, login form or not.

WHAT THIS DOES NOT CHECK. Whether the password itself is still correct, or
whether the login throttle fires -- both need a real login attempt, which
this check deliberately never makes (a wrong-password attempt is exactly
what the throttle and the notification mailer are built to react to, and a
health check should not be the thing triggering them). This only answers
"is a visitor with no credentials kept out", the same scope
`form_defences_and_disk.py`'s page-side checks hold for the contact form:
presence and enforcement, not a full penetration test.

LOCKS FOUND, NOT ONLY DECLARED (2026-09-27). The declared list was one hand-typed
route; the site's real locks live in its server-side lock-config.json, next to
the password hashes, and were never visible here. So the link crawl now marks a
link that answers the gate's 401 login form as "locked" rather than broken, and
remembers it. This check watches those routes too. A declared lock that stops
showing the login form is CRITICAL, as before. A found one is only a NOTICE: it
was locked when last crawled and is public now, which is what launching a page
looks like -- worth a question, never an alarm.

LOCKS DECLARED ON PURPOSE ARE CHECKED TOO (held on purpose, 10/15/2026). The
deploy tool records each live lock as a hold (src/health/holds): why it exists, who
owns it, when to look again. The routes a hold covers are checked here with
source "held", so a locked page nothing links to -- which the crawl can never
find, and which left one site `not_applicable` -- is still proven
locked. A held route that does not show the login form is CRITICAL like a
declared one: the hold says it must be locked. The converse is reported too: a
lock the crawl found that no in-force hold covers is a NOTICE, "locked without
a declared reason", so a lock nobody explained does not stay silent. That
finding is only made when the holds were actually read; an unreadable table
says nothing either way (the holds grader reports it).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List
from urllib.parse import urljoin

import requests

from src.config.canary_secret import CanarySecretStore
from src.health import severity
from src.health.holds import HELD_SOURCE, SiteHolds
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests

#: Both of GateController's login-form field names -- see LoginForm.php.
#: Requiring both is deliberate: a page that happens to mention one of these
#: words in ordinary prose must not read as a login form.
LOGIN_FORM_MARKERS = ("lg_username", "lg_password")
USER_AGENT = "site-ops-page-lock-check"

DECLARED = "declared"
DISCOVERED = "discovered"


def shows_login_form(body: str | None) -> bool:
    """Whether a response body is the lock gate's login form -- both field names present."""
    return bool(body) and all(marker in body for marker in LOGIN_FORM_MARKERS)


def _route_key(route: str) -> str:
    return "/" + route.strip("/").lower()


class PageLockEnforcementCheck:
    """Proves each known password lock still keeps an unauthenticated visitor out.

    Known means declared in sites.yaml's `static_checks.page_locks`, declared as
    a hold in the deploy tool's database (`holds`), or found locked by the link
    crawl (`discovered_routes`, injected so this check does not reach into the
    crawl's storage).
    """

    def __init__(self, site_config: Dict[str, Any],
                 discovered_routes: Callable[[], List[str]] | None = None,
                 canary_secrets: CanarySecretStore | None = None,
                 holds: SiteHolds | None = None) -> None:
        self.site_config = site_config
        self._http = SiteRequests(site_config, canary_secrets, user_agent=USER_AGENT, settings=ProbeSettings.for_site(site_config))
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        self._discovered_routes = discovered_routes or (lambda: [])
        self._holds = holds or SiteHolds(None, None)

    @property
    def _locks(self) -> List[Dict[str, Any]]:
        declared = [{**lock, "source": DECLARED}
                    for lock in (self.site_config.get("static_checks") or {}).get("page_locks") or []]
        covered = {_route_key(lock["route"]) for lock in declared if lock.get("route")}
        held = []
        for hold in self._holds.snapshot.holds:
            for route in hold.check_routes:
                if _route_key(route) not in covered:
                    covered.add(_route_key(route))
                    held.append({"route": route, "source": HELD_SOURCE, "lock_id": hold.lock_id})
        # A crawl-found lock a hold already covers is that hold's to verify.
        discovered = [{"route": route, "source": DISCOVERED}
                      for route in self._discovered_routes()
                      if _route_key(route) not in covered and not self._holds.is_held(route)]
        return declared + held + discovered

    def run_full_check(self) -> Dict[str, Any]:
        locks = self._locks
        if not locks:
            return {"status": "not_applicable", "reason": "no page locks declared or found on this site"}
        if not self.base_url:
            return {"status": "skipped", "reason": "no health_check_url configured"}

        checked = {
            (lock.get("route") or f"lock-{i}"): self._check_with_hold_id(lock)
            for i, lock in enumerate(locks)
        }
        statuses = {r["status"] for r in checked.values()}
        status = next((s for s in ("fail", "skipped", "notice") if s in statuses), "pass")
        return {"status": status, "locks": checked, "holds_read": self._holds.snapshot.is_read}

    def _check_with_hold_id(self, lock: Dict[str, Any]) -> Dict[str, Any]:
        """The lock's result, carrying the hold's id so the holds report can match it back."""
        result = self._check_lock(lock)
        return {**result, "lock_id": lock["lock_id"]} if "lock_id" in lock else result

    def _check_lock(self, lock: Dict[str, Any]) -> Dict[str, Any]:
        route = lock.get("route")
        source = lock.get("source", DECLARED)
        if not route:
            return {"status": "skipped", "source": source, "reason": "no route declared for this lock entry"}
        url = urljoin(self.base_url + "/", route.lstrip("/"))
        try:
            # Signed, so the gate sends no "gate viewed" email (site_requests.py).
            response = self._http.get(url, timeout=PROBE_TIMEOUTS.standard)
        except requests.RequestException as e:
            return {"status": "skipped", "route": route, "source": source, "reason": f"could not reach {url}: {e}"}

        if shows_login_form(response.text):
            return {"status": "pass", "route": route, "source": source}
        if source == DISCOVERED:
            return {
                "status": "notice",
                "route": route,
                "source": source,
                "reason": f"{url} was locked when last crawled and now serves the page -- unlocked on purpose?",
            }
        return {
            "status": "fail",
            "route": route,
            "source": source,
            "reason": f"{url} did not show the page-lock login form -- the gate may have failed open",
        }

    @staticmethod
    def findings(result: Dict[str, Any] | None) -> List[tuple[str, str]]:
        """(severity, text) pairs for the graders in src/health/grading/."""
        locks = (result or {}).get("locks") or {}
        out: List[tuple[str, str]] = []
        failed = [route for route, r in locks.items() if r.get("status") == "fail"]
        if failed:
            # CRITICAL: a password lock that failed open is not a degraded
            # experience, it is protected content a visitor with no
            # credentials can now read.
            out.append((severity.CRITICAL,
                        f"Password lock failed open on {', '.join(failed)} -- "
                        f"an unauthenticated visitor is not seeing the login form"))
        if (result or {}).get("holds_read"):
            unexplained = [route for route, r in locks.items()
                           if r.get("source") == DISCOVERED and r.get("status") == "pass"]
            if unexplained:
                out.append((severity.NOTICE,
                            f"Locked without a declared reason: {', '.join(unexplained)} -- "
                            f"no hold in the deploy tool records why this is locked, who owns it or when to review it"))
        unlocked = [route for route, r in locks.items() if r.get("status") == "notice"]
        if unlocked:
            out.append((severity.NOTICE,
                        f"No longer locked: {', '.join(unlocked)} -- was behind a password when last crawled"))
        return out

"""When the domain itself expires.

Every other check in this app asks whether a site is serving correctly. This
one asks whether it will still be the site's address next month, which is a
different and worse kind of failure: an expired certificate degrades a site for
a few hours until someone renews it, and an expired domain can be bought by
somebody else. Nothing in Site Ops watched for it until now, and nothing else
would -- the registrar's reminder goes to an inbox, not to a dashboard.

Read over RDAP rather than WHOIS. RDAP is the registry-operated JSON successor
to port-43 WHOIS, it needs no new dependency beyond `requests`, and it returns
a machine-readable date instead of free text that differs per registrar. The
older protocol's output would have to be parsed with a per-registrar regex, and
a parse that silently fails would report "no expiry known" for a domain that is
about to lapse.

Deliberately slow-moving: this is queried once per health check like everything
else, but the answer only changes once a year, and RDAP servers rate-limit.
`RDAP_TIMEOUT` is short for that reason -- a slow registry must not hold up the
rest of a site's check, and a timeout is reported as "could not look".
"""

import datetime
import re
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

import requests

from src.logging.logger import logger

#: rdap.org is a redirector: it looks up which registry serves a TLD and
#: forwards there, so one URL covers every domain in the fleet without this
#: module carrying a TLD-to-registry table that would go stale.
RDAP_BASE = "https://rdap.org/domain/"
RDAP_TIMEOUT = 12

#: TLDs the redirector does not know about, pointed at their registry directly.
#:
#: `.us` is the case that forced this: rdap.org answers 404 for every .us
#: domain because the TLD is absent from IANA's RDAP bootstrap file, while
#: `rdap.nic.us` serves a perfectly good record with an expiration event --
#: verified 2026-09-06 against a live .us domain. Two of the five sites in the
#: fleet are .us, so without this the check would be permanently skipped for
#: the ones most likely to be forgotten about.
RDAP_TLD_OVERRIDES = {
    "us": "https://rdap.nic.us/domain/",
}

#: An expiry closer than this is worth acting on now. Registrars send their
#: final notice around 30 days, so surfacing at 45 puts the dashboard ahead of
#: the email rather than beside it.
EXPIRY_NOTICE_DAYS = 45
#: Inside this, a lapse is imminent and a lapse means losing the address.
EXPIRY_CRITICAL_DAYS = 14

#: The TLDs whose expiry this check can look up. A domain under any other TLD is
#: reported as `not_covered` and graded a NOTICE, never as fine.
COVERED_TLDS = ("com", "net", "org", "us", "io", "dev")

#: A hostname's registrable part. Deliberately simple: every domain in the
#: fleet is a two-label .com, and a full public-suffix implementation would be
#: a dependency and a data file to keep current for no present benefit. A
#: hostname this cannot reduce is never guessed at (see `uncovered_tld`).
_SIMPLE_DOMAIN_RE = re.compile(rf"^(?:[\w-]+\.)*?([\w-]+\.(?:{'|'.join(COVERED_TLDS)}))$", re.I)
_TLD_RE = re.compile(r"^[a-z][a-z-]*$")


def _hostname(url_or_host: str) -> str:
    host = urlsplit(url_or_host).netloc or url_or_host
    return host.split("@")[-1].split(":")[0].strip().lower().rstrip(".")


def registrable_domain(url_or_host: str) -> Optional[str]:
    host = _hostname(url_or_host)
    if not host:
        return None
    match = _SIMPLE_DOMAIN_RE.match(host)
    return match.group(1) if match else None


def uncovered_tld(url_or_host: str) -> Optional[str]:
    """The TLD of a real domain name this check cannot look up, else None.

    None for a covered TLD and for anything that is not a domain name at all
    (an IP address, `localhost`), which has no expiry to look up.
    """
    host = _hostname(url_or_host)
    if not host or registrable_domain(host):
        return None
    labels = host.split(".")
    return labels[-1] if len(labels) >= 2 and _TLD_RE.match(labels[-1]) else None


def _parse_rdap_expiry(payload: Dict[str, Any]) -> Optional[datetime.datetime]:
    """The expiration event's date, timezone-aware.

    RDAP returns a list of events, each tagged with an action. "expiration" is
    the one that matters; "registration" and "last changed" sit beside it and
    picking the wrong one would report a date years in the past as an expiry.
    """
    for event in payload.get("events") or []:
        if (event.get("eventAction") or "").lower() != "expiration":
            continue
        raw = event.get("eventDate")
        if not raw:
            continue
        try:
            # RDAP dates are RFC 3339. Python needs the Z spelled out as an offset.
            return datetime.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            logger.debug(f"Unparseable RDAP expiration date: {raw!r}")
    return None


class DomainExpiryCheck:
    def __init__(self, site_config: Dict[str, Any]):
        self.site_config = site_config
        self.url = site_config.get("health_check_url") or ""

    def run_full_check(self) -> Dict[str, Any]:
        domain = registrable_domain(self.url)
        if not domain:
            return self._unreducible()

        payload, skipped = self._lookup(domain)
        if payload is None:
            return skipped

        expires = _parse_rdap_expiry(payload)
        if expires is None:
            # Some registries omit the event for privacy or simply do not
            # publish it. Not knowing is not the same as being fine.
            return {"status": "skipped", "domain": domain,
                    "reason": "RDAP response carried no expiration event"}

        now = datetime.datetime.now(datetime.timezone.utc)
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=datetime.timezone.utc)
        days = (expires - now).days

        if days <= EXPIRY_CRITICAL_DAYS:  # includes already expired
            status = "critical"
        elif days <= EXPIRY_NOTICE_DAYS:
            status = "notice"
        else:
            status = "pass"

        return {
            "status": status,
            "domain": domain,
            "expires_at": expires.isoformat(),
            "days_remaining": days,
            "registrar": _registrar_name(payload),
        }

    def _unreducible(self) -> Dict[str, Any]:
        """The answer for an address with no registrable domain under a covered TLD."""
        tld = uncovered_tld(self.url)
        if tld:
            # Not looked at is not the same as fine: graded a NOTICE.
            return {"status": "not_covered", "tld": tld,
                    "reason": f"domain expiry is not checked for .{tld}"}
        return {"status": "skipped",
                "reason": f"could not reduce {self.url!r} to a registrable domain"}

    @staticmethod
    def _lookup(domain: str) -> tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
        """The RDAP payload for `domain`, or None with the skipped answer saying why not."""
        base = RDAP_TLD_OVERRIDES.get(domain.rsplit(".", 1)[-1], RDAP_BASE)
        try:
            res = requests.get(
                base + domain,
                timeout=RDAP_TIMEOUT,
                headers={"Accept": "application/rdap+json", "User-Agent": "site-ops-health-check"},
            )
        except requests.RequestException as e:
            return None, {"status": "skipped", "domain": domain, "reason": f"RDAP lookup failed: {e}"}
        if res.status_code != 200:
            return None, {"status": "skipped", "domain": domain,
                          "reason": f"RDAP lookup answered {res.status_code}"}
        try:
            return res.json(), {}
        except ValueError as e:
            return None, {"status": "skipped", "domain": domain, "reason": f"RDAP response was not JSON: {e}"}


def _registrar_name(payload: Dict[str, Any]) -> Optional[str]:
    """Whoever the renewal has to be done with, when RDAP names them.

    Worth carrying: the finding is actionable only if the person reading it
    knows which account to log into, and the fleet is not all at one registrar.
    """
    for entity in payload.get("entities") or []:
        roles = [r.lower() for r in (entity.get("roles") or [])]
        if "registrar" not in roles:
            continue
        for item in entity.get("vcardArray", [None, []])[1] or []:
            if isinstance(item, list) and len(item) >= 4 and item[0] == "fn":
                return str(item[3])[:120]
    return None

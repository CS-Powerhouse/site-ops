"""What the site's names point at, and whether that changed while nobody looked.

Every other check here starts by connecting to the site, which means every one
of them silently depends on DNS being right and none of them can tell you when
it is not. A name that resolves to the wrong place fails as "the site is down",
and a name that resolves to *nobody* fails as something worse than downtime.

Two questions, and they are different:

**Dangling records.** A CNAME whose target no longer exists is the subdomain
takeover shape: the record still points at a provider's hostname, the account
behind it has lapsed, and anyone who claims that hostname next serves content
from this domain, with this domain's cookies and this domain's reputation.
Nothing about the site itself looks wrong while that is true, which is why it
needs a check rather than a visitor.

**Drift.** The addresses changed since the last check. That is not by itself a
fault -- a host migration looks exactly the same -- so it is reported at NOTICE
and it clears itself on the following run, once the new answer has become the
recorded one. The value is knowing the *day* an address moved, which is the one
thing nobody can reconstruct afterwards.

Drift is measured against this site's previous health check rather than against
a declared expectation in `sites.yaml`. A declared expectation would be the
stronger check and it is deliberately not what this does: nothing declares one
today, so the check would be permanently skipped for all five sites, and a check
that cannot pass is one people route around -- the lesson `headers_check` records
about Content-Security-Policy. Comparing against the last answer needs no
configuration and is right from the first run.

Scope, stated because its absence is easy to mistake for coverage: this resolves
the site's own hostname, its registrable domain and `www`. There is no inventory
of other subdomains anywhere in Site Ops, and takeover risk lives mostly in
subdomains nobody remembers -- `staging.`, `mail.`, an old CDN alias. Closing
that properly needs a name inventory this app does not have; until it does, what
is checked is what is known, and this docstring is the record of the gap.
"""

from __future__ import annotations

import ipaddress
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

import dns.exception
import dns.resolver

from src.health.domain_check import registrable_domain
from src.logging.logger import logger

#: Short on purpose, and shorter than it first was. A resolver that is not
#: answering must not hold up the rest of a site's check, and "could not look"
#: is a reportable answer here.
#:
#: `timeout` is per nameserver and `lifetime` is the budget for the whole query
#: across all of them, which matters more than it looks: this machine's first
#: configured nameserver does not answer at all, so every single lookup pays the
#: per-server timeout before falling through to the next one. Measured
#: 2026-09-06 -- one A lookup took 3.1s against a `timeout` of 3. Multiply that
#: by every name and record type and the check becomes the slowest thing in a
#: fleet run, which is why the query count below is kept down as well.
DNS_TIMEOUT = 2.0
DNS_LIFETIME = 10.0

#: The record types worth recording per name. AAAA is looked up but its absence
#: is never a finding: none of these sites publish IPv6, and a check nobody can
#: pass teaches people to ignore it.
ADDRESS_TYPES = ("A", "AAAA")

#: How a name failed to resolve, in the vocabulary this module reports.
NXDOMAIN = "nxdomain"
NO_ADDRESS = "no_address"
LOOKUP_FAILED = "lookup_failed"


def has_no_dns_name(host: str) -> bool:
    """An IP literal or localhost: nothing a public resolver could answer for."""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _resolver() -> dns.resolver.Resolver:
    resolver = dns.resolver.Resolver()
    resolver.timeout = DNS_TIMEOUT
    resolver.lifetime = DNS_LIFETIME
    return resolver


def _query(resolver: dns.resolver.Resolver, name: str, rdtype: str) -> Tuple[List[str], Optional[str]]:
    """Records of one type for one name, or a reason there are none.

    The three no-answer cases are kept apart because they mean different things
    and this module grades them differently: NXDOMAIN is a name that does not
    exist, NoAnswer is a name that exists with no record of this type, and
    everything else is the lookup itself having failed -- which must never be
    reported as an empty answer, since "we could not ask" and "there is nothing
    there" are the two states a takeover hides between.
    """
    try:
        answer = resolver.resolve(name, rdtype, raise_on_no_answer=True)
    except dns.resolver.NXDOMAIN:
        return [], NXDOMAIN
    except dns.resolver.NoAnswer:
        return [], None
    except (dns.resolver.NoNameservers, dns.exception.Timeout, dns.exception.DNSException) as e:
        logger.debug(f"DNS {rdtype} lookup for {name} failed: {e}")
        return [], LOOKUP_FAILED
    return sorted(str(r).rstrip(".").lower() for r in answer), None


def _resolve_name(resolver: dns.resolver.Resolver, name: str) -> Dict[str, Any]:
    """One name's addresses, and what is wrong with it if anything.

    Addresses first, and the CNAME asked for only when there are none. A
    resolver follows a CNAME chain on an A query by itself, so a name that
    returned an address cannot be dangling and its CNAME target answers no
    question worth a second round trip -- and on a machine whose first
    nameserver is dead, every round trip saved is seconds off the fleet run.
    """
    out: Dict[str, Any] = {"name": name, "cname": None, "addresses": [], "issue": None}

    addresses: List[str] = []
    errors = set()
    for rdtype in ADDRESS_TYPES:
        found, err = _query(resolver, name, rdtype)
        addresses.extend(found)
        if err:
            errors.add(err)
    out["addresses"] = sorted(set(addresses))

    if out["addresses"]:
        return out

    # Nothing resolved, so now it matters whether a record is still pointing
    # somewhere. This is the query that separates "the name is simply gone"
    # from "the name still points at a target somebody else could claim".
    cnames, cname_err = _query(resolver, name, "CNAME")
    if cnames:
        out["cname"] = cnames[0]
    elif cname_err == LOOKUP_FAILED:
        errors.add(LOOKUP_FAILED)

    if LOOKUP_FAILED in errors:
        out["issue"] = LOOKUP_FAILED
    elif NXDOMAIN in errors:
        out["issue"] = NXDOMAIN
    else:
        out["issue"] = NO_ADDRESS

    # A CNAME that resolves to nothing is the takeover shape, and it is worth
    # naming separately from a plain unresolvable name: the record is still
    # there, still pointing somewhere, and whoever claims that target next
    # inherits this hostname.
    if out["cname"] and out["issue"] in (NXDOMAIN, NO_ADDRESS):
        out["dangling_target"] = out["cname"]
    return out


def _previous_names(previous: Optional[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Last run's address set per name, from the previous DNS result."""
    if not isinstance(previous, dict):
        return {}
    return {
        entry.get("name"): entry.get("addresses") or []
        for entry in previous.get("names") or []
        if entry.get("name")
    }


class DNSHealthCheck:
    def __init__(self, site_config: Dict[str, Any]):
        self.site_config = site_config
        self.url = site_config.get("health_check_url") or ""

    def _names(self) -> Tuple[Optional[str], List[str]]:
        """The hostname that must resolve, and the advisory names beside it."""
        primary = (urlsplit(self.url).hostname or "").strip().rstrip(".")
        if not primary:
            return None, []

        advisory: List[str] = []
        apex = registrable_domain(primary)
        if apex and apex != primary:
            advisory.append(apex)
        # `www` is advisory, never required: a site legitimately may not publish
        # it, and whether the browser can actually reach it is already
        # headers_check's canonical-host question. What is asked here is only
        # whether a `www` record that DOES exist points somewhere real.
        www = f"www.{apex or primary}"
        if www != primary:
            advisory.append(www)
        return primary, advisory

    def run_full_check(self, previous: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        primary, advisory = self._names()
        if not primary:
            return {"status": "skipped", "reason": "no health_check_url configured"}
        if has_no_dns_name(primary):
            # Asking public resolvers for "127.0.0.1" and "www.127.0.0.1"
            # answers nothing and costs a timeout per name.
            return {"status": "skipped", "reason": f"{primary} is an address, not a DNS name"}

        resolver = _resolver()
        names = [_resolve_name(resolver, n) for n in [primary] + advisory]
        apex = registrable_domain(primary) or primary
        nameservers, ns_err = _query(resolver, apex, "NS")

        out: Dict[str, Any] = {
            "primary": primary,
            "names": names,
            "nameservers": nameservers,
            "drift": self._drift(names, nameservers, previous),
        }

        by_name = {entry["name"]: entry for entry in names}
        primary_entry = by_name[primary]

        # The whole lookup failing is "could not look", not "nothing is there".
        if primary_entry["issue"] == LOOKUP_FAILED and not nameservers:
            out["status"] = "skipped"
            out["reason"] = "DNS lookups failed; no answer either way"
            return out

        dangling = [e for e in names if e.get("dangling_target")]
        if dangling:
            out["status"] = "critical"
        elif primary_entry["issue"] in (NXDOMAIN, NO_ADDRESS):
            out["status"] = "critical"
        elif primary_entry["issue"] == LOOKUP_FAILED:
            out["status"] = "skipped"
            out["reason"] = f"could not resolve {primary}"
        elif out["drift"]["changed"]:
            out["status"] = "notice"
        else:
            out["status"] = "pass"

        if ns_err == LOOKUP_FAILED:
            out["nameservers_unknown"] = True
        return out

    def _drift(self, names: Sequence[Dict[str, Any]], nameservers: List[str],
               previous: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """What moved since the last check, or nothing on the first one.

        A first run has nothing to compare against and reports `changed: False`
        with `baseline: False` -- deliberately not "changed", which would make
        every newly added site announce a drift it did not have.
        """
        if not isinstance(previous, dict) or not previous.get("names"):
            return {"changed": False, "baseline": False, "details": []}

        details: List[str] = []
        was = _previous_names(previous)
        for entry in names:
            before = sorted(was.get(entry["name"]) or [])
            after = sorted(entry.get("addresses") or [])
            # A name that could not be looked up this time has not "changed"
            # to nothing; skipping it is what keeps a resolver blip out of the
            # drift report.
            if entry.get("issue") == LOOKUP_FAILED:
                continue
            if entry["name"] in was and before != after:
                details.append(
                    f"{entry['name']} {', '.join(before) or 'nothing'} -> {', '.join(after) or 'nothing'}"
                )

        ns_before = sorted(previous.get("nameservers") or [])
        ns_after = sorted(nameservers)
        # Only when both are known: an unanswered NS lookup is not a change.
        if ns_before and ns_after and ns_before != ns_after:
            details.append(f"nameservers {', '.join(ns_before)} -> {', '.join(ns_after)}")

        return {"changed": bool(details), "baseline": True, "details": details}

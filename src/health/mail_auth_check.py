"""Whether a site's domain publishes SPF, DKIM and DMARC -- in public DNS, no credentials.

Asked for on 09/07/2026: once the records exist, assert them on
every run, "reported like the certificate and domain-expiry checks", so a record
removed or a provider changed is caught before deliverability quietly drops.
A ruling of 09/21/2026 made it part of the same job as adding the records
through `manage.py dns`.

What each question means here:

- **SPF**: exactly one TXT at the domain starting `v=spf1`. Two is a permanent
  error that fails SPF for every message, which is worse than none -- DEGRADED.
- **DKIM**: every service the domain sends through signs with its own
  selector, so the question is asked per sender. A site lists them under
  `static_checks.mail_auth.senders` (default: the edition's, `Edition.default_mail_senders` --
  DreamHost alone in the estate, whose mailboxes sign every hosted domain, and
  none in the public edition, where DKIM then goes unasked with a note saying
  why); a sender is satisfied when any one of its
  selectors publishes a key (a TXT containing `p=`, the resolver following
  Brevo's CNAME to it). Brevo's `brevo1`/`brevo2` are therefore asked only of
  a site that sends through Brevo -- asking them of every domain reported
  "no DKIM" for domains DreamHost and MailerLite were already signing.
  `static_checks.mail_auth.dkim_selectors` still replaces all of that with one
  explicit group, for a provider not listed below.
- **DMARC**: one `v=DMARC1` TXT at `_dmarc.<domain>`, or at the registrable
  domain's `_dmarc` for a subdomain, which is where receivers fall back to.

A domain that sends no mail at all publishes SPF `v=spf1 -all` and DMARC
`p=reject` (one live subdomain, ruled 09/21/2026). That is the
correct, finished state -- nothing may send as it -- so it passes as "locked"
and no DKIM is asked of it: there is nothing to sign.

Missing records are a NOTICE, not DEGRADED: the site serves and mail still
sends, and a degraded verdict nobody can clear until a provider is set up
would be the check-that-fails-forever this app avoids. A lookup that could not
be made is "skipped", never "missing" (dns_check.py draws the same line), and
so is a sender name this check does not know -- that is a fault in the site's
configuration, not in its DNS.

What this does not answer: whether mail actually arrives, or which sender a
signup flow uses (#17 item 1 -- not visible from DNS or Brevo's API).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

import dns.exception
import dns.resolver

from src.config.edition import Edition
from src.health import severity
from src.health.dns_check import DNS_LIFETIME, DNS_TIMEOUT, LOOKUP_FAILED, NXDOMAIN, has_no_dns_name
from src.health.domain_check import registrable_domain

#: Sender name (as written in sites.yaml) -> (display name, its DKIM selectors).
DKIM_SENDERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "dreamhost": ("DreamHost", ("dreamhost",)),
    "brevo": ("Brevo", ("brevo1", "brevo2")),
    "mailerlite": ("MailerLite", ("litesrv",)),
}
DECLARED_GROUP = "declared"
SPF_PREFIX = "v=spf1"
DMARC_PREFIX = "v=dmarc1"
#: The SPF record of a domain that authorizes no sender at all.
SPF_SENDS_NOTHING = "v=spf1 -all"
LOCKED_SUMMARY = "sends no mail: locked against spoofing"
#: Why DKIM went unasked: a key lives under a selector only the sending service knows.
NO_SENDER_NOTE = ("DKIM not checked: no mail service is set for this site, and each service signs "
                  "under its own name (set static_checks.mail_auth.senders or dkim_selectors)")


@dataclass(frozen=True)
class TxtAnswer:
    values: tuple[str, ...]
    error: str | None = None

    @property
    def failed(self) -> bool:
        return self.error == LOOKUP_FAILED


TxtLookup = Callable[[str], TxtAnswer]


@dataclass(frozen=True)
class DkimGroup:
    """One sender's selectors; the sender signs if any of them publishes a key."""

    label: str
    selectors: tuple[str, ...]

    @property
    def description(self) -> str:
        return f"{self.label} DKIM key ({'/'.join(self.selectors)})"


class DnsTxtLookup:
    """TXT values for a name, with multi-string records joined as receivers read them."""

    def __init__(self) -> None:
        self._resolver = dns.resolver.Resolver()
        self._resolver.timeout = DNS_TIMEOUT
        self._resolver.lifetime = DNS_LIFETIME

    def __call__(self, name: str) -> TxtAnswer:
        try:
            answer = self._resolver.resolve(name, "TXT")
        except dns.resolver.NXDOMAIN:
            return TxtAnswer((), NXDOMAIN)
        except dns.resolver.NoAnswer:
            return TxtAnswer(())
        except dns.exception.DNSException:
            return TxtAnswer((), LOOKUP_FAILED)
        return TxtAnswer(tuple(b"".join(r.strings).decode("utf-8", "replace") for r in answer))


def _starting(values: tuple[str, ...], prefix: str) -> list[str]:
    return [v for v in values if v.strip().lower().startswith(prefix)]


def _tags(record: str) -> dict[str, str]:
    """`v=DKIM1; p = abc` -> {"v": "dkim1", "p": "abc"}, keys and values trimmed.

    Both RFCs allow whitespace around `=`; reading `p = reject` as no policy
    graded a properly locked domain as merely incomplete.
    """
    tags = {}
    for part in record.split(";"):
        key, _, value = part.partition("=")
        tags[key.strip().lower()] = value.strip()
    return tags


def _dmarc_policy(dmarc: dict[str, Any]) -> str | None:
    """The policy receivers apply: `sp=` when inherited from the parent domain, else `p=`."""
    if len(dmarc["records"]) != 1:
        return None
    tags = _tags(dmarc["records"][0])
    if dmarc.get("inherited_from") and tags.get("sp"):
        return tags["sp"].lower()
    return tags.get("p", "").lower() or None


def _has_dkim_key(value: str) -> bool:
    """A published DKIM key: a non-empty `p=` tag.

    `p=` with nothing after it is how a key is REVOKED (RFC 6376, 3.6.1), and
    a substring test for "p=" also matched it -- and `sp=` in any other TXT.
    """
    return bool(_tags(value).get("p"))


class MailAuthCheck:
    def __init__(self, site_config: dict[str, Any], lookup: TxtLookup | None = None,
                 edition: Edition | None = None) -> None:
        self.site_config = site_config
        self._lookup = lookup or DnsTxtLookup()
        self._edition = edition

    @property
    def domain(self) -> str | None:
        host = urlsplit(self.site_config.get("health_check_url") or "").hostname or ""
        host = host.lower().rstrip(".")
        return host[4:] if host.startswith("www.") else (host or None)

    @property
    def _settings(self) -> dict[str, Any]:
        return (self.site_config.get("static_checks") or {}).get("mail_auth") or {}

    @property
    def senders(self) -> tuple[str, ...]:
        declared = self._settings.get("senders") or (self._edition or Edition.from_environment()).default_mail_senders
        if isinstance(declared, str):
            declared = (declared,)  # `senders: brevo` is one sender, not five letters
        return tuple(str(s).strip().lower() for s in declared)

    @property
    def unknown_senders(self) -> list[str]:
        return [s for s in self.senders if s not in DKIM_SENDERS]

    @property
    def dkim_groups(self) -> tuple[DkimGroup, ...]:
        declared = self._settings.get("dkim_selectors")
        if isinstance(declared, str):
            declared = (declared,)
        if declared:
            return (DkimGroup(DECLARED_GROUP, tuple(declared)),)
        return tuple(DkimGroup(*DKIM_SENDERS[s]) for s in self.senders if s in DKIM_SENDERS)

    def run_full_check(self) -> dict[str, Any]:
        domain = self.domain
        if not domain:
            return {"status": "skipped", "reason": "no health_check_url configured"}
        if has_no_dns_name(domain):
            return {"status": "skipped", "reason": f"{domain} is an address, not a DNS name"}
        if self.unknown_senders and not self._settings.get("dkim_selectors"):
            return {"status": "skipped", "domain": domain,
                    "reason": f"the site's static_checks.mail_auth.senders names {', '.join(self.unknown_senders)}, "
                              f"which this check does not know; known: {', '.join(DKIM_SENDERS)}"}

        spf = self._singleton(domain, SPF_PREFIX)
        dmarc = self._singleton(f"_dmarc.{domain}", DMARC_PREFIX)
        apex = registrable_domain(domain)
        if not dmarc["records"] and not dmarc.get("lookup_failed") and apex and apex != domain:
            dmarc = {**self._singleton(f"_dmarc.{apex}", DMARC_PREFIX), "inherited_from": apex}

        result: dict[str, Any] = {"domain": domain, "spf": spf, "dmarc": dmarc, "missing": [], "duplicated": []}
        # The locked shortcut is for a domain that sends nothing. One whose
        # senders are declared does send -- SPF -all with DMARC reject is also
        # a valid setup for a Brevo-only domain, which passes DMARC on DKIM
        # alone -- so its DKIM is still checked rather than skipped.
        declares_senders = bool(self._settings.get("senders") or self._settings.get("dkim_selectors"))
        if not declares_senders and self._sends_no_mail(spf, dmarc):
            return {**result, "locked": True, "dkim": {"required": False}, "status": "pass",
                    "summary": LOCKED_SUMMARY}

        dkim = self._dkim(domain)
        result["dkim"] = dkim
        result["missing"] = [label for label, present in (("SPF record", spf["records"]),) if not present]
        result["missing"] += dkim["missing"]
        if not dmarc["records"]:
            result["missing"].append("DMARC record")
        result["duplicated"] = [label for label, part in (("SPF", spf), ("DMARC", dmarc))
                                if len(part["records"]) > 1]
        failed = spf["lookup_failed"] or dmarc["lookup_failed"] or dkim["lookup_failed"]
        if result["duplicated"]:
            result["status"] = "degraded"
        elif failed:
            result["status"] = "skipped"
            result["reason"] = "DNS lookups failed; no answer either way"
        elif result["missing"]:
            result["status"] = "notice"
        else:
            result["status"] = "pass"
        return result

    def _singleton(self, name: str, prefix: str) -> dict[str, Any]:
        answer = self._lookup(name)
        return {"name": name, "records": _starting(answer.values, prefix), "lookup_failed": answer.failed}

    @staticmethod
    def _sends_no_mail(spf: dict[str, Any], dmarc: dict[str, Any]) -> bool:
        spf_records = [" ".join(r.lower().split()) for r in spf["records"]]
        return spf_records == [SPF_SENDS_NOTHING] and _dmarc_policy(dmarc) == "reject"

    def _dkim(self, domain: str) -> dict[str, Any]:
        """Per sender: signed if any selector has a key; unanswerable only if none did and one failed."""
        signing, missing, lookup_failed = [], [], []
        for group in self.dkim_groups:
            answers = {s: self._lookup(f"{s}._domainkey.{domain}") for s in group.selectors}
            found = [s for s, a in answers.items() if any(_has_dkim_key(value) for value in a.values)]
            if found:
                signing.append({"sender": group.label, "selectors": found})
            elif any(a.failed for a in answers.values()):
                lookup_failed.append(group.label)
            else:
                missing.append(group.description)
        answer = {"senders": [g.label for g in self.dkim_groups], "signing": signing,
                  "missing": missing, "lookup_failed": lookup_failed}
        return answer if self.dkim_groups else {**answer, "note": NO_SENDER_NOTE}

    @staticmethod
    def findings(result: dict[str, Any] | None) -> list[tuple[str, str]]:
        """(severity, text) pairs for the graders in src/health/grading/."""
        result = result or {}
        domain = result.get("domain")
        if result.get("status") == "degraded":
            return [(severity.DEGRADED,
                     f"Mail authentication broken on {domain}: more than one "
                     f"{' and '.join(result['duplicated'])} record, which fails every message")]
        if result.get("status") == "notice":
            return [(severity.NOTICE,
                     f"Mail authentication incomplete on {domain}: no {'; no '.join(result['missing'])}")]
        return []

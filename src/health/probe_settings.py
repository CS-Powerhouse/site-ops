"""How a health check's HTTP request to a site behaves: TLS verification and
how long it waits. One place, so a change to either is one edit.

TLS VERIFICATION. Every check verifies a site's certificate unless that site
opts out. 11/09/2026 (a decision of the 11/08 estate survey): a check
that skips verification can never notice a bad certificate, so the default is
on, and an exception is one site's own `ssl_verify: false` in its settings --
never a global switch. Each exception is the operator's call.

A check that follows the site's setting builds its `SiteRequests` with
`ProbeSettings.for_site(site_config)`. A check built without settings sends no
`verify`, so `requests` verifies anyway (ads.txt, payments, portal,
questionnaire, the submit-form and release-download reads, the server-log
probes); a site's opt-out does not reach those, so a site that needs one there
too is a change to that check, not to this default.

Until 11/09/2026 the default was False, and `ssl_verify` was not a field of the
site model, so a stored opt-out was dropped on load and no site could ever set
one: every following check skipped verification on every site.

TIMEOUTS. `PROBE_TIMEOUTS` holds the waits for a request to the site's own
pages, and for the plain-HTTP reads of the oEmbed and image addresses a page
names. The waits for SSH commands, DNS, IMAP, RDAP, PageSpeed, PayPal and a
release download stay beside their checks: each is a different service with
its own pace, and folding them in would make this a list of every number.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

TLS_VERIFY_DEFAULT = True


@dataclass(frozen=True)
class ProbeSettings:
    """The per-site part: whether this site's requests verify TLS."""

    verify_tls: bool

    @classmethod
    def for_site(cls, site_config: Mapping[str, Any]) -> "ProbeSettings":
        """The site's `ssl_verify` when it sets one (an explicit null is no setting), else the default."""
        setting = site_config.get("ssl_verify")
        return cls(verify_tls=TLS_VERIFY_DEFAULT if setting is None else bool(setting))


@dataclass(frozen=True)
class ProbeTimeouts:
    """Seconds a request to a site waits, by how much the page has to do.

    quick:    a link, a HEAD, a small fixed endpoint
    standard: a page fetch or a form submission
    patient:  a page the server builds, or a manifest listing many addresses
    split:    (connect, read) where a dead host should fail fast but a slow
              page may take its time
    """

    quick: int = 10
    standard: int = 15
    patient: int = 20
    split: tuple[int, int] = (10, 20)


PROBE_TIMEOUTS = ProbeTimeouts()

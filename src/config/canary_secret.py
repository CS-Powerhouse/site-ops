"""The per-site shared secret behind `X-Site-Ops-Canary`, the header that
lets form_canary_check.py's live submissions skip a site's reCAPTCHA gate
without skipping anything else -- see CanaryTrust.php on the deploy
tool's side for the other half of this trust.

ONE SECRET PER SITE, not account-level: each site's PHP verifies its own
`data/canary.php`, hand-placed there from what this store generates, so a
secret is scoped to the site it was made for the same way a site's own SSH
or database password already is (raw_credentials[site_name][...]) -- never
under `_vendors`, which is for an account-wide integration shared across
every site (see vendor_keys.py).

THE ROLLOUT GATE. Every site's manifest already declares `canary.enabled:
true` (forms-hardening stage 1) -- so what actually turns the live canary on
for one site is not a code change but this store: a secret that has been
INSTALLED on that site's server. `set-canary-secret SITE --write` stores and
installs; only a successful install records the installed fingerprint, and
form_canary_check.py submits only when the stored secret still matches it.

Presence alone used to be the gate, and storing is also what the report-only
run does. So running the verb without --write -- documented as safe --
armed live submissions the server could not yet verify, and `--regenerate`
without --write broke a working site the same way; either one read, 90
minutes later, as "delivery may be broken". Keeping the fingerprint beside
the secret makes a stored-but-not-installed secret, or one regenerated since
its install, read as "not installed" instead.

This is still how the plan's one-site-at-a-time rollout (one site, then
the next) is enforced, with no site-ops release per
site.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets as _secrets
from datetime import datetime, timezone

import src.config.loader as loader

_SECRET_FIELD = "canary_secret"
_INSTALLED_FIELD = "canary_secret_installed"
_SECRET_BYTES = 32

#: The header php-core's StudioCore\CanaryTrust reads, for the contact relay and the lock gate.
TRUST_HEADER_NAME = "X-Site-Ops-Canary"


def generate_secret() -> str:
    """A fresh, unguessable secret, hex-encoded so it can be pasted into a
    PHP single-quoted string with no escaping."""
    return _secrets.token_hex(_SECRET_BYTES)


def trust_token(secret: str, today: str | None = None) -> str:
    """Must match StudioCore\\CanaryTrust::expectedToken() exactly: an
    HMAC-SHA256 hex digest over `canary:<today's UTC date>`, so both sides
    agree with no handshake beyond the shared secret. `today` is for tests;
    both repositories pin the same known answer (tests/unit/test_site_requests.py
    and php-core's tests/canary-trust.test.php)."""
    today = today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return hmac.new(secret.encode("utf-8"), f"canary:{today}".encode("utf-8"), hashlib.sha256).hexdigest()


def trust_header(secret: str) -> dict[str, str]:
    """The header that lets a Site Ops submission past the relay's reCAPTCHA
    gate -- and only that gate: the honeypot, time floor and throttle run
    before it and still apply."""
    return {TRUST_HEADER_NAME: trust_token(secret)}


class CanarySecretStore:
    """The `canary_secret` field of one site's own entry in the encrypted
    store -- a sibling of that site's `db_password`, not a vendor secret."""

    def save(self, site_name: str, secret: str) -> None:
        loader.update_credentials(lambda raw: raw.setdefault(site_name, {}).__setitem__(_SECRET_FIELD, secret))

    def load(self, site_name: str) -> str | None:
        raw = loader.load_raw_credentials() or {}
        return (raw.get(site_name) or {}).get(_SECRET_FIELD) or None

    def has_secret(self, site_name: str) -> bool:
        return self.load(site_name) is not None

    def mark_installed(self, site_name: str) -> None:
        """Record that the secret stored now is the one on the server."""
        def record(raw: dict) -> None:
            secret = (raw.get(site_name) or {}).get(_SECRET_FIELD)
            if secret:
                raw[site_name][_INSTALLED_FIELD] = self._fingerprint(secret)

        loader.update_credentials(record)

    def load_installed(self, site_name: str) -> str | None:
        """The stored secret, only while it is the one last installed."""
        entry = (loader.load_raw_credentials() or {}).get(site_name) or {}
        secret = entry.get(_SECRET_FIELD)
        if secret and entry.get(_INSTALLED_FIELD) == self._fingerprint(secret):
            return secret
        return None

    @staticmethod
    def _fingerprint(secret: str) -> str:
        return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def installed_trust_header(site_name: str, store: CanarySecretStore | None = None) -> dict[str, str]:
    """The trusted-canary header for a Site Ops submission to this site, or
    none when its secret is not installed there.

    Every scripted submission Site Ops sends a relay carries it. Past
    reCAPTCHA it is the only way through; and since php-core 0.0.3 /
    form-relay 0.0.4 a trusted request skips the relay's IP throttle and is
    never a strike -- so the honeypot probe, which is rejected on purpose,
    stops counting against this machine's own address. The
    honeypot and time floor still apply to it.

    Every health check that loads a page which may sit behind a site's
    password lock carries it too: since deploy-kit 0.1.64 the lock gate
    sends no "gate viewed" email for it, so a sweep proving a lock still
    holds no longer reads to the operator as a stranger finding the page. The gate
    still shows it the login form.

    An unreadable store is no header rather than a failed check.
    """
    try:
        secret = (store or CanarySecretStore()).load_installed(site_name or "")
    except Exception:
        return {}
    return trust_header(secret) if secret else {}

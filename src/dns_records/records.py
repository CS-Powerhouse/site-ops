"""What a DNS record is here, and when a wanted record counts as already there.

"Add only what is missing" is not the same as "add unless this exact record
exists", and the difference is the part that could break live mail:

- A domain has at most ONE SPF record and ONE DMARC record. Two of either is a
  permanent error that fails every message, so an existing `v=spf1` or
  `v=DMARC1` with a different value is left alone and reported, never joined by
  a second one.
- A CNAME cannot share its name with any other record, so anything already at
  that name blocks it.
- `brevo-code:` is one verification token per domain; a different one already
  there means the domain was registered before, and is reported.
- Anything else (an ordinary TXT, an A record) is present only if the same
  value is already there.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

#: TXT values that may appear once per name, keyed by their leading token.
SINGLETON_TXT_PREFIXES = ("v=spf1", "v=dmarc1", "brevo-code:")


class DnsRecordError(Exception):
    """A record or records file that cannot be used; the message is for the operator."""


def fully_qualified(name: str, domain: str) -> str:
    """`_dmarc` -> `_dmarc.example.com`; `@` or empty -> `example.com`.

    A name already ending in the domain is kept, and so is one ending in a dot
    (the zone-file spelling of "absolute") -- so a caller can tell a foreign
    name from a relative one rather than having it silently re-homed.
    """
    raw = name.strip().lower()
    domain = domain.strip().lower().rstrip(".")
    name = raw.rstrip(".")
    if name in ("", "@"):
        return domain
    if raw.endswith(".") or name == domain or name.endswith("." + domain):
        return name
    return f"{name}.{domain}"


@dataclass(frozen=True)
class DnsRecord:
    name: str
    type: str
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", self.name.strip().lower().rstrip("."))
        object.__setattr__(self, "type", self.type.strip().upper())
        value = self.value.strip()
        if self.type == "CNAME":
            value = value.lower().rstrip(".")
        elif self.type == "TXT" and len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]  # zone-file quoting is not part of the value
        object.__setattr__(self, "value", value)
        if not self.name or not self.type or not self.value:
            raise DnsRecordError(f"A record needs a name, a type and a value: {self.name!r} {self.type!r}")

    def __str__(self) -> str:
        return f"{self.type:<5} {self.name}  {self.value}"


class PresenceRule(str, Enum):
    EXACT = "exact"                   # same name, type and value
    NAME_EXCLUSIVE = "name-exclusive"  # CNAME: anything at the name blocks it
    SINGLETON_TXT = "singleton-txt"    # one per name for its leading token


def _singleton_prefix(value: str) -> str | None:
    lowered = value.lower()
    return next((prefix for prefix in SINGLETON_TXT_PREFIXES if lowered.startswith(prefix)), None)


@dataclass(frozen=True)
class DesiredRecord:
    """A record that should exist, and how to tell whether it effectively does."""

    record: DnsRecord

    @property
    def rule(self) -> PresenceRule:
        if self.record.type == "CNAME":
            return PresenceRule.NAME_EXCLUSIVE
        if self.record.type == "TXT" and _singleton_prefix(self.record.value):
            return PresenceRule.SINGLETON_TXT
        return PresenceRule.EXACT

    def rivals(self, existing: list[DnsRecord]) -> list[DnsRecord]:
        """Existing records that occupy this record's place, identical or not."""
        at_name = [r for r in existing if r.name == self.record.name]
        if self.rule is PresenceRule.NAME_EXCLUSIVE:
            return at_name
        # A CNAME owns its name outright, so nothing else can be added beside
        # one; reported as left alone rather than planned and refused.
        cnames = [r for r in at_name if r.type == "CNAME"]
        if self.rule is PresenceRule.SINGLETON_TXT:
            prefix = _singleton_prefix(self.record.value)
            return cnames + [r for r in at_name if r.type == "TXT" and _singleton_prefix(r.value) == prefix]
        return cnames + [r for r in at_name if r.type == self.record.type and r.value == self.record.value]

"""Which records a domain needs: the Brevo sending preset, or a JSON file of records.

THE BREVO PRESET. One live site is the one
domain authenticated in Brevo (verified 09/11/2026, and its records re-read from
public DNS on 09/21/2026). What it carries, and so what each other domain needs:

    CNAME brevo1._domainkey  b1.<domain with dots as dashes>.dkim.brevo.com
    CNAME brevo2._domainkey  b2.<domain with dots as dashes>.dkim.brevo.com
    TXT   (root)             brevo-code:<token Brevo issues for this domain>
    TXT   _dmarc             v=DMARC1; p=none; rua=mailto:rua@dmarc.brevo.com

The DKIM hosts follow the pattern that site's records show; the brevo-code is
per domain and exists only once the domain is registered as a Brevo sending
domain, which is a Brevo API call this app does not make (the deploy tool's
`brevo.mjs domain <domain> --site <dir>` does, and prints
all four records). So the preset refuses to write without `--brevo-code`: having
the token is the proof the domain is registered, which is when Brevo's DKIM
hosts exist to point at. Compare the dry run against brevo.mjs's output.

SPF IS DELIBERATELY ABSENT. Brevo aligns DMARC through DKIM on its own
return-path domain, and every domain here already has an SPF record ending
`-all` that current mail depends on (#17, 09/07 comment). Editing it is a change
to mail that works; the preset never touches it.

`p=none` is monitor-only and cannot block mail.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from src.dns_records.records import DesiredRecord, DnsRecord, DnsRecordError, fully_qualified

BREVO_PRESET = "brevo"
BREVO_DMARC = "v=DMARC1; p=none; rua=mailto:rua@dmarc.brevo.com"
BREVO_DKIM_SELECTORS = ("brevo1", "brevo2")
BREVO_CODE_PREFIX = "brevo-code:"


@dataclass(frozen=True)
class RecordSet:
    """What should exist on a domain, plus anything that cannot be known yet."""

    domain: str
    wanted: tuple[DesiredRecord, ...]
    missing_values: tuple[str, ...] = ()

    @property
    def is_complete(self) -> bool:
        return not self.missing_values


class BrevoPreset:
    """The four records a domain needs to send authenticated mail through Brevo."""

    def __init__(self, domain: str, brevo_code: str | None = None) -> None:
        self.domain = domain.strip().lower().rstrip(".")
        self.brevo_code = (brevo_code or "").strip() or None

    @property
    def dkim_target_label(self) -> str:
        return self.domain.replace(".", "-")

    def record_set(self) -> RecordSet:
        records = [
            DnsRecord(fully_qualified(f"{selector}._domainkey", self.domain), "CNAME",
                      f"b{index}.{self.dkim_target_label}.dkim.brevo.com")
            for index, selector in enumerate(BREVO_DKIM_SELECTORS, start=1)
        ]
        records.append(DnsRecord(fully_qualified("_dmarc", self.domain), "TXT", BREVO_DMARC))
        missing: tuple[str, ...] = ()
        if self.brevo_code:
            code = self.brevo_code if self.brevo_code.startswith(BREVO_CODE_PREFIX) else BREVO_CODE_PREFIX + self.brevo_code
            records.append(DnsRecord(self.domain, "TXT", code))
        else:
            missing = (
                f"TXT {self.domain} brevo-code:<token> -- register the domain in Brevo first "
                f"(with the deploy tool: brevo.mjs domain {self.domain} --site <site dir>), "
                f"then pass --brevo-code",
            )
        return RecordSet(self.domain, tuple(DesiredRecord(r) for r in records), missing)


class RecordsFile:
    """A JSON file of records: a list, or {"records": [...]}, each {name, type, value}.

    Names may be relative (`_dmarc`, `@`) or fully qualified; relative ones are
    placed under the domain given on the command line.
    """

    def __init__(self, path: Path, domain: str) -> None:
        self.path = path
        self.domain = domain.strip().lower().rstrip(".")

    def record_set(self) -> RecordSet:
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as failure:
            raise DnsRecordError(f"Could not read {self.path}: {failure}") from failure
        rows = document.get("records") if isinstance(document, dict) else document
        if not isinstance(rows, list) or not rows:
            raise DnsRecordError(f"{self.path} holds no records (expected a list of {{name, type, value}}).")
        wanted = []
        for row in rows:
            if not isinstance(row, dict):
                raise DnsRecordError(f"{self.path}: every record must be an object with name, type and value.")
            name = fully_qualified(str(row.get("name", "")), self.domain)
            if not (name == self.domain or name.endswith("." + self.domain)):
                raise DnsRecordError(f"{self.path}: {name} is not under {self.domain}.")
            wanted.append(DesiredRecord(DnsRecord(name, str(row.get("type", "")), str(row.get("value", "")))))
        return RecordSet(self.domain, tuple(wanted))


def resolve_record_set(spec: str, domain: str, brevo_code: str | None = None) -> RecordSet:
    """`brevo` names the preset; anything else is a path to a records file."""
    if spec.strip().lower() == BREVO_PRESET:
        return BrevoPreset(domain, brevo_code).record_set()
    if brevo_code:
        raise DnsRecordError("--brevo-code applies only to the brevo preset.")
    return RecordsFile(Path(spec), domain).record_set()

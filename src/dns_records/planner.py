"""Wanted records against what DreamHost holds: add, already present, or left alone.

Pure: no network and no key, so every decision the `dns --ensure` verb makes is
testable with plain lists. The one thing it can decide to do is ADD; there is no
outcome that edits or removes a record.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from src.dns_records.presets import RecordSet
from src.dns_records.records import DesiredRecord, DnsRecord


class PlanAction(str, Enum):
    ADD = "add"
    PRESENT = "present"
    LEFT_ALONE = "left-alone"  # something else holds its place; never overwritten


@dataclass(frozen=True)
class PlanLine:
    action: PlanAction
    wanted: DesiredRecord
    existing: tuple[DnsRecord, ...] = ()

    def describe(self) -> str:
        record = self.wanted.record
        if self.action is PlanAction.LEFT_ALONE:
            holders = "; ".join(f"{r.type} {r.value}" for r in self.existing)
            return f"LEFT ALONE {record}\n             already there instead: {holders}"
        label = "ADD" if self.action is PlanAction.ADD else "PRESENT"
        return f"{label:<10} {record}"


@dataclass(frozen=True)
class EnsurePlan:
    record_set: RecordSet
    lines: tuple[PlanLine, ...]

    @property
    def to_add(self) -> list[DnsRecord]:
        return [line.wanted.record for line in self.lines if line.action is PlanAction.ADD]

    @property
    def left_alone(self) -> list[PlanLine]:
        return [line for line in self.lines if line.action is PlanAction.LEFT_ALONE]


class EnsurePlanner:
    """Builds the plan for one domain from the account's existing records."""

    @staticmethod
    def records_for(domain: str, existing: list[DnsRecord]) -> list[DnsRecord]:
        domain = domain.strip().lower().rstrip(".")
        return [r for r in existing if r.name == domain or r.name.endswith("." + domain)]

    def plan(self, record_set: RecordSet, existing: list[DnsRecord]) -> EnsurePlan:
        # What the zone will hold once the adds planned so far land. Judged
        # against DreamHost's list alone, a records file carrying two
        # `v=spf1` values, or two DMARC records, planned both -- and a second
        # SPF or DMARC record fails every message the domain sends.
        zone = list(existing)
        lines = []
        for wanted in record_set.wanted:
            rivals = wanted.rivals(zone)
            if not rivals:
                lines.append(PlanLine(PlanAction.ADD, wanted))
                zone.append(wanted.record)
            elif wanted.record in rivals:
                lines.append(PlanLine(PlanAction.PRESENT, wanted))
            else:
                lines.append(PlanLine(PlanAction.LEFT_ALONE, wanted, tuple(rivals)))
        return EnsurePlan(record_set, tuple(lines))

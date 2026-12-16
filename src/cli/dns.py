"""The CLI verb for DNS records at DreamHost. Thin: planning is src/dns_records/.

    python manage.py dns --domain example.com --list
    python manage.py dns --domain example.com --ensure brevo [--brevo-code <token>]
    python manage.py dns --domain example.com --ensure brevo --brevo-code <token> --write
    python manage.py dns --domain example.com --ensure <records.json> [--write]

Dry run by default: without --write it prints what it would add and touches
nothing. With --write it adds only the records marked ADD, then lists the
account again and confirms each one is there. It never edits or removes a
record -- one already holding a record's place is reported as LEFT ALONE.

Exit status: 0 done or dry run, 1 an add failed or did not show up afterwards,
2 could not run (no key stored, DreamHost refused, domain not on the account).
The API key is read from the store and never printed.
"""
from __future__ import annotations

import argparse
import sys

from src.cli.commands import BaseCommand
from src.config.vendor_keys import Vendor, VendorKeyStore
from src.dns_records.dreamhost import DreamHostDnsClient, DreamHostError
from src.dns_records.planner import EnsurePlan, EnsurePlanner
from src.dns_records.presets import resolve_record_set
from src.dns_records.records import DnsRecordError

ADD_FAILED = 1
COULD_NOT_RUN = 2


class DnsCommand(BaseCommand):
    """List a domain's DNS records at DreamHost, or add the missing ones from a preset or file (dry run by default)."""

    def __init__(self, client_factory=DreamHostDnsClient, store: VendorKeyStore | None = None) -> None:
        self._client_factory = client_factory
        self._store = store

    def execute(self, args: argparse.Namespace) -> int:
        domain = args.domain.strip().lower().rstrip(".")
        api_key = (self._store or VendorKeyStore()).load(Vendor.DREAMHOST)
        if not api_key:
            print("No DreamHost API key is stored. Run: python manage.py set-vendor-key dreamhost", file=sys.stderr)
            return COULD_NOT_RUN
        client = self._client_factory(api_key)
        planner = EnsurePlanner()
        try:
            existing = planner.records_for(domain, client.list_records())
            if not existing:
                print(f"DreamHost returned no records for {domain}; is it a domain on this account?", file=sys.stderr)
                return COULD_NOT_RUN
            if args.list:
                for record in sorted(existing, key=lambda r: (r.name, r.type, r.value)):
                    print(record)
                return 0
            record_set = resolve_record_set(args.ensure, domain, getattr(args, "brevo_code", None))
        except (DreamHostError, DnsRecordError) as refusal:
            print(str(refusal), file=sys.stderr)
            return COULD_NOT_RUN

        plan = planner.plan(record_set, existing)
        self._print_plan(plan)
        if not args.write:
            print("Dry run: nothing was changed. Re-run with --write to add the ADD lines.")
            return 0
        if not record_set.is_complete:
            print("Not writing: a value above is still missing. Nothing was changed.", file=sys.stderr)
            return COULD_NOT_RUN
        return self._write(client, planner, plan, domain)

    @staticmethod
    def _print_plan(plan: EnsurePlan) -> None:
        print(f"{plan.record_set.domain}:")
        for line in plan.lines:
            print(f"  {line.describe()}")
        for missing in plan.record_set.missing_values:
            print(f"  NEEDS VALUE {missing}")

    @staticmethod
    def _write(client, planner: EnsurePlanner, plan: EnsurePlan, domain: str) -> int:
        if not plan.to_add:
            print("Nothing to add.")
            return 0
        failed = 0
        for record in plan.to_add:
            try:
                client.add_record(record)
                print(f"  added {record}")
            except DreamHostError as refusal:
                failed += 1
                print(f"  FAILED {record}: {refusal}", file=sys.stderr)
        try:
            after = set(planner.records_for(domain, client.list_records()))
        except DreamHostError as refusal:
            print(f"Added, but could not re-read the records to confirm: {refusal}", file=sys.stderr)
            return ADD_FAILED
        unconfirmed = [r for r in plan.to_add if r not in after]
        for record in unconfirmed:
            print(f"  NOT CONFIRMED {record}: DreamHost does not list it after the add", file=sys.stderr)
        if failed or unconfirmed:
            return ADD_FAILED
        print(f"All {len(plan.to_add)} confirmed at DreamHost. Public DNS can take hours; "
              f"the health check's mail-auth result follows it: python manage.py check --site <site> --check mail-auth")
        return 0

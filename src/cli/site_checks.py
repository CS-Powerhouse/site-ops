"""Run one named check or read a site's health history (`coverage` is estate-only, in coverage.py).

Moved out of commands.py, unchanged.
"""

from __future__ import annotations

import argparse
import sys

import dotenv

from src.cli import line_health
from src.cli.commands import BaseCommand
from src.config.loader import ENV_PATH, load_credentials, load_sites_config
from src.config.site_kind import is_wordpress
from src.health.manager import HealthCheckManager

# Where a check's result says why it did not pass. Most use "reason"; the HTTP check
# reports "error", and the ads.txt and portal checks list "problems". A deploy log that
# read only "[FAIL] purchase on example-site: fail" left nothing to act on (11/22/2026).
REASON_KEYS = ("reason", "error")
DETAIL_KEYS = ("dead", "misdirected", "mismatched", "differences", "problems")
DETAIL_ROWS_SHOWN = 10
#: Fields of a result that say when or how it ran, never what it found.
_BOOKKEEPING_KEYS = frozenset({"status", "checked_at", "timestamp", "duration_seconds", "duration_ms", "reused"})
_FINDING_CHARACTERS = 200


def result_findings(result: dict) -> list[str]:
    """What a result holds besides its verdict, one line each, for a check that names no reason.

    A check's own fields differ (`missing` headers, `issues`, `records`...), so
    each non-empty field is shown as it is rather than looked for by name: a
    newcomer who runs one check alone sees what it found, not only `fail`.
    """
    return _findings_in(result, "")[:DETAIL_ROWS_SHOWN]


def _findings_in(result: dict, prefix: str) -> list[str]:
    """One line per finding; a part of the check that passed is left out, one that did not is opened a level."""
    lines: list[str] = []
    for key, value in result.items():
        if key in _BOOKKEEPING_KEYS or value in (None, "", [], {}) or isinstance(value, bool):
            continue
        label = f"{prefix}{key}"
        if isinstance(value, dict):
            if not prefix and value.get("status") not in ("pass", "ok", "skipped", "not_applicable"):
                lines.extend(_findings_in(value, f"{label} "))
            continue
        for item in (value if isinstance(value, list) else [value]):
            lines.append(f"{label}: {item}"[:_FINDING_CHARACTERS])
    return lines


class CheckCommand(BaseCommand):
    """Run one named check against one site, for a caller that wants a verdict.

    The callable check surface the deploy tool uses in place of carrying
    its own copy of a check. A command rather than an
    HTTP call because the API is behind a token, and copying this app's token
    into another repository is forbidden -- the same reasoning that settled
    where deploy connectivity comes from.

    Exit status is the contract: 0 passed or does not apply, 1 failed, 2 could
    not run with the reason on stderr. The third is what lets a deploy report a
    skipped check as skipped instead of as passed.
    """

    def execute(self, args: argparse.Namespace) -> int:
        dotenv.load_dotenv(ENV_PATH)
        started_at = line_health.now()

        import json as _json

        from src.execution import get_executor
        from src.health import single
        from src.health.manager import HealthCheckManager

        try:
            sites = load_sites_config()
        except Exception as e:
            print(f"Could not read the site list: {e}", file=sys.stderr)
            return single.COULD_NOT_RUN

        config = sites.get(args.site)
        if config is None:
            # Accept any name the estate knows this site by, the same way
            # `deploy-config` does -- the caller is a deploy script sitting in a
            # directory whose name is not this app's slug.
            from src.config.deploy_connectivity import build_payload, find_site
            from src.config.loader import load_raw_credentials
            profiles = (load_raw_credentials() or {}).get("_profiles", {})
            row = find_site(build_payload(sites, profiles), args.site)
            config = sites.get(row["site"]) if row else None
        if config is None:
            known = ", ".join(sorted(sites)) or "none yet (run `python manage.py add-site` first)"
            print(f"No site matches '{args.site}'. Known sites: {known}", file=sys.stderr)
            return single.COULD_NOT_RUN

        executor = None
        if config.get("status", "Ready") == "Ready" and config.get("ssh_host"):
            try:
                executor = get_executor(config, load_credentials())
            except Exception as e:
                # Reported, not fatal: several checks need no connection at all,
                # and the ones that do will say so themselves.
                print(f"Warning: no connection to {args.site}: {e}", file=sys.stderr)

        try:
            manager = HealthCheckManager(config, executor, None)
            status, result, error = single.run_one(manager, args.check)
        finally:
            if executor:
                executor.disconnect()

        if error:
            print(error, file=sys.stderr)
        if args.json:
            if status != single.PASS:
                result = {**result, "line": line_health.LineLabel(started_at).report().as_dict()}
            print(_json.dumps(result, indent=2, default=str))
            return status
        verdict = {single.PASS: "PASS", single.FAIL: "FAIL",
                   single.COULD_NOT_RUN: "COULD NOT RUN"}[status]
        print(f"[{verdict}] {args.check} on {args.site}: {result.get('status', 'no result')}")
        if status != single.PASS:
            reason = next((result[key] for key in REASON_KEYS if result.get(key)), None)
            if reason:
                print(f"  reason: {reason}")
            elif not any(result.get(key) for key in DETAIL_KEYS):
                findings = result_findings(result)
                for finding in findings:
                    print(f"  {finding}")
                if not findings:
                    # Said out loud: a bare verdict reads as if the reason had been lost.
                    print("  reason: the check gave none")
        for key in DETAIL_KEYS:
            for row in (result.get(key) or [])[:DETAIL_ROWS_SHOWN]:
                print(f"  {key}: {row}")
        if status != single.PASS:
            line_health.LineLabel(started_at).print()
        return status


class HealthHistoryCommand(BaseCommand):
    """Retrieve and display health check history for a site."""

    def execute(self, args: argparse.Namespace) -> int:
        dotenv.load_dotenv(ENV_PATH)

        try:
            sites = load_sites_config()
            if args.site not in sites:
                print(f"Site '{args.site}' is not configured.")
                return 1

            config = sites[args.site]
            if "site_name" not in config:
                config["site_name"] = args.site

            manager = HealthCheckManager(config, None, None)
            history = manager.get_health_history()

            if not history:
                print(f"No health check history found for site '{args.site}'.")
                return 0

            print(f"Health Check History for '{args.site}' (Last {args.limit} entries):")
            print("-" * 100)
            # The WordPress columns only for a WordPress site: a static one has
            # none of those checks, and its history entries hold None there.
            wordpress = is_wordpress(config)
            wordpress_heading = f" | {'WP Core':<8} | {'Plugins (Act/Up)':<16} | {'DB':<6}" if wordpress else ""
            print(f"{'Timestamp':<20} | {'Status':<10} | {'HTTP Code':<9} | {'Resp Time':<9}{wordpress_heading}")
            print("-" * 100)

            for entry in history[:args.limit]:
                timestamp = entry.get("timestamp") or "N/A"
                status = (entry.get("overall_status") or "unknown").upper()
                checks = entry.get("checks") or {}

                http = checks.get("http") or {}
                http_code = http.get("status_code") or "N/A"
                resp_time = f"{http.get('response_time_ms') or 'N/A'}ms"
                row = f"{timestamp:<20} | {status:<10} | {http_code!s:<9} | {resp_time:<9}"
                if wordpress:
                    wp_status = ((checks.get("wp_core") or {}).get("status") or "N/A").upper()
                    plugins = checks.get("plugins") or {}
                    plugin_info = f"{plugins.get('active_count') or 0}/{plugins.get('updates_available') or 0}"
                    db_status = ((checks.get("database") or {}).get("status") or "N/A").upper()
                    row += f" | {wp_status:<8} | {plugin_info:<16} | {db_status:<6}"
                print(row)
            print("-" * 100)
        except Exception as e:
            print(f"Error loading health history: {e}")
            return 1
        return 0

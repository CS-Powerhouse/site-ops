"""The verbs every edition registers: what works on any machine with no estate.

Kept apart from `estate_verbs.py`, which the router loads only in the estate
edition (`verb_editions.py`), so the public edition never imports an estate
verb's module and the export can leave those modules out
(`docs/active/public-edition.md`, Phase 4).
"""
from __future__ import annotations

import argparse

from src.cli import line_health
from src.cli.argument_types import non_negative_int, positive_int
from src.cli.commands import (
    AddSiteCommand,
    InitCommand,
    ListSitesCommand,
    RotateKeyCommand,
    TestConnectionCommand,
)
from src.cli.dashboard_token import DashboardTokenCommand
from src.cli.dns import DnsCommand
from src.cli.health_check import HealthCheckCommand
from src.cli.mail_credentials import SetAlertEmailCommand
from src.cli.maintenance import CleanupCommand
from src.cli.page_evidence import JudgePageEvidenceCommand
from src.cli.server_ports import PortsCommand
from src.cli.servers import HealthDashboardCommand, RunServerCommand
from src.cli.site_checks import CheckCommand, HealthHistoryCommand
from src.cli.vendor_keys import SetVendorKeyCommand
from src.cli.verb_registry import Register
from src.config.vendor_keys import Vendor


def register_public_verbs(register: Register) -> None:
    """Register this edition's verbs through `register(name, command_class, setup=None)`."""
    # 1. init
    register("init", InitCommand, summary="Set up this folder: the settings file with a new encryption key and dashboard token")

    # 2. add-site
    register("add-site", AddSiteCommand, summary="Add a site: it asks for an identifier and the site's address")

    # 3. list-sites
    register("list-sites", ListSitesCommand, summary="List the sites you have added")

    # 4. rotate-key
    register("rotate-key", RotateKeyCommand, summary="Replace the encryption key and re-encrypt the stored passwords with it")

    # 5. test-connection
    def setup_test_conn(p: argparse.ArgumentParser):
        p.add_argument("--site", help="Specific site slug to test")
        p.add_argument("--auto-install", action="store_true", help="Install WP-CLI on the server if missing (WordPress sites only)")
    register("test-connection", TestConnectionCommand, setup_test_conn, summary="Try the server login of one or all sites (only for sites with one)")

    # 6. health-check
    def setup_health_chk(p: argparse.ArgumentParser):
        p.add_argument("--site", help="Specific site slug to check")
    register("health-check", HealthCheckCommand, setup_health_chk, summary="Check every site (or one) now and print what was found; exit 1 if any needs attention")

    # One named check against one named site, for a caller that wants a
    # verdict rather than a full report.
    def setup_check(p: argparse.ArgumentParser):
        from src.health.single import check_menu
        p.add_argument("--site", required=True,
                       help="The site's identifier (as list-sites shows it) or its domain")
        p.add_argument("--check", required=True,
                       help=f"Which check to run: {check_menu()}")
        p.add_argument("--json", action="store_true", help="Print the raw result")
    register("check", CheckCommand, setup_check, summary="Run one named check on one site and print what it found")

    # 7. health-history
    def setup_health_hist(p: argparse.ArgumentParser):
        p.add_argument("--site", required=True, help="Specific site slug to show history for")
        p.add_argument("--limit", type=positive_int, default=10, help="Number of history entries to show")
    register("health-history", HealthHistoryCommand, setup_health_hist, summary="Show a site's recent results")

    # 8. runserver
    def setup_runserver(p: argparse.ArgumentParser):
        p.add_argument("--host", default="127.0.0.1", help="Host address to bind to")
        p.add_argument("--port", type=int, help="Port to listen on (default: the backend's, as `manage.py ports` prints)")
        p.add_argument("--no-debug", action="store_true", help="Disable debug mode")
        p.add_argument("--no-takeover", action="store_true",
                       help="Wait for the port to come free instead of stopping what holds it (what launchers other than the operator use)")
    register("runserver", RunServerCommand, setup_runserver, summary="Start the dashboard (http://127.0.0.1:8710), which also checks every site on a schedule")

    # 8b. health-dashboard
    def setup_health_dashboard(p: argparse.ArgumentParser):
        p.add_argument("--host", default="127.0.0.1", help="Host address to bind to")
        p.add_argument("--port", type=int, help="Port to listen on (default: the health dashboard's, as `manage.py ports` prints)")
        p.add_argument("--no-debug", action="store_true", help="Disable debug mode")
    register("health-dashboard", HealthDashboardCommand, setup_health_dashboard, summary="Start a read-only dashboard of the results, without the site settings or the schedule")

    # 9. cleanup
    def setup_cleanup(p: argparse.ArgumentParser):
        p.add_argument("--days", type=positive_int, help="Retention period in days (default: read from .env)")
        p.add_argument("--keep", type=non_negative_int, help="Max backups to keep per site, newest first; 0 disables "
                                               "(default: read BACKUP_KEEP_PER_SITE from .env, else 5)")
        p.add_argument("--backups-only", action="store_true", help="Only prune old backup files")
        p.add_argument("--logs-only", action="store_true", help="Only prune old health/update log entries")
    register("cleanup", CleanupCommand, setup_cleanup, summary="Delete old results and backups past their keeping period")

    # 20. set-vendor-key -- an account-level API key (DreamHost, PageSpeed), hidden
    # prompt or stdin, never argv; the vendor is asked before it is saved.
    def setup_set_vendor_key(p: argparse.ArgumentParser):
        p.add_argument("vendor", choices=[v.value for v in Vendor], help="Which vendor the key belongs to")
        p.add_argument("--check", action="store_true", help="Say whether a key is stored and the vendor still accepts it (never prints it)")
    register("set-vendor-key", SetVendorKeyCommand, setup_set_vendor_key, summary="Store an API key once the vendor accepts it: pagespeed (page-speed check) or dreamhost (the dns command)")

    # 21. dns -- DreamHost DNS records: list, or add only the missing ones.
    def setup_dns(p: argparse.ArgumentParser):
        p.add_argument("--domain", required=True, help="Domain whose records to read, e.g. example.com")
        action = p.add_mutually_exclusive_group(required=True)
        action.add_argument("--list", action="store_true", help="Print the domain's records at DreamHost")
        action.add_argument("--ensure", metavar="PRESET_OR_FILE",
                            help="'brevo', or a JSON file of {name, type, value} records to add if missing")
        p.add_argument("--brevo-code", help="The brevo-code token Brevo issued for this domain (brevo preset)")
        p.add_argument("--write", action="store_true", help="Add the missing records; otherwise a dry run")
    register("dns", DnsCommand, setup_dns, summary="For a domain hosted at DreamHost: list its DNS records, or add missing ones (dry run unless --write)")

    # 22. set-alert-email -- the SMTP credentials form-check alerts send
    # through (forms-hardening, 2026-09-22). Hidden prompt for the
    # password, same as every other secret here; never argv.
    def setup_set_alert_email(p: argparse.ArgumentParser):
        p.add_argument("--check", action="store_true",
                       help="Log in with the stored credentials (STARTTLS, no mail sent): 0 works, 1 not stored or refused, 2 unreachable")
    register("set-alert-email", SetAlertEmailCommand, setup_set_alert_email, summary="Store the mail login that alerts are sent through when a site goes down or recovers")

    # 29. judge-page-evidence -- Site Ops' page rules on evidence another tool captured.
    def setup_judge_page_evidence(p: argparse.ArgumentParser):
        p.add_argument("--file", required=True, help="The evidence JSON (schema 1; src/health/page_evidence.py)")
    register("judge-page-evidence", JudgePageEvidenceCommand, setup_judge_page_evidence, summary="Judge a page another testing tool captured, by the same rules as the page checks")

    # 30. line-health -- was this machine's own line failing lately, and at which hop?
    register("line-health", line_health.LineHealthCommand, line_health.setup_arguments, summary="Was this computer's own internet connection failing in the last few minutes?")

    # 31. ports -- every Site Ops server's port for this edition, for the Vite dev server.
    register("ports", PortsCommand, summary="Print the port each Site Ops server uses")

    # 32. dashboard-token -- the token the dashboard asks for, so nobody opens config/.env for it.
    register("dashboard-token", DashboardTokenCommand, summary="Print the token the dashboard asks for the first time you open it")

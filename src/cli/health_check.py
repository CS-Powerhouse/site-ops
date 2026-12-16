"""`manage.py health-check [--site S]`: every check for one site or all of them.

THE EXIT STATUS IS THE CONTRACT. The deploy tool's deploy-site.sh runs this after a
live deploy and prints "Site Ops reported findings" when it exits non-zero, so
an exit of 0 means nothing needs looking at. It used to return 0 whatever the
checks found, so that message could never print:

    0  every site checked is healthy, healthy with an exception, or a notice
    1  any site is degraded or critical, or its checks could not run at all

A notice is advisory by design (src/health/severity.py), so it does not count.
A site whose checks raised is counted, since "we could not look" must never read
as "nothing to report".
"""

from __future__ import annotations

import argparse
import logging
from typing import Iterable, Optional

import dotenv

from src.cli import line_health
from src.cli.check_tally import CheckTally
from src.cli.commands import BaseCommand
from src.config.loader import ENV_PATH, load_credentials, load_sites_config
from src.config.site_kind import is_wordpress
from src.execution import site_check_executor
from src.health.manager import HealthCheckManager
from src.health.severity import DEGRADED, RANK
from src.wp.cli import WPCLI
from src.display.counts import counted

logger = logging.getLogger(__name__)

NOTHING_TO_REPORT = 0
FINDINGS = 1


def exit_status(overall_statuses: Iterable[Optional[str]]) -> int:
    """FINDINGS if any site's status is degraded or worse, unknown, or None (its checks raised)."""
    for status in overall_statuses:
        if status is None or RANK.get(status, RANK[DEGRADED]) >= RANK[DEGRADED]:
            return FINDINGS
    return NOTHING_TO_REPORT


class HealthCheckCommand(BaseCommand):
    """Run every health check for one or all sites, print them, and exit by the worst."""

    def execute(self, args: argparse.Namespace) -> int:
        dotenv.load_dotenv(ENV_PATH)

        try:
            sites = load_sites_config()
            credentials = load_credentials()
        except Exception as e:
            print(f"Error loading configuration: {e}")
            return 1

        if not sites:
            print("No sites configured yet. Run 'python manage.py add-site' to add one.")
            return 0

        if args.site:
            if args.site not in sites:
                print(f"Site '{args.site}' is not configured.")
                return 1
            sites_to_test = {args.site: sites[args.site]}
        else:
            sites_to_test = sites

        print(f"Running health checks for {counted(len(sites_to_test), 'site')}...")
        print("=" * 80)
        started_at = line_health.now()

        statuses = [self._check_one(name, config, credentials) for name, config in sites_to_test.items()]
        status = exit_status(statuses)
        if status == FINDINGS:
            line_health.LineLabel(started_at).print()
        return status

    def _check_one(self, name: str, config: dict, credentials: dict) -> Optional[str]:
        """Run and print one site's checks; its overall status, or None if they raised."""
        config.setdefault("site_name", name)
        print(f"Site: {name} ({config.get('display_name', 'No Name')})")
        print(f"URL: {config.get('health_check_url', 'No URL')}")
        print("Running checks, please wait...")

        executor = None
        try:
            executor = site_check_executor(config, credentials)
            # WP-CLI only for a site that has WordPress: a static site has no
            # `wp_path`, and WPCLI raised on the None (the API path in
            # src/api/routes/health.py already made this distinction).
            wp = None
            if is_wordpress(config) and config.get("wp_path"):
                wp = WPCLI(executor, config["wp_path"], config.get("wp_cli_path"))

            report = HealthCheckManager(config, executor, wp).run_all_checks()
            self._print_report(report, wordpress=wp is not None)
            return report.get("overall_status", "unknown")
        except Exception as e:
            print(f"  [ERROR] Health check failed: {e}")
            return None
        finally:
            if executor:
                try:
                    executor.disconnect()
                except Exception as e:
                    logger.warning(f"Could not disconnect from {name}: {e}")
            print("=" * 80)

    @staticmethod
    def _print_report(report: dict, wordpress: bool) -> None:
        print("-" * 80)
        print(f"OVERALL STATUS: [{report.get('overall_status', 'unknown').upper()}]")
        print("-" * 80)

        checks = report.get("checks", {})
        http = checks.get("http", {})
        print("[HTTP Check]")
        print(f"  Status Code:   {http.get('status_code')} ({http.get('status', 'fail').upper()})")
        print(f"  Response Time: {http.get('response_time_ms')} ms")

        # Only for a site that actually has them: "Version: None ... Status:
        # FAIL" for a static site invents failures of checks never run.
        if wordpress:
            wp_core = checks.get("wp_core", {})
            print("[WordPress Core]")
            print(f"  Version:       {wp_core.get('version')}")
            print(f"  Status:        {wp_core.get('status', 'fail').upper()}")

            plugins = checks.get("plugins", {})
            print("[Plugins]")
            print(f"  Active Count:  {plugins.get('active_count')}")
            print(f"  Updates Avail: {plugins.get('updates_available')}")
            print(f"  Status:        {plugins.get('status', 'fail').upper()}")

            db = checks.get("database", {})
            print("[Database Connection]")
            print(f"  Connection:    {db.get('connection')}")
            print(f"  Status:        {db.get('status', 'fail').upper()}")

        for line in CheckTally.of(report).lines():
            print(line)
        reasons = report.get("status_reasons", [])
        if reasons:
            print("What was found:")
        for reason in reasons:
            print(f"  - {reason}")

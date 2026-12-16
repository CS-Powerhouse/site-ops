"""`list-sites`: print every registered site's slug, name, host and address as a table."""
import argparse

import dotenv

from src.cli.base_command import BaseCommand
from src.config.loader import ENV_PATH, load_sites_config


class ListSitesCommand(BaseCommand):
    """List all currently configured sites."""

    def execute(self, args: argparse.Namespace) -> int:
        try:
            dotenv.load_dotenv(ENV_PATH)
            sites = load_sites_config()
        except Exception as e:
            print(f"Error loading configurations: {e}")
            return 1

        if not sites:
            print("No sites configured yet. Run 'python manage.py add-site' to add one.")
            return 0

        print(f"{'Identifier (Slug)':<20} | {'Display Name':<30} | {'Host':<25} | {'URL':<30}")
        print("-" * 115)
        for name, config in sites.items():
            display_name = config.get("display_name") or ""
            ssh_host = config.get("ssh_host") or ""
            health_check_url = config.get("health_check_url") or ""
            print(f"{name:<20} | {display_name:<30} | {ssh_host:<25} | {health_check_url:<30}")
        return 0

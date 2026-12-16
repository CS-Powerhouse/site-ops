"""`test-connection`: try each site's SSH login and, for a WordPress site, its WP-CLI."""
import argparse
import sys

import dotenv

from src.cli.base_command import BaseCommand
from src.config.loader import ENV_PATH, load_credentials, load_sites_config
from src.config.site_kind import is_wordpress
from src.execution import get_executor
from src.wp.cli import WPCLI
from src.display.counts import counted


class TestConnectionCommand(BaseCommand):
    """Test SSH connectivity and WP-CLI status for one or all sites."""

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

        print(f"Testing connectivity and WP-CLI for {counted(len(sites_to_test), 'site')}...")
        print("-" * 80)

        has_failures = False
        for name, config in sites_to_test.items():
            print(f"Site: {name} ({config.get('display_name', 'No Name')})")
            print(f"  Target: {config.get('ssh_host', 'localhost')}:{config.get('ssh_port', 22)}")

            executor = None
            try:
                executor = get_executor(config, credentials)
                print("  Connecting...")
                if not executor.test_connection():
                    print("  [ERROR] Connection test failed! Please check your SSH config, key, or password.")
                    print("-" * 80)
                    has_failures = True
                    continue
                print("  [SUCCESS] Connected successfully.")

                # WP-CLI is a WordPress site's tool. A static site has none, so
                # the check below reported a warning for every site, and
                # --auto-install would have tried to put WP-CLI on its server.
                if not is_wordpress(config):
                    print("  Static site: no WP-CLI to check.")
                    print("-" * 80)
                    continue

                wp_path = config.get("wp_path")
                wp_cli_path = config.get("wp_cli_path")
                print(f"  Checking WP-CLI at: {wp_path}...")
                wp = WPCLI(executor, wp_path, wp_cli_path)

                if wp.check_installed():
                    version = wp.get_version()
                    print(f"  [SUCCESS] WP-CLI is installed. Version: {version}")
                    try:
                        wp_version = wp.get_core_version()
                        print(f"  WordPress Core Version: {wp_version}")
                    except Exception as e:
                        print(f"  [WARNING] Failed to fetch WordPress Core version: {e}")
                else:
                    print("  [WARNING] WP-CLI is not installed/detected on the target.")
                    do_install = args.auto_install
                    if not do_install:
                        try:
                            if sys.stdin.isatty():
                                resp = input("  Would you like to attempt auto-installing WP-CLI? (y/N): ").strip().lower()
                                do_install = (resp == 'y')
                            else:
                                print("  Non-interactive environment detected. Skipping auto-install prompt.")
                        except Exception:
                            pass

                    if do_install:
                        print("  Attempting WP-CLI installation...")
                        if wp.install():
                            print(f"  [SUCCESS] WP-CLI installed successfully! Version: {wp.get_version()}")
                        else:
                            print("  [ERROR] WP-CLI auto-installation failed.")
                            has_failures = True
                    else:
                        print("  Skipping WP-CLI installation.")

            except Exception as e:
                print(f"  [ERROR] An unexpected error occurred: {e}")
                has_failures = True
            finally:
                if executor:
                    try:
                        executor.disconnect()
                    except Exception:
                        pass
            print("-" * 80)

        return 1 if has_failures else 0

"""The `manage.py` router: argparse subcommands mapped to Command instances.

Which verbs exist is the edition's (`verb_editions.py`); the verbs themselves
are defined in `public_verbs.py` and `estate_verbs.py`.
"""
from __future__ import annotations

import argparse
import sys

from src.cli.commands import BaseCommand
from src.cli.verb_editions import VerbEditions
from src.config.app_version import APP_VERSION
from src.config.edition import Edition
from src.predeploy import gate as predeploy
from src.predeploy.policy import LiveActionPolicy


class SiteManagerCLI:
    """Argparse command router mapping subcommands to Command instances."""

    def __init__(self):
        self.parser = argparse.ArgumentParser(
            description="Site Ops - health, access and upkeep for your sites"
        )
        self.parser.add_argument("--version", action="version", version=f"Site Ops {APP_VERSION}")
        self.subparsers = self.parser.add_subparsers(dest="command", help="Command to run")
        self.commands: dict[str, BaseCommand] = {}
        self._editions = VerbEditions()

        self._register_commands()

    def _register(self, name: str, cmd_class: type[BaseCommand], parser_setup_fn=None,
                  summary: str | None = None) -> None:
        """Register a command mapping and create its subparser.

        `summary` is the line `--help` shows; without one, the first line of the
        class's docstring, which is written for this code's readers.
        """
        self.commands[name] = cmd_class()
        doc = cmd_class.__doc__
        help_text = summary or (doc.split("\n")[0] if doc else "")
        subparser = self.subparsers.add_parser(name, help=help_text)
        # Every verb takes it where the edition has a tier to skip; only a live one (LiveActionPolicy) uses it.
        if predeploy.bypass_offered(Edition.from_environment()):
            subparser.add_argument("--skip-predeploy-tests", metavar="REASON", default=None,
                                   help="Go live without the unit tier; the reason is logged")
        if parser_setup_fn:
            parser_setup_fn(subparser)

    def _register_commands(self):
        self._editions.register_all(self._register)

    def run(self, argv=None) -> int:
        args = self.parser.parse_args(argv)
        if not args.command:
            self.parser.print_help()
            return 0

        cmd = self.commands.get(args.command)
        if not cmd:
            print(f"Unknown command: {args.command}")
            self.parser.print_help()
            return 1

        live_action = LiveActionPolicy.action_for(args)
        if live_action:
            try:
                predeploy.predeploy_gate().require(live_action, getattr(args, "skip_predeploy_tests", None))
            except predeploy.PredeployRefused as refused:
                print(f"Refused: {refused}", file=sys.stderr)
                return 1

        try:
            return cmd.execute(args)
        except (KeyboardInterrupt, EOFError):
            # Ctrl+C, or input that ran out (a closed pipe, Ctrl+D): a prompt was left unanswered.
            print(f"\nStopped: '{args.command}' was interrupted before it finished. Anything it had not yet saved is lost.",
                  file=sys.stderr)
            return 130
        except Exception as e:
            print(f"Error executing command '{args.command}': {e}", file=sys.stderr)
            return 1

class CLIApp:
    @staticmethod
    def main():
        """Main entry point for command-line execution."""
        cli = SiteManagerCLI()
        sys.exit(cli.run())

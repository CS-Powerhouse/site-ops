"""The contract every CLI verb implements, and the port lookup the server verbs share."""
import abc
import argparse
import sys

from src.config.service_ports import ServicePortUnknown, SiteOpsServer, port_or_registry


class BaseCommand(abc.ABC):
    """Abstract base class representing a CLI Command."""

    @abc.abstractmethod
    def execute(self, args: argparse.Namespace) -> int:
        """Execute the command with parsed arguments.

        Args:
            args: Namespace object from argparse.

        Returns:
            Exit code (0 for success, non-zero for failure).
        """
        pass

    @staticmethod
    def resolve_port(args: argparse.Namespace, server: SiteOpsServer) -> bool:
        """Fill `args.port` from the estate's port registry unless `--port` named one.

        False, after saying why on stderr, when the registry cannot answer
        (src/config/service_ports.py): the caller exits 1 rather than guess.
        """
        try:
            args.port = port_or_registry(args.port, server)
        except ServicePortUnknown as error:
            print(error, file=sys.stderr)
            return False
        return True

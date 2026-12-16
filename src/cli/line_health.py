"""`manage.py line-health`, and the line label every failing check verb prints.

The deploy tool runs `check` and `health-check`; when one of them fails,
the line it prints under the verdict says whether this machine's own line was
failing while it ran (src/line_health/). `line-health` asks the same question
for any window, so a deploy step that is not a Site Ops check (an upload, a
preview fetch) can label its own failure the same way.

Exit status is the contract for `line-health`: 0 the line was sound for the
whole window, 1 it was failing at some point in it.
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from types import MappingProxyType

from src.cli.argument_types import positive_int
from src.cli.commands import BaseCommand
from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.line_health.probe import LineProbe
from src.line_health.report import (
    CurrentSampleOnly,
    LineHistory,
    LineReport,
    LineWitness,
)

SOUND = 0
FAILING = 1
DEFAULT_WINDOW_MINUTES = 10
#: A failed check's window opens this long before the check started: its
#: request may have been the first to suffer a loss that began just before.
LEAD_IN = timedelta(minutes=1)


#: Where each edition's line label finds its history: the estate's stored
#: samples in the shared database (loaded by name: the public edition has no
#: shared database), or, in the public edition, only the sample taken now.
_LINE_HISTORY: Mapping[Edition, Callable[[], LineHistory]] = MappingProxyType({
    Edition.ESTATE: EstateHook("src.line_health.monitor", "shared_repository"),
    Edition.PUBLIC: CurrentSampleOnly,
})


def line_history() -> Callable[[], LineHistory]:
    """Where this process's edition keeps line samples."""
    return _LINE_HISTORY[Edition.from_environment()]


def line_witness() -> LineWitness:
    """The witness the CLI verbs use. A seam: the suite refuses outbound connections."""
    return LineWitness(LineProbe(), line_history())


def now() -> datetime:
    return datetime.now(timezone.utc)


class LineLabel:
    """Prints, under a failed verdict, what this machine's line was doing while the check ran."""

    def __init__(self, started_at: datetime) -> None:
        self._started_at = started_at

    def report(self) -> LineReport:
        return line_witness().report(self._started_at - LEAD_IN)

    def print(self) -> LineReport:
        report = self.report()
        print(f"  your connection: {report.sentence}")
        return report


class LineHealthCommand(BaseCommand):
    """Was this machine's own internet line failing in the last few minutes, and at which hop?"""

    def execute(self, args: argparse.Namespace) -> int:
        report = line_witness().report(now() - timedelta(minutes=args.minutes))
        if args.json:
            print(json.dumps(report.as_dict(), indent=2))
        else:
            print(f"Line {report.state.value.replace('_', ' ')}: {report.sentence}")
        return FAILING if report.is_failing else SOUND


def setup_arguments(parser) -> None:
    parser.add_argument("--minutes", type=positive_int, default=DEFAULT_WINDOW_MINUTES,
                        help=f"How far back to look (default {DEFAULT_WINDOW_MINUTES})")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON")

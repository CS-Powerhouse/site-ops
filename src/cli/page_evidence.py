"""The CLI verb that judges page evidence another tool captured, by Site Ops' page rules.

    python manage.py judge-page-evidence --file evidence.json

Called by the test rig's health and a11y suites (MISSION.md, `page-evidence-judge`):
its rigs capture each page in a browser that may reach only the rig, and the
verdict on what was captured comes from here, so the rules have one owner
(src/health/page_evidence.py says what is and is not judged).

Prints the verdict as JSON on stdout and nothing else. Exit status: 0 no fault,
1 at least one fault, 2 the evidence could not be read or judged (the reason on
stderr) -- the same 0/1/2 as `check`.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.cli.commands import BaseCommand
from src.health.page_evidence import EvidenceError, PageEvidence, PageEvidenceJudge

FAULTS_FOUND = 1
COULD_NOT_JUDGE = 2


class JudgePageEvidenceCommand(BaseCommand):
    """Read one evidence file, judge it, print the verdict; see the module docstring."""

    def __init__(self, judge: PageEvidenceJudge | None = None) -> None:
        self._judge = judge or PageEvidenceJudge()

    def execute(self, args: argparse.Namespace) -> int:
        try:
            document = json.loads(Path(args.file).read_text(encoding="utf-8"))
            verdict = self._judge.judge(PageEvidence.from_dict(document))
        except (OSError, json.JSONDecodeError, EvidenceError) as exc:
            print(f"Could not judge {args.file}: {exc}", file=sys.stderr)
            return COULD_NOT_JUDGE
        print(json.dumps(verdict.to_dict(), indent=2))
        return 0 if verdict.passed else FAULTS_FOUND

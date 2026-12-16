"""One site's health record on disk: the JSONL history and the latest snapshot.

`logs/health/<site>.jsonl` keeps every report; `last_snapshot_<site>.json` keeps
the newest, which the dashboard polls and the portfolio snapshot is built from.
Moved out of HealthCheckManager. Reports come back as stored --
re-grading them under today's acknowledgments is acknowledgment_overlay.py.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config.atomic_file import write_text_atomically
from src.logging.logger import logger

Report = Dict[str, Any]


class HealthHistory:
    """Reads and appends the health reports stored under one log directory."""

    def __init__(self, health_log_dir: str) -> None:
        self._dir = health_log_dir

    def log_file(self, site_name: str) -> str:
        return os.path.join(self._dir, f"{site_name}.jsonl")

    def snapshot_file(self, site_name: str) -> str:
        return os.path.join(self._dir, f"last_snapshot_{site_name}.json")

    def load(self, site_name: str) -> List[Report]:
        """Every stored report, newest first, with the latest snapshot in front when it is newer.

        The snapshot is written before the history line, so it can carry a run
        whose JSONL write failed; merging it keeps the newest run visible.
        """
        history: List[Report] = []
        path = self.log_file(site_name)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        history.append(json.loads(line))
                    except ValueError as e:
                        logger.warning(f"Skipping corrupted health history line in '{path}': {e}")
        history.sort(key=lambda report: report.get("timestamp", ""), reverse=True)

        snapshot = self.latest_snapshot(site_name)
        if snapshot and snapshot.get("timestamp", "") > (history[0].get("timestamp", "") if history else ""):
            history.insert(0, snapshot)
        return history

    def latest_snapshot(self, site_name: str) -> Optional[Report]:
        """The newest report, or None when there is none or it cannot be read (logged)."""
        path = self.snapshot_file(site_name)
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError) as e:
            logger.warning(f"Could not read the latest health snapshot for '{site_name}' ({path}): {e}")
            return None

    def record(self, site_name: str, report: Report) -> None:
        """Write `report` as the latest snapshot, then append it to the history.

        Each write failing is logged and survived: the snapshot is what the
        dashboard polls, the history is what it lists, and losing one must not
        lose the other.
        """
        try:
            os.makedirs(self._dir, exist_ok=True)
            # Atomic: a reader (a deploy's `check`, the dashboard) never sees a half-written snapshot.
            write_text_atomically(Path(self.snapshot_file(site_name)), json.dumps(report, indent=2))
        except (OSError, TypeError, ValueError) as e:
            logger.warning(f"Failed to write latest snapshot for site '{site_name}': {e}")
        try:
            os.makedirs(self._dir, exist_ok=True)
            with open(self.log_file(site_name), "a", encoding="utf-8") as f:
                f.write(json.dumps(report) + "\n")
        except (OSError, TypeError, ValueError) as e:
            logger.warning(f"Failed to write health JSONL log for site '{site_name}': {e}")

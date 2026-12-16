"""Where this app keeps what it records as it runs: health reports and screenshots.

One place for both, read on every call. Four modules each built `logs/health`
from their own file's location, so a test suite had no single switch to move
them -- and full runs wrote fixture sites' snapshots into the real folder the
dashboard and the hub read. `tests/conftest.py` sets both
variables below to a temporary directory for the whole session.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

HEALTH_LOG_DIR_ENV = "SITE_OPS_HEALTH_LOG_DIR"
SCREENSHOTS_DIR_ENV = "SITE_OPS_SCREENSHOTS_DIR"


def health_log_dir() -> str:
    """Each site's JSONL history and latest snapshot, and the disk-capacity cache."""
    return os.environ.get(HEALTH_LOG_DIR_ENV) or str(PROJECT_ROOT / "logs" / "health")


def screenshots_dir() -> str:
    """Each site's health-check screenshots, by month."""
    return os.environ.get(SCREENSHOTS_DIR_ENV) or str(PROJECT_ROOT / "screenshots")

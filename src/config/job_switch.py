"""Whether one of the backend's background jobs may start, and why not when it may not.

Each job (the health sweep, the timed checks, the crawler census, the line
monitor, portal maintenance, self-update) had its own copy of the same test:
read an environment variable, decline when it says off. This is that test once,
plus the one thing the copies could not know: whether the job needs the estate.
An estate-only job reads or writes something a stranger's machine does not have
(the shared database, a checkout of the deploy tool, the per-site portal service, this
checkout's own git history), so the public edition declines it rather than
starting a loop whose every pass can only fail (`docs/active/public-edition.md`,
Phase 2).

A declined job says why in its `state()`, which `/api/system/status` shows, so
a job that is not running is never a quiet one.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from src.config.edition import Edition

#: The values that switch a job off, in any case.
OFF_VALUES = ("off", "0", "false", "no")

#: What a job declined for being estate-only says, in its state and the log.
ESTATE_ONLY_REASON = "needs the estate: the public edition does not run it"


@dataclass(frozen=True)
class JobSwitch:
    """One background job's on/off switch, and whether the job needs the estate."""

    env: str
    estate_only: bool = False

    @property
    def is_switched_off(self) -> bool:
        """True when the job's own variable says off; unset means on."""
        return os.environ.get(self.env, "on").strip().lower() in OFF_VALUES

    def declined_reason(self, edition: Edition | None = None) -> str | None:
        """Why the job must not start in `edition` (this process's by default), or None when it may."""
        if self.is_switched_off:
            return f"disabled by {self.env}"
        edition = edition or Edition.from_environment()
        if self.estate_only and not edition.has_estate:
            return ESTATE_ONLY_REASON
        return None

"""Which CLI invocations put code or configuration live, and so must pass the pre-deploy gate.

One rule instead of a list to keep in step: any verb run with `--write` changes a
live server, so it is gated without being named here. The verbs below go live
with no `--write` flag of their own.
"""
from __future__ import annotations

from argparse import Namespace

#: Starting a server, or a verb that writes to a server or database on every run.
ALWAYS_LIVE = frozenset({
    "runserver",            # the backend: run.bat, ensure-running, self-update and self-recovery all start it
    "health-dashboard",     # a second server
    "install-paypal-keys",  # writes a site's key file, locally or on its server
    "git-push",             # WordPress-era: pushes a site's code
    "git-init",             # WordPress-era: creates a repository on a site's server
})

#: Verbs that are live unless run with --dry-run.
LIVE_UNLESS_DRY_RUN = frozenset({"db-migrate"})


class LiveActionPolicy:
    """Names the live action an invocation performs, or None when it only reads."""

    @staticmethod
    def action_for(args: Namespace) -> str | None:
        command = getattr(args, "command", None)
        if not command:
            return None
        if command in ALWAYS_LIVE or getattr(args, "write", False):
            return command
        if command in LIVE_UNLESS_DRY_RUN and not getattr(args, "dry_run", False):
            return command
        return None

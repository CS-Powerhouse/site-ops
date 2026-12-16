"""Which of a site's fields someone decided, and which the app records as it runs.

Declared settings are what a person chose -- kind, status, paths, checks -- and
every change to them is a revision. Recorded state is what the app writes on
every run, kept apart so a check never shows up as a settings change.
Both site stores split a site the same way, here.
"""
from __future__ import annotations

from typing import Any

SiteConfig = dict[str, Any]
SiteMap = dict[str, SiteConfig]

#: Written by the app as it runs (src/api/routes/users.py, vulnerability.py),
#: never by a person deciding something.
RUNTIME_FIELDS = frozenset({
    "last_users_checked",
    "last_vulnerability_scan",
    "vulnerability_status",
    "last_vulnerability_details",
})

#: Assigned on every load, so storing it only repeats what the loader decides.
DERIVED_FIELDS = frozenset({"source"})


def split_settings_and_state(config: SiteConfig) -> tuple[SiteConfig, SiteConfig]:
    """Separate one site's declared settings from its recorded state.

    An empty value is left out of both. Stored as an explicit null it made every
    save touch every field, and broke `.get(key, default)` for any code that read
    the stored copy (AGENTS.md, "an explicit null is not an absent key").
    """
    settings: SiteConfig = {}
    state: SiteConfig = {}
    for key, value in config.items():
        if value is None or key in DERIVED_FIELDS:
            continue
        (state if key in RUNTIME_FIELDS else settings)[key] = value
    return settings, state

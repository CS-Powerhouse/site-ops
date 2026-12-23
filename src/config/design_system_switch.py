"""Whether this app serves its design-system page and offers it from Admin Settings.

The shared design-system standard ("One switch turns the page on, and when it
is on the page is in the nav"): one `DESIGN_SYSTEM_PAGE` environment variable,
never given this app's `SITE_OPS_` prefix so one search finds it in every app,
and its default is the edition's (`Edition.shows_design_system_page`). On, the
single-page app's `/design-system` route is served and Admin Settings links to
it; off, a request for it answers 404 and the link is not shown. The frontend
learns the value from `/api/system/mode`.

Read once when the app is built (`src/api/app.py`), so a word that is neither on
nor off stops the backend at startup, naming the variable, rather than quietly
picking a side.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from src.config.edition import Edition

#: The one name every app on the drive reads this switch from.
VARIABLE = "DESIGN_SYSTEM_PAGE"

#: The key the built app keeps its switch under, in `Flask.extensions`.
EXTENSION_KEY = "design_system_switch"

#: Where the single-page app shows the page (frontend/src/hooks/useAppRoute.js).
DESIGN_SYSTEM_PATH = "/design-system"

_ON = frozenset({"on", "true", "1", "yes"})
_OFF = frozenset({"off", "false", "0", "no"})


@dataclass(frozen=True)
class DesignSystemSwitch:
    """The design-system page switch, and which request paths it withholds."""

    enabled: bool = True

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> DesignSystemSwitch:
        """What `DESIGN_SYSTEM_PAGE` says; unset or blank is the edition's default.

        Raises ValueError, naming the variable, for any word that is neither on
        nor off.
        """
        env = os.environ if environ is None else environ
        raw = env.get(VARIABLE, "")
        word = raw.strip().lower()
        if not word:
            return cls(enabled=Edition.from_environment().shows_design_system_page)
        if word not in _ON | _OFF:
            raise ValueError(f"{VARIABLE} must be on or off (or true/false, 1/0, yes/no), not {raw!r}")
        return cls(enabled=word in _ON)

    def withholds(self, path: str) -> bool:
        """True when `path` is the design-system page and the switch is off."""
        return not self.enabled and path == DESIGN_SYSTEM_PATH

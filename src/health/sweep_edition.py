"""Which of the sweep's own checks an edition runs.

Five checks in `HealthCheckManager` exist for the deploy tool's packages and
nothing else: its checkout (payments), its questionnaire, its contact-form
relay (the relay's spam defences read from its log, and the delivery canary
that needs the relay's trust secret) and the reCAPTCHA its form manifest
declares. On a stranger's machine none of those is there, so each could only
answer `skipped` or `not_applicable`. The public edition leaves them out of the
run: their keys are absent from the report, and their graders read None, which
grades to nothing (`docs/active/public-edition.md`, Phase 2).

The site-fact checks make the same choice in `site_facts.py`, and the named
checks of `manage.py check` in `single.ESTATE_ONLY_CHECKS`.
"""
from __future__ import annotations

from collections.abc import Iterable

from src.config.edition import Edition
from src.health.check_lanes import LaneCheck

#: The report keys of the sweep checks that need the deploy tool's packages.
ESTATE_ONLY_SWEEP_CHECKS: frozenset[str] = frozenset({
    "payments", "questionnaire", "form_canary", "form_enforcement", "captcha",
})


class SweepEdition:
    """Answers whether one edition runs a sweep check, by its report key."""

    def __init__(self, edition: Edition | None = None) -> None:
        self._edition = edition or Edition.from_environment()

    def runs(self, key: str) -> bool:
        return self._edition.has_estate or key not in ESTATE_ONLY_SWEEP_CHECKS

    def keep(self, checks: Iterable[LaneCheck | None]) -> list[LaneCheck]:
        """The planned checks this edition runs, dropping a site's absent ones (None) too."""
        return [check for check in checks if check is not None and self.runs(check.key)]

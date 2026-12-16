"""The checks `HealthCheckManager` holds only in the estate edition.

Five checks exist for the estate's own site packages and nothing else -- its checkout
(payments, and the sandbox purchase asked for at Stage), its questionnaire, the
reCAPTCHA its form manifest declares and the delivery canary that needs its
relay's trust secret -- and every site-fact check reads an estate record
(`site_facts.py`). The estate edition builds them in `estate_checks.py`, loaded
by name through an `EstateHook`, so the public edition never imports them and
the public export leaves them out (`docs/active/public-edition.md`, Phase 4).

The public edition gets `EditionChecks()`: each check None, which the manager
already reads as "this site does not run it", and no fact checks. The sweep
and `manage.py check` already leave these out of a public run
(`sweep_edition.py`, `single.ESTATE_ONLY_CHECKS`); this keeps the code out too.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol

from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.health.check_lanes import LaneCheck

Result = dict[str, Any]
#: How the manager guards a check: runs it, and turns a raise into a "could not run" result.
Guard = Callable[[str, Callable[[], Result]], Result]


class FactChecks(Protocol):
    """A site's fact checks, as the manager runs them (`site_facts.SiteFactChecks`)."""

    @property
    def keys(self) -> tuple[str, ...]: ...

    def lane_checks(self, guard: Guard) -> list[LaneCheck]: ...


class NoFactChecks:
    """The public edition's fact checks: none."""

    keys: tuple[str, ...] = ()

    def lane_checks(self, guard: Guard) -> list[LaneCheck]:
        return []


@dataclass(frozen=True)
class EditionChecks:
    """One site's estate-only checks; None where the site, or the edition, has none."""

    payment_check: Any = None
    questionnaire_check: Any = None
    purchase_check: Any = None
    captcha_check: Any = None
    canary_check: Any = None
    site_facts: FactChecks = field(default_factory=NoFactChecks)


def _public_checks(site_config: dict[str, Any], executor: Any) -> EditionChecks:
    return EditionChecks()


#: How each edition builds a site's estate-only checks.
_BUILDERS: Mapping[Edition, Callable[[dict[str, Any], Any], EditionChecks]] = MappingProxyType({
    Edition.PUBLIC: _public_checks,
    Edition.ESTATE: EstateHook("src.health.estate_checks", "build_estate_checks"),
})


def edition_checks(site_config: dict[str, Any], executor: Any, edition: Edition | None = None) -> EditionChecks:
    return _BUILDERS[edition or Edition.from_environment()](site_config, executor)

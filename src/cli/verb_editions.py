"""Which `manage.py` verbs each edition registers.

The verbs live in two modules: `public_verbs.py`, what works on any machine,
and `estate_verbs.py`, what needs the estate (a shared data folder file another
app reads, the shared database, a checkout of the deploy tool, the portal
service, the operator's own accounts, the dormant WordPress git verbs). The
public edition loads only the first, so `manage.py --help` lists only what can
work on the buyer's machine, naming an estate verb is argparse's "invalid
choice", and no estate verb's module is imported at all -- which is what lets
the public export leave those modules out (`docs/active/public-edition.md`,
Phases 2 and 4).

The estate module is loaded by name (`src/config/estate_hook.py`), never imported here: a static walk of the
public edition's imports (`src/public_export/import_closure.py`) must not reach
it. `tests/unit/test_verb_editions.py` pins the public list, so a new verb fails
that test until it is placed in one module or the other.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType

from src.cli.public_verbs import register_public_verbs
from src.cli.verb_registry import Register
from src.config.edition import Edition
from src.config.estate_hook import EstateHook

#: The estate verbs: loaded by name, so a static walk of the public edition's imports never reaches them.
_register_estate_verbs = EstateHook("src.cli.estate_verbs", "register_estate_verbs")


#: The registrations each edition runs, in order.
_REGISTRATIONS: Mapping[Edition, tuple[Callable[[Register], None], ...]] = MappingProxyType({
    Edition.PUBLIC: (register_public_verbs,),
    Edition.ESTATE: (register_public_verbs, _register_estate_verbs),
})


class VerbEditions:
    """Registers one edition's verbs."""

    def __init__(self, edition: Edition | None = None) -> None:
        self._edition = edition or Edition.from_environment()

    def register_all(self, register: Register) -> None:
        for registration in _REGISTRATIONS[self._edition]:
            registration(register)

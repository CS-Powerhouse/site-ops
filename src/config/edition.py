"""Which edition of Site Ops this process runs as, and what each edition defaults to.

THE ESTATE EDITION IS THE DEFAULT. It is what the operator runs, and everything
`MISSION.md` describes. The public edition is the one a stranger can run with
nothing from the operator's other apps.

No caller branches on the edition (the public-edition rule, "Keep
aligned as you go"). A coupling whose editions differ by a value asks this
class for it (`default_data_store`); one whose editions differ by behavior has
one adapter per edition, picked by a table keyed on `Edition` in its own
module (`service_ports.port_source`). An `if edition` anywhere is the missing
entry in one of those.

Read at each use, never cached at import, so a test can set the variable.
An unknown value raises rather than falling back: a typo that quietly ran the
estate edition on a stranger's machine would look like a working install.

THE SHIPPED TREE DEFAULTS TO PUBLIC. The public export writes
`default_edition.txt` beside this module (`src/public_export/`), so a person who
sets nothing runs the public edition. This repository never carries that file
(`tests/unit/test_public_edition.py` fails if it does), so here the default stays
the estate.
"""
from __future__ import annotations

import enum
import os
from pathlib import Path

#: The environment variable that selects the edition.
EDITION_ENV = "SITE_OPS_EDITION"

#: Written only into an exported tree, naming the edition used when EDITION_ENV is unset.
DEFAULT_EDITION_FILE = Path(__file__).with_name("default_edition.txt")


class Edition(enum.Enum):
    """An edition of Site Ops, with the defaults it gives the estate couplings."""

    ESTATE = "estate"
    PUBLIC = "public"

    @classmethod
    def from_environment(cls, default_file: Path = DEFAULT_EDITION_FILE) -> Edition:
        """The edition SITE_OPS_EDITION names; when it is unset or blank, the one
        `default_file` names, and ESTATE when there is no such file.

        Raises ValueError for any other value, from either place.
        """
        value = os.environ.get(EDITION_ENV, "").strip().lower() or cls._default_value(default_file)
        try:
            return cls(value)
        except ValueError:
            choices = ", ".join(edition.value for edition in cls)
            raise ValueError(f"{EDITION_ENV}={value!r} is not one of: {choices}") from None

    @classmethod
    def _default_value(cls, default_file: Path) -> str:
        try:
            return default_file.read_text(encoding="utf-8").strip().lower() or cls.ESTATE.value
        except FileNotFoundError:
            return cls.ESTATE.value

    @property
    def default_data_store(self) -> str:
        """The `SITE_OPS_DATA_STORE` value this edition uses when that is unset.

        The estate keeps its data in the Hub's shared Postgres. The public
        edition has no such server, so it keeps it in files under CONFIG_DIR
        (`src/site_data/backend.py`, which validates the value).
        """
        return _DATA_STORES[self][0]

    @property
    def data_stores(self) -> tuple[str, ...]:
        """Every `SITE_OPS_DATA_STORE` value this edition accepts, its default first.

        The public edition offers files only: its database store could read
        nothing but the estate's own logins, and its migrations do not ship.
        """
        return _DATA_STORES[self]

    @property
    def has_estate(self) -> bool:
        """Whether this edition runs on the estate, so its estate-only work may run.

        Asked by the background-job switch (`src/config/job_switch.py`), the
        shared data folder's publish guard and the line label's history.
        """
        return _HAS_ESTATE[self]

    @property
    def shows_design_system_page(self) -> bool:
        """Whether the design-system page is on when `DESIGN_SYSTEM_PAGE` is unset.

        It is a catalog for whoever works on the dashboard's code, so a person
        who installed Site Ops to watch their sites is not shown it.
        """
        return _SHOWS_DESIGN_SYSTEM_PAGE[self]

    @property
    def site_kinds(self) -> tuple[str, ...]:
        """The kinds of site this edition offers to add, its default first.

        The public edition is for static sites (D42A): its WordPress code is
        dormant, so offering a WordPress site would hand a stranger features
        nobody has run since 2026-09-06. The estate keeps both, with WordPress
        still the default where a caller names no kind, as it always was.
        """
        return _SITE_KINDS[self]

    @property
    def default_mail_senders(self) -> tuple[str, ...]:
        """The mail services a site is assumed to send through when its settings name none.

        The estate's mail all goes through DreamHost, which signs every hosted
        domain, so its sites need not say so. A stranger's could send through
        anything: assuming DreamHost told them "no DreamHost DKIM key" about a
        host they have never used (found 12/12/2026), so the public edition
        assumes none and asks DKIM only of the senders a site names.
        """
        return _MAIL_SENDERS[self]

    @property
    def secrets_dir(self) -> Path:
        """The folder under the home directory that holds the encrypted password
        store and the SSH host keys first seen.

        The estate's keeps its WordPress-era name, so nothing it holds moves.
        A public install starts with nothing there, so it gets the product's
        own name rather than a migration.
        """
        return Path.home() / _SECRETS_DIRS[self]


_DATA_STORES: dict[Edition, tuple[str, ...]] = {
    Edition.ESTATE: ("database", "files"),
    Edition.PUBLIC: ("files",),
}

_HAS_ESTATE: dict[Edition, bool] = {
    Edition.ESTATE: True,
    Edition.PUBLIC: False,
}

_SHOWS_DESIGN_SYSTEM_PAGE: dict[Edition, bool] = {
    Edition.ESTATE: True,
    Edition.PUBLIC: False,
}

_SITE_KINDS: dict[Edition, tuple[str, ...]] = {
    Edition.ESTATE: ("wordpress", "static"),
    Edition.PUBLIC: ("static",),
}

_MAIL_SENDERS: dict[Edition, tuple[str, ...]] = {
    Edition.ESTATE: ("dreamhost",),
    Edition.PUBLIC: (),
}

_SECRETS_DIRS: dict[Edition, str] = {
    Edition.ESTATE: ".wp_site_manager",
    Edition.PUBLIC: ".site-ops",
}

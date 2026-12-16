"""Where this edition keeps the files other apps read, and whether one may be written there.

The estate publishes into a shared data folder that its other apps read,
behind a guard that refuses to publish a fixture site list over the real one
(`estate_shared_folder.py`, estate-only, reached by name).
The public edition has no such readers: its folder is one of its own that
nothing reads, and every write there is refused, so a buyer's machine never
gains files only the estate's apps would read (`docs/active/public-edition.md`,
Phase 3, slice E).

Both answers are chosen at each call, so a test can set the edition.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from types import MappingProxyType

from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.logging.logger import logger

#: The public edition's folder: its own, and never written (`_public_refuses`).
PUBLIC_FOLDER = Path.home() / ".site-ops" / "published"


def _public_folder() -> Path:
    return PUBLIC_FOLDER


def _public_refuses(target: Path, sites: Iterable[str]) -> bool:
    logger.debug(f"Not writing {target}: the public edition publishes nothing for other apps.")
    return False


_ESTATE = "src.config.estate_shared_folder"

_FOLDERS: Mapping[Edition, Callable[[], Path]] = MappingProxyType({
    Edition.ESTATE: EstateHook(_ESTATE, "data_folder"),
    Edition.PUBLIC: _public_folder,
})

_PERMITS: Mapping[Edition, Callable[[Path, Iterable[str]], bool]] = MappingProxyType({
    Edition.ESTATE: EstateHook(_ESTATE, "permit_write"),
    Edition.PUBLIC: _public_refuses,
})


def shared_data_folder() -> Path:
    """The folder this edition publishes into when `SITE_OPS_PORTFOLIO_DIR` names none."""
    return _FOLDERS[Edition.from_environment()]()


def permit_shared_write(target: Path, sites: Iterable[str]) -> bool:
    """Whether a writer may write `target` for this site set; a refusal is logged by the edition's rule."""
    return _PERMITS[Edition.from_environment()](target, sites)

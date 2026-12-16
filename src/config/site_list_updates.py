"""The one way to change the site list: load, change and save under the store's lock.

WHY THIS EXISTS. A save writes the whole site list, and a site missing from it
is deleted. Every writer did load, change one site, save -- so two overlapping
writers lost the first one's change, and a site added while a dashboard edit
was in flight was deleted by the edit's stale list (review, 11/28/2026). The
same shape as `admin_data_updates.py`: a thread lock for this process, the
store's own lock for the others (an advisory lock held for one transaction, or
a lock file for the file store).

A MUTATOR MAY NOT CALL update_sites_config ITSELF: the outer save would write
its older copy over the inner one. That raises NestedSiteUpdateError.
"""
from __future__ import annotations

import copy
import threading
from collections.abc import Callable
from functools import lru_cache
from typing import Any, TypeVar

from src.config import loader
from src.site_data.backend import active_backend

# The loader's module names, looked up per call, so a route and this update
# read the same (and, in tests, the same patched) site list.

T = TypeVar("T")


class NestedSiteUpdateError(RuntimeError):
    """update_sites_config was called from inside another update's mutator."""


class SiteListUpdates:
    """Applies a change to the site list with no other writer in between."""

    def __init__(self) -> None:
        self._thread_lock = threading.Lock()
        self._inside = threading.local()

    def apply(self, mutator: Callable[[dict[str, Any]], T]) -> T:
        """Load the resolved site list, let `mutator` change it in place, save it if
        it changed, and return what `mutator` returned. A mutator that raises
        leaves the site list untouched."""
        if getattr(self._inside, "active", False):
            raise NestedSiteUpdateError("update_sites_config called inside another update; the outer save would undo it")
        with self._thread_lock, active_backend().sites().locked():
            self._inside.active = True
            try:
                sites = loader.load_sites_config()
                before = copy.deepcopy(sites)
                result = mutator(sites)
                if sites != before:
                    loader.save_sites_config(sites)
                return result
            finally:
                self._inside.active = False


@lru_cache(maxsize=1)
def _updates() -> SiteListUpdates:
    return SiteListUpdates()


def update_sites_config(mutator: Callable[[dict[str, Any]], T]) -> T:
    """Change the site list safely against every other writer; see SiteListUpdates.apply."""
    return _updates().apply(mutator)


class SiteNotInList(KeyError):
    """The site a change names is not in the site list (removed by another writer, or never there)."""


class SiteAlreadyInList(ValueError):
    """A site is being added under a name the list already holds."""


def add_site(site_name: str, config: dict[str, Any]) -> None:
    """Add one site; refused when another writer added the name first."""
    def mutate(sites: dict[str, Any]) -> None:
        if site_name in sites:
            raise SiteAlreadyInList(f"Site '{site_name}' already exists.")
        sites[site_name] = config
    update_sites_config(mutate)


def replace_site(site_name: str, config: dict[str, Any]) -> None:
    """Replace one site's settings; never brings back a site another writer removed."""
    def mutate(sites: dict[str, Any]) -> None:
        if site_name not in sites:
            raise SiteNotInList(site_name)
        sites[site_name] = config
    update_sites_config(mutate)


def update_site_fields(site_name: str, fields: dict[str, Any]) -> None:
    """Set only `fields` on one site, leaving whatever else another writer changed."""
    def mutate(sites: dict[str, Any]) -> None:
        if site_name not in sites:
            raise SiteNotInList(site_name)
        sites[site_name] = {**sites[site_name], **fields}
    update_sites_config(mutate)


def remove_site(site_name: str) -> None:
    """Remove one site; refused when it is already gone."""
    def mutate(sites: dict[str, Any]) -> None:
        if sites.pop(site_name, None) is None:
            raise SiteNotInList(site_name)
    update_sites_config(mutate)

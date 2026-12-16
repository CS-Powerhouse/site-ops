"""Resolves this app's site slugs against the portfolio-wide property registry.

site-ops is one of five systems that hold a record of the operator's properties, and
all five spelled the keys differently: what `config/sites.yaml` calls
`tools-example-us` is `tools_example` in the shared database and in
the content app, `tools-example` in the deploy tool's `sites/` directory, and
`Tools-Example` in the mail-sorting routine. `example-site` here is `examplesite`
everywhere else. Nothing could join those, so nothing ever did -- every
cross-app link was a person knowing all four spellings.

The registry now publishes an alias map, materialised as a plain JSON
file (the shared data folder's `property-registry.json`) so a consumer needs no database
client to read it. This module looks this app's own slug up in that map and
returns the canonical key, which is what lets a site here be matched to the
same property elsewhere.

IDENTITY IS THE REGISTRY'S; EVERYTHING ELSE IS THIS APP'S.
For a site the registry lists, its name and domain come from the registry on
every load and are never written back to `sites.yaml`: `display_name`,
`property_key` and `property_domain` used to be saved there, and four of the
five display names had drifted from the registry's (one still read as the
portfolio's old title). What this app owns -- the slug that names its
own rows, hosts, paths, credential profiles, checks -- stays in `sites.yaml`.

A missing or unreadable registry still annotates nothing rather than failing a
load. A missing coordination file must never stop this app managing the sites
it manages -- it is a backup and health tool, and the failure that matters is
it not running at all. A site the registry does not list keeps its own
`display_name`.

WHERE THE REGISTRY IS READ FROM IS THE EDITION'S. The estate reads the Hub's
published files (`estate_registry.py`, reached by name); the public edition has
no registry at all (`NoRegistry`), which is the same answer as an unreadable
one: no aliases, no annotation, and no checkout placed, so the checks that read
a site's checkout skip (`docs/active/public-edition.md`, Phase 3, slice D).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

from src.config.edition import Edition
from src.config.estate_hook import EstateHook

#: How this app is named in the registry's alias map.
SYSTEM = "site-ops"

#: Whose property a site is: the operator's own, or built and hosted for a client. The
#: registry's `ownership` column takes the same two values (the registry's
#: 20260929e migration), and the site config's validator reads this tuple, so
#: the two vocabularies are one list.
OWNERSHIP_VALUES = ("internal", "client")


class Property(Protocol):
    """One registry property, as far as this app reads it."""

    key: str
    name: str | None
    domain: str | None
    ownership: str | None
    ads_permitted: bool | None
    ads_enabled: bool | None
    ads_txt_required: bool | None
    adsense_publisher_id: str | None
    mission_detail_path: str | None


class Registry(Protocol):
    """The published registry: every property, looked up by key or by one system's aliases."""

    @property
    def properties(self) -> Iterable[Property]: ...

    def aliases_for(self, system: str) -> dict[str, Property]: ...

    def by_key(self, key: str) -> Property | None: ...


class PropertySource(Protocol):
    """Where this edition reads the registry, and places a site's repository, from."""

    @property
    def location(self) -> str: ...

    def load(self) -> Registry | None: ...

    def repository_dir(self, repository: str) -> Path | None: ...


class NoRegistry:
    """The public edition's source: there is no registry, so nothing is annotated or placed."""

    @property
    def location(self) -> str:
        return "no property registry (the public edition has none)"

    def load(self) -> None:
        return None

    def repository_dir(self, repository: str) -> None:
        return None


_SOURCES: Mapping[Edition, Callable[[], PropertySource]] = MappingProxyType({
    Edition.ESTATE: EstateHook("src.config.estate_registry", "EstatePropertySource"),
    Edition.PUBLIC: NoRegistry,
})


def property_source() -> PropertySource:
    """This edition's registry source, chosen at each call so a test can set the edition."""
    return _SOURCES[Edition.from_environment()]()


def load_registry() -> Registry | None:
    """The published registry, or None when it cannot be read or this edition has none.

    This app must keep managing its sites without it (see the note at the top),
    so the answer here is None, never an error. A caller that must tell
    "unreadable" from "no match" checks for None itself.
    """
    return property_source().load()


@dataclass(frozen=True)
class AdvertisingPolicy:
    """Whether a property may carry ads, and whether it is meant to now.

    The registry is the one shared list (its migration
    20260923_property_advertising_policy.sql); the deploy tool's build gates read
    the same row, so the two apps cannot disagree about a site.
    """

    permitted: bool
    enabled: bool


def advertising_policy(site_slug: str) -> AdvertisingPolicy | None:
    """The policy for one of this app's slugs, or None if the registry cannot say.

    None -- a missing registry, a site it does not list, or one published
    before the policy existed -- means no expectation either way, in keeping
    with the note at the top: a coordination file must never stop a check
    running. The deploy tool's build is where an unknown policy blocks a release.
    """
    prop = alias_index().get(site_slug)
    if prop is None or prop.ads_permitted is None or prop.ads_enabled is None:
        return None
    return AdvertisingPolicy(permitted=prop.ads_permitted, enabled=prop.ads_permitted and prop.ads_enabled)


@dataclass(frozen=True)
class AdsTxtRequirement:
    """Whether a property's domain must publish ads.txt, and whom it must name."""

    domain: str
    required: bool
    #: Publisher ids as ads.txt writes them (no `ca-`): the property's own and
    #: those of any property on a subdomain under it. May be empty, and the
    #: file is then only required to exist.
    publisher_ids: tuple[str, ...]


def ads_txt_requirement(site_slug: str) -> AdsTxtRequirement | None:
    """What one of this app's slugs must publish in ads.txt, or None if the registry cannot say.

    Google reads ads.txt at the root domain and applies it to the subdomains, so
    example.com needs one because tools.example.com serves ads. The need is
    the registry's own `ads_txt_required`, never inferred here (SITE_BUILD.md,
    "Advertising"); a row published before that column existed answers None.
    Mirrors the deploy tool's `adsTxtRequirement`, so a live check and a deploy gate
    cannot disagree about the same domain.
    """
    registry = load_registry()
    prop = alias_index().get(site_slug) if registry else None
    if prop is None or prop.ads_txt_required is None or not prop.domain:
        return None
    domain = prop.domain.lower()
    carriers = [other for other in registry.properties
                if other.ads_permitted and (other.key == prop.key or (other.domain or "").lower().endswith(f".{domain}"))]
    ids = dict.fromkeys(str(other.adsense_publisher_id or "").removeprefix("ca-") for other in carriers)
    return AdsTxtRequirement(domain, prop.ads_txt_required, tuple(i for i in ids if i))


def alias_index() -> dict[str, Property]:
    """This app's slug -> the registry property it names; empty when the registry is unreadable.

    Built from the alias map rather than from slug similarity. `example-site`
    and `examplesite` are not the same string and no amount of normalising
    makes matching them safe in general -- a guess that is usually right is
    exactly the kind of thing that attaches one site's record to another.
    """
    registry = load_registry()
    return registry.aliases_for(SYSTEM) if registry else {}


def canonical_key(site_slug: str) -> str | None:
    """The portfolio-wide key for one of this app's slugs, or None if unknown.

    None is an ordinary answer, not an error: `sites.yaml` may legitimately hold
    a site the registry does not track, and the registry may be absent entirely.
    """
    match = alias_index().get(site_slug)
    return match.key if match else None


def local_repo_dir(property_key: str) -> Path | None:
    """This property's own site repository on disk, if the registry names one and the inventory places it.

    The repository's name is the first segment of `mission_detail_path`
    (`<repo-folder>/MISSION.md`, as the registry publishes it), so there is
    no second field to keep in step with the first. Its folder is wherever
    the hub's inventory says that repository lives, not a root fixed here.
    No opinion about whether the directory exists -- a caller that needs a file
    inside it will find that out itself.

    None means "cannot be placed": no registry, an unknown key, no
    `mission_detail_path`, or a name the inventory does not list exactly once.
    A missing or malformed inventory is different -- it would turn every
    site's checkout-reading checks into "cannot be placed" at once -- so
    `InventoryUnavailable` propagates to the caller's guard, which reports the
    check as not run and says why.
    """
    source = property_source()
    registry = source.load()
    prop = registry.by_key(property_key) if registry else None
    if prop is None or not prop.mission_detail_path:
        return None
    repository = str(prop.mission_detail_path).split("/")[0]
    if not repository:
        return None
    return source.repository_dir(repository)


#: Fields that are the registry's statement about a site it lists: set on
#: every load by annotate(), removed before a save by strip_registry_identity().
REGISTRY_OWNED_FIELDS = ("display_name", "property_key", "property_domain", "ownership")


def published_ownership(prop: Property) -> str | None:
    """The `ownership` a registry property publishes, or None when it publishes none.

    None covers a registry written before the field existed as well as a value
    this app does not know: in both cases the site's own setting stands rather
    than being overwritten with a guess.
    """
    return prop.ownership if prop.ownership in OWNERSHIP_VALUES else None


def annotate(sites: dict[str, dict]) -> dict[str, dict]:
    """Set each listed site's identity from the registry; fill the rest's name.

    A site the registry lists gets its `display_name`, `property_key`,
    `property_domain` and, where the registry publishes one, `ownership` from
    the registry, overwriting whatever the site's own config held -- the
    registry is where a property's identity is written. A site it does not list
    keeps its own values, and falls back to its slug for a display name, so
    every loaded site has one.
    """
    index = alias_index()
    for slug, config in sites.items():
        match = index.get(slug)
        if match:
            config["property_key"] = match.key
            config["property_domain"] = match.domain
            config["display_name"] = match.name or config.get("display_name")
            ownership = published_ownership(match)
            if ownership:
                config["ownership"] = ownership
        if not config.get("display_name"):
            config["display_name"] = slug
    return sites


def strip_registry_identity(site_slug: str, config: dict, index: Mapping[str, Property]) -> None:
    """Remove from `config`, before it is saved, what the registry owns.

    `property_key` and `property_domain` are only ever annotations and are
    always removed. `display_name` is removed only for a site the registry
    lists: for any other site it is this app's own record and is kept.
    `ownership` is removed only when the registry actually publishes one for
    the site -- otherwise the site's own value is the only record of it, and
    dropping it would quietly turn a client site into one of the operator's.
    """
    config.pop("property_key", None)
    config.pop("property_domain", None)
    if site_slug in index:
        config.pop("display_name", None)
        if published_ownership(index[site_slug]):
            config.pop("ownership", None)

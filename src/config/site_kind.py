"""What kind of site a site record describes: the one place that reads `kind`.

A record with no `kind`, or an explicit null, predates static sites and is
WordPress -- the model's own default (`SiteConfigModel.kind`). Before this,
fifteen files compared the raw value with two different defaults:
`get("kind", "wordpress")` (which returns None for an explicit null) and a bare
`get("kind")` (which reads an absent key as "not WordPress").
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Mapping


class SiteKind(str, Enum):
    """The two kinds of site Site Ops knows, as stored in a site's `kind`."""

    WORDPRESS = "wordpress"
    STATIC = "static"


def kind_of(site_config: Mapping[str, Any]) -> str:
    """The kind a site record declares, as stored; "wordpress" when it declares none.

    A string, not a SiteKind: the model validates the value, and a raw record a
    test or a script hands in is compared, never refused, here.
    """
    return site_config.get("kind") or SiteKind.WORDPRESS.value


def is_static(site_config: Mapping[str, Any]) -> bool:
    """Whether the record is a static site."""
    return kind_of(site_config) == SiteKind.STATIC.value


def is_wordpress(site_config: Mapping[str, Any]) -> bool:
    """Whether the record is a WordPress site (the default for a record with no kind)."""
    return kind_of(site_config) == SiteKind.WORDPRESS.value

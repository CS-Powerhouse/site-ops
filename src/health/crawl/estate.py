"""Which hosts belong to this estate, read from the site list."""

from __future__ import annotations

from typing import Set

from src.config.loader import SiteConfigManager
from src.health.site_requests import host_variants
from src.logging.logger import logger


def estate_hosts() -> Set[str]:
    """Every host this estate serves, from the site list.

    The crawl needs this to tell a broken link to another of the operator's own sites
    from a broken link to a stranger's. Both are 404s and only one of them is
    the operator's to fix -- and that one was being graded as the milder of the
    two, because a different hostname read as somebody else's server.

    Read from the site list rather than configured per site: a property added to
    the fleet becomes known to every other site's crawl with no second edit, and
    the alternative is a list that is correct on the day it is written.
    """
    try:
        sites = SiteConfigManager.load_raw_sites_config()
    except Exception as e:
        # A crawl that cannot read the site list still works; it just grades an
        # estate link the way it graded them before, which is the milder side.
        logger.debug(f"Link crawl could not read the site list: {e}")
        return set()
    hosts: Set[str] = set()
    for config in (sites or {}).values():
        hosts |= host_variants(config.get("health_check_url") or "")
    return hosts

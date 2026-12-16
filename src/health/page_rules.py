"""What Site Ops calls a fault on a loaded page, stated once for every caller.

The browser check (`http_check.run_browser_check`) applies these to the live
sites, the link crawl to every reference it fetches, and the page-evidence judge
(`page_evidence.py`) to evidence another tool captured -- the test rig's. Site
quality checks are Site Ops' (ARCHITECTURE.md, "Who owns what"), so a rule
changes here and every caller moves with it, rather than each keeping a copy.

What is not here: how a console message is classified (`ConsoleErrorClassifier`
in http_check), and which axe impacts block (`page_audit.AXE_BLOCKING_IMPACTS`).
Both already had one home; this module holds the rules that were literals.
"""
from __future__ import annotations

#: The highest status a page may answer with and still count as answering. A
#: redirect is how a site moves a page; anything above, or no answer at all
#: (Playwright reports 0), is a page a visitor does not get.
PAGE_STATUS_LIMIT = 302

#: The requests whose failure leaves a visible hole in the page. A failed beacon
#: or API call is the page's own business and shows up, if it matters, as a
#: console error.
FAULT_ASSET_TYPES = ("image", "stylesheet", "script", "font")

#: Where an answered request starts to count as failed.
FAILED_STATUS_FROM = 400

#: The console message types that are errors. Playwright reports an uncaught
#: exception as a `pageerror` event rather than a console message, so a caller
#: that listens for it passes it as this type.
CONSOLE_ERROR_TYPES = ("error", "pageerror")


def page_answer_fails(status: int | None) -> bool:
    """A page that did not answer, or answered above the redirect range."""
    return not status or status > PAGE_STATUS_LIMIT


def asset_response_fails(resource_type: str | None, status: int | None) -> bool:
    """An image, stylesheet, script or font that answered with an error status, or never answered.

    None is a request the browser made that got no answer at all. The live browser
    check listens only to responses, so it never passes None; evidence captured
    elsewhere (a rig's browser records failed requests too) can.
    """
    return resource_type in FAULT_ASSET_TYPES and (status is None or status >= FAILED_STATUS_FROM)


def own_reference_is_broken(status: int) -> bool:
    """A reference to a page this estate serves: any 4xx or 5xx is a fault.

    External links are judged more leniently, in link_crawl, because their hosts
    answer scripts with statuses that say nothing about the link.
    """
    return status >= FAILED_STATUS_FROM

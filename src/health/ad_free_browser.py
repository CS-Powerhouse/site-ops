"""Every browser a health check opens on a site is opened here, so none of them can load an ad.

Loading a site's page in a check would otherwise fetch real ads. Google counts views made by automated tools as
invalid traffic, and the account that serves the ads is what pays for it.

Two layers, because each covers what the other cannot:
- each ad request is answered here with an empty file. The page still ASKS, so `page_audit.check_analytics` still
  sees whether a site requests ads; and because the answer is a clean one, the block never reads as a console
  error, a failed asset or a broken image on the site.
- the ad hosts do not resolve in the browser at all, which catches what the first layer never sees (a request a
  service worker makes).

`tests/unit/test_ad_free_browser.py` fails a browser launched anywhere else under `src/health/`.
"""
from __future__ import annotations

import base64
import re
from typing import Any

#: Domains that serve, measure or ask consent for ads, each with its subdomains.
#: `www.google.com` is left out: reCAPTCHA is served from there too.
AD_DOMAINS = (
    "googlesyndication.com",
    "doubleclick.net",
    "googleadservices.com",
    "googletagservices.com",
    "adservice.google.com",
    "fundingchoicesmessages.google.com",
    "adtrafficquality.google",
)

_AD_URL = re.compile(r"^https?://(?:[^/?#@]+\.)?(?:" + "|".join(map(re.escape, AD_DOMAINS)) + r")(?::\d+)?(?:[/?#]|$)", re.IGNORECASE)
#: One transparent pixel: an empty body would read as a broken image.
_PIXEL = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBTAA7")
_CONTENT_TYPES = {"script": "text/javascript", "document": "text/html", "stylesheet": "text/css"}


def is_ad_url(url: str) -> bool:
    """Whether a request goes to a host that serves, measures or asks consent for ads."""
    return bool(_AD_URL.match(url))


def launch_ad_free(chromium: Any) -> Any:
    """A headless Chromium that cannot reach the ad hosts. Open its pages through `new_ad_free_context`."""
    rules = ", ".join(f"MAP {pattern} ~NOTFOUND" for domain in AD_DOMAINS for pattern in (domain, f"*.{domain}"))
    return chromium.launch(headless=True, args=[f"--host-resolver-rules={rules}"])


def new_ad_free_context(browser: Any, **options: Any) -> Any:
    """`browser.new_context(**options)` in which every ad request gets an empty answer from here."""
    context = browser.new_context(**options)
    context.route(_AD_URL, _answer_with_nothing)
    return context


def _answer_with_nothing(route: Any) -> None:
    kind = route.request.resource_type
    route.fulfill(
        status=200,
        content_type="image/gif" if kind == "image" else _CONTENT_TYPES.get(kind, "text/plain"),
        body=_PIXEL if kind == "image" else "",
    )

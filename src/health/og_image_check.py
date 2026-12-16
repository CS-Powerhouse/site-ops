"""Whether the image a shared link pulls is actually there.

`page_audit.check_meta` already reads `og:image` off the loaded page and grades
a missing one as a notice. What nothing asked until now is whether the URL it
names **resolves** -- and that is the half that fails silently, because the
markup being right and the image being served are different facts. A tag
pointing at a moved or misspelled file looks perfect in the DOM and produces a
blank card everywhere the link is shared, where only the recipient sees it.

Found when one live site's `og:image` had been resolving to an
unrelated stock illustration with no branding, and it was noticed only because
somebody curled the page by hand.

**It fetches, and it does not download.** The verdict this records is the
answer to "would a scraper get an image here" -- a status code, a content type,
a size. The hub renders the live URL rather than a copy, deliberately: a
cached thumbnail that still looks right while the live URL 404s is a false green
of exactly the kind this estate keeps recording, and a second copy of a picture
that already exists on a public URL earns nothing.

**Three outcomes, not two.** `VERIFICATION.md` is emphatic that a check which
could not run must never render as one that passed *or* as one that failed, and
this runs against live third-party infrastructure over somebody else's network.
A request that times out is `skipped` with its reason, never `fail`: the site is
not at fault for our socket.

**A HEAD, falling back to a ranged GET.** Some hosts answer HEAD with 405 while
serving the file perfectly, so a HEAD-only check would report a healthy image as
broken. The fallback asks for the first kilobyte rather than the whole file --
enough to learn the status and the content type without pulling a megabyte of
image per site per check.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

import requests

from src.health.probe_settings import PROBE_TIMEOUTS
from src.logging.logger import logger

#: Generous: this is a third party's CDN, and a slow answer is not a fault.

#: Enough to see the headers. The body is discarded; nothing here reads pixels.
PROBE_BYTES = 1024

#: A scraper announces itself. Sending nothing invites a bot wall, which would
#: be reported as the site's fault rather than as ours.
USER_AGENT = "site-ops-health-check/1.0"

#: What a link preview will actually render. WebP and AVIF are accepted here
#: because the big scrapers now decode them -- but see SITE_BUILD.md's format-floor
#: rule: a consumer outside the site does not upgrade when the site does, and
#: an SVG is never rasterised by any of them.
RENDERABLE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp", "image/avif")

#: Served but never rendered in a link preview. Worth its own verdict rather
#: than a pass, because the fetch succeeds and the card is still empty.
UNRENDERABLE_TYPES = ("image/svg+xml",)


class OgImageProbe:
    """Fetches the URL a page's `og:image` names, and grades what came back.

    The session is passed in so a test can supply a fake; `AGENTS.md` fails any
    test that reaches off this machine, and a probe that could only be tested
    against a live site would not be tested.
    """

    def __init__(self, session: Any = None, timeout: int = PROBE_TIMEOUTS.quick) -> None:
        self._session = session or requests
        self._timeout = timeout

    def check(self, og_image_url: Optional[str]) -> Dict[str, Any]:
        """A verdict for one page's `og:image`, on the app's usual status ladder."""
        if not og_image_url:
            # Not skipped: `check_meta` already looked at the page and there was
            # no tag. That is a finding about the site, not a failure to look.
            return self._verdict("notice", og_image_url, reason="no og:image is declared")
        if not og_image_url.lower().startswith(("http://", "https://")):
            return self._verdict(
                "fail", og_image_url,
                reason="og:image is not an absolute http(s) URL, so no scraper can fetch it")

        response = self._fetch(og_image_url)
        if isinstance(response, str):
            return self._verdict("skipped", og_image_url, reason=response)

        status = getattr(response, "status_code", 0)
        content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        length = response.headers.get("Content-Length")
        try:
            size = int(length) if length is not None else None
        except (TypeError, ValueError):
            size = None

        if status >= 400:
            return self._verdict("fail", og_image_url, http_status=status, content_type=content_type,
                                 reason=f"the og:image URL answers {status}")
        if content_type in UNRENDERABLE_TYPES:
            return self._verdict("fail", og_image_url, http_status=status, content_type=content_type,
                                 reason=f"{content_type} is served but never rendered in a link preview")
        if content_type and not content_type.startswith("image/"):
            return self._verdict("fail", og_image_url, http_status=status, content_type=content_type,
                                 reason=f"the og:image URL serves {content_type}, not an image")
        if content_type and content_type not in RENDERABLE_TYPES:
            # An image, and not one of the formats a preview is known to decode.
            # A notice rather than a failure: this is a claim about somebody
            # else's scraper, which we cannot test from here, and SITE_BUILD.md's own
            # rule is that the question is what the worst renderer will do.
            return self._verdict("notice", og_image_url, http_status=status,
                                 content_type=content_type, bytes=size,
                                 reason=f"{content_type} is an uncommon share format; "
                                        "some link previews will not render it")
        if size == 0:
            return self._verdict("fail", og_image_url, http_status=status, content_type=content_type,
                                 reason="the og:image URL serves an empty file")
        return self._verdict("pass", og_image_url, http_status=status,
                             content_type=content_type, bytes=size)

    def _fetch(self, url: str):
        """The response, or a string saying why looking was not possible."""
        headers = {"User-Agent": USER_AGENT}
        try:
            response = self._session.head(url, timeout=self._timeout,
                                          allow_redirects=True, headers=headers)
            # 405 and 403 to a HEAD are the host refusing the method, not the
            # file being absent -- several CDNs do this, and treating it as a
            # 4xx would report a healthy image as broken.
            if getattr(response, "status_code", 0) in (403, 405, 501):
                raise _MethodRefused
            return response
        except _MethodRefused:
            pass
        except requests.RequestException as error:
            logger.debug(f"og:image HEAD failed for {url}: {error}")
        try:
            return self._session.get(
                url, timeout=self._timeout, allow_redirects=True, stream=True,
                headers={**headers, "Range": f"bytes=0-{PROBE_BYTES - 1}"})
        except requests.RequestException as error:
            return f"could not reach the og:image URL: {error}"

    @staticmethod
    def _verdict(status: str, url: Optional[str], reason: Optional[str] = None,
                 **extra: Any) -> Dict[str, Any]:
        """`status` is this check's verdict; the HTTP one travels as
        `http_status`. Two things called status in one dict is how a caller
        ends up reading the wrong one."""
        verdict: Dict[str, Any] = {"status": status, "url": url}
        if reason:
            verdict["reason"] = reason
        verdict.update(extra)
        return verdict


class _MethodRefused(Exception):
    """A HEAD the host declined to answer. Internal; never leaves this module."""


def check_og_image(og_image_url: Optional[str], session: Any = None) -> Dict[str, Any]:
    """Module-level entry point, matching `page_audit`'s shape."""
    return OgImageProbe(session=session).check(og_image_url)

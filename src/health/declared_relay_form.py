"""Whether a site's own repository declares a contact-form relay, read from its
local checkout rather than from anything deployed.

WHY THIS EXISTS. The form check finds its forms in
the manifest the last Stage published. When that manifest declares none it
answers `not_applicable`, which `check --check form` exits 0 for -- and
`deploy-site.sh` showed "Testing the contact form: Passed" for a site whose
repository has a `form.config.mjs` and whose form was never tested. The
repository is the statement of intent; the published manifest is only what
reached the server. When they disagree, "nothing to test" is a gap, not an
answer.

`form.config.mjs` at the repository root is the deploy tool's per-site relay
configuration (packages/form-relay's build-relay.mjs reads it); a site without
a relay has no such file.

It also names the booking calendar (`booking: { url: ... }`, which the relay
puts in its booking email), the after-form page (`thanksPath`) and the other
after-form pages that offer it (`booking.offeredOn`); the guarded-booking
check reads them (`booking()`), because the calendar address
must never be published as a plain link (11/22/2026: a bot harvested it).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from src.config import property_registry

RELAY_CONFIG_FILE = "form.config.mjs"

#: `siteKey: 'example-site',` -- the key the relay and the forms
#: package name the site's folders and rows by (UploadStore's KEY rule).
_SITE_KEY = re.compile(r"""\bsiteKey\s*:\s*['"]([a-z0-9][a-z0-9-]*)['"]""")
#: `booking: {` -- the opening of the booking object; its end is found by brace depth.
_BOOKING_OPEN = re.compile(r"""\bbooking\s*:\s*\{""")
_URL = re.compile(r"""\burl\s*:\s*['"]([^'"]+)['"]""")
_THANKS_PATH = re.compile(r"""\bthanksPath\s*:\s*['"]([^'"]+)['"]""")
_QUOTES = "'\"`"
#: `offeredOn: ['/thank-you/', '/subscribed/']` inside the booking object.
_OFFERED_ON_KEY = re.compile(r"""\bofferedOn\s*:""")
_OFFERED_ON = re.compile(r"""\bofferedOn\s*:\s*\[([^\]]*)\]""")
_QUOTED = re.compile(r"""['"]([^'"]+)['"]""")


class BookingDeclarationError(ValueError):
    """The checkout declares a booking object whose address or thanks page cannot be read."""


@dataclass(frozen=True)
class DeclaredBooking:
    """The booking calendar a site's form.config.mjs declares, and the page a visitor lands on after a form."""

    url: str
    thanks_path: str
    declared_in: Path
    #: `offeredOn`: the other after-form pages that offer the booking as a guarded link.
    offered_on: tuple[str, ...] = ()

    @property
    def guarded_paths(self) -> tuple[str, ...]:
        """Every page that must carry the guarded link: `thanksPath`, then `offeredOn`, without repeats."""
        return tuple(dict.fromkeys((self.thanks_path, *self.offered_on)))


class DeclaredRelayForm:
    """Finds the relay configuration a site's own checkout declares, and what it names."""

    def __init__(self, repo_dir_of: Callable[[str], Path | None] | None = None) -> None:
        self._repo_dir_of = repo_dir_of or property_registry.local_repo_dir

    def config_file(self, site_config: Mapping[str, Any]) -> Path | None:
        """The checkout's `form.config.mjs`, or None when the registry cannot
        place the checkout or the checkout declares no relay."""
        property_key = site_config.get("property_key")
        if not property_key:
            return None
        repo_dir = self._repo_dir_of(property_key)
        if repo_dir is None:
            return None
        candidate = Path(repo_dir) / RELAY_CONFIG_FILE
        return candidate if candidate.is_file() else None

    def site_key(self, site_config: Mapping[str, Any]) -> str | None:
        """The `siteKey` the checkout's form.config.mjs declares, or None when
        there is no such file or it names none."""
        config_file = self.config_file(site_config)
        if config_file is None:
            return None
        match = _SITE_KEY.search(config_file.read_text(encoding="utf-8", errors="replace"))
        return match.group(1) if match else None

    def is_placed(self, site_config: Mapping[str, Any]) -> bool:
        """Whether the registry can place this site's checkout at all, so "declares nothing" can be believed."""
        property_key = site_config.get("property_key")
        repo_dir = self._repo_dir_of(property_key) if property_key else None
        return repo_dir is not None and Path(repo_dir).is_dir()

    def booking(self, site_config: Mapping[str, Any]) -> DeclaredBooking | None:
        """The declared booking calendar, or None when there is no form.config.mjs or it has no `booking` object.

        Raises BookingDeclarationError when `booking` is there but its `url`,
        or the file's `thanksPath`, cannot be read: a declaration nobody can
        read is not the same answer as no declaration.
        """
        config_file = self.config_file(site_config)
        if config_file is None:
            return None
        text = _without_comments(config_file.read_text(encoding="utf-8", errors="replace"))
        opening = _BOOKING_OPEN.search(text)
        if opening is None:
            return None
        body = _object_body(text, opening.end())
        url = _URL.search(body)
        if url is None:
            raise BookingDeclarationError(f"{config_file} declares `booking` with no readable `url`")
        thanks = _THANKS_PATH.search(text)
        if thanks is None:
            raise BookingDeclarationError(f"{config_file} declares `booking` but no readable `thanksPath`")
        return DeclaredBooking(url.group(1), thanks.group(1), config_file, _offered_on(body, config_file))


def _offered_on(booking_body: str, config_file: Path) -> tuple[str, ...]:
    """The `offeredOn` paths, () when the key is absent; a key that is not a list of strings raises."""
    if _OFFERED_ON_KEY.search(booking_body) is None:
        return ()
    listed = _OFFERED_ON.search(booking_body)
    if listed is None:
        raise BookingDeclarationError(f"{config_file} declares `booking.offeredOn` but not as a readable list")
    leftover = _QUOTED.sub("", listed.group(1)).replace(",", "").strip()
    if leftover:
        raise BookingDeclarationError(f"{config_file}'s `booking.offeredOn` holds something other than quoted paths")
    return tuple(_QUOTED.findall(listed.group(1)))


def _without_comments(text: str) -> str:
    """The module's text with `/* */` and `//` comments blanked out, strings left alone.

    A commented-out `booking` block (one site's, waiting for a real calendar)
    is not a declaration, and `//` inside a quoted URL is not a comment.
    """
    out: list[str] = []
    quote, index = "", 0
    while index < len(text):
        char, pair = text[index], text[index:index + 2]
        if quote:
            out.append(char)
            if char == "\\" and index + 1 < len(text):
                out.append(text[index + 1])
                index += 1
            elif char == quote:
                quote = ""
        elif pair == "/*":
            end = text.find("*/", index + 2)
            index = len(text) if end == -1 else end + 2
            out.append(" ")
            continue
        elif pair == "//":
            end = text.find("\n", index)
            index = len(text) if end == -1 else end
            continue
        else:
            if char in _QUOTES:
                quote = char
            out.append(char)
        index += 1
    return "".join(out)


def _object_body(text: str, start: int) -> str:
    """The text of an object literal from just past its `{` to its matching `}`.

    Braces inside quoted or template strings are skipped -- the booking body is
    a template string full of `{greeting}` placeholders. An unclosed object
    returns the rest of the file.
    """
    depth, quote, index = 1, "", start
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in _QUOTES:
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index]
        index += 1
    return text[start:]

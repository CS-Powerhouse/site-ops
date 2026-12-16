"""Whether an update request takes a pre-update backup and runs health checks."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

_FLAG_NAMES = ("create_backup", "quality_checks", "bypass_checks")


class InvalidUpdateFlag(ValueError):
    """An update request carried a safety flag that is not true, false or null."""


@dataclass(frozen=True)
class UpdateSafetyFlags:
    """The two guards an update request may switch off.

    An explicit ``create_backup`` / ``quality_checks`` wins; where one is absent
    or null, the legacy ``bypass_checks`` decides it, and both default to on.
    Anything but a boolean is refused rather than coerced: ``bool("false")`` is
    True and ``bool(0)`` False, so coercing would guess at which way the caller
    meant a guard to go.
    """

    create_backup: bool
    quality_checks: bool

    @classmethod
    def from_request_body(cls, body: Mapping[str, Any]) -> UpdateSafetyFlags:
        for name in _FLAG_NAMES:
            value = body.get(name)
            if value is not None and not isinstance(value, bool):
                raise InvalidUpdateFlag(f"'{name}' must be true, false or null, not {value!r}.")
        guards_default = not body.get("bypass_checks", False)
        return cls(
            create_backup=cls._explicit_or(body.get("create_backup"), guards_default),
            quality_checks=cls._explicit_or(body.get("quality_checks"), guards_default),
        )

    @staticmethod
    def _explicit_or(value: bool | None, default: bool) -> bool:
        return default if value is None else value

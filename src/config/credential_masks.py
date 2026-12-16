"""The placeholders the dashboard shows instead of a stored secret.

A form sends a placeholder back unchanged to mean "keep the stored one", so
every reader that has to tell "kept" from "typed" compares against these.
"""
from __future__ import annotations

MASKED_PASSWORD = "●●●●●●●●"
MASKED_PRIVATE_KEY = "📄 [Stored Private Key]"


def is_kept_secret(value: str | None, placeholder: str) -> bool:
    """True when a submitted secret means "use the stored one": blank, or the placeholder itself."""
    return not value or value == placeholder

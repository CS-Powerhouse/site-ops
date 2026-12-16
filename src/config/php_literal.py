"""Writing a Python value into generated PHP source as a string literal."""

from __future__ import annotations


def php_quote(value: object) -> str:
    """Escape for a PHP single-quoted string: backslash and quote only."""
    return str(value).replace("\\", "\\\\").replace("'", "\\'")

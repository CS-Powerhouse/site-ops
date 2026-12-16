"""How a count reads to a person: `1 broken link`, `3 broken links`, never `1 broken link(s)`.

Every sentence Site Ops writes for a person that carries a count words it here, so the noun always
agrees with the number. The dashboard's copy of the rule is `frontend/src/utils/plural.js`.
"""

from __future__ import annotations


def noun(count: int | None, singular: str, plural: str | None = None) -> str:
    """`singular` when `count` is exactly one, else `plural` (default: `singular` + "s").

    An unknown count (None) reads as plural, the form that is true of "some".
    """
    return singular if count == 1 else (plural or f"{singular}s")


def counted(count: int | None, singular: str, plural: str | None = None) -> str:
    """`count` followed by its noun in the form that agrees with it: "1 page", "2 pages"."""
    return f"{count} {noun(count, singular, plural)}"

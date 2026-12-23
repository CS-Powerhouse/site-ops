"""What a check says about an exception: the line that names the fault, never the whole banner under it.

A library's message can run to a dozen lines (Playwright boxes its install advice in line-drawing characters),
and a check's error is shown whole on a site's card. The full text belongs in the log.
"""
from __future__ import annotations

MAX_ERROR_CHARS = 200


def first_line(error: Exception) -> str:
    """The first line of an exception's message, cut to a length a card can hold; empty when it has none."""
    return (str(error).strip().splitlines() or [""])[0][:MAX_ERROR_CHARS]

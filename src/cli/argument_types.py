"""argparse types that refuse a number a command cannot sensibly take, in words a newcomer can act on."""
from __future__ import annotations

import argparse
from collections.abc import Callable


def whole_number_from(minimum: int) -> Callable[[str], int]:
    """An argparse type for a whole number of at least `minimum`, or an error naming the floor."""

    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"'{text}' is not a whole number (try {minimum}).") from None
        if value < minimum:
            raise argparse.ArgumentTypeError(f"must be {minimum} or more, not {value}.")
        return value

    return parse


positive_int = whole_number_from(1)
non_negative_int = whole_number_from(0)

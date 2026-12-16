"""Which app.log entries a Logs-tab query keeps, and how many each level holds.

The Admin Logs tab filters by level with toggle chips (docs/DESIGN_SYSTEM.md,
"Filters"), so a query can name several levels at once, and each chip shows how
many entries it would add -- counted after the search term and before the level
filter, so a count never depends on which other chips are pressed.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class LogQuery:
    """A level set (empty means every level) and a case-insensitive search term."""

    levels: frozenset[str] = frozenset()
    search: str = ""

    @classmethod
    def from_args(cls, level: str, search: str) -> LogQuery:
        """Parse the route's `level` (a comma list, any case) and `query` arguments."""
        levels = frozenset(part.strip().upper() for part in level.split(",") if part.strip())
        return cls(levels=levels, search=search.strip().lower())

    def matches_search(self, entry: Mapping[str, str]) -> bool:
        return not self.search or self.search in entry["message"].lower()

    def matches(self, entry: Mapping[str, str]) -> bool:
        return (not self.levels or entry["level"] in self.levels) and self.matches_search(entry)

    def level_counts(self, entries: Iterable[Mapping[str, str]]) -> dict[str, int]:
        """Entries per level among those the search term keeps, ignoring the level set."""
        return dict(Counter(entry["level"] for entry in entries if self.matches_search(entry)))

"""Whether a site's `data/` folder is sealed in a way Apache can actually obey.

WHY THIS EXISTS. `data/` holds a site's database credentials, the IP-hash
pepper and the throttle stores, and it sits inside the web root. The deploy tool's
`install-htaccess.sh` seals it twice: a deny rule in `data/.htaccess`, and
owner-only modes on everything else. Apache runs as a different user from the
site, so the deny rule only applies if Apache can enter the folder (0711) and
read the rule (0644).

Until 11/22/2026 the folder was 0700 and the rule 0600. Apache could read
neither, so the rule never applied: `/data/` was refused only as a side effect
of the lock, and every probe of it -- Site Ops' own security probe, on all six
sites -- logged `[crit] Permission denied: AH00529 ... unable to check htaccess
file`. Nothing served over HTTP shows the difference, since both states refuse
the request; only the modes on the box do, so this reads them over SSH.

WHAT IT JUDGES, from one `ls -la` of the folder:

  1. the folder can be entered by Apache but not listed (`o+x`, not `o+r`);
  2. the deny rule is there and Apache can read it (`o+r`);
  3. nothing else in the folder is readable by anyone but the owner.

The listing is parsed here and judged as plain values, so the rules can be
tested without a server.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

#: The folders `install-htaccess.sh` seals, relative to the web root.
DATA_DIRS = ("data", "data.preview")

GUARD_NAME = ".htaccess"
SELF = "."
PARENT = ".."

#: `ls -la` fields before the name: mode, links, owner, group, size, and three
#: for the date. The name is everything after them.
_FIELDS_BEFORE_NAME = 8
_SYMLINK_ARROW = " -> "
_MODE_LENGTH = 10

# Positions in a mode string such as `drwx--x--x`.
_GROUP_READ, _OTHER_READ, _OTHER_EXECUTE = 4, 7, 9


@dataclass(frozen=True)
class ListingEntry:
    """One line of `ls -la`: the entry's name and its mode string."""

    mode: str
    name: str

    @classmethod
    def parse(cls, line: str) -> ListingEntry | None:
        """The entry a listing line describes, or None for `total N` and blank lines."""
        fields = line.split(None, _FIELDS_BEFORE_NAME)
        if len(fields) <= _FIELDS_BEFORE_NAME or len(fields[0]) < _MODE_LENGTH:
            return None
        name = fields[_FIELDS_BEFORE_NAME].split(_SYMLINK_ARROW, 1)[0]
        return cls(mode=fields[0], name=name)

    @property
    def others_can_read(self) -> bool:
        return self.mode[_OTHER_READ] == "r"

    @property
    def others_can_enter(self) -> bool:
        # `t` is execute plus the sticky bit; `T` is the sticky bit alone.
        return self.mode[_OTHER_EXECUTE] in ("x", "t")

    @property
    def readable_beyond_owner(self) -> bool:
        return self.mode[_GROUP_READ] == "r" or self.others_can_read


class DataGuardListing:
    """The problems with one sealed folder's seal, judged from its `ls -la` listing."""

    def __init__(self, folder: str, listing: str) -> None:
        self.folder = folder
        entries = (ListingEntry.parse(line) for line in listing.splitlines())
        self._by_name = {e.name: e for e in entries if e is not None}

    @property
    def is_readable(self) -> bool:
        """Whether the listing included the folder itself, without which nothing can be judged."""
        return SELF in self._by_name

    def problems(self) -> List[str]:
        """Each way the seal falls short, in words; empty when it is sound."""
        return [*self._folder_problems(), *self._guard_problems(), *self._exposure_problems()]

    def _folder_problems(self) -> List[str]:
        own = self._by_name.get(SELF)
        if own is None:
            return []
        found = []
        if not own.others_can_enter:
            found.append(f"{self.folder}/ is {own.mode}, so Apache cannot read its deny rule and logs a "
                         "critical error on every request for it; it should be drwx--x--x")
        if own.others_can_read:
            found.append(f"{self.folder}/ is {own.mode}, so it can be listed; it should be drwx--x--x")
        return found

    def _guard_problems(self) -> List[str]:
        guard = self._by_name.get(GUARD_NAME)
        if guard is None:
            return [f"{self.folder}/ has no {GUARD_NAME} deny rule"]
        if not guard.others_can_read:
            return [f"{self.folder}/{GUARD_NAME} is {guard.mode}, so Apache cannot read it and the "
                    "deny rule never applies; it should be -rw-r--r--"]
        return []

    def _exposure_problems(self) -> List[str]:
        exposed = sorted(name for name, entry in self._by_name.items()
                         if name not in (SELF, PARENT, GUARD_NAME) and entry.readable_beyond_owner)
        if not exposed:
            return []
        return [f"readable by more than the site's own user in {self.folder}/: " + ", ".join(exposed)]

"""Whether every package a requirements file names is installed, before anything else is imported.

`run.bat` asks this before it starts the app, so it reads the same list
`pip install -r` would rather than a copy of it typed into the batch file
(three such copies had fallen behind the real list). Standard library only:
it runs when the app's own dependencies may be missing.

    python -m src.config.requirements_check requirements.txt

Exit 0 when every named package is installed, 1 naming the missing ones, 2
when the file cannot be read.
"""
from __future__ import annotations

import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

#: A requirement's distribution name: what comes before a version, extra, marker or `@ url`.
_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_INCLUDE = re.compile(r"^\s*-r\s+(\S+)")


class RequirementsUnreadable(Exception):
    """A requirements file, or one it includes, could not be read."""


@dataclass(frozen=True)
class RequirementsFile:
    """The distribution names one requirements file asks for, following `-r` includes."""

    path: Path

    def names(self) -> list[str]:
        return self._names_in(self.path, seen=set())

    def _names_in(self, path: Path, seen: set[Path]) -> list[str]:
        resolved = path.resolve()
        if resolved in seen:
            return []
        seen.add(resolved)
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as failure:
            raise RequirementsUnreadable(f"{path}: {failure.strerror or failure}") from failure
        names: list[str] = []
        for raw in lines:
            line = raw.split(" #", 1)[0].strip()
            if not line or line.startswith("#"):
                continue
            include = _INCLUDE.match(line)
            if include:
                names += self._names_in(path.parent / include.group(1), seen)
                continue
            if line.startswith("-") or "://" in line.split("@", 1)[0]:
                continue  # an option, or a bare URL with no name to look up
            match = _NAME.match(line)
            if match:
                names.append(match.group(1))
        return names


def _is_installed(name: str) -> bool:
    try:
        metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return False
    return True


@dataclass(frozen=True)
class RequirementsCheck:
    """Which of a requirements file's packages this Python lacks."""

    requirements: RequirementsFile
    is_installed: Callable[[str], bool] = _is_installed

    def missing(self) -> list[str]:
        return [name for name in self.requirements.names() if not self.is_installed(name)]


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m src.config.requirements_check <requirements file>", file=sys.stderr)
        return 2
    try:
        missing = RequirementsCheck(RequirementsFile(Path(args[0]))).missing()
    except RequirementsUnreadable as failure:
        print(f"Cannot read the requirements: {failure}", file=sys.stderr)
        return 2
    if missing:
        print(f"Not installed: {', '.join(missing)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

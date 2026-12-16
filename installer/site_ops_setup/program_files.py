"""Putting a release's files into an installation without touching the person's data."""
from __future__ import annotations

import shutil
from pathlib import Path

from site_ops_setup.layout import DATA_FOLDERS, RUN_FOLDER, SHIPPED_EXAMPLE_SUFFIX

#: Never copied out of a release folder: a virtual environment, history, caches, and the installer's own scratch.
_NEVER_COPIED = {"venv", ".venv", ".git", "__pycache__", "node_modules", RUN_FOLDER, ".staging"}
#: Top-level names in an installation that are not the release's and are never removed as "stale".
_KEPT = {*DATA_FOLDERS, RUN_FOLDER, "venv", ".staging"}
STAGING = ".staging"


class ProgramFiles:
    """Replaces the program's files with a release's and leaves `config/`, `logs/`, `screenshots/` and `backups/` alone.

    The new files are copied beside the old ones first and swapped in only when the copy
    is whole, so an upgrade that fails halfway leaves the working installation as it was.
    Inside the data folders only files named `*.example` are refreshed.
    """

    def __init__(self, source: Path, target: Path) -> None:
        self._source = source.resolve()
        self._target = target.resolve()

    @property
    def is_in_place(self) -> bool:
        """The release folder is the installation itself: there is nothing to copy."""
        return self._source == self._target

    def install(self) -> list[str]:
        """Copy the release in; return the top-level names now in place."""
        if self.is_in_place:
            return []
        stage = self._target / STAGING
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        try:
            names = self._copy_release_into(stage)
            self._swap_in(stage, names)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        self._remove_stale(set(names))
        return sorted(names)

    def _copy_release_into(self, stage: Path) -> list[str]:
        names = []
        for entry in sorted(self._source.iterdir()):
            if entry.name in _NEVER_COPIED or _is_installer_entry_point(entry):
                continue
            if entry.name in DATA_FOLDERS:
                self._copy_examples(entry, stage / entry.name)
            elif entry.is_dir():
                shutil.copytree(entry, stage / entry.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            else:
                shutil.copy2(entry, stage / entry.name)
            names.append(entry.name)
        return names

    def _copy_examples(self, folder: Path, into: Path) -> None:
        for example in folder.rglob(f"*{SHIPPED_EXAMPLE_SUFFIX}"):
            destination = into / example.relative_to(folder)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(example, destination)

    def _swap_in(self, stage: Path, names: list[str]) -> None:
        for name in names:
            staged = stage / name
            if not staged.exists():
                continue
            if name in DATA_FOLDERS:
                self._merge_examples(staged, self._target / name)
                continue
            self._replace(staged, self._target / name)

    def _replace(self, staged: Path, live: Path) -> None:
        """Put `staged` where `live` is; if that fails the old one is put back, never left half-replaced."""
        aside = live.with_name(f"{live.name}.replaced")
        _remove(aside)
        had_old = live.exists() or live.is_symlink()
        if had_old:
            live.rename(aside)
        try:
            shutil.move(str(staged), live)
        except BaseException:
            _remove(live)
            if had_old:
                aside.rename(live)
            raise
        _remove(aside)

    def _merge_examples(self, staged: Path, live: Path) -> None:
        for example in staged.rglob(f"*{SHIPPED_EXAMPLE_SUFFIX}"):
            destination = live / example.relative_to(staged)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(example, destination)

    def _remove_stale(self, shipped: set[str]) -> None:
        """Remove what an earlier release put here and this one no longer ships."""
        for entry in self._target.iterdir():
            if entry.name not in shipped and entry.name not in _KEPT and not _is_generated(entry):
                _remove(entry)


def _is_installer_entry_point(entry: Path) -> bool:
    """The double-click files sit beside the release, not inside an installation."""
    return entry.is_file() and (entry.suffix in (".cmd", ".sh") and entry.name.lower().startswith(("install", "uninstall")))


def _is_generated(entry: Path) -> bool:
    """Start, Stop and Uninstall launchers the installer wrote into the installation."""
    return entry.is_file() and entry.name.lower().startswith(("start ", "stop ", "uninstall "))


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()

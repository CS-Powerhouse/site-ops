"""Which working tree a checkout belongs to, read off disk rather than by running git.

Used by `src/api/background_lease.py`, which lets only the main tree's backend
run the schedulers. Read from files, because subprocesses belong in
`src/execution/`.
"""
from __future__ import annotations

import os
from pathlib import Path


def main_tree_root(project_root: Path) -> Path:
    """The main working tree this checkout belongs to.

    A linked worktree's `.git` is a file (`gitdir: <main>/.git/worktrees/<n>`),
    and that directory's `commondir` names the shared `.git`, whose parent is
    the main tree. A checkout with a `.git` directory, or none at all, is its
    own main tree.
    """
    dot_git = project_root / ".git"
    if not dot_git.is_file():
        return project_root
    text = dot_git.read_text(encoding="utf-8").strip()
    if not text.startswith("gitdir:"):
        return project_root
    gitdir = Path(text[len("gitdir:"):].strip())
    if not gitdir.is_absolute():
        gitdir = project_root / gitdir
    commondir_file = gitdir / "commondir"
    common = gitdir
    if commondir_file.is_file():
        common = gitdir / commondir_file.read_text(encoding="utf-8").strip()
    return Path(os.path.abspath(common)).parent

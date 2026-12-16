"""Which branch and commit a checkout is on, read off disk instead of by running git.

`git rev-parse HEAD` gives the same answer, but starting a process is the
expensive part, above all on Windows: one app measured 5.3 s of a 7.7 s import
spent on that one call just to print its commit on a health page, and a scan of
21 repositories took 1.44 s by process against 0.005 s reading the files. `HEAD`, the loose refs and `packed-refs` are fixed
plumbing, not porcelain output that a git release might reformat.

**Nothing here raises for a folder that is not a checkout.** Unlike the
published files this package reads, "no git here" is an ordinary answer (an
unpacked release, a copied folder), so every lookup returns None and the caller
decides what that means. A repository that keeps refs some other way
(reftable) also reads as None, which is the safe direction: the caller falls
back to whatever it did before it knew the commit.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_BRANCH_PREFIX = "refs/heads/"


@dataclass(frozen=True)
class GitCheckout:
    """One working tree's git state, read from its `.git` directory or file."""

    path: Path

    @property
    def git_dir(self) -> Path | None:
        """The real git directory, following a linked worktree's `.git` *file*.

        A worktree has a file holding `gitdir: <path>` where a repository has a
        directory. Git writes that path absolute by default and relative under
        `worktree.useRelativePaths` (2.48+); a relative one is anchored to the
        file that carried it, not the process's working directory.
        """
        marker = Path(self.path) / ".git"
        try:
            if marker.is_dir():
                return marker
            if not marker.is_file():
                return None
            text = marker.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
        _, _, target = text.partition("gitdir:")
        target = target.strip()
        if not target:
            return None
        resolved = Path(target)
        return resolved if resolved.is_absolute() else marker.parent / resolved

    @property
    def branch(self) -> str | None:
        """The checked-out branch's short name; None when detached or not a checkout."""
        head = self._head()
        if head is None or not head.startswith("ref:"):
            return None
        ref = head[len("ref:"):].strip()
        return ref[len(_BRANCH_PREFIX):] if ref.startswith(_BRANCH_PREFIX) else None

    @property
    def head_commit(self) -> str | None:
        """The full sha `HEAD` points at, whether on a branch or detached."""
        head = self._head()
        if not head:
            return None
        if head.startswith("ref:"):
            return self.commit_of(head[len("ref:"):].strip())
        return head

    def commit_of(self, ref: str) -> str | None:
        """The sha a full ref names (`refs/heads/main`, `refs/remotes/origin/main`).

        Reads the loose ref, then `packed-refs`. Refs live in the main
        repository's git directory, which a linked worktree names in its
        `commondir` file.
        """
        git_dir = self.git_dir
        if git_dir is None:
            return None
        try:
            common = git_dir
            marker = git_dir / "commondir"
            if marker.is_file():
                common = git_dir / marker.read_text(encoding="utf-8").strip()
            loose = common / ref
            if loose.is_file():
                return loose.read_text(encoding="utf-8").strip() or None
            packed = (common / "packed-refs").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        for line in packed.splitlines():
            sha, _, name = line.partition(" ")
            if name.strip() == ref:
                return sha
        return None

    def _head(self) -> str | None:
        git_dir = self.git_dir
        if git_dir is None:
            return None
        try:
            return (git_dir / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None


def head_commit(path: Path | str) -> str | None:
    """The commit the checkout at `path` is on, or None when it cannot be read off disk."""
    return GitCheckout(Path(path)).head_commit

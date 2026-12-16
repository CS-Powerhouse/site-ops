"""Reads a server's files over a read-only executor, trying a failed round trip once more unless the file is absent."""

from __future__ import annotations

from typing import Any, Optional, Tuple


def is_absent(result: Any) -> bool:
    """Whether a failed remote command failed because its file is not there."""
    return "no such file" in (getattr(result, "stderr", "") or "").lower()


class RemoteFileReader:
    """Whole-file reads and retried commands for the server health sub-checks."""

    def __init__(self, executor: Any) -> None:
        self._executor = executor

    def read_whole_file(self, path: str) -> Optional[str]:
        """A remote file's whole text, or None if it is absent or cannot be read."""
        return self.fetch(path)[0]

    def fetch(self, path: str) -> Tuple[Optional[str], bool]:
        """(text, missing): the file's whole text, or None with whether that is
        because the file is not there (an answer) rather than a read that failed
        (a gap).

        Two round trips rather than one so this stays inside the read-only
        executor's existing `tail -n `/`wc -l ` allow-list instead of adding
        `cat` to it: `wc -l` first for the real line count, since a
        pretty-printed manifest can run to thousands of lines, and a `tail -n`
        short of the whole file would silently drop whatever came before the
        cut. A round trip that fails for any reason but absence is tried once
        more: on 11/11/2026 single dropped reads, in two sweeps, turned files a
        deploy or installer had recorded into CRITICAL stray PHP.
        """
        count = self.execute_retrying(f"wc -l {path}")
        if not count.success:
            return None, is_absent(count)
        try:
            lines = int((count.stdout or "").split()[0])
        except (ValueError, IndexError):
            return None, False
        if lines <= 0:
            return None, False
        content = self.execute_retrying(f"tail -n {lines} {path}")
        return (content.stdout, False) if content.success else (None, False)

    def execute_retrying(self, command: str) -> Any:
        """The command's result, run a second time when the first failed for
        any reason but the file being absent."""
        result = self._executor.execute(command)
        if result.success or is_absent(result):
            return result
        return self._executor.execute(command)

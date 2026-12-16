"""Writing a file whole, so a reader never sees half of it.

The text goes to a file of its own beside the target, is flushed to disk, and is
renamed into place with one `os.replace`; a reader sees the old file or the new
one, and a crash leaves the old one. Three details are what hand-written copies of this usually get wrong:

- **A partial name per write.** A shared `<name>.tmp` let two writers of the
  same file replace each other's half-written temp.
- **A rename Windows refuses is tried again.** Windows will not rename over a
  file another process has open. Measured with a
  reader polling the target, 205 of 300 renames were refused at first, the
  longest for 6.9 s; half a second of retries is not enough, so the default waits about ten and a half seconds in all, and a
  caller on a request path passes a shorter `delays`.
- **The data reaches disk before the rename.** Without the fsync a hard stop
  can commit the rename first and leave an empty file where a whole one was.

Text, JSON and bytes take the same path. The byte write keeps a file exactly as
given, for a caller that rewrites a file it read without decoding it (a log that
holds a line which is not UTF-8). It writes only the path its caller names.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

#: Seconds waited between tries when Windows refuses the rename. Matches the JS twin.
RETRY_DELAYS_SECONDS: tuple[float, ...] = (0.05, 0.1, 0.2, 0.4, 0.8, *([1.0] * 9))


class AtomicFile:
    """One file, replaced whole on every write.

    `replace` and `sleep` are injectable so a test can refuse the rename on cue
    without waiting. A failed write removes its partial file and raises: the
    last `PermissionError` once every retry was refused, any other `OSError` at once.
    """

    def __init__(
        self,
        path: Path | str,
        *,
        delays: tuple[float, ...] = RETRY_DELAYS_SECONDS,
        replace: Callable[[Path, Path], object] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._path = Path(path)
        self._delays = delays
        self._replace = replace
        self._sleep = sleep

    @property
    def path(self) -> Path:
        return self._path

    def write_text(self, text: str, *, newline: str | None = None) -> None:
        """Replace the file with `text` (UTF-8), creating its folder if needed."""
        self._write(lambda handle: os.fdopen(handle, "w", encoding="utf-8", newline=newline), text)

    def write_bytes(self, data: bytes) -> None:
        """Replace the file with `data` exactly as given, creating its folder if needed."""
        self._write(lambda handle: os.fdopen(handle, "wb"), data)

    def write_json(self, document: Any, *, indent: int | None = 2) -> None:
        """Replace the file with `document` as JSON, non-ASCII kept as written, ending in a newline."""
        self.write_text(json.dumps(document, indent=indent, ensure_ascii=False) + "\n")

    def _write(self, open_partial: Callable[[int], IO[Any]], content: str | bytes) -> None:
        """Write `content` to a partial of this write's own, flush it to disk, rename it into place."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=self._path.parent, prefix=f"{self._path.name}.", suffix=".partial")
        partial = Path(name)
        try:
            with open_partial(handle) as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            self._replace_retrying(partial)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise

    def _replace_retrying(self, partial: Path) -> None:
        replace = self._replace or os.replace  # looked up per call, so a test can patch os.replace
        for delay in self._delays:
            try:
                replace(partial, self._path)
                return
            except PermissionError:
                self._sleep(delay)
        replace(partial, self._path)


def write_text(path: Path | str, text: str, **options: Any) -> None:
    """`AtomicFile(path).write_text(text)`; keyword options go to `AtomicFile`, except `newline`."""
    newline = options.pop("newline", None)
    AtomicFile(path, **options).write_text(text, newline=newline)


def write_json(path: Path | str, document: Any, **options: Any) -> None:
    """`AtomicFile(path).write_json(document)`; keyword options go to `AtomicFile`, except `indent`."""
    indent = options.pop("indent", 2)
    AtomicFile(path, **options).write_json(document, indent=indent)


def write_bytes(path: Path | str, data: bytes, **options: Any) -> None:
    """`AtomicFile(path).write_bytes(data)`; keyword options go to `AtomicFile`."""
    AtomicFile(path, **options).write_bytes(data)

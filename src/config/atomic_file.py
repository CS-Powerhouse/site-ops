"""Replace a file's contents so no reader ever sees it half written.

Opening a file with "w" truncates it first, so a reader landing mid-write --
a deploy's `check` beside the sweep -- read an empty file and got the empty
default. Everything is written to a temporary beside the target and renamed
over it instead.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import IO, Any, Callable

_REPLACE_ATTEMPTS = 10
_REPLACE_RETRY_SECONDS = 0.05


def write_text_atomically(target: Path, text: str) -> None:
    """Write `text` to `target` through a temporary file and a rename.

    Text mode, so line endings are the platform's, exactly as an ordinary
    write would leave them.
    """
    _write_atomically(target, lambda handle: handle.write(text), mode="w", encoding="utf-8")


def write_bytes_atomically(target: Path, data: bytes) -> None:
    """Write `data` to `target`, byte for byte, through a temporary file and a rename."""
    _write_atomically(target, lambda handle: handle.write(data), mode="wb", encoding=None)


def _write_atomically(target: Path, write: Callable[[IO[Any]], Any], mode: str, encoding: str | None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=f".{target.stem}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, mode, encoding=encoding) as handle:
            write(handle)
            # Flushed to disk before the rename: a rename that lands without the
            # data leaves an empty file after a power cut.
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(tmp_path, target)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def _replace_with_retry(source: str, target: Path) -> None:
    """os.replace, retried briefly: on Windows it is refused while another
    process holds the target open for its own (short) read."""
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_RETRY_SECONDS)

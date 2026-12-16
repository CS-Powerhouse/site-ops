"""The state every check keeps between runs -- the document formerly called admin_data.json.

Two stores hold it, with one contract (`AdminStateStore`): the `site_ops.admin_state`
table in production, and a JSON file for the test suite and fixture runs.

THE CONTRACT. `load()` returns the whole document as a dict, one key per
section. `save(document)` makes the stored document equal to it. `locked()`
holds the store's writer lock for its block; a `load()` and `save()` made
inside it, on the same thread, see and change the store with no other writer
in between. That is what `src/config/admin_data_updates.py` builds
update_admin_data on, and why a mutator there can never lose another writer's
change. Nothing else should call `save()` on a copy it loaded itself.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol

from filelock import FileLock
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Connection, Engine

from src.config.atomic_file import write_text_atomically
from src.site_data.tables import admin_state
from src.site_data.transactions import locked_transaction, read_connection

AdminDocument = dict[str, Any]

#: Long enough for any writer's load-change-save (milliseconds), short enough
#: that a process stuck holding the file lock surfaces as an error, not a hang.
FILE_LOCK_TIMEOUT_SECONDS = 30

#: The advisory lock every writer of `site_ops.admin_state` takes.
ADMIN_STATE_LOCK = "site_ops.admin_state"

#: What an absent or empty file has always read as.
EMPTY_FILE_DOCUMENT: AdminDocument = {"admin_notes": "", "global_settings": {}}


class AdminStateStore(Protocol):
    """Loads and saves the admin state document; see the module docstring for the contract."""

    def load(self) -> AdminDocument: ...

    def save(self, document: AdminDocument) -> None: ...

    def locked(self) -> Any: ...


class JsonFileAdminStateStore:
    """The admin state document as one JSON file, guarded by a lock file beside it."""

    def __init__(self, path: Path, lock_timeout: float = FILE_LOCK_TIMEOUT_SECONDS) -> None:
        self._path = path
        self._lock = FileLock(f"{path}.lock", timeout=lock_timeout)

    def load(self) -> AdminDocument:
        if not self._path.exists():
            return dict(EMPTY_FILE_DOCUMENT)
        content = self._path.read_text(encoding="utf-8").strip()
        if not content:
            return dict(EMPTY_FILE_DOCUMENT)
        try:
            return json.loads(content) or {}
        except ValueError as exc:
            raise ValueError(f"Failed to parse JSON admin file: {exc}") from exc

    def save(self, document: AdminDocument) -> None:
        """Atomically: a reader that once caught the file half written got the
        empty default, and its next save wiped every site's state (atomic_file.py)."""
        write_text_atomically(self._path, json.dumps(document, indent=2, ensure_ascii=False))

    @contextmanager
    def locked(self) -> Iterator[None]:
        os.makedirs(self._path.parent, exist_ok=True)
        with self._lock:
            yield


class PostgresAdminStateStore:
    """The admin state document as `site_ops.admin_state`, one row per section."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._held = threading.local()

    def load(self) -> AdminDocument:
        connection = self._held_connection()
        if connection is not None:
            return self._read(connection)
        with read_connection(self._engine) as connection:
            return self._read(connection)

    def save(self, document: AdminDocument) -> None:
        connection = self._held_connection()
        if connection is not None:
            self._write(connection, document)
            return
        with locked_transaction(self._engine, ADMIN_STATE_LOCK) as connection:
            self._write(connection, document)

    @contextmanager
    def locked(self) -> Iterator[None]:
        """One transaction for the block: committed when it ends, rolled back if it raises."""
        with locked_transaction(self._engine, ADMIN_STATE_LOCK) as connection:
            self._held.connection = connection
            try:
                yield
            finally:
                self._held.connection = None

    def _held_connection(self) -> Connection | None:
        return getattr(self._held, "connection", None)

    @staticmethod
    def _read(connection: Connection) -> AdminDocument:
        rows = connection.execute(select(admin_state.c.section, admin_state.c.body).order_by(admin_state.c.id))
        return {section: body for section, body in rows}

    @staticmethod
    def _write(connection: Connection, document: AdminDocument) -> None:
        """Write only the sections that differ, and remove the ones the document dropped."""
        if not isinstance(document, dict) or not all(isinstance(key, str) for key in document):
            raise ValueError("the admin state document must be an object with string keys")
        stored = {section: (row_id, body) for row_id, section, body in connection.execute(
            select(admin_state.c.id, admin_state.c.section, admin_state.c.body))}
        for section, body in document.items():
            if section not in stored:
                connection.execute(insert(admin_state).values(section=section, body=body))
            elif stored[section][1] != body:
                connection.execute(update(admin_state).where(admin_state.c.id == stored[section][0])
                                   .values(body=body, updated_at=func.now()))
        dropped = [row_id for section, (row_id, _) in stored.items() if section not in document]
        if dropped:
            connection.execute(delete(admin_state).where(admin_state.c.id.in_(dropped)))

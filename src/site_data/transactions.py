"""One way the Postgres stores open a write: a transaction holding a named lock, with a database outage named as such.

Each store serializes its own writers with `pg_advisory_xact_lock`, which the
server releases at commit or rollback, so a crashed writer can never leave a
lock behind the way a stale lock file could. The lock name is hashed by the
server (`hashtext`), so it stays distinct from every other application's
advisory locks on the shared server without a registry of numbers.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError, OperationalError


class SiteDataUnavailable(RuntimeError):
    """Site Ops' data could not be read or written because its database could not be reached."""


@contextmanager
def database_outage_named() -> Iterator[None]:
    """Re-raise a connection failure as SiteDataUnavailable, keeping the cause.

    Anything else -- a constraint violation, a caller's own exception -- passes
    through unchanged: those are not outages, and naming them one would hide them.
    """
    try:
        yield
    except OperationalError as exc:
        raise SiteDataUnavailable(f"Site Ops' database is unreachable: {exc}") from exc
    except DBAPIError as exc:
        if exc.connection_invalidated:
            raise SiteDataUnavailable(f"Site Ops' database connection was lost: {exc}") from exc
        raise


@contextmanager
def locked_transaction(engine: Engine, lock_name: str) -> Iterator[Connection]:
    """A transaction that holds `lock_name` until it commits or rolls back.

    SQLite (the stores' tests) has no advisory locks and one writer at a time
    anyway, so the lock is taken only on Postgres.
    """
    with database_outage_named(), engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(select(func.pg_advisory_xact_lock(func.hashtext(lock_name))))
        yield connection


@contextmanager
def read_connection(engine: Engine) -> Iterator[Connection]:
    """A connection for reads, with an outage named as such."""
    with database_outage_named(), engine.connect() as connection:
        yield connection

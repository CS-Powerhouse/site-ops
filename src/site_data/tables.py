"""Site Ops' own data tables in the `site_ops` schema, defined once for building queries.

They describe the schema; they do not own it. The schema is
`database/site_ops_migrations/20261004_site_data.sql`, applied by
`manage.py db-migrate`. On their own `MetaData`, so nothing else in this app
can create or drop them. The SQLite variants exist only so the stores' tests
can build these tables in memory; production is Postgres.
"""
from __future__ import annotations

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    MetaData,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

SCHEMA = "site_ops"

metadata = MetaData(schema=SCHEMA)

_ID = BigInteger().with_variant(Integer, "sqlite")
_DOCUMENT = JSONB().with_variant(JSON(), "sqlite")

sites = Table(
    "sites",
    metadata,
    Column("id", _ID, Identity(always=True), primary_key=True),
    Column("site_key", Text, nullable=False, unique=True),
    Column("property_key", Text),
    Column("settings", _DOCUMENT, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

site_revisions = Table(
    "site_revisions",
    metadata,
    Column("id", _ID, Identity(always=True), primary_key=True),
    Column("site_key", Text, nullable=False),
    Column("property_key", Text),
    Column("change", Text, nullable=False),
    Column("settings", _DOCUMENT),
    Column("changed_by", Text, nullable=False),
    Column("changed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

site_state = Table(
    "site_state",
    metadata,
    Column("site_id", _ID, ForeignKey(sites.c.id, ondelete="CASCADE"), primary_key=True),
    Column("state", _DOCUMENT, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

admin_state = Table(
    "admin_state",
    metadata,
    Column("id", _ID, Identity(always=True), primary_key=True),
    Column("section", Text, nullable=False, unique=True),
    Column("body", _DOCUMENT, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

discovery_scans = Table(
    "discovery_scans",
    metadata,
    Column("id", _ID, Identity(always=True), primary_key=True),
    Column("scan_key", Text, nullable=False, unique=True),
    Column("ssh_user", Text),
    Column("ssh_host", Text),
    Column("credential_profile", Text),
    Column("baseline_site_name", Text),
    Column("last_scanned", Text),
    Column("discovered", _DOCUMENT, nullable=False),
)

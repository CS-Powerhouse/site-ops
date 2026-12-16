"""Where Site Ops keeps what it holds: its site list, each check's state, and the discovery cache.

In production every store here is the `site_ops` schema on the shared Postgres
server (DATABASE.md, "App data lives in the database"). The
file-backed stores remain for the test suite and for running against fixture
files; `backend.py` decides which a process uses.
"""

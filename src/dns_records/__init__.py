"""DNS records managed through DreamHost's API.

records.py   what a record is, and when a wanted one counts as already present
presets.py   which records a domain needs for a purpose (Brevo sending), or a file of them
planner.py   compares wanted against what DreamHost holds: add, present, or left alone
dreamhost.py the API client; the only module that holds the key

Additive only, by construction: nothing here can edit or remove a record. The
health-side question -- do SPF, DKIM and DMARC resolve in public DNS -- is
src/health/mail_auth_check.py, which needs no key at all.
"""

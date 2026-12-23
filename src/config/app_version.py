"""The version of Site Ops, in one place.

`manage.py --version`, the dashboard footer and the issue template's "find your
version" line all read this. The release's CHANGELOG.md heads its newest entry
with the same number (`tests/unit/test_app_version.py` fails when they differ).
"""
from __future__ import annotations

#: The released version. Early preview: 0.x means anything may still change.
APP_VERSION = "0.1.3"

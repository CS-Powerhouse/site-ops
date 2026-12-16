"""The result a server health sub-check returns when it could not reach a verdict."""

from __future__ import annotations

from typing import Any, Dict

#: A remote command failed for a reason other than its file being absent.
COMMAND_FAILED = "command_failed"


def unresolved(name: str, code: str, detail: str) -> Dict[str, Any]:
    """A sub-check that could not answer, with a reason code a caller can match on."""
    return {"name": name, "status": "unresolved", "reason_code": code, "detail": detail}

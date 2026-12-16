"""Code only the estate edition runs, reached by name so the public edition never imports it.

An edition's adapter table (`src/cli/verb_editions.py`, `src/api/background_jobs.py`,
`src/health/scheduler.py`) lists an `EstateHook` where the estate runs more
than the public edition. The hook imports its module only when it is called,
so a static walk of the public edition's imports
(`src/public_export/import_closure.py`) never reaches that module, and the
public export leaves it out (`docs/active/public-edition.md`, Phase 4).
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EstateHook:
    """One function in an estate-only module, named rather than imported."""

    module: str
    function: str

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return getattr(importlib.import_module(self.module), self.function)(*args, **kwargs)

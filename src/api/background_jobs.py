"""Which background jobs a backend that holds the lease starts, by edition.

`runserver` starts these once it holds the background-work lease
(`src/api/background_lease.py`). Every edition runs the log cleanup, the
standing health sweep and the key-page check. The estate edition also runs the
jobs in `estate_jobs.py`: this machine's line monitor and the crawler census
(both stored in the estate's shared Postgres), the portal service's retention,
the order reconciliation for the estate's own checkout package, and the restart
onto new commits (which needs a git checkout; an exported tree has none).
Until 11/26/2026 the public edition started all of them too, each failing or
finding nothing on a buyer's machine (`docs/active/public-edition.md`, Phase 4).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any

from src.config.edition import Edition
from src.config.estate_hook import EstateHook


def start_shared_jobs(debug: bool) -> None:
    """The jobs every edition runs."""
    # Imported here, as runserver does: src.api.app is the server itself.
    from src.api import app
    from src.health.key_page_scheduler import backend_key_page_scheduler

    app.start_cleanup_scheduler(debug=debug)
    # Standing sweeps, so a site is checked between deploys rather than only
    # when somebody opens the dashboard (src/health/scheduler.py).
    app.start_health_scheduler(debug=debug)
    # Key pages every 15 minutes, between sweeps (src/health/key_pages.py).
    backend_key_page_scheduler().start(debug=debug)


def shared_job_states() -> dict[str, Any]:
    """The scheduled checks every edition runs, as `/api/system/status` reports them."""
    from src.health.key_page_scheduler import backend_key_page_scheduler

    return {"key_page_check": backend_key_page_scheduler().state()}


#: The starters each edition runs, in order.
_STARTERS: Mapping[Edition, tuple[Callable[[bool], None], ...]] = MappingProxyType({
    Edition.PUBLIC: (start_shared_jobs,),
    Edition.ESTATE: (start_shared_jobs, EstateHook("src.api.estate_jobs", "start_estate_jobs")),
})
#: Where each edition's job states come from; the estate jobs' keys are absent from the public edition's status.
_STATES: Mapping[Edition, tuple[Callable[[], dict[str, Any]], ...]] = MappingProxyType({
    Edition.PUBLIC: (shared_job_states,),
    Edition.ESTATE: (shared_job_states, EstateHook("src.api.estate_jobs", "estate_job_states")),
})


class BackgroundJobs:
    """Starts one edition's background jobs."""

    def __init__(self, edition: Edition | None = None) -> None:
        self._edition = edition or Edition.from_environment()

    def start(self, *, debug: bool) -> None:
        for starter in _STARTERS[self._edition]:
            starter(debug)

    def states(self) -> dict[str, Any]:
        """Each of this edition's scheduled jobs' state, by its status key."""
        return {key: state for source in _STATES[self._edition] for key, state in source().items()}

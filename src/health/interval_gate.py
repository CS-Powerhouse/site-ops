"""Whether enough time has passed since a check last did something that
costs real money or attention -- a mail send, a synthetic form submission --
to do it again.

form_relay_check.py and static_check.py's `check_contact_form` each compute
this the same way already: "now minus a stored ISO-8601 timestamp, compared
against an interval in hours". Neither is touched here -- both are small,
already tested, and out of this stage's scope -- but form_canary_check.py
needed the identical question a third time, and a third hand-copy is exactly
the DRY violation this repo's own conventions ask not to introduce. New
checks that need the same gate should use this rather than writing their own
copy.

Storage stays with the caller: admin_data.json's shape differs per check
(some nest by form name, some do not), and this class only ever answers
"is it due", never how or where the timestamp is kept.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class IntervalGate:
    interval_hours: float

    @staticmethod
    def hours(value: object, default: float) -> float:
        """An interval read from a manifest or sites.yaml, or `default`.

        An explicit null is not an absent key (AGENTS.md): `.get(k, default)`
        returns None for `intervalHours: null`, and `timedelta(hours=None)`
        then took the whole health run down. A string, zero or a negative
        number is no more usable, so each reads as "not set" too.
        """
        try:
            hours = float(value)
        except (TypeError, ValueError):
            return default
        return hours if hours > 0 else default

    def due(self, last_run_at: str | None) -> bool:
        """True when nothing has run yet, or the interval has elapsed.

        An unparseable timestamp reads as due rather than raising -- a
        corrupted admin_data.json entry must not be the reason a check never
        runs again.
        """
        if not last_run_at:
            return True
        try:
            return self.age(last_run_at) >= timedelta(hours=self.interval_hours)
        except (TypeError, ValueError):
            return True

    @staticmethod
    def age(since_at: str) -> timedelta:
        """How long ago an ISO-8601 timestamp was, for a caller that needs
        the duration itself rather than a yes/no against an interval --
        form_canary_check's grace-period and fail-timeout windows, which
        are measured in minutes rather than this gate's hours.

        A timestamp with no offset is read as UTC, which is what every
        writer here records; comparing it as naive against an aware "now"
        raised TypeError instead.
        """
        when = datetime.fromisoformat(since_at)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - when

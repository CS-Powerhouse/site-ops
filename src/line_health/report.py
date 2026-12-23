"""Answers "was this machine's line failing then, and where?" for a window of time.

A failed check or deploy step asks for the window it ran in. The answer is the
samples the backend's monitor stored for that window plus one taken now, so it
is still an answer when the backend was not running, and says so when the
history could not be read rather than passing off one sample as the window.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy.exc import SQLAlchemyError

from src.display.moments import moment_text
from src.line_health.probe import LineProbe
from src.line_health.sample import LineSample, LineState
from src.display.counts import counted

#: Nearest hop first: losing the router explains losing the internet too.
_BLAME_ORDER = (LineState.LOCAL_LINK, LineState.UNPLACED, LineState.BEYOND_ROUTER)


class LineHistoryUnavailable(RuntimeError):
    """The stored line history could not be reached: no login for it, or no server."""


class LineHistory(Protocol):
    """Where a witness keeps samples: the backend's stored history, or only the one taken now."""

    def add(self, sample: LineSample) -> None: ...

    def between(self, start: datetime, end: datetime) -> list[LineSample]: ...


class CurrentSampleOnly:
    """A history of only the sample taken now: the public edition stores no line history.

    Its report judges that one sample and, unlike an unreadable database, is
    not an error to report.
    """

    def __init__(self) -> None:
        self._samples: list[LineSample] = []

    def add(self, sample: LineSample) -> None:
        self._samples.append(sample)

    def between(self, start: datetime, end: datetime) -> list[LineSample]:
        return [sample for sample in self._samples if start <= sample.sampled_at <= end]


@dataclass(frozen=True)
class LineReport:
    """The samples of one window, judged together. Always holds at least the fresh sample."""

    samples: tuple[LineSample, ...]
    start: datetime
    history_error: str | None = None

    def __post_init__(self) -> None:
        if not self.samples:
            raise ValueError("a line report needs at least one sample")

    @property
    def failing(self) -> tuple[LineSample, ...]:
        return tuple(s for s in self.samples if s.state.is_failing)

    @property
    def state(self) -> LineState:
        states = {s.state for s in self.failing}
        return next((state for state in _BLAME_ORDER if state in states), LineState.SOUND)

    @property
    def is_failing(self) -> bool:
        return self.state.is_failing

    @property
    def sentence(self) -> str:
        """One line for a person reading a failed check or deploy."""
        span = f"{moment_text(self.start)} to {moment_text(self.samples[-1].sampled_at)}"
        if self.is_failing:
            worst = next(s for s in self.failing if s.state is self.state)
            text = (f"this machine's line was failing {self.state.where}: "
                    f"{len(self.failing)} of {counted(len(self.samples), 'sample')} from {span} lost connections "
                    f"({worst.summary}), so the failure may be this end's, not the site's")
        else:
            # A sample is a few connections, once a minute. On 12/22/2026 a release lost connections
            # between samples, and the old wording said the failure was not this end's.
            text = (f"no loss was seen on this machine's line: {counted(len(self.samples), 'sample')} from {span}, "
                    f"none failing. They are a moment each, so a short drop between them would not show")
        if self.history_error:
            text += f" [history unreadable ({self.history_error}); judged on a sample taken now only]"
        return text

    def as_dict(self) -> dict[str, object]:
        return {
            "state": self.state.value,
            "failing": self.is_failing,
            "start": self.start.isoformat(),
            "end": self.samples[-1].sampled_at.isoformat(),
            "samples": len(self.samples),
            "failing_samples": len(self.failing),
            "history_error": self.history_error,
            "sentence": self.sentence,
        }


class LineWitness:
    """Builds a `LineReport` for a window: stored history plus one sample taken now."""

    def __init__(self, probe: LineProbe, repository: Callable[[], LineHistory]) -> None:
        self._probe = probe
        self._repository = repository

    def report(self, start: datetime) -> LineReport:
        """The line from `start` until now. Never raises for an unreadable history; says so instead."""
        fresh = self._probe.sample()
        try:
            store = self._repository()
            store.add(fresh)
            samples = store.between(start, fresh.sampled_at)
        except (SQLAlchemyError, LineHistoryUnavailable, OSError) as exc:
            return LineReport((fresh,), start, history_error=f"{exc.__class__.__name__}: {exc}"[:200])
        return LineReport(tuple(samples) or (fresh,), start)

"""What the installer says, and the questions it asks before it changes anything on the machine."""
from __future__ import annotations

import sys
from typing import TextIO


class Console:
    """Prints progress and asks yes-or-no questions.

    With `assume_yes` every question is answered with its default and the answer
    is printed, so an unattended run (a test, a script) reads like an attended one.
    Without a person at the keyboard a question also takes its default rather than
    hang, and says so.
    """

    def __init__(self, *, assume_yes: bool = False, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        self._assume_yes = assume_yes
        self._stdin = stdin or sys.stdin
        self._stdout = stdout or sys.stdout

    def say(self, text: str = "") -> None:
        print(text, file=self._stdout, flush=True)

    def step(self, text: str) -> None:
        self.say(f"\n== {text}")

    def confirm(self, question: str, *, default: bool = True) -> bool:
        hint = "[Y/n]" if default else "[y/N]"
        if self._assume_yes or not self._interactive():
            self.say(f"{question} {hint} -> {'yes' if default else 'no'} (no one to ask)")
            return default
        self._stdout.write(f"{question} {hint} ")
        self._stdout.flush()
        answer = self._stdin.readline().strip().lower()
        if not answer:
            return default
        return answer in ("y", "yes")

    def pause_before_closing(self) -> None:
        """Keep a window the person opened by double-clicking on screen until they have read it."""
        if self._interactive():
            self._stdout.write("\nPress Enter to close this window. ")
            self._stdout.flush()
            self._stdin.readline()

    def _interactive(self) -> bool:
        return bool(getattr(self._stdin, "isatty", lambda: False)())

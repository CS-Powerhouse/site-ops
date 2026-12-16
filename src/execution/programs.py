"""
Running a program on THIS machine with an argument list and an environment --
never a shell string -- for the callers that need a secret to reach a child
without ever being an argument (a throwaway database's password goes through
the environment, as the per-site portal service's MySQL check does).

Kept in src/execution/ because that is the one place subprocess lives
(AGENTS.md, "Subprocess and paramiko stay in src/execution/"). `LocalExecutor`
runs a shell string; this runs an argv, which is what quoting a password into a
command line cannot be.
"""
from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from typing import IO

from src.execution import quiet

from src.execution.base import CommandResult


class ProgramRunner:
    """Runs one named program (for example `podman`) with arguments, an environment and stdin."""

    def __init__(self, program: str) -> None:
        self.program = program

    def run(self, arguments: Sequence[str], *, env: Mapping[str, str] | None = None,
            stdin: str | None = None, timeout: int = 120, cwd: str | None = None) -> CommandResult:
        """Capture the result; a program that cannot start or times out is a failed result, not an exception."""
        try:
            done = quiet.run([self.program, *arguments], capture_output=True, text=True, input=stdin,
                             env=self._environment(env), timeout=timeout, cwd=cwd)
        except FileNotFoundError:
            return CommandResult(-1, "", f"{self.program} is not installed or not on the PATH", False)
        except subprocess.TimeoutExpired:
            return CommandResult(-1, "", f"{self.program} did not finish within {timeout} seconds", False)
        except OSError as failure:
            return CommandResult(-1, "", str(failure), False)
        return CommandResult(done.returncode, done.stdout, done.stderr, done.returncode == 0)

    def run_streamed(self, arguments: Sequence[str], *, env: Mapping[str, str] | None = None) -> int:
        """Run, relaying the child's output (stderr merged in) line by line to this process's stdout; return its exit code.

        Not "inherit the console": a windowless child (quiet.py's default) loses an
        inherited stdout when this process itself has no console, so the output is
        relayed instead of trusted to reach the terminal.
        """
        try:
            child = quiet.popen([self.program, *arguments], env=self._environment(env), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        except OSError:
            return 127
        for line in child.stdout:
            print(line, end="", flush=True)
        return child.wait()

    def start(self, arguments: Sequence[str], *, env: Mapping[str, str], cwd: str, output: IO[str]) -> RunningProgram:
        """Start a program that keeps running (a server), its output to `output`.

        `env` is the child's whole environment, not added to this process's own:
        the caller decides exactly what the child sees.
        """
        return RunningProgram(quiet.popen([self.program, *arguments], env=dict(env), cwd=cwd,
                                          stdout=output, stderr=subprocess.STDOUT))

    @staticmethod
    def _environment(extra: Mapping[str, str] | None) -> dict[str, str]:
        return {**os.environ, **(extra or {})}


class RunningProgram:
    """A started program: whether it is still running, and stopping it."""

    def __init__(self, process: subprocess.Popen) -> None:
        self._process = process

    @property
    def exit_code(self) -> int | None:
        """None while it runs."""
        return self._process.poll()

    def stop(self, timeout: int = 15) -> None:
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout)

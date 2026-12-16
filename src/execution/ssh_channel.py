"""Runs one command on an open SSH login's channel and turns what happened into a CommandResult."""
from __future__ import annotations

import contextlib
import os
import socket
import threading
from typing import Any, Callable, Iterable

import paramiko

from src.execution.base import CommandResult

#: Reads a started command's streams: (stdin, stdout, stderr) in, (stdout text, stderr text) out.
StreamCollector = Callable[[Any, Any, Any], tuple[str, str]]

#: Bytes read from a command's stdout, or from a local file, at a time.
CHUNK_BYTES = 65536


def not_connected(error: Exception) -> CommandResult:
    """The result a command gets when its login could not be made."""
    return CommandResult(exit_code=-1, stdout="", stderr=f"SSH Connection Failed: {error}", success=False,
                         transport_failed=True)


def uninitialized() -> CommandResult:
    """The result a command gets when the executor has no client to run it on."""
    return CommandResult(exit_code=-1, stdout="", stderr="SSH Client is uninitialized.", success=False,
                         transport_failed=True)


def exit_status(channel, timeout: float) -> int:
    """The command's exit code, waiting at most `timeout` seconds for it.

    `recv_exit_status()` alone ignores the channel's timeout and waits
    forever, so a command whose exit never arrives held its caller -- and
    the shared connection's slot -- for good (review 1.E, 11/28/2026).
    """
    if not channel.status_event.wait(timeout):
        raise socket.timeout(f"no exit status within {timeout} seconds")
    return channel.recv_exit_status()


def _drain_stderr(stderr: Any) -> tuple[threading.Thread, list]:
    """Start reading `stderr` to its end on a thread; the bytes land in the returned list."""
    box: list = []

    def drain() -> None:
        # A channel closed at the deadline ends the read; the caller then sees what arrived.
        with contextlib.suppress(OSError, paramiko.SSHException):
            box.append(stderr.read())

    thread = threading.Thread(target=drain, daemon=True)
    thread.start()
    return thread, box


def _finish_stderr(thread: threading.Thread, box: list) -> str:
    thread.join()
    return (box[0] if box else b"").decode('utf-8', errors='ignore')


def read_output(stdin, stdout, stderr) -> tuple[str, str]:
    """Both streams as text, read together.

    One stream read to its end before the other stalls the channel once the
    other fills paramiko's 2 MB window: more than that on stderr blocked the
    command, and the run timed out with its output lost. The caller's deadline
    closes the channel, which ends both reads.
    """
    thread, box = _drain_stderr(stderr)
    out = stdout.read().decode('utf-8', errors='ignore')
    return out, _finish_stderr(thread, box)


def stdout_to_file(local_file_path: str) -> StreamCollector:
    """A collector that writes stdout into `local_file_path` and returns no stdout text."""
    def collect(stdin, stdout, stderr) -> tuple[str, str]:
        thread_box = _drain_stderr(stderr)
        # Ensure containing directory exists
        os.makedirs(os.path.dirname(os.path.abspath(local_file_path)), exist_ok=True)
        with open(local_file_path, "wb") as f:
            while True:
                chunk = stdout.read(CHUNK_BYTES)
                if not chunk:
                    break
                f.write(chunk)
        return "", _finish_stderr(*thread_box)
    return collect


def stdin_from(chunks: Iterable[bytes]) -> StreamCollector:
    """A collector that writes each chunk to the command's stdin, closes it, then reads both streams."""
    def collect(stdin, stdout, stderr) -> tuple[str, str]:
        try:
            for chunk in chunks:
                stdin.write(chunk)
                stdin.flush()
        finally:
            try:
                stdin.close()
            except Exception:
                # Stream already closed or corrupted; best-effort cleanup. Command exit status still available.
                pass
        return read_output(stdin, stdout, stderr)
    return collect


class ChannelRunner:
    """Runs one command on `client`, calling `on_transport_failure` when the transport died under it."""

    def __init__(self, client: paramiko.SSHClient, on_transport_failure: Callable[[], None]) -> None:
        self._client = client
        self._on_transport_failure = on_transport_failure

    def run(self, command: str, timeout: float, collect: StreamCollector) -> CommandResult:
        """Start `command`, let `collect` handle its streams, and wait at most `timeout` for its exit.

        `timeout` bounds the whole command, the exec request included:
        paramiko's `Channel.exec_command` waits for the server's reply with no
        timeout, so a server that never answers it held the caller (and its
        shared slot) for good. A timer closes the channel at the deadline,
        which ends every blocked call on it.
        """
        expired = threading.Event()
        channel = None
        timer = None
        try:
            transport = self._client.get_transport()
            if transport is None:
                raise paramiko.SSHException("SSH transport is not open")
            channel = transport.open_session(timeout=timeout)
            timer = threading.Timer(timeout, self._expire, (channel, expired))
            timer.daemon = True
            timer.start()
            channel.settimeout(timeout)
            channel.exec_command(command)
            stdin = channel.makefile_stdin("wb", -1)
            stdout = channel.makefile("r", -1)
            stderr = channel.makefile_stderr("r", -1)
            stdout_str, stderr_str = collect(stdin, stdout, stderr)
            if expired.is_set():
                raise socket.timeout()
            code = exit_status(stdout.channel, timeout)
            return CommandResult(
                exit_code=code,
                stdout=stdout_str,
                stderr=stderr_str,
                success=(code == 0)
            )
        except socket.timeout:
            return self._timed_out(timeout)
        except Exception as e:
            if expired.is_set():
                return self._timed_out(timeout)
            # If transport error occurred, mark as disconnected
            transport = self._client.get_transport()
            dead = not transport or not transport.is_active()
            if dead:
                self._on_transport_failure()
            return CommandResult(
                exit_code=-1,
                stdout="",
                stderr=str(e),
                success=False,
                transport_failed=dead
            )
        finally:
            if timer is not None:
                timer.cancel()
            if channel is not None:
                with contextlib.suppress(OSError, paramiko.SSHException):
                    channel.close()  # already closed is fine; nothing left to release

    @staticmethod
    def _expire(channel: Any, expired: threading.Event) -> None:
        expired.set()
        with contextlib.suppress(OSError, paramiko.SSHException):
            channel.close()  # already closed is fine

    @staticmethod
    def _timed_out(timeout: float) -> CommandResult:
        return CommandResult(
            exit_code=-1,
            stdout="",
            stderr=f"Command timed out after {timeout} seconds.",
            success=False
        )

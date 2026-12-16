import fnmatch
import os
import subprocess
import threading

from src.execution import quiet

from src.execution.base import BaseExecutor, CommandResult


def _as_text(output: str | bytes | None) -> str:
    """A process's captured output as text, whichever form subprocess handed it over in.

    `TimeoutExpired.stdout`/`.stderr` are `str` on Windows under `text=True` (the
    killed process's pipes are re-read in text mode) but can be `bytes` on POSIX,
    and either may be `None`; decoding unconditionally raised `AttributeError`
    in place of the timeout being reported.
    """
    if output is None:
        return ""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="ignore")
    return output


class LocalExecutor(BaseExecutor):
    def __init__(self):
        self.connected = True

    def connect(self) -> bool:
        # No-op for local
        self.connected = True
        return True

    def execute(self, command: str, timeout: int = 30) -> CommandResult:
        """
        Execute command locally using subprocess.
        Runs in a shell environment by default to support pipelines and redirection.
        """
        try:
            # On Windows, we use shell=True. On Linux/macOS as well.
            result = quiet.run(
                command,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=timeout
            )
            return CommandResult(
                exit_code=result.returncode,
                stdout=result.stdout,
                stderr=result.stderr,
                success=(result.returncode == 0)
            )
        except subprocess.TimeoutExpired as e:
            return CommandResult(
                exit_code=-1,
                stdout=_as_text(e.stdout),
                stderr=f"Command timed out after {timeout} seconds. " + _as_text(e.stderr),
                success=False
            )
        except Exception as e:
            return CommandResult(
                exit_code=-1,
                stdout="",
                stderr=str(e),
                success=False
            )

    def execute_stream(self, command: str, local_file_path: str, timeout: int = 60) -> CommandResult:
        """
        Execute command locally and stream stdout directly into a local file.

        One deadline covers the whole run: a timer kills the process when it
        passes, which ends the blocked read, and stderr is drained on its own
        thread so a chatty command cannot fill its pipe and stall.
        """
        process = None
        timer = None
        try:
            process = quiet.popen(
                command,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            expired = threading.Event()
            timer = threading.Timer(timeout, self._expire, (process, expired))
            timer.daemon = True
            timer.start()
            errors: list[bytes] = []
            drain = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
            drain.start()

            # Ensure containing directory exists
            os.makedirs(os.path.dirname(os.path.abspath(local_file_path)), exist_ok=True)

            with open(local_file_path, "wb") as f:
                while True:
                    chunk = process.stdout.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)

            process.wait()
            drain.join()
            if expired.is_set():
                return CommandResult(exit_code=-1, stdout="",
                                     stderr=f"Command timed out after {timeout} seconds.", success=False)
            return CommandResult(
                exit_code=process.returncode,
                stdout="",
                stderr=_as_text(errors[0] if errors else b""),
                success=(process.returncode == 0)
            )
        except Exception as e:
            if process is not None:
                process.kill()
            return CommandResult(
                exit_code=-1,
                stdout="",
                stderr=str(e),
                success=False
            )
        finally:
            if timer is not None:
                timer.cancel()

    def _expire(self, process: subprocess.Popen, expired: threading.Event) -> None:
        """Past the deadline: stop the shell and what it started, which is what holds stdout open."""
        expired.set()
        self.stop_process_tree(process.pid)
        process.kill()

    def execute_stream_input(self, command: str, local_file_path: str, timeout: int = 60) -> CommandResult:
        """
        Execute command locally and stream a local file directly into command's stdin.
        """
        try:
            process = quiet.popen(
                command,
                shell=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )

            with open(local_file_path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    process.stdin.write(chunk)

            # Deliberately NOT closing stdin here. communicate() flushes and
            # closes it itself, and on POSIX doing it first makes that flush
            # raise `ValueError: flush of closed file` -- so every call failed
            # with exit_code -1 and an opaque message. Windows tolerates the
            # double close, which is why this survived until the suite first
            # ran on Linux.
            #
            # communicate() is what gives EOF to the child, and it drains
            # stdout and stderr concurrently; reading them in sequence instead
            # would deadlock as soon as a restore wrote enough to fill a pipe.
            stdout_data, stderr_data = process.communicate(timeout=timeout)
            return CommandResult(
                exit_code=process.returncode,
                stdout=_as_text(stdout_data),
                stderr=_as_text(stderr_data),
                success=(process.returncode == 0)
            )
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()  # reap it and close its pipes, as Python's documentation says to after a timeout
            return CommandResult(
                exit_code=-1,
                stdout="",
                stderr=f"Command timed out after {timeout} seconds.",
                success=False
            )
        except Exception as e:
            return CommandResult(
                exit_code=-1,
                stdout="",
                stderr=str(e),
                success=False
            )

    def start_background_process(self, command_args: list) -> subprocess.Popen:
        """Start a background process using Popen."""
        return quiet.popen(
            command_args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=(os.name == 'nt')
        )

    def kill_port_process(self, port: int) -> None:
        """Stop whatever listens on `port`, with everything it started, excluding this process."""
        if os.name == 'nt':
            res = self.execute(f'netstat -aon | findstr LISTENING | findstr :{port}')
            pids = [parts[4] for parts in (line.split() for line in (res.stdout or "").splitlines())
                    if res.success and len(parts) >= 5 and parts[1].endswith(f':{port}')]
        else:
            res = self.execute(f'lsof -t -i:{port}')
            pids = (res.stdout or "").split() if res.success else []
        for pid in pids:
            if pid.isdigit() and int(pid) not in self._own_pids():
                self.stop_process_tree(int(pid))

    def stop_process_tree(self, pid: int) -> None:
        """Stop a process and every process it started.

        Stopping only the process left its children running: a replaced backend
        left its `vite build --watch` behind, and four were found writing into
        the same static/ at once. `taskkill /T` takes the tree.
        """
        if os.name == 'nt':
            self.execute(f'taskkill /F /T /PID {pid}')
        else:
            self.execute(f'pkill -TERM -P {pid}; kill -TERM {pid}')

    def stop_processes_matching(self, patterns: list[str]) -> list[int]:
        """Stop every process (and its tree) whose command line matches one of `patterns`.

        Patterns are wildcard matches on the whole command line (`*` for any
        run), which is what finds a process whatever interpreter fronts it
        (WINDOWS.md, "match on the command line"). Returns the pids stopped.
        """
        if os.name == 'nt':
            # The query's own command line carries the patterns, so it excludes itself.
            condition = " -or ".join(f"($_.CommandLine -like '{p}')" for p in patterns)
            res = self.execute('powershell -NoProfile -Command "Get-CimInstance Win32_Process | '
                               f"Where-Object {{ ({condition}) -and ($_.CommandLine -notlike '*Get-CimInstance*') }} | "
                               'ForEach-Object { $_.ProcessId }"')
            pids = [int(pid) for pid in (res.stdout or "").split() if pid.isdigit()] if res.success else []
        else:
            res = self.execute("ps -eo pid=,args=")
            pids = [int(line.split(None, 1)[0]) for line in (res.stdout or "").splitlines()
                    if len(line.split(None, 1)) == 2 and line.split(None, 1)[0].isdigit()
                    and any(fnmatch.fnmatchcase(line.split(None, 1)[1], p) for p in patterns)]
        stopped = [pid for pid in pids if pid not in self._own_pids()]
        for pid in stopped:
            self.stop_process_tree(pid)
        return stopped

    @staticmethod
    def _own_pids() -> set[int]:
        return {os.getpid(), os.getppid()}

    def disconnect(self) -> None:
        # No-op for local
        self.connected = False


class LocalScriptExecutor(LocalExecutor):
    """A LocalExecutor that can also pipe a script to a command's stdin.

    Deliberately a separate class: `get_executor` returns a plain LocalExecutor for a
    site with no SSH host, and the installers read the absence of `execute_input` as
    "there is no server to install on" (remote_php.py). Only the portal's explicit
    local mode asks for this one, so a site misconfigured without a
    host can never have a script run on this machine by accident.
    """

    def execute_input(self, command: str, data: bytes, timeout: int = 60) -> CommandResult:
        """
        Execute command locally with `data` as its stdin -- the same call the SSH
        executor offers, so a script piped to `php` runs identically on a server
        and on this machine (the portal's local mode).
        """
        try:
            result = quiet.run(
                command,
                shell=True,
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout
            )
            return CommandResult(
                exit_code=result.returncode,
                stdout=result.stdout.decode("utf-8", errors="replace"),
                stderr=result.stderr.decode("utf-8", errors="replace"),
                success=(result.returncode == 0)
            )
        except subprocess.TimeoutExpired:
            return CommandResult(exit_code=-1, stdout="",
                                 stderr=f"Command timed out after {timeout} seconds.", success=False)
        except Exception as e:
            return CommandResult(exit_code=-1, stdout="", stderr=str(e), success=False)

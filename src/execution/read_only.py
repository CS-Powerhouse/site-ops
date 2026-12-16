"""A read-only view of an executor, for the checks that only ever look.

Wraps any executor and refuses anything not on the allowed list. A health check
reads logs and a disk summary; it has no business writing, uploading, or running
whatever it likes, and the cheapest way to guarantee that is to hand it a thing
that cannot.

This began life as `src/execution/studio_ssh.py`, which built its own `ssh`
invocation from the connection details in a static site's `.env` in the deploy
tool's tree. It had already been ruled that deploy
connectivity comes *from* Site Ops rather than from those per-site copies, so
the borrowing was removed on 2026-09-07 and Site Ops now resolves the connection
itself, for either kind of site.

What survived the move is the restriction, and deliberately so. The original
argument for it was that borrowing another project's credentials and running
arbitrary commands with them are different powers. That argument dissolved with
the borrowing -- these are Site Ops' own credentials now -- but a second one
stands on its own: a check that only reads should not be handed the ability to
write, whosever credentials they are. So the allowlist is kept, and it now
guards the connection Site Ops owns.
"""

from __future__ import annotations

import shlex

from src.execution.base import CommandResult

#: Only these may be run.
#:
#: `df -h` was added on 2026-09-07, on the operator's authorisation, for the disk
#: capacity check. It is worth stating why it was not simply added when it was
#: first wanted: this list is a security boundary, and widening it is a
#: deliberate act rather than a convenience. `df` reads a filesystem summary,
#: takes no path from us, writes nothing, and is still subject to the
#: metacharacter guard below -- so it cannot be turned into a second command or
#: made to read a file. Each entry here should get the same argument made for
#: it, in writing, before it goes in.
#: Every entry ends in a space on purpose. "df -h" without one also admits
#: "df -hsomethingelse", because this is a prefix test -- the trailing space
#: is what makes it a whole flag rather than the start of one.
#:
#: `find ` was added on 2026-09-09 for the server health check, which asks
#: whether there is an executable .php file under a site's web root that no
#: deploy put there. There is no way to answer that without enumerating the
#: server: a stray file is by definition absent from every manifest, so nothing
#: already recorded can be compared against. `find` reads directory entries,
#: writes nothing, and has no flag on this list's terms that could make it
#: write -- `-delete` and `-exec` would, and both are refused below rather than
#: left to the caller's good manners. It does take a path from us, which `df`
#: does not; that path is a site's own recorded web root, and the metacharacter
#: guard still stops it being turned into a second command.
ALLOWED_PREFIXES = ("tail -n ", "wc -l ", "ls -la ", "df -h ", "find ")

#: Commands that take no arguments at all, matched whole rather than by prefix.
#:
#: `mailq` is the only one, added on 2026-09-09 with `find` above and for the
#: same check: a queue silently backing up is how the 2026-08-30 alert failure
#: went unnoticed. It reads the queue and prints it. A prefix entry would have
#: been wrong here -- "mailq" as a prefix also admits "mailqfoo", and the
#: trailing-space trick that fixes that for a flag cannot be used on a command
#: that takes nothing after its own name.
#:
#: `php -v` and `php -m` were added on 10/11/2026 for the host PHP file
#:: the deploy tool's PHP gates must run the PHP the host runs, and
#: the CLI version and its modules are only visible from a shell on the host.
#: Both print a fixed report, take nothing from us, read no file we name and
#: write nothing; matched whole, so no `-r` code or `-f` script can follow.
ALLOWED_EXACT = ("mailq", "php -v", "php -m")

#: Flags that turn `find` from something that looks into something that acts.
#: Refused by name because the cost of missing one is a check with the power to
#: delete the files it was written to notice.
FORBIDDEN_FIND_ACTIONS = ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fls", "-fprint", "-fprint0", "-fprintf")

#: A prefix match alone is not a gate. `ssh host "tail -n 5 f; rm -rf ~"` starts
#: with an allowed prefix and runs both halves, because the remote shell -- not
#: ssh -- splits the command. Anything that could start a second command, read
#: from one, or redirect into a file is refused outright.
SHELL_METACHARACTERS = (";", "&", "|", "`", "$(", ">", "<", chr(10), chr(13))

DEFAULT_TIMEOUT = 25


class ReadOnlyExecutor:
    """Enough of the executor surface for a log check: `execute` and
    `disconnect`, delegated to whatever it wraps.

    Deliberately not a `BaseExecutor`. It cannot write, upload or stream, and
    claiming that interface would suggest otherwise to the next reader.
    """

    def __init__(self, inner):
        self.inner = inner

    def execute(self, command: str, timeout: int = DEFAULT_TIMEOUT) -> CommandResult:
        # Refused rather than run. The check behind this reads logs and a disk
        # summary; anything else reaching here is a bug or worse, and either way
        # the right answer is not to run it.
        refusal = self._refusal(command)
        if refusal is not None:
            return refusal
        return self.inner.execute(command, timeout=timeout)

    def stream_to_file(self, command: str, local_file_path: str,
                       timeout: int = DEFAULT_TIMEOUT) -> CommandResult:
        """Run an allowed command and write its stdout, byte for byte, to a local file.

        Added 2026-09-24 for the AI crawler census, which copies whole access
        logs -- a day on one busy site is ~1.9 MB, close to paramiko's
        2 MB channel window. Output is read while the command runs, so a larger
        file no longer stalls until the timeout. It is
        the same allowlist and the same metacharacter guard as `execute`; the
        only thing written is the local file the caller names, never anything
        on the server.
        """
        refusal = self._refusal(command)
        if refusal is not None:
            return refusal
        return self.inner.execute_stream(command, local_file_path, timeout=timeout)

    @staticmethod
    def _refusal(command: str) -> CommandResult | None:
        """Why `command` may not run here, or None when it may."""
        if command not in ALLOWED_EXACT and not command.startswith(ALLOWED_PREFIXES):
            permitted = ", ".join(p.strip() for p in ALLOWED_PREFIXES + ALLOWED_EXACT)
            return CommandResult(
                exit_code=126, stdout="", success=False,
                stderr=f"refused: only {permitted} are permitted here",
            )
        if "$'" in command:
            # bash ANSI-C quoting ($'-delete') builds a flag from escapes no tokenizer here would see.
            return ReadOnlyExecutor._refused("refused: $' quoting could spell a forbidden flag")
        if command.startswith("find "):
            refusal = ReadOnlyExecutor._find_refusal(command)
            if refusal is not None:
                return refusal
        found = [m for m in SHELL_METACHARACTERS if m in command]
        if found:
            return CommandResult(
                exit_code=126, stdout="", success=False,
                stderr=f"refused: shell metacharacter(s) {found} would let a second command run",
            )
        return None

    @staticmethod
    def _refused(reason: str) -> CommandResult:
        return CommandResult(exit_code=126, stdout="", success=False, stderr=reason)

    @staticmethod
    def _find_refusal(command: str) -> CommandResult | None:
        """Why this `find` may not run, or None. Judged on the words the remote shell will see.

        The remote shell strips quotes, so `'-delete'` and `-del""ete` are `-delete`
        to it; splitting on whitespace alone saw neither. The command is tokenized
        the way a POSIX shell does, one that will not tokenize is refused, and a
        backslash anywhere, or a quote inside a word that starts with `-`, is
        refused outright: no flag is ever spelled in pieces here.
        """
        if "\\" in command:
            return ReadOnlyExecutor._refused("refused: a backslash could reassemble a forbidden find flag")
        if any(w.startswith("-") and ("'" in w or '"' in w) for w in command.split()):
            return ReadOnlyExecutor._refused("refused: a quoted find flag could hide a forbidden action")
        try:
            tokens = shlex.split(command, posix=True)
        except ValueError:
            return ReadOnlyExecutor._refused("refused: the command could not be tokenized as a shell would")
        acting = [f for f in FORBIDDEN_FIND_ACTIONS if f in tokens]
        if acting:
            return ReadOnlyExecutor._refused(
                f"refused: find {acting[0]} would act on what it finds, not report it")
        return None

    def disconnect(self) -> None:
        """Closes whatever was wrapped, if it has anything to close."""
        disconnect = getattr(self.inner, "disconnect", None)
        if callable(disconnect):
            disconnect()

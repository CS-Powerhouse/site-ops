"""Run the fast test tier before code goes live, and refuse when it fails.

10/11/2026: pre-deployment checks are "done and enforced directly in our
local tooling" -- no paid CI. A git hook is not enforcement on its own: one that
was never installed lets everything through. So every path that puts this
checkout's code live asks this gate itself: starting or restarting the backend,
every verb that writes to a server, and the pre-push hook.

- **What runs:** the unit tier (`pytest -m unit tests/unit`), in this checkout.
- **Cached by tree state:** HEAD plus a digest of any uncommitted change. A pass
  is reused for that exact state, so the watchdog's relaunch, a self-update's
  restart and the push of a tree that already passed cost nothing. A failure is
  reused for an hour, so a broken commit does not burn three minutes of CPU on
  every ten-minute watchdog tick -- and is asked again after that, in case it
  was the machine and not the code.
- **Fails closed:** if git or pytest cannot run, the answer is "refused", with
  the reason.
- **One bypass, never silent:** a non-empty reason (`--skip-predeploy-tests
  "<why>"`, or SITE_OPS_SKIP_PREDEPLOY_TESTS for the hook), logged to the app log
  and appended to `logs/predeploy/bypasses.jsonl`.
- **The hook installs itself:** each gate run sets `core.hooksPath` to the
  checked-in `.githooks/` when it is not already.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Protocol

from filelock import FileLock

from src.config.atomic_file import write_text_atomically
from src.config.checkout_tree import main_tree_root
from src.config.edition import Edition
from src.execution.programs import ProgramRunner

logger = logging.getLogger("app")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FAST_TIER_ARGUMENTS = ("-m", "pytest", "-m", "unit", "tests/unit", "-q", "-rfE", "-p", "no:cacheprovider")
BYPASS_ENV = "SITE_OPS_SKIP_PREDEPLOY_TESTS"
HOOKS_PATH = ".githooks"

#: The unit tier takes about three minutes here; this is a ceiling, not an estimate.
_TEST_TIMEOUT_SECONDS = 1200
#: How long a recorded failure is trusted before the tests are asked again.
_FAILURE_REUSE_SECONDS = 3600
#: Verdicts kept on file; older tree states are forgotten.
_VERDICTS_KEPT = 30
#: One gate run at a time on this machine, whichever path or worktree asks.
_MACHINE_LOCK = Path(tempfile.gettempdir()) / "site-ops-predeploy.lock"
_LOCK_WAIT_SECONDS = 1800
#: pytest's closing count line, e.g. "1 failed, 1489 passed in 180.00s".
_PYTEST_COUNTS = re.compile(r"\b\d+ (passed|failed|errors?)\b")
#: What pytest-timeout prints before it ends a hung run, and the frame naming the test.
_TIMEOUT_BANNER = "+ Timeout +"
_TEST_FRAME = re.compile(r'File ".*[\\/]tests[\\/].*\.py", line \d+, in (test_\w+)')


class PredeployRefused(Exception):
    """The fast tier failed or could not run, so the action did not go ahead."""


@dataclass(frozen=True)
class GateVerdict:
    """One answer for one tree state."""

    tree: str
    passed: bool
    summary: str
    at: float
    interpreter: str = ""  # the Python the tier ran on; a failure under another one proves nothing here


def unit_tier_interpreter(repo_root: Path) -> str:
    """The Python that runs the unit tier: this checkout's `venv`, else the main tree's, else the one running the gate.

    The pre-push hook starts `python manage.py ...` on whatever `python` the shell finds,
    which has none of the dev requirements (pytest-xdist, which `pytest.ini` asks for). A
    linked worktree has no `venv` of its own, so it borrows the main tree's. 12/11/2026: the
    first push of the xdist change was refused for exactly that, and the refusal was cached.
    """
    for root in (repo_root, main_tree_root(repo_root)):
        for relative in ("venv/Scripts/python.exe", "venv/bin/python"):
            candidate = root / relative
            if candidate.is_file():
                return str(candidate)
    return sys.executable


class PredeployGate:
    """Decides whether this checkout may go live; see the module docstring."""

    def __init__(self, repo_root: Path, record_dir: Path, *, git: ProgramRunner | None = None,
                 python: ProgramRunner | None = None, clock: Callable[[], float] = time.time,
                 lock_path: Path = _MACHINE_LOCK) -> None:
        self._repo_root = repo_root
        # A test's gate takes its own lock: the real one is held by the gate
        # that is running those very tests, and waiting on it deadlocks.
        self._lock_path = lock_path
        self._record_dir = record_dir
        self._git = git or ProgramRunner("git")
        self._python = python or ProgramRunner(unit_tier_interpreter(repo_root))
        self._interpreter = getattr(self._python, "program", "")
        self._clock = clock

    def require(self, action: str, bypass_reason: str | None = None) -> GateVerdict:
        """Return the passing verdict for `action`, or raise PredeployRefused."""
        self.install_hooks()
        if bypass_reason is not None:
            return self._bypass(action, bypass_reason)
        tree = self._tree_state()
        with FileLock(str(self._lock_path), timeout=_LOCK_WAIT_SECONDS):
            verdict = self._reusable_verdict(tree)
            if verdict is None:
                print(f"Pre-deploy gate: running the unit tier before {action} (about three minutes)...", flush=True)
                verdict = self._run_fast_tier(tree)
                self._remember(verdict)
        if not verdict.passed:
            logger.warning(f"Pre-deploy gate refused {action}: {verdict.summary}")
            raise PredeployRefused(
                f"{action} refused: the unit tier did not pass on this tree ({verdict.summary}). "
                f"The full run is in {self._record_dir / 'last-run.txt'}. "
                f"Fix it, or bypass once with --skip-predeploy-tests \"<reason>\" (logged)."
            )
        return verdict

    def install_hooks(self) -> bool:
        """Point git at the checked-in hooks if it is not already. True when it changed anything."""
        if not (self._repo_root / HOOKS_PATH / "pre-push").is_file():
            return False
        current = self._git.run(["config", "--get", "core.hooksPath"], cwd=str(self._repo_root))
        if current.success and current.stdout.strip() == HOOKS_PATH:
            return False
        result = self._git.run(["config", "core.hooksPath", HOOKS_PATH], cwd=str(self._repo_root))
        if result.success:
            logger.info(f"Pre-deploy gate: set core.hooksPath to {HOOKS_PATH} for {self._repo_root}")
        return result.success

    def _bypass(self, action: str, reason: str) -> GateVerdict:
        reason = reason.strip()
        if not reason:
            raise PredeployRefused(f"{action} refused: a bypass needs a reason, and none was given.")
        verdict = GateVerdict(tree="bypassed", passed=True, summary=f"bypassed: {reason}", at=self._clock())
        self._record_dir.mkdir(parents=True, exist_ok=True)
        entry = {"action": action, "reason": reason, "at": verdict.at, "user": os.environ.get("USERNAME", "")}
        with open(self._record_dir / "bypasses.jsonl", "a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")
        logger.warning(f"Pre-deploy gate BYPASSED for {action}: {reason}")
        print(f"Pre-deploy gate bypassed for {action}: {reason} (logged)", flush=True)
        return verdict

    def _tree_state(self) -> str:
        """HEAD, plus a digest of every uncommitted change and untracked file."""
        head = self._git_output(["rev-parse", "HEAD"])
        status = self._git_output(["status", "--porcelain=v1", "--untracked-files=all"])
        if not status:
            return head
        digest = hashlib.sha256(self._git_output(["diff", "HEAD", "--binary"]).encode("utf-8"))
        for line in status.splitlines():
            if line.startswith("??"):
                untracked = self._repo_root / line[3:].strip().strip('"')
                digest.update(line.encode("utf-8"))
                if untracked.is_file():
                    digest.update(untracked.read_bytes())
        return f"{head}+{digest.hexdigest()[:16]}"

    def _git_output(self, arguments: list[str]) -> str:
        result = self._git.run(arguments, cwd=str(self._repo_root))
        if not result.success:
            raise PredeployRefused(f"could not read the tree with git {' '.join(arguments)}: {result.stderr.strip()}")
        return result.stdout.strip()

    def _reusable_verdict(self, tree: str) -> GateVerdict | None:
        recorded = self._verdicts().get(tree)
        if recorded is None:
            return None
        if recorded.passed:
            return recorded
        if recorded.interpreter == self._interpreter and self._clock() - recorded.at < _FAILURE_REUSE_SECONDS:
            return recorded
        return None

    def _run_fast_tier(self, tree: str) -> GateVerdict:
        result = self._python.run(list(FAST_TIER_ARGUMENTS), cwd=str(self._repo_root), timeout=_TEST_TIMEOUT_SECONDS)
        # The whole run is kept, so a refusal can be read rather than guessed at.
        self._record_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomically(self._record_dir / "last-run.txt", f"{result.stdout}\n{result.stderr}")
        return GateVerdict(tree=tree, passed=result.success, summary=self._summarize(result.stdout, result.stderr),
                           at=self._clock(), interpreter=self._interpreter)

    @staticmethod
    def _summarize(stdout: str, stderr: str) -> str:
        """The failing tests and pytest's own count line; for a run pytest-timeout
        killed, the test that hung -- never just the last line of output."""
        lines = [line.strip() for line in (stdout or "").splitlines() if line.strip()]
        failed = [line for line in lines if line.startswith(("FAILED", "ERROR"))][:5]
        counts = [line for line in lines if _PYTEST_COUNTS.search(line)]
        if counts:
            return "; ".join([*failed, counts[-1]])
        hung = [match.group(1) for line in lines if (match := _TEST_FRAME.search(line))]
        if any(_TIMEOUT_BANNER in line for line in lines):
            return f"a test hung past pytest-timeout's limit: {hung[0] if hung else 'unnamed'}"
        stderr_lines = (stderr or "").strip().splitlines()
        return lines[-1] if lines else (stderr_lines[-1] if stderr_lines else "no output")

    def _verdicts(self) -> dict[str, GateVerdict]:
        path = self._record_dir / "verdicts.json"
        if not path.is_file():
            return {}
        try:
            return {tree: GateVerdict(**fields) for tree, fields in json.loads(path.read_text(encoding="utf-8")).items()}
        except (ValueError, TypeError) as exc:
            logger.warning(f"Pre-deploy gate: ignoring an unreadable {path} ({exc}); the tests will run.")
            return {}

    def _remember(self, verdict: GateVerdict) -> None:
        verdicts = self._verdicts()
        verdicts[verdict.tree] = verdict
        newest = sorted(verdicts.values(), key=lambda v: v.at)[-_VERDICTS_KEPT:]
        self._record_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomically(self._record_dir / "verdicts.json",
                              json.dumps({v.tree: asdict(v) for v in newest}, indent=1))


class Gate(Protocol):
    """What every caller asks of a pre-deploy gate."""

    def require(self, action: str, bypass_reason: str | None = None) -> GateVerdict: ...

    def install_hooks(self) -> bool: ...


class NoTestSuiteGate:
    """The public edition's gate. Its exported tree ships without `tests/`, so
    there is no tier to run; refusing would stop a buyer's backend from ever
    starting, and running nothing is not a pass to report as one."""

    SUMMARY = "the public edition ships without its test suite, so nothing was run"

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock

    def require(self, action: str, bypass_reason: str | None = None) -> GateVerdict:
        logger.info(f"Pre-deploy gate: {action} goes ahead; {self.SUMMARY}.")
        return GateVerdict(tree="public-edition", passed=True, summary=self.SUMMARY, at=self._clock())

    def install_hooks(self) -> bool:
        return False


def _checkout_gate() -> PredeployGate:
    logs_dir = Path(os.environ.get("SITE_OPS_LOGS_DIR") or PROJECT_ROOT / "logs")
    return PredeployGate(PROJECT_ROOT, logs_dir / "predeploy")


_GATES: Mapping[Edition, Callable[[], Gate]] = MappingProxyType({
    Edition.ESTATE: _checkout_gate,
    Edition.PUBLIC: NoTestSuiteGate,
})


#: Whether an edition's gate can be bypassed, so whether its CLI offers the flag
#: for it. The public edition runs no tier, so there is nothing to skip.
_BYPASS_OFFERED: Mapping[Edition, bool] = MappingProxyType({
    Edition.ESTATE: True,
    Edition.PUBLIC: False,
})


def bypass_offered(edition: Edition) -> bool:
    return _BYPASS_OFFERED[edition]


def gate_for(edition: Edition) -> Gate:
    """The gate one edition uses: the unit tier in the estate, none in the public tree."""
    return _GATES[edition]()


def predeploy_gate() -> Gate:
    """The gate for this checkout. Looked up through this module at call time
    (`gate.predeploy_gate()`), so the test suite can stand in a fake for every
    caller at once."""
    return gate_for(Edition.from_environment())


def bypass_reason_from_environment() -> str | None:
    """The hook's bypass: git push cannot pass a flag, so the reason comes from the environment."""
    return os.environ.get(BYPASS_ENV)

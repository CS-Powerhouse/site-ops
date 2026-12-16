"""SSHExecutor: runs commands on a site's server over one paramiko login, its own or a shared one.

The host-key policy is `ssh_host_keys.py`, running a command on a channel is
`ssh_channel.py`, and what this machine offers for logins is `ssh_discovery.py`;
their names are re-exported here so existing imports keep working.
"""
import functools
import inspect
import io
import os
import time
import paramiko
from typing import Callable, Dict, Any, Iterable, Optional
from src.execution.base import BaseExecutor, CommandResult
from src.logging.logger import logger
from src.execution import ssh_connect_policy as policy
from src.execution import ssh_discovery
from src.execution.ssh_channel import (
    CHUNK_BYTES,
    ChannelRunner,
    StreamCollector,
    exit_status,
    not_connected,
    read_output,
    stdin_from,
    stdout_to_file,
    uninitialized,
)
from src.execution.ssh_host_keys import MANAGER_KNOWN_HOSTS, configure_host_key_verification
from src.execution.ssh_pool import SharedConnection, SSHConnectionPool, connection_key

#: Seconds between keepalive packets on a shared login, so a host that drops idle
#: connections does not do it between two tasks.
KEEPALIVE_SECONDS = 30


def _on_shared_channel(method: Callable[..., CommandResult]) -> Callable[..., CommandResult]:
    """Run a command method inside one of its shared login's channel slots.

    A no-op for an executor with its own login. For a pooled one the login is
    made first, so the slot to wait for exists; a failure to connect is the same
    failed CommandResult the method itself would have returned.
    """
    signature = inspect.signature(method)

    @functools.wraps(method)
    def wrapper(self: "SSHExecutor", *args: Any, **kwargs: Any) -> CommandResult:
        if self._pool is None:
            return method(self, *args, **kwargs)
        try:
            self.connect()
        except Exception as e:
            return not_connected(e)
        lease = self._lease
        if lease is None:
            return uninitialized()
        # Waiting for a slot is bounded by the command's own timeout: a login whose
        # four channels are all stuck must fail the next caller, not hold it for good.
        arguments = signature.bind(self, *args, **kwargs)
        arguments.apply_defaults()
        timeout = arguments.arguments["timeout"]
        if not lease.slots.acquire(timeout=timeout):
            return CommandResult(
                exit_code=-1, stdout="", success=False,
                stderr=f"Timed out after {timeout} seconds waiting for a free channel on the shared SSH login.")
        try:
            return method(self, *args, **kwargs)
        finally:
            lease.slots.release()
    return wrapper


class SSHExecutor(BaseExecutor):
    def __init__(self, host: str, port: int, user: str, credentials: Dict[str, Any],
                 pool: Optional[SSHConnectionPool] = None):
        self.host = host
        self.port = port
        self.user = user
        self.credentials = credentials
        self.client: Optional[paramiko.SSHClient] = None
        self.connected = False
        # With a pool, the login is shared with every other executor for the same
        # host and user (ssh_pool.py); `disconnect` then lets go of it rather than
        # closing it. Without one, this executor owns its login, as it always did.
        self._pool = pool
        self._lease: Optional[SharedConnection] = None

    # Trust on first use (ssh_host_keys.py). A class attribute so a test or a
    # caller can point the executor at another store.
    MANAGER_KNOWN_HOSTS = MANAGER_KNOWN_HOSTS

    @classmethod
    def _configure_host_key_verification(cls, client: paramiko.SSHClient) -> None:
        configure_host_key_verification(client, cls.MANAGER_KNOWN_HOSTS)

    def _parse_private_key(self, key_string: str, password: Optional[str] = None) -> paramiko.PKey:
        """
        Attempt to parse a private key string using different key types.
        """
        key_classes = []
        for name in ["Ed25519Key", "RSAKey", "ECDSAKey", "DSSKey"]:
            cls = getattr(paramiko, name, None)
            if cls is not None:
                key_classes.append(cls)

        for key_class in key_classes:
            try:
                return key_class.from_private_key(io.StringIO(key_string), password=password)
            except paramiko.SSHException:
                continue
        raise ValueError("Invalid private key format or passphrase.")

    def _load_private_key(self, key_string: str, ssh_password: Optional[str]) -> tuple[paramiko.PKey, bool]:
        """The key, and whether `ssh_password` was needed to decrypt it (so it is the passphrase).

        An unencrypted key parses without a passphrase and leaves the password
        to be the login's; only a key that will not open without one is
        retried with it.
        """
        try:
            return self._parse_private_key(key_string, password=None), False
        except ValueError:
            if not ssh_password:
                raise
        return self._parse_private_key(key_string, password=ssh_password), True

    def connect(self) -> bool:
        """
        Establish connection via SSH. Reuse existing connection if healthy.
        """
        if self.connected and self.client:
            # Check if connection is active
            transport = self.client.get_transport()
            if transport and transport.is_active():
                return True
            else:
                self.disconnect()
        if self._lease is not None:
            self.disconnect()  # a login that failed under us: let go of it before taking another

        if self._pool is not None:
            return self._connect_shared()
        try:
            self._dial()
            self.connected = True
            return True
        except Exception as e:
            self.disconnect()
            raise ConnectionError(f"Failed to connect to {self.host}:{self.port} via SSH: {e}") from e

    def _connect_shared(self) -> bool:
        """Take the process's open login for this host and user, dialing only if there is none."""
        key = connection_key(self.host, self.port, self.user, self.credentials)
        try:
            lease = self._pool.acquire(key, self._dial)
        except Exception as e:
            self.disconnect()
            raise ConnectionError(f"Failed to connect to {self.host}:{self.port} via SSH: {e}") from e
        self._lease = lease
        self.client = lease.client
        self.connected = True
        return True

    def _key_and_login_password(self) -> tuple[Optional[paramiko.PKey], Optional[str]]:
        """The private key to offer (if one loads) and the password to send as the login's.

        A password that unlocked the key is its passphrase, not this account's
        login password, so it is never also offered to the server as one.
        """
        pkey = None
        passphrase_used = False
        private_key_str = self.credentials.get("ssh_private_key")
        ssh_password = self.credentials.get("ssh_password")

        if private_key_str:
            private_key_str = private_key_str.strip()
            # If it is a path rather than the raw PEM key content
            if not private_key_str.startswith("-----BEGIN") and "\n" not in private_key_str:
                expanded_path = os.path.expanduser(private_key_str)
                if os.path.exists(expanded_path) and os.path.isfile(expanded_path):
                    try:
                        with open(expanded_path, "r", encoding="utf-8", errors="ignore") as f:
                            private_key_str = f.read().strip()
                    except Exception as e:
                        logger.warning(
                            f"Could not read SSH private key file '{expanded_path}' for {self.host}: {e}. "
                            f"Falling back to password/agent authentication."
                        )

            try:
                pkey, passphrase_used = self._load_private_key(private_key_str, ssh_password)
            except Exception as e:
                logger.warning(
                    f"Could not parse the SSH private key for {self.host}: {e}. "
                    f"Falling back to password/agent authentication."
                )
                pkey = None
        return pkey, (None if passphrase_used else ssh_password)

    def _dial(self) -> paramiko.SSHClient:
        """Open a login of this executor's own (with the retry and pacing policy) and return it."""
        self.client = paramiko.SSHClient()
        self._configure_host_key_verification(self.client)

        pkey, ssh_password = self._key_and_login_password()

        connect_kwargs = {
            "hostname": self.host,
            "port": self.port,
            "username": self.user,
            "timeout": 15,
            "banner_timeout": 15
        }

        if pkey:
            connect_kwargs["pkey"] = pkey
        if ssh_password:
            connect_kwargs["password"] = ssh_password

        self._connect_with_retry(connect_kwargs)
        # One line per real handshake, so connections per sweep can be counted from app.log.
        logger.info(f"SSH login opened to {self.host}:{self.port} as {self.user}"
                    f"{' (shared)' if self._pool is not None else ''}.")
        if self._pool is not None:
            transport = self.client.get_transport()
            if transport is not None:
                transport.set_keepalive(KEEPALIVE_SECONDS)
        return self.client

    def _note_transport_failure(self) -> None:
        """A command failed on a dead transport: this executor must redial, and a shared login must not be handed on."""
        self.connected = False
        if self._lease is not None and not self._lease.is_alive():
            self._pool.discard(self._lease)

    def _connect_with_retry(self, connect_kwargs: Dict[str, Any]) -> None:
        """Connect, repeating a handshake that was cut off (see ssh_connect_policy).

        Every attempt waits its turn at the process-wide pacer, and a fresh
        client is made for each: a half-open paramiko client is not reusable.
        """
        attempts = policy.CONNECT_ATTEMPTS
        for attempt in range(1, attempts + 1):
            policy.PROCESS_PACER.wait_turn(self.host, self.port)
            try:
                self.client.connect(**connect_kwargs)
                return
            except Exception as e:
                if attempt == attempts or not policy.is_transient(e):
                    raise
                delay = policy.RETRY_DELAYS[min(attempt - 1, len(policy.RETRY_DELAYS) - 1)]
                logger.warning(
                    f"SSH connect to {self.host}:{self.port} failed ({e}); "
                    f"retrying in {delay:g}s (attempt {attempt + 1} of {attempts})."
                )
                self._reset_client()
                time.sleep(delay)

    def _reset_client(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass
        self.client = paramiko.SSHClient()
        self._configure_host_key_verification(self.client)

    _exit_status = staticmethod(exit_status)

    def _run(self, command: str, timeout: float, collect: StreamCollector) -> CommandResult:
        """Connect if needed, then run `command` on a channel of this executor's login."""
        if not self.connected:
            try:
                self.connect()
            except Exception as e:
                return not_connected(e)

        if not self.client:
            return uninitialized()

        return ChannelRunner(self.client, self._note_transport_failure).run(command, timeout, collect)

    @_on_shared_channel
    def execute(self, command: str, timeout: int = 30) -> CommandResult:
        """
        Execute command on the remote server via SSH.
        Automatically connects if not already connected.
        """
        return self._run(command, timeout, read_output)

    @_on_shared_channel
    def execute_stream(self, command: str, local_file_path: str, timeout: int = 60) -> CommandResult:
        """
        Execute command remotely and stream stdout directly into a local file.
        """
        return self._run(command, timeout, stdout_to_file(local_file_path))

    def execute_stream_input(self, command: str, local_file_path: str, timeout: int = 60) -> CommandResult:
        """
        Execute command remotely and stream a local file directly into command's stdin.
        """
        def chunks():
            with open(local_file_path, "rb") as f:
                while True:
                    chunk = f.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    yield chunk

        return self._run_with_stdin(command, chunks(), timeout)

    def execute_input(self, command: str, data: bytes, timeout: int = 60) -> CommandResult:
        """
        Execute command remotely with `data` as its stdin, never touching a local file.

        For input that must not land on this machine's disk -- a generated file
        carrying a credential, which install-relay-db pipes to the server this
        way rather than staging it in a temporary file first.
        """
        return self._run_with_stdin(command, iter((data,)), timeout)

    @_on_shared_channel
    def _run_with_stdin(self, command: str, chunks: Iterable[bytes], timeout: int) -> CommandResult:
        """Run `command`, write each chunk to its stdin, close it, and collect the result."""
        return self._run(command, timeout, stdin_from(chunks))

    # What this machine offers for logins (ssh_discovery.py).
    get_agent_keys = staticmethod(ssh_discovery.agent_keys)
    parse_ssh_config = staticmethod(ssh_discovery.parse_ssh_config)

    def disconnect(self) -> None:
        """
        Close SSH connection and reset status.

        A shared login is let go of, not closed: the pool closes it once nobody
        holds it and it has sat idle, and at once if it is dead.
        """
        lease, self._lease = self._lease, None
        if lease is not None:
            self.client = None
            self.connected = False
            if not lease.is_alive():
                self._pool.discard(lease)
            self._pool.release(lease)
            return
        if self.client:
            try:
                self.client.close()
            except Exception:
                # Connection already closed or corrupted; best-effort cleanup. Reset state regardless.
                pass
            self.client = None
        self.connected = False

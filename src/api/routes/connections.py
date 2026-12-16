"""The SSH connection endpoints under /api/system: this machine's keys and ssh config, starting an agent, and a trial login."""
import os

from flask import Blueprint

from src.api.auth import require_api_key
from src.api.request_body import json_body
from src.api.response import ok, err, server_error

connections_bp = Blueprint("connections", __name__)


class ConnectionsController:
    """What this machine offers for SSH logins, and a login tried before a site is saved."""

    @staticmethod
    @require_api_key
    def get_ssh_keys():
        """Discover active SSH Agent keys and keys inside ~/.ssh folder."""
        from pathlib import Path
        from src.execution.ssh import SSHExecutor

        agent_active, agent_keys = SSHExecutor.get_agent_keys()

        ssh_dir = Path.home() / ".ssh"
        discovered_keys = []
        if ssh_dir.exists() and ssh_dir.is_dir():
            for entry in ssh_dir.iterdir():
                if entry.is_file():
                    name = entry.name
                    if name in ["known_hosts", "authorized_keys", "config", "environment"] or name.endswith(".pub"):
                         continue
                    try:
                        with open(entry, "r", encoding="utf-8", errors="ignore") as f:
                            first_line = f.readline()
                            if "PRIVATE KEY" in first_line:
                                discovered_keys.append({
                                    "name": name,
                                    "path": str(entry),
                                    "type": first_line.strip("- \n\r")
                                })
                    except Exception:
                        # Malformed key file or read error; skip it, continue listing others
                        pass

        return ok({
                "agent_active": agent_active or ("SSH_AUTH_SOCK" in os.environ),
                "agent_keys": agent_keys,
                "keys": discovered_keys
            })

    @staticmethod
    @require_api_key
    def get_ssh_config():
        """Discover hosts and profiles defined in ~/.ssh/config."""
        from pathlib import Path
        from src.execution.ssh import SSHExecutor

        ssh_config_path = Path.home() / ".ssh" / "config"
        profiles = SSHExecutor.parse_ssh_config(str(ssh_config_path))

        return ok({
                "profiles": profiles
            })

    @staticmethod
    @require_api_key
    def start_ssh_agent():
        """Programmatically start a user-space ssh-agent process and update os.environ."""
        from src.execution.local import LocalExecutor
        import re
        import platform
        from pathlib import Path

        # Determine the ssh-agent command to run
        ssh_agent_cmd = "ssh-agent -s"
        if platform.system() == "Windows":
            # Prefer Git's ssh-agent.exe because it runs in user-space and does not require the system service to be enabled
            default_paths = [
                Path(os.environ.get("SystemDrive", "C:")) / "Program Files" / "Git" / "usr" / "bin" / "ssh-agent.exe",
                Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32" / "OpenSSH" / "ssh-agent.exe",
            ]
            for path in default_paths:
                if path.exists():
                    ssh_agent_cmd = f'"{str(path)}" -s'
                    break

        try:
            executor = LocalExecutor()
            result = executor.execute(ssh_agent_cmd)
            if not result.success:
                err_msg = result.stderr or result.stdout or ""
                if "1058" in err_msg or "disabled" in err_msg.lower():
                    err_msg = "The Windows OpenSSH Authentication Agent service is disabled (Error 1058). Please enable it by running 'Set-Service -Name ssh-agent -StartupType Manual' in an Administrator PowerShell first."
                return err(f"Failed to start ssh-agent: {err_msg}", 500)

            stdout = result.stdout

            # Parse SSH_AUTH_SOCK and SSH_AGENT_PID
            auth_sock_match = re.search(r'SSH_AUTH_SOCK=(.*?);', stdout)
            agent_pid_match = re.search(r'SSH_AGENT_PID=(\d+);', stdout)

            if auth_sock_match:
                sock_path = auth_sock_match.group(1).strip()
                os.environ["SSH_AUTH_SOCK"] = sock_path

                pid = None
                if agent_pid_match:
                    pid = agent_pid_match.group(1).strip()
                    os.environ["SSH_AGENT_PID"] = pid

                return ok({
                        "ssh_auth_sock": sock_path,
                        "ssh_agent_pid": pid
                    })
            else:
                return err(f"Failed to parse SSH_AUTH_SOCK from ssh-agent output: {stdout}", 500)

        except Exception as e:
            return server_error(e, "Failed to run ssh-agent")

    @staticmethod
    @require_api_key
    def test_connection():
        """Try an SSH login from the site form before saving; a stored secret only goes to its own host."""
        from src.config.loader import load_raw_credentials, load_raw_sites_config
        from src.execution import get_executor
        from src.execution.connection_probe import ConnectionProbe, ConnectionProbeRefused

        body = json_body()
        probe = ConnectionProbe(load_raw_credentials(), load_raw_sites_config(), get_executor)
        try:
            outcome = probe.run(body.get("site_config") or {}, body.get("credentials") or {})
        except ConnectionProbeRefused as refused:
            return err(str(refused), 400)
        except Exception as e:  # noqa: BLE001 -- any login failure is the answer this endpoint gives
            return err(str(e), 400)
        return ok({"message": outcome.message, "wp_path_status": outcome.wp_path_status})


connections_bp.route("/ssh-keys", methods=["GET"])(ConnectionsController.get_ssh_keys)
connections_bp.route("/ssh-config", methods=["GET"])(ConnectionsController.get_ssh_config)
connections_bp.route("/ssh-agent/start", methods=["POST"])(ConnectionsController.start_ssh_agent)
connections_bp.route("/test-connection", methods=["POST"])(ConnectionsController.test_connection)

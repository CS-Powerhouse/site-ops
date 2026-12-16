"""What this machine offers for SSH logins: the running agent's keys and the profiles in ~/.ssh/config."""
from __future__ import annotations

import os
from typing import Any

import paramiko


def agent_keys() -> tuple[bool, list[str]]:
    """Query active SSH Agent keys safely."""
    agent_active = False
    agent_keys = []
    try:
        agent = paramiko.Agent()
        keys = agent.get_keys()
        if keys:
            agent_active = True
            agent_keys = [f"{k.get_name()}: {k.get_base64()[:16]}..." for k in keys]
    except Exception:
        # SSH agent not running or inaccessible; optional info for diagnostics. Return empty list.
        pass
    return agent_active, agent_keys


def parse_ssh_config(config_path: str) -> list[dict[str, Any]]:
    """Parse ~/.ssh/config profiles into structured list."""
    profiles = []
    if os.path.exists(config_path) and os.path.isfile(config_path):
        try:
            with open(config_path, "r", encoding="utf-8", errors="ignore") as f:
                ssh_config = paramiko.SSHConfig()
                ssh_config.parse(f)
                for host in ssh_config.get_hostnames():
                    if host == "*":
                        continue
                    lookup = ssh_config.lookup(host)
                    profiles.append({
                        "host_alias": host,
                        "hostname": lookup.get("hostname", ""),
                        "user": lookup.get("user", ""),
                        "port": int(lookup.get("port", 22)),
                        "identity_file": lookup.get("identityfile", [""])[0] if isinstance(lookup.get("identityfile"), list) else lookup.get("identityfile", "")
                    })
        except Exception:
            # SSH config format may be invalid or entries malformed; optional profile discovery. Return what parsed ok.
            pass
    return profiles

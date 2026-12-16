"""How a CLI verb here reads a value the operator types, secret or not.

One definition for every verb that stores a credential (set-paypal-keys,
set-vendor-key). A secret is never an argument -- the process list and shell
history would keep it -- so it comes from a hidden prompt on a terminal (paste
with a right-click on Windows terminals) or from the next line of piped stdin.
"""
from __future__ import annotations

import getpass
import sys


def read_value(prompt: str, hidden: bool) -> str:
    """One value, from a prompt on a terminal or the next line of piped stdin."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().strip()
    return (getpass.getpass(prompt) if hidden else input(prompt)).strip()

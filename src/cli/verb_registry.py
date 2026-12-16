"""The shape both verb modules register through (`public_verbs.py`, `estate_verbs.py`)."""
from __future__ import annotations

from collections.abc import Callable

#: register(name, command_class, setup=None): `setup` adds the verb's arguments to its subparser.
Register = Callable[..., None]

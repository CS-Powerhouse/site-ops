"""Reads a `KEY=VALUE` file the way python-dotenv's `dotenv_values` does, with the standard library only.

Login and settings files written by tools and by hand hold comment lines, plain
`KEY=value` lines and sometimes a quoted value. This package takes no
dependency, so it carries the subset of python-dotenv such files actually use:

- blank lines and `#` comment lines are skipped, and so is a line with no `=`;
- an optional leading `export ` is dropped;
- a value in single or double quotes is taken up to its closing quote, and a
  double-quoted value has `\\"`, `\\\\` and `\\n` unescaped;
- an unquoted value is stripped, and anything from ` #` onward is a comment.

Values are returned as read; nothing here logs or prints one, because these
files hold passwords.
"""

from __future__ import annotations

from pathlib import Path

_EXPORT_PREFIX = "export "
_DOUBLE_QUOTE_ESCAPES = {'"': '"', "\\": "\\", "n": "\n"}


class EnvFileReader:
    """Parses one `KEY=VALUE` file into a dictionary of its values."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def read(self) -> dict[str, str]:
        """Every key the file sets. Raises `OSError` when the file cannot be read; the caller words why it matters."""
        values: dict[str, str] = {}
        for line in self._path.read_text(encoding="utf-8").splitlines():
            entry = self._parse_line(line)
            if entry is not None:
                values[entry[0]] = entry[1]
        return values

    @classmethod
    def _parse_line(cls, line: str) -> tuple[str, str] | None:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            return None
        stripped = stripped.removeprefix(_EXPORT_PREFIX)
        key, raw_value = stripped.split("=", 1)
        key = key.strip()
        if not key:
            return None
        return key, cls._parse_value(raw_value.strip())

    @staticmethod
    def _parse_value(raw: str) -> str:
        if raw[:1] == "'":
            closing = raw.find("'", 1)
            return raw[1:closing] if closing != -1 else raw[1:]
        if raw[:1] == '"':
            return _unescape_double_quoted(raw[1:])
        comment = raw.find(" #")
        return (raw[:comment] if comment != -1 else raw).strip()


def _unescape_double_quoted(body: str) -> str:
    """The text up to the first unescaped `"`, with the three escapes python-dotenv honors resolved."""
    out: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == '"':
            break
        if char == "\\" and index + 1 < len(body) and body[index + 1] in _DOUBLE_QUOTE_ESCAPES:
            out.append(_DOUBLE_QUOTE_ESCAPES[body[index + 1]])
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)

"""libpq keyword/value connection strings (`host=... port=... user=...`), parsed and written with the standard library.

An app that configures the server address as a base DSN string and then puts
the login into it usually reaches for psycopg2's `make_dsn`. This module does
the same job without importing a driver, so code that resolves a login can
return a DSN and leave the choice of driver to the app.

The grammar is libpq's: `key = value` pairs separated by whitespace, where a
value is either bare or single-quoted with `\\'` and `\\\\` escapes. A value that
is empty or contains whitespace, a quote or a backslash is written quoted, so
`format_dsn(parse_dsn(text))` keeps every value intact. The URI form
(`postgresql://...`) is not handled and is refused rather than misread.
"""

from __future__ import annotations

_QUOTE = "'"
_BACKSLASH = "\\"


class DsnFormatError(ValueError):
    """A connection string this module cannot read as keyword/value pairs."""


class DsnParser:
    """Reads one keyword/value connection string into an ordered dictionary."""

    def __init__(self, text: str) -> None:
        if text.lstrip().startswith(("postgresql://", "postgres://")):
            raise DsnFormatError("a URI connection string is not supported here; use keyword/value form")
        self._text = text
        self._index = 0

    def parse(self) -> dict[str, str]:
        """Every keyword in the string, in the order written; a later repeat wins, as in libpq."""
        values: dict[str, str] = {}
        while self._skip_space():
            key = self._read_key()
            self._expect_equals(key)
            self._skip_space()
            values[key] = self._read_value()
        return values

    def _skip_space(self) -> bool:
        while self._index < len(self._text) and self._text[self._index].isspace():
            self._index += 1
        return self._index < len(self._text)

    def _read_key(self) -> str:
        start = self._index
        while self._index < len(self._text) and self._text[self._index] not in "= \t\r\n":
            self._index += 1
        return self._text[start:self._index]

    def _expect_equals(self, key: str) -> None:
        self._skip_space()
        if self._index >= len(self._text) or self._text[self._index] != "=":
            raise DsnFormatError(f"missing '=' after {key!r}")
        self._index += 1

    def _read_value(self) -> str:
        if self._index < len(self._text) and self._text[self._index] == _QUOTE:
            return self._read_quoted()
        start = self._index
        while self._index < len(self._text) and not self._text[self._index].isspace():
            self._index += 1
        return self._text[start:self._index]

    def _read_quoted(self) -> str:
        self._index += 1
        out: list[str] = []
        while self._index < len(self._text):
            char = self._text[self._index]
            if char == _BACKSLASH and self._index + 1 < len(self._text):
                out.append(self._text[self._index + 1])
                self._index += 2
                continue
            self._index += 1
            if char == _QUOTE:
                return "".join(out)
            out.append(char)
        raise DsnFormatError("unterminated quoted value")


def parse_dsn(text: str) -> dict[str, str]:
    """The keyword/value pairs of a libpq connection string."""
    return DsnParser(text).parse()


def format_dsn(values: dict[str, str | int]) -> str:
    """A libpq connection string from keyword/value pairs, quoting each value that needs it."""
    return " ".join(f"{key}={_quote(str(value))}" for key, value in values.items())


def merge_dsn(base: str, **overrides: str | int | None) -> str:
    """`base` with each non-None override set, as psycopg2's `make_dsn(base, **overrides)` does.

    Keywords already in `base` keep their position; new ones are appended.
    """
    values: dict[str, str | int] = dict(parse_dsn(base))
    values.update({key: value for key, value in overrides.items() if value is not None})
    return format_dsn(values)


def _quote(value: str) -> str:
    needs_quoting = value == "" or any(char.isspace() or char in (_QUOTE, _BACKSLASH) for char in value)
    if not needs_quoting:
        return value
    escaped = value.replace(_BACKSLASH, _BACKSLASH * 2).replace(_QUOTE, _BACKSLASH + _QUOTE)
    return f"{_QUOTE}{escaped}{_QUOTE}"

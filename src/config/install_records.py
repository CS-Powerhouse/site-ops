"""Install records: what an installer placed on a site's server outside any deploy.

A deploy replaces `_site/` wholesale and writes a manifest of what it shipped,
so the stray-PHP check can derive what a deploy put there. Some files are
placed by hand-run installers instead, and survive every deploy on purpose:
the relay's database login, the canary and reCAPTCHA secrets (this app's own
installers, through `remote_php.PhpConfigFile`), and the page lock
gate's `lock-gate.php` and `lock-gate-lib/` (the deploy tool's `install-lock-gate.sh`).

Until 09/23/2026 Site Ops knew about those only through hand-kept lists --
`expect_php` in the untracked `sites.yaml`, then a code tuple for this app's
own installers -- and a newly installed file was reported as PHP nobody
shipped until somebody typed it in. The ruling that day: every installer
records what it placed, on the server, and the check trusts exactly that.

THE CONTRACT, shared with the deploy tool's `remote-ops.sh`
(`_install_record_lines`), which writes the same shape from shell:

  data/install-records/<path with '/' spelled '__'>.json
  {"schema_version": 1, "path": "lock-gate.php", "kind": "file",
   "installed_at": "2026-09-23T00:00:00Z", "source": "install-lock-gate.sh"}

One file per installed path, so two installers never read-modify-write the
same list and cannot overwrite each other's entries. `kind` is "dir" for a
directory installed as a unit: its contents, and the installer's own `.bak` and
`.prerollback.bak` copies of it, are all expected.
"""

from __future__ import annotations

import json
import posixpath
from dataclasses import dataclass
from enum import Enum

from src.config.php_literal import php_quote

#: Where records live, relative to the site's web root. Inside the sealed
#: `data/` directory, so a record is read over SSH and never served.
INSTALL_RECORDS_DIR = "data/install-records"

RECORD_SCHEMA_VERSION = 1

#: The copies `remote_push_dir` and its rollback keep of a directory beside it.
DIR_BACKUP_SUFFIXES = ("", ".bak", ".prerollback.bak")


class RecordKind(str, Enum):
    FILE = "file"
    DIR = "dir"


def record_filename(path: str) -> str:
    """The record's own file name for an installed `path`."""
    return path.replace("/", "__") + ".json"


def is_safe_relative_path(path: str) -> bool:
    """A root-relative path that cannot point outside the web root."""
    if not path or path.startswith("/") or "\\" in path:
        return False
    return ".." not in path.split("/") and posixpath.normpath(path) == path


@dataclass(frozen=True)
class InstallRecord:
    """One installed path, as its installer recorded it."""

    path: str
    kind: RecordKind
    source: str

    @classmethod
    def from_json(cls, text: str) -> InstallRecord | None:
        """The record in `text`, or None when it is not one this app can trust.

        None rather than an exception: a malformed record excuses nothing, so
        the file it meant to cover is reported as a stray, which is the safe
        way to be wrong.
        """
        try:
            data = json.loads(text)
            kind = RecordKind(data.get("kind"))
        except (ValueError, TypeError, AttributeError):
            return None
        path = data.get("path")
        if data.get("schema_version") != RECORD_SCHEMA_VERSION or not isinstance(path, str):
            return None
        if not is_safe_relative_path(path):
            return None
        return cls(path=path, kind=kind, source=str(data.get("source") or "unknown"))

    @property
    def expected_paths(self) -> list[str]:
        """Exact paths this record accounts for."""
        return [self.path] if self.kind is RecordKind.FILE else []

    @property
    def ignored_prefixes(self) -> list[str]:
        """Directory prefixes this record accounts for, each ending in '/'."""
        if self.kind is not RecordKind.DIR:
            return []
        return [f"{self.path}{suffix}/" for suffix in DIR_BACKUP_SUFFIXES]


class InstallRecordPhp:
    """PHP lines that write one install record on the server.

    Rendered into the same script as the install itself (PhpConfigFile), so a
    file and its record land together or the script exits 1 -- never an
    installed file with no record for the next check to find. Written to a
    temporary name and renamed, like the file it records.
    """

    def __init__(self, root: str, path: str, kind: RecordKind, source: str) -> None:
        if not is_safe_relative_path(path):
            raise ValueError(f"{path!r} is not a safe path relative to the web root")
        self.root = root.rstrip("/")
        self.path = path
        self.kind = kind
        self.source = source

    def render_lines(self, require_existing: bool = False) -> list[str]:
        """The PHP. With `require_existing`, refuse unless the path is already
        there -- how a file installed before records existed is adopted."""
        quote = php_quote
        target = f"{self.root}/{self.path}"
        lines: list[str] = []
        if require_existing:
            test = "is_dir" if self.kind is RecordKind.DIR else "is_file"
            lines += [
                f"if (!{test}('{quote(target)}')) {{",
                f"    echo '  FAILED: {quote(self.path)} is not on the server as a {self.kind.value}', PHP_EOL; exit(1);",
                "}",
            ]
        lines += [
            f"$recDir = '{quote(self.root + '/' + INSTALL_RECORDS_DIR)}';",
            "if (!is_dir($recDir) && !@mkdir($recDir, 0700, true) && !is_dir($recDir)) {",
            f"    echo '  FAILED: could not create {INSTALL_RECORDS_DIR}/', PHP_EOL; exit(1);",
            "}",
            "$rec = json_encode(["
            f"'schema_version' => {RECORD_SCHEMA_VERSION}, "
            f"'path' => '{quote(self.path)}', "
            f"'kind' => '{self.kind.value}', "
            "'installed_at' => gmdate('Y-m-d\\TH:i:s\\Z'), "
            f"'source' => '{quote(self.source)}'"
            "], JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES) . PHP_EOL;",
            f"$recFile = $recDir . '/{quote(record_filename(self.path))}';",
            "$recTmp = $recFile . '.' . getmypid() . '.tmp';",
            "if (@file_put_contents($recTmp, $rec) === false || !@chmod($recTmp, 0600) || !@rename($recTmp, $recFile)) {",
            "    @unlink($recTmp);",
            f"    echo '  FAILED: could not write the install record for {quote(self.path)}', PHP_EOL; exit(1);",
            "}",
            f"echo '  recorded {quote(self.path)} in {INSTALL_RECORDS_DIR}/', PHP_EOL;",
        ]
        return lines


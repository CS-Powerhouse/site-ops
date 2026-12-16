"""The app log read as entries: one per logged line, with continuation lines folded into the entry above."""
from __future__ import annotations

import re

#: `[timestamp] [LEVEL] message`, the logger's own line shape (src/logging/logger.py).
LOG_LINE = re.compile(r'^\[([^\]]+)\]\s+\[([^\]]+)\]\s+(.*)$')


def parse_log_lines(lines: list[str]) -> list[dict]:
    """Every non-blank line as {timestamp, level, message}; a line of another shape (a stack trace) joins the entry above."""
    parsed_entries = []
    for line in lines:
        line_str = line.strip()
        if not line_str:
            continue
        match = LOG_LINE.match(line_str)
        if match:
            parsed_entries.append({
                "timestamp": match.group(1),
                "level": match.group(2),
                "message": match.group(3)
            })
        else:
            if parsed_entries:
                # Append details (like stacktrace) to the last entry
                parsed_entries[-1]["message"] += "\n" + line_str
            else:
                parsed_entries.append({
                    "timestamp": "",
                    "level": "INFO",
                    "message": line_str
                })
    return parsed_entries


def legacy_lines(entries: list[dict]) -> list[str]:
    """The entries rebuilt as raw log lines, for the dashboard's older `lines` field."""
    lines = []
    for entry in entries:
        ts_part = f"[{entry['timestamp']}] " if entry['timestamp'] else ""
        lvl_part = f"[{entry['level']}] " if entry['level'] else ""
        lines.append(f"{ts_part}{lvl_part}{entry['message']}")
    return lines

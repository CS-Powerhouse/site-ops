"""Prune old backups and logs (`setup-gdrive` is estate-only, in drive_setup.py).

Moved out of commands.py, unchanged.
"""

from __future__ import annotations

import argparse
import os

import dotenv

from src.cli.commands import BaseCommand
from src.config.loader import ENV_PATH
from src.display.counts import counted


class CleanupCommand(BaseCommand):
    """Run system cleanup to prune old backups and log entries."""

    def execute(self, args: argparse.Namespace) -> int:
        dotenv.load_dotenv(ENV_PATH)

        days = args.days
        log_days = days
        keep = args.keep
        if keep is None:
            try:
                keep = int(os.getenv("BACKUP_KEEP_PER_SITE", "5"))
            except Exception:
                print(f"  [WARNING] BACKUP_KEEP_PER_SITE='{os.getenv('BACKUP_KEEP_PER_SITE')}' is not a valid "
                      f"integer; falling back to 5.")
                keep = 5
        if days is None:
            try:
                days = int(os.getenv("BACKUP_RETENTION_DAYS", "30"))
            except Exception:
                print(f"  [WARNING] BACKUP_RETENTION_DAYS='{os.getenv('BACKUP_RETENTION_DAYS')}' is not a valid "
                      f"integer; falling back to 30 days.")
                days = 30
            try:
                log_days = int(os.getenv("LOG_RETENTION_DAYS", "30"))
            except Exception:
                print(f"  [WARNING] LOG_RETENTION_DAYS='{os.getenv('LOG_RETENTION_DAYS')}' is not a valid "
                      f"integer; falling back to 30 days.")
                log_days = 30
        else:
            log_days = days

        keep_note = f"keep {keep} per site" if keep > 0 else "no per-site count limit"
        print(f"Starting system cleanup (backup retention: {days} days, {keep_note}, log retention: {log_days} days)...")

        from src.logging.cleanup import CleanupManager
        cleanup_mgr = CleanupManager()
        failed_steps = []

        if not args.logs_only:
            print(f"Cleaning up old backups (retention: {days} days, {keep_note})...")
            try:
                deleted_backups = cleanup_mgr.cleanup_old_backups(days, keep)
                print(f"  [SUCCESS] Deleted {deleted_backups} old backups.")
            except Exception as e:
                print(f"  [ERROR] Backup cleanup failed: {e}")
                failed_steps.append("backups")

        if not args.backups_only:
            print(f"Pruning old health/update JSONL log entries and app.log (retention: {log_days} days)...")
            try:
                pruned_logs = cleanup_mgr.cleanup_old_logs(log_days)
                print(f"  [SUCCESS] Pruned {counted(pruned_logs, 'log file')}.")
            except Exception as e:
                print(f"  [ERROR] Log cleanup failed: {e}")
                failed_steps.append("logs")

        # A failed step is an exit 1, so a scheduled run that stops pruning is
        # seen as failing rather than reporting success every day.
        if failed_steps:
            print(f"Cleanup finished with errors ({', '.join(failed_steps)}).")
            return 1
        print("Cleanup completed successfully.")
        return 0

"""The sentence an update's result carries about its automatic rollback."""
from __future__ import annotations


def describe_rollback(backup_id: str | None, rollback_ok: bool, rollback_error: str | None) -> str:
    """Say whether a failed update was rolled back, so a rollback that itself
    failed is never left out of the error: the core, plugin and
    theme updaters once reported only the update command's failure there."""
    if not backup_id:
        return "No backup was taken, so nothing was rolled back."
    if rollback_ok:
        return f"Rolled back to pre-update backup {backup_id}."
    return f"Rollback failed: {rollback_error or 'the restore reported failure'}."

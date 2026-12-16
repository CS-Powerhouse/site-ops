import { useState } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";
import { TYPED_DELETE } from "../../hooks/useConfirm";
import { formatDateTime } from "../../utils/formatDate";

const BACKUP_CREATED = "Backup created successfully!";
const RESTORE_COMPLETED = "Restore completed successfully!";

/**
 * A site's backups: listing, creating, restoring and deleting. WordPress-era;
 * a static site only ever deletes archives left from before it migrated.
 * `onRestored` reloads the whole page, since a restore changes everything.
 */
export function useSiteBackups(siteName, { pollTask, confirm, onRestored }) {
    const [backups, setBackups] = useState([]);
    const [loadingBackups, setLoadingBackups] = useState(false);
    const [includeMedia, setIncludeMedia] = useState(false);

    const loadBackups = async () => {
        setLoadingBackups(true);
        try {
            setBackups(await api.getBackups(siteName));
        } catch (error) {
            console.error("Failed to load backups:", error);
        } finally {
            setLoadingBackups(false);
        }
    };

    const createBackup = async (label) => {
        try {
            showToast(`Initiating backup for ${label}...`, "info");
            const description = `Manual Backup via Dashboard (${formatDateTime(new Date())})`;
            const task = await api.createBackup(siteName, description, includeMedia);
            pollTask(task.task_id, BACKUP_CREATED, loadBackups);
        } catch (error) {
            showToast(`Failed to trigger backup: ${error.message}`, "error");
        }
    };

    const restoreBackup = async (backupId, label) => {
        const ok = await confirm({
            title: "Restore this backup?",
            message: `The current state of ${label} will be overwritten with backup "${backupId}".`,
            confirmLabel: "Restore",
            destructive: true,
        });
        if (!ok) {
            return;
        }
        try {
            showToast(`Initiating restore for ${label}...`, "info");
            const task = await api.restoreBackup(siteName, backupId);
            pollTask(task.task_id, RESTORE_COMPLETED, onRestored);
        } catch (error) {
            showToast(`Failed to trigger restore: ${error.message}`, "error");
        }
    };

    const deleteBackup = async (backupId) => {
        const ok = await confirm({
            title: "Delete this backup?",
            message: `Backup "${backupId}" will be permanently removed. This cannot be undone.`,
            requireTyped: TYPED_DELETE,
            confirmLabel: "Delete backup",
            destructive: true,
        });
        if (!ok) {
            return;
        }
        try {
            await api.deleteBackup(siteName, backupId);
            showToast("Backup deleted.", "success");
            loadBackups();
        } catch (error) {
            showToast(`Failed to delete backup: ${error.message}`, "error");
        }
    };

    const resumableTasks = [
        { match: "Backup", successMsg: BACKUP_CREATED, callback: loadBackups },
        { match: "Restore", successMsg: RESTORE_COMPLETED, callback: onRestored },
    ];

    const reset = () => setBackups([]);

    return {
        backups, loadingBackups, includeMedia, setIncludeMedia,
        loadBackups, createBackup, restoreBackup, deleteBackup,
        resumableTasks, reset,
    };
}

import { useState, useEffect } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";
import { TYPED_DELETE, TYPED_RESTORE } from "../../hooks/useConfirm";

/**
 * This app's own configuration backups: list, create, restore, delete and
 * upload. Returns the exact props AdminBackupsTab takes. A restore replaces
 * the site list, so `onRestored` reloads it. Loads on mount.
 */
export function useSystemBackups({ confirm, onRestored }) {
    const [systemBackups, setSystemBackups] = useState([]);
    const [loadingSystemBackups, setLoadingSystemBackups] = useState(false);
    const [creatingSystemBackup, setCreatingSystemBackup] = useState(false);
    const [restoringSystemBackup, setRestoringSystemBackup] = useState(false);
    const [uploadingSystemBackup, setUploadingSystemBackup] = useState(false);

    const loadBackups = async () => {
        setLoadingSystemBackups(true);
        try {
            setSystemBackups((await api.getSystemBackups()) || []);
        } catch (error) {
            showToast(`Failed to load system backups: ${error.message}`, "error");
        } finally {
            setLoadingSystemBackups(false);
        }
    };

    useEffect(() => {
        loadBackups();
    }, []);

    const handleCreateSystemBackup = async () => {
        setCreatingSystemBackup(true);
        try {
            showToast((await api.createSystemBackup()).message, "success");
            await loadBackups();
        } catch (error) {
            showToast(`Failed to create system backup: ${error.message}`, "error");
        } finally {
            setCreatingSystemBackup(false);
        }
    };

    const handleRestoreSystemBackup = async (filename) => {
        const ok = await confirm({
            title: "Restore configuration from backup?",
            message: `This overwrites your current site configurations and credentials database with the contents of "${filename}". You may be logged out and need to sign in again.`,
            requireTyped: TYPED_RESTORE,
            confirmLabel: "Restore",
            destructive: true,
        });
        if (!ok) return;
        setRestoringSystemBackup(true);
        try {
            showToast((await api.restoreSystemBackup(filename)).message, "success");
            await onRestored();
            await loadBackups();
        } catch (error) {
            showToast(`Failed to restore system backup: ${error.message}`, "error");
        } finally {
            setRestoringSystemBackup(false);
        }
    };

    const handleDeleteSystemBackup = async (filename) => {
        const ok = await confirm({
            title: "Delete backup file?",
            message: `"${filename}" will be permanently removed. This cannot be undone.`,
            requireTyped: TYPED_DELETE,
            confirmLabel: "Delete backup",
            destructive: true,
        });
        if (!ok) return;
        try {
            showToast((await api.deleteSystemBackup(filename)).message, "success");
            await loadBackups();
        } catch (error) {
            showToast(`Failed to delete backup: ${error.message}`, "error");
        }
    };

    const handleUploadSystemBackup = async (event) => {
        const file = event.target.files[0];
        if (!file) return;
        if (!file.name.endsWith(".zip")) {
            showToast("Only ZIP files are supported.", "error");
            return;
        }
        const ok = await confirm({
            title: "Upload and restore configuration?",
            message: "This overwrites your current configuration files with the contents of the uploaded archive.",
            requireTyped: TYPED_RESTORE,
            confirmLabel: "Upload and restore",
            destructive: true,
        });
        if (!ok) return;
        setUploadingSystemBackup(true);
        try {
            showToast((await api.uploadSystemBackup(file)).message, "success");
            await onRestored();
            await loadBackups();
            event.target.value = null;
        } catch (error) {
            showToast(`Failed to upload/restore backup: ${error.message}`, "error");
        } finally {
            setUploadingSystemBackup(false);
        }
    };

    return {
        systemBackups, loadingSystemBackups, creatingSystemBackup, restoringSystemBackup, uploadingSystemBackup,
        handleCreateSystemBackup, handleRestoreSystemBackup, handleDeleteSystemBackup, handleUploadSystemBackup,
    };
}

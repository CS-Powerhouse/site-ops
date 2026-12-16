// The settings-backup API calls: list, create, restore, delete, download and upload the app's own backups.
import { ApiError, apiPath } from "./httpClient";
import { ApiArea } from "./apiArea";

export class SettingsBackupsClient extends ApiArea {
    // System Backups API
    getSystemBackups() {
        return this.http.request("/api/system/backups");
    }

    createSystemBackup() {
        return this.http.request("/api/system/backups/create", {
            method: "POST"
        });
    }

    restoreSystemBackup(filename) {
        return this.http.request("/api/system/backups/restore", {
            method: "POST",
            body: JSON.stringify({ filename })
        });
    }

    deleteSystemBackup(filename) {
        return this.http.request(apiPath`/api/system/backups/${filename}`, {
            method: "DELETE"
        });
    }

    async downloadSystemBackup(filename) {
        const response = await this.http.authorizedFetch(apiPath`/api/system/backups/${filename}/download`);
        if (!response.ok) {
            throw new ApiError(`Failed to download backup: ${response.status}`, response.status);
        }
        const blob = await response.blob();
        const downloadUrl = window.URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = downloadUrl;
        anchor.download = filename;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        window.URL.revokeObjectURL(downloadUrl);
    }

    uploadSystemBackup(file) {
        const formData = new FormData();
        formData.append("file", file);
        return this.http.request("/api/system/backups/upload", {
            method: "POST",
            body: formData
        });
    }
}

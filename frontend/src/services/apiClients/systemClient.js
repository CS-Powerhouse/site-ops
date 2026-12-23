// The backend's own API calls: status, edition, tasks, logs, SSH, connection tests, admin data and notes.
import { apiPath } from "./httpClient";
import { ApiArea } from "./apiArea";

export class SystemClient extends ApiArea {
    // System methods
    getSystemStatus() {
        return this.http.request("/api/system/status");
    }

    getCspBrowserStatus() {
        return this.http.request("/api/system/csp-browser-status");
    }

    getOpenProblems() {
        return this.http.request("/api/system/open-problems");
    }

    getEdition() {
        return this.http.request("/api/system/edition");
    }

    getSystemMode() {
        return this.http.request("/api/system/mode");
    }

    getTaskStatus(taskId) {
        return this.http.request(apiPath`/api/tasks/${taskId}`);
    }

    getSystemLogs(limit = 100, level = "", query = "") {
        return this.http.request(`/api/system/logs?limit=${limit}&level=${encodeURIComponent(level)}&query=${encodeURIComponent(query)}`);
    }

    getSSHKeys() {
        return this.http.request("/api/system/ssh-keys");
    }

    getSSHConfig() {
        return this.http.request("/api/system/ssh-config");
    }

    startSSHAgent() {
        return this.http.request("/api/system/ssh-agent/start", {
            method: "POST"
        });
    }

    testConnection(siteConfig, credentials) {
        return this.http.request("/api/system/test-connection", {
            method: "POST",
            body: JSON.stringify({ site_config: siteConfig, credentials })
        });
    }

    getAdminData() {
        return this.http.request("/api/system/admin-data");
    }

    updateAdminData(data) {
        return this.http.request("/api/system/admin-data", {
            method: "PUT",
            body: JSON.stringify(data)
        });
    }

    getNotes() {
        return this.http.request("/api/system/notes");
    }

    updateNotes(notes) {
        return this.http.request("/api/system/notes", {
            method: "PUT",
            body: JSON.stringify({ notes })
        });
    }
}

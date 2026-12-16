// The WordPress-only API calls (dormant: no site runs WordPress): backups, updates, vulnerability scans, users and git.
import { apiPath } from "./httpClient";
import { ApiArea } from "./apiArea";

export class WordPressClient extends ApiArea {
    // Backup methods
    getBackups(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/backups`);
    }

    createBackup(siteName, description, includeMedia) {
        return this.http.request(apiPath`/api/sites/${siteName}/backups`, {
            method: "POST",
            body: JSON.stringify({ description, include_media: includeMedia })
        });
    }

    restoreBackup(siteName, backupId) {
        return this.http.request(apiPath`/api/sites/${siteName}/backups/${backupId}/restore`, {
            method: "POST"
        });
    }

    deleteBackup(siteName, backupId) {
        return this.http.request(apiPath`/api/sites/${siteName}/backups/${backupId}`, {
            method: "DELETE"
        });
    }

    // Update methods
    checkUpdates(siteName, force = false, isAsync = false) {
        const params = [];
        if (force) params.push("force=true");
        if (isAsync) params.push("async=true");
        const query = params.length > 0 ? `?${params.join("&")}` : "";
        return this.http.request(apiPath`/api/sites/${siteName}/updates` + query);
    }

    triggerCheckUpdates(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/updates/check`, {
            method: "POST"
        });
    }

    updateCore(siteName, major = false, createBackup = true, qualityChecks = true) {
        return this.http.request(apiPath`/api/sites/${siteName}/updates/core`, {
            method: "POST",
            body: JSON.stringify({ major, create_backup: createBackup, quality_checks: qualityChecks })
        });
    }

    updatePlugins(siteName, plugin = null, createBackup = true, qualityChecks = true) {
        return this.http.request(apiPath`/api/sites/${siteName}/updates/plugins`, {
            method: "POST",
            body: JSON.stringify({ plugin, create_backup: createBackup, quality_checks: qualityChecks })
        });
    }

    updateThemes(siteName, theme = null, createBackup = true, qualityChecks = true) {
        return this.http.request(apiPath`/api/sites/${siteName}/updates/themes`, {
            method: "POST",
            body: JSON.stringify({ theme, create_backup: createBackup, quality_checks: qualityChecks })
        });
    }

    updateAll(siteName, createBackup = true, qualityChecks = true) {
        return this.http.request(apiPath`/api/sites/${siteName}/updates/all`, {
            method: "POST",
            body: JSON.stringify({ create_backup: createBackup, quality_checks: qualityChecks })
        });
    }

    getUpdateHistory(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/updates/history`);
    }

    runVulnerabilityScan(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/vulnerability-scan`, {
            method: "POST"
        });
    }

    installVulnerabilityPackage(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/vulnerability-package`, {
            method: "POST"
        });
    }


    getUsers(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/users`);
    }

    updateUserRole(siteName, userId, role) {
        return this.http.request(apiPath`/api/sites/${siteName}/users/${userId}/role`, {
            method: "PUT",
            body: JSON.stringify({ role })
        });
    }

    deactivateUser(siteName, userId) {
        return this.http.request(apiPath`/api/sites/${siteName}/users/${userId}/deactivate`, {
            method: "POST"
        });
    }

    deleteUser(siteName, userId, reassignId) {
        return this.http.request(apiPath`/api/sites/${siteName}/users/${userId}` + `?reassign_id=${encodeURIComponent(reassignId)}`, {
            method: "DELETE"
        });
    }

    // Git integration methods
    getGitStatus(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/git/status`);
    }

    initGitRepo(siteName, options = {}) {
        return this.http.request(apiPath`/api/sites/${siteName}/git/init`, {
            method: "POST",
            body: JSON.stringify(options)
        });
    }

    pushGitRepo(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/git/push`, {
            method: "POST"
        });
    }
}

// The health checks' API calls: run and read checks, screenshots, purges, and acknowledged errors and visual diffs.
import { ApiError, apiPath } from "./httpClient";
import { ApiArea } from "./apiArea";

export class HealthClient extends ApiArea {
    // Health methods
    runHealthCheck(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health`);
    }

    triggerHealthCheckAsync(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health` + "?async=true");
    }

    getHealthHistory(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/history`);
    }

    getLatestSnapshot(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/latest`);
    }

    getServerHealthStatus(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/server-check/status`);
    }

    runServerHealthCheck(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/server-check/run`, {
            method: "POST"
        });
    }

    getHealthCheck(siteName, checkId) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/${checkId}`);
    }

    async getScreenshotBlob(siteName, checkId, device) {
        const response = await this.http.authorizedFetch(apiPath`/api/sites/${siteName}/health/${checkId}/screenshot/${device}`);
        if (!response.ok) {
            throw new ApiError(`Failed to load screenshot: ${response.status}`, response.status);
        }
        return await response.blob();
    }
    // Health purge
    purgeHealthData(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/purge`, {
            method: "POST"
        });
    }

    // Console error acknowledgment methods
    getAcknowledgedErrors(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/errors/acknowledged`);
    }

    acknowledgeConsoleError(siteName, fingerprint, reason = "") {
        return this.http.request(apiPath`/api/sites/${siteName}/health/errors/acknowledge`, {
            method: "POST",
            body: JSON.stringify({ fingerprint, reason })
        });
    }

    unacknowledgeConsoleError(siteName, fingerprint) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/errors/acknowledge/${fingerprint}`, {
            method: "DELETE"
        });
    }

    // Visual diff acceptance methods
    getAcceptedVisualDiffs(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/diffs/accepted`);
    }

    acceptVisualDiff(siteName, checkId, reason = "") {
        return this.http.request(apiPath`/api/sites/${siteName}/health/diffs/accept`, {
            method: "POST",
            body: JSON.stringify({ check_id: checkId, reason })
        });
    }

    unacceptVisualDiff(siteName, checkId) {
        return this.http.request(apiPath`/api/sites/${siteName}/health/diffs/accept/${checkId}`, {
            method: "DELETE"
        });
    }
}

// The site list's API calls: list, read, add, change, delete and scan for sites.
import { ApiError, HttpClient, apiPath } from "./httpClient";
import { ApiArea } from "./apiArea";

export class SitesClient extends ApiArea {
    // Site methods
    getSites() {
        return this.http.request("/api/sites");
    }

    getSite(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}`);
    }

    /** What the site has mailed (the outbound mail record), masked; `params` are the route's filters. Estate edition only. */
    getSiteMail(siteName, params = {}) {
        const query = new URLSearchParams(withoutBlanks(params)).toString();
        return this.http.request(`${apiPath`/api/sites/${siteName}/mail`}${query ? `?${query}` : ""}`);
    }

    /** What the site has mailed to one exact address, with why. Sent as a POST body so the address never sits in a URL. */
    lookupSiteMail(siteName, lookup) {
        return this.http.request(apiPath`/api/sites/${siteName}/mail`, {
            method: "POST",
            body: JSON.stringify(Object.fromEntries(withoutBlanks(lookup))),
        });
    }

    addSite(siteData) {
        return this.http.request("/api/sites", {
            method: "POST",
            body: JSON.stringify(siteData)
        });
    }

    updateSite(siteName, siteData) {
        return this.http.request(apiPath`/api/sites/${siteName}`, {
            method: "PUT",
            body: JSON.stringify(siteData)
        });
    }

    deleteSite(siteName) {
        return this.http.request(apiPath`/api/sites/${siteName}`, {
            method: "DELETE"
        });
    }

    async scanSites(data = {}, returnFullEnvelope = false) {

        const endpoint = "/api/sites/scan";
        const options = {
            method: "POST",
            body: JSON.stringify(data)
        };
        if (returnFullEnvelope) {
            const resp = await this.http.authorizedFetch(endpoint, options);
            let json = null;
            try {
                json = await resp.json();
            } catch {
                throw new ApiError(HttpClient.describeHttpError(resp.status, resp.statusText), resp.status);
            }
            if (!resp.ok || !json?.success) throw new ApiError(json?.error || "Scan failed", resp.status);
            return json;
        }
        return this.http.request(endpoint, options);
    }
}

/** The entries of `params` that carry a value: a blank filter is left out rather than sent empty. */
function withoutBlanks(params) {
    return Object.entries(params).filter(([, value]) => value !== "" && value != null);
}

// The HTTP layer every Site Ops API client shares: the token, fetch(), and turning a failed response into an ApiError.

/** A failed API call, with the HTTP status when the server answered (0 when it never did). */
export class ApiError extends Error {
    constructor(message, status = 0) {
        super(message);
        this.name = "ApiError";
        this.status = status;
    }
}

/**
 * A path whose interpolated parts are encoded as URL segments, so a name
 * holding "/", "?" or "#" can never point a request at another route.
 */
export function apiPath(strings, ...values) {
    return strings.reduce((out, part, i) => out + part + (i < values.length ? encodeURIComponent(values[i]) : ""), "");
}

export class HttpClient {
    constructor() {
        this.baseUrl = "";
        this.tokenKey = "site_manager_api_token";

        // The Vite dev server may skip the sign-in with VITE_API_TOKEN from
        // frontend/.env.local. Only the dev server: Vite reads .env.local for a
        // production build too, and the built bundle under static/ is served
        // without auth, so reading it there published the token (11/28/2026).
        const envToken = import.meta.env.DEV ? import.meta.env.VITE_API_TOKEN : "";
        if (envToken && envToken.trim()) {
            try {
                localStorage.setItem(this.tokenKey, envToken.trim());
            } catch (error) {
                console.warn("Unable to persist API token to localStorage.", error);
            }
        }
    }

    getToken() {
        return localStorage.getItem(this.tokenKey) || "";
    }

    setToken(token) {
        localStorage.setItem(this.tokenKey, token);
    }

    clearToken() {
        localStorage.removeItem(this.tokenKey);
    }

    hasToken() {
        return !!this.getToken();
    }

    /** Human-readable message for a non-JSON HTTP failure. */
    static describeHttpError(status, statusText) {
        const known = {
            0: "The request did not complete.",
            403: "Forbidden: this action is not permitted.",
            404: "Not found: the requested resource does not exist.",
            409: "An operation is already in progress for this site. Please wait for it to finish.",
            413: "The uploaded file is too large.",
            500: "The server hit an internal error. Check the backend logs for details.",
            502: "The backend is unreachable or restarting (502). It may be busy with a long-running operation.",
            503: "The backend is temporarily unavailable (503).",
            504: "The request timed out waiting for the backend (504)."
        };
        return known[status] || `Request failed with HTTP ${status}${statusText ? ` ${statusText}` : ""}.`;
    }

    /**
     * fetch() with the token, for every call this client makes: a 401 signs
     * out once, here, and an unreachable backend is named as such. Three
     * methods used to call fetch() themselves and skipped both (review 2.G).
     */
    async authorizedFetch(endpoint, options = {}) {
        const headers = new Headers(options.headers || {});
        if (!headers.has("Content-Type") && !(options.body instanceof FormData)) {
            headers.set("Content-Type", "application/json");
        }
        const token = this.getToken();
        if (token) {
            headers.set("Authorization", `Bearer ${token}`);
        }
        let response;
        try {
            response = await fetch(`${this.baseUrl}${endpoint}`, { ...options, headers });
        } catch (error) {
            if (error instanceof TypeError) {
                // fetch() rejects with a TypeError when the server is unreachable.
                throw new ApiError("Cannot reach the Site Ops backend. Is the server running?", 0);
            }
            throw error;
        }
        if (response.status === 401) {
            this.clearToken();
            // Custom event to notify React App to show authentication guard
            window.dispatchEvent(new Event("unauthorized"));
            throw new ApiError("Unauthorized access. Token has been cleared.", 401);
        }
        return response;
    }

    async request(endpoint, options = {}) {
        try {
            const response = await this.authorizedFetch(endpoint, options);

            // The body is not guaranteed to be JSON: a proxy 502, a crashed
            // worker, or an empty 404 all return HTML or nothing, and calling
            // response.json() on those surfaced
            // "Unexpected token '<'" / "Unexpected end of JSON input"
            // straight into user-facing toasts.
            let json = null;
            let parseFailed = false;
            const rawBody = await response.text();
            if (rawBody) {
                try {
                    json = JSON.parse(rawBody);
                } catch {
                    parseFailed = true;
                }
            }

            if (parseFailed || json === null) {
                if (response.ok) {
                    throw new ApiError("The server returned an unreadable response.", response.status);
                }
                throw new ApiError(HttpClient.describeHttpError(response.status, response.statusText), response.status);
            }

            if (!response.ok || !json.success) {
                throw new ApiError(json.error || HttpClient.describeHttpError(response.status, response.statusText), response.status);
            }

            return json.data;
        } catch (error) {
            // A 409 is an expected outcome (the site is busy), not a fault.
            const expected = typeof error?.message === "string" && error.message.includes("already in progress");
            if (expected) {
                console.debug("API request skipped:", error.message);
            } else {
                console.error("API Request failed:", error);
            }
            throw error;
        }
    }
}

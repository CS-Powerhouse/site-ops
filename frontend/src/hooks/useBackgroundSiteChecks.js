import { useRef, useEffect } from "react";
import api from "../services/api";
import { showToast } from "../services/toast";
import { HEALTH_CHECK_STALE_DAYS, isHealthCheckStale } from "../utils/siteStaleness";
import { isStaticSite, isWordPress } from "../utils/siteHelpers";
import { plural } from "../utils/plural";

const DAY_MS = 24 * 60 * 60 * 1000;
// Spacing between triggers that each open an SSH session or a browser probe,
// so a catch-up never starts a stampede of concurrent work on the shared box.
const STALE_CHECK_STAGGER_MS = 10000;
// Staggered, not fired all at once: each opens its own SSH session to the
// shared box -- see src/health/server_health_check.py. 3s is enough gap for
// that without making a batch of a handful of sites feel slow.
const STALE_SERVER_CHECK_STAGGER_MS = 3000;

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Whether a WordPress site's last update scan is missing or more than a day old. */
function hasStaleUpdateScan(site) {
    const checkTime = site.update_summary?.timestamp ? new Date(site.update_summary.timestamp).getTime() : NaN;
    return isNaN(checkTime) || Date.now() - checkTime > DAY_MS;
}

/**
 * The checks the dashboard starts on the fleet's behalf: update scans for
 * WordPress sites whose last one is stale, the "server health check due"
 * reminder for static sites, the "Check overdue sites" button, and a single site's
 * health check on request. `onCheckFinished` reloads the site list.
 */
/** The notices for one site's health check, as `pollTask` takes them. */
export const checkMessages = (label) => ({
    started: `Checking ${label}. This usually takes under a minute.`,
    done: `Health check complete for ${label}`,
});

export function useBackgroundSiteChecks({ sitesContext, pollTaskWithDelay, onCheckFinished }) {
    const updateScanTimeouts = useRef([]);
    const healthCheckTimeouts = useRef([]);
    // Sites already named in a "server health check due" reminder. The site
    // list reloads on every Manage Sites tab, Refresh and finished task, and
    // each reload repeated the same toast (review 2.B, 11/28/2026).
    const remindedSites = useRef(new Set());

    useEffect(() => () => {
        updateScanTimeouts.current.forEach(clearTimeout);
        healthCheckTimeouts.current.forEach(clearTimeout);
    }, []);

    const setInFlight = (siteName, inFlight) => sitesContext?.setSiteCheckInFlight?.(siteName, inFlight);

    const runUpdateScan = async (siteName) => {
        try {
            setInFlight(siteName, true);
            const res = await api.triggerCheckUpdates(siteName);
            if (!res?.task_id) {
                setInFlight(siteName, false);
                return;
            }
            pollTaskWithDelay(res.task_id, `Updates check completed for ${siteName}`, (result) => {
                setInFlight(siteName, false);
                if (result) sitesContext?.setSiteUpdates?.(siteName, result);
            });
        } catch (err) {
            // 409 just means the backend is already working on this site.
            console.debug("Stale check trigger skipped for", siteName, err);
            setInFlight(siteName, false);
        }
    };

    /** Queue an update scan, staggered, for every Ready WordPress site whose last one is stale. */
    const scanStaleUpdates = (siteList) => {
        // Cancel any staggered checks still pending from a previous call
        // (e.g. a rapid site add/edit/delete triggering another refresh).
        updateScanTimeouts.current.forEach(clearTimeout);
        updateScanTimeouts.current = [];
        if (!Array.isArray(siteList)) return;

        // Don't re-queue a site whose check is already running: the site list
        // reloads on mount, after each completed task and on refresh, and
        // re-triggering produced 409s against the backend's per-site lock.
        const due = siteList.filter((s) => s.status === "Ready" && isWordPress(s)
            && hasStaleUpdateScan(s) && !sitesContext?.inFlightChecks?.has(s.site_name));
        due.forEach((site, index) => {
            updateScanTimeouts.current.push(setTimeout(() => runUpdateScan(site.site_name), index * STALE_CHECK_STAGGER_MS));
        });
    };

    // Server health (mail queue / .htaccess drift / unexpected .php -- see
    // src/health/server_health_check.py) runs in the standing sweep every six
    // hours. The reminder only fires when no fresh answer has
    // come back from either the sweep or an on-request run, and its button is
    // the force-run.
    const runServerHealthChecks = async (sitesToCheck) => {
        let started = 0;
        let failed = 0;
        for (const [i, site] of sitesToCheck.entries()) {
            if (i > 0) await wait(STALE_SERVER_CHECK_STAGGER_MS);
            try {
                const resp = await api.runServerHealthCheck(site.site_name);
                if (resp?.task_id) {
                    started += 1;
                    pollTaskWithDelay(resp.task_id, `Server health check complete for ${site.display_name || site.site_name}`);
                } else {
                    failed += 1;
                }
            } catch (err) {
                failed += 1;
                console.debug("Failed to start server health check for", site.site_name, err);
            }
        }
        if (started > 0) {
            showToast(
                `Started ${started} server health check${started > 1 ? "s" : ""}${failed > 0 ? ` (${failed} failed to start)` : ""} -- each can take up to 90s; watch for its own completion toast.`,
                failed > 0 ? "warning" : "info"
            );
        } else {
            showToast("Could not start any server health checks.", "error");
        }
    };

    /** Remind, with a run-now button, about static sites whose server health check is stale. */
    const remindStaleServerHealth = async (siteList) => {
        if (!Array.isArray(siteList)) return;
        const staticSites = siteList.filter((s) => s.status === "Ready" && isStaticSite(s));
        if (staticSites.length === 0) return;

        const results = await Promise.all(staticSites.map(async (site) => {
            try {
                return { site, status: await api.getServerHealthStatus(site.site_name) };
            } catch (err) {
                console.debug("Server health status check failed for", site.site_name, err);
                return null;
            }
        }));
        const stale = results.filter((r) => r?.status?.available && r.status.stale).map((r) => r.site);
        const unreminded = stale.filter((s) => !remindedSites.current.has(s.site_name));
        if (unreminded.length === 0) return;
        unreminded.forEach((s) => remindedSites.current.add(s.site_name));

        showToast(
            `${plural(stale.length, "static site")} ${stale.length === 1 ? "hasn't" : "haven't"} had a server health check (mail queue, .htaccess drift, unexpected .php) in a while: ${stale.map((s) => s.display_name || s.site_name).join(", ")}.`,
            "warning",
            {
                title: "Server health check due",
                action: {
                    label: stale.length > 1 ? `Run all ${stale.length} now` : "Run now",
                    busyLabel: "Running…",
                    onClick: () => runServerHealthChecks(stale),
                },
            }
        );
    };

    // A site as its owner names it: the display name the list holds, the key only when there is none.
    const nameOf = (siteName) => sitesContext?.sites?.find((s) => s.site_name === siteName)?.display_name || siteName;

    // `onDone` is called once the check has ended, whether it passed, failed or never started.
    const startHealthCheck = async (siteName, label, onDone) => {
        const res = await api.triggerHealthCheckAsync(siteName);
        if (!res?.task_id) return false;
        pollTaskWithDelay(res.task_id, checkMessages(label), (result) => {
            if (result) onCheckFinished();
            onDone?.();
        });
        return true;
    };

    // Run a health check for one site on demand. Uses the async endpoint and
    // polls the task, so it never blocks a request thread the way the old
    // per-card auto-backfill did.
    const requestSiteCheck = async (siteName, onDone) => {
        try {
            if (!(await startHealthCheck(siteName, nameOf(siteName), onDone))) {
                showToast(`Could not start health check for ${nameOf(siteName)}`, "error");
                onDone?.();
            }
        } catch (error) {
            showToast(`Health check failed: ${error.message}`, "error");
            onDone?.();
        }
    };

    // Health-check every site whose last check is HEALTH_CHECK_STALE_DAYS or
    // older, staggered so a fleet-wide catch-up doesn't open N concurrent SSH/
    // browser probes at once. Carried over from the retired Fleet dashboard's
    // "Check overdue sites" button, which did the same thing for the fleet-only view.
    const checkStaleHealth = (sites) => {
        healthCheckTimeouts.current.forEach(clearTimeout);
        healthCheckTimeouts.current = [];
        const stale = sites.filter((s) => isHealthCheckStale(s.health_summary));
        if (stale.length === 0) {
            showToast(`Every site has been health-checked within the last ${HEALTH_CHECK_STALE_DAYS} days.`, "info");
            return;
        }
        stale.forEach((site, index) => {
            healthCheckTimeouts.current.push(setTimeout(async () => {
                try {
                    await startHealthCheck(site.site_name, site.display_name || site.site_name);
                } catch (err) {
                    console.debug("Stale health check trigger failed for", site.site_name, err);
                }
            }, index * STALE_CHECK_STAGGER_MS));
        });
        showToast(`Checking ${plural(stale.length, "stale site")}, staggered to avoid overload...`, "info");
    };

    return { scanStaleUpdates, remindStaleServerHealth, requestSiteCheck, checkStaleHealth };
}

import { useState } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";
import { useObjectUrl } from "../../hooks/useObjectUrl";
import { checkMessages } from "../../hooks/useBackgroundSiteChecks";

/**
 * A site's latest stored health snapshot, its screenshots and its recent
 * check history -- plus running a live check on request.
 */
export function useSiteSnapshot(siteName, { pollTask, activeTasks }) {
    const [latestSnapshot, setLatestSnapshot] = useState(null);
    const [desktopUrl, setDesktopUrl] = useObjectUrl();
    const [mobileUrl, setMobileUrl] = useObjectUrl();
    const [healthHistory, setHealthHistory] = useState([]);
    // Separate flags: loadHistory and loadSnapshot run concurrently, and a
    // shared flag let the first to finish clear the spinner for the section
    // that was still loading.
    const [loadingHistory, setLoadingHistory] = useState(false);
    const [loadingSnapshot, setLoadingSnapshot] = useState(false);
    const [startingHealthCheck, setStartingHealthCheck] = useState(false);
    const [healthCheckTaskId, setHealthCheckTaskId] = useState(null);
    // Derived from the poller's own task list, so a failed or lost task can
    // never leave the button stuck on "Checking…".
    const healthCheckRunning = startingHealthCheck || Boolean(healthCheckTaskId && activeTasks[healthCheckTaskId]);

    const loadHistory = async () => {
        setLoadingHistory(true);
        try {
            setHealthHistory(await api.getHealthHistory(siteName));
        } catch (error) {
            console.error("Failed to load health history:", error);
        } finally {
            setLoadingHistory(false);
        }
    };

    // Read-only: shows the stored snapshot and nothing else. This used to fall
    // back to api.runHealthCheck() -- the synchronous endpoint that drives a
    // headless browser against the live site -- whenever the stored snapshot
    // had no screenshot, so merely opening a site's page could start a live
    // check with no indication it was happening. Site Cards dropped the same
    // auto-backfill for the same reason (docs/retro/HANDOFF.md, "Dashboard request
    // storm"); a check now runs only from runHealthCheck, on request.
    const loadSnapshot = async () => {
        setLoadingSnapshot(true);
        try {
            const data = await api.getLatestSnapshot(siteName);
            setLatestSnapshot(data);
            setDesktopUrl(null);
            setMobileUrl(null);
            if (data?.id) {
                try {
                    setDesktopUrl(URL.createObjectURL(await api.getScreenshotBlob(siteName, data.id, "desktop")));
                } catch (e) {
                    console.error("Failed to load snapshot desktop img", e);
                }
                try {
                    setMobileUrl(URL.createObjectURL(await api.getScreenshotBlob(siteName, data.id, "mobile")));
                } catch (e) {
                    console.error("Failed to load snapshot mobile img", e);
                }
            }
        } catch (error) {
            console.error("Failed to fetch latest snapshot:", error);
        } finally {
            setLoadingSnapshot(false);
        }
    };

    // Runs a live health check through the async endpoint and refreshes the
    // snapshot and history when it finishes. The button this backs was
    // labelled "Re-run Snapshot" and only re-read the stored snapshot, so
    // pressing it on a site that already had one did nothing new.
    const runHealthCheck = async (label) => {
        setStartingHealthCheck(true);
        try {
            const res = await api.triggerHealthCheckAsync(siteName);
            if (!res?.task_id) {
                showToast(`Could not start a health check for ${label}.`, "error");
                return;
            }
            setHealthCheckTaskId(res.task_id);
            pollTask(res.task_id, checkMessages(label), () => {
                loadSnapshot();
                loadHistory();
            });
        } catch (error) {
            showToast(`Could not start a health check for ${label}: ${error.message}`, "error");
        } finally {
            setStartingHealthCheck(false);
        }
    };

    const reset = () => setLatestSnapshot(null);

    return {
        latestSnapshot, desktopUrl, mobileUrl, loadingSnapshot,
        healthHistory, loadingHistory, healthCheckRunning,
        loadHistory, loadSnapshot, runHealthCheck, reset,
    };
}

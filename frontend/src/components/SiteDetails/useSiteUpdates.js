import { useState } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";

// The four update runs differ only in these fields. `start` takes the site and
// the two pre-update safety switches.
export const UPDATE_KINDS = {
    core: {
        taskName: "Update Core",
        title: "Update core?",
        subject: "updating WordPress core",
        confirmLabel: "Update core",
        successMsg: "Core update completed!",
        failureLabel: "core update",
        start: (site, backup, checks) => api.updateCore(site, true, backup, checks),
    },
    plugins: {
        taskName: "Update Plugins",
        title: "Update plugins?",
        subject: "updating all available plugins",
        confirmLabel: "Update plugins",
        successMsg: "Plugins updated!",
        failureLabel: "plugins update",
        start: (site, backup, checks) => api.updatePlugins(site, null, backup, checks),
    },
    themes: {
        taskName: "Update Themes",
        title: "Update themes?",
        subject: "updating all available themes",
        confirmLabel: "Update themes",
        successMsg: "Themes updated!",
        failureLabel: "themes update",
        start: (site, backup, checks) => api.updateThemes(site, null, backup, checks),
    },
    all: {
        taskName: "Update All",
        title: "Update all?",
        subject: "updating plugins, themes and WordPress core",
        confirmLabel: "Update all",
        successMsg: "All updates applied successfully!",
        failureLabel: "update all",
        start: (site, backup, checks) => api.updateAll(site, backup, checks),
    },
};

/** The caches an update run reports it flushed, or null when it names none. */
export function clearedCachesFrom(kind, result) {
    if (kind !== "all") {
        return result?.cleared_caches || null;
    }
    const all = (result?.steps || []).flatMap((step) => step.cleared_caches || []);
    return all.length > 0 ? [...new Set(all)] : null;
}

/**
 * WordPress core, plugin and theme updates: the cached offer, the history,
 * the two pre-update safety switches and the runs themselves. `onUpdated`
 * reloads the whole page, since an update can change everything on it.
 */
export function useSiteUpdates(siteName, { pollTask, confirm, onUpdated, sitesContext }) {
    const [updateOffers, setUpdateOffers] = useState(null);
    const [checkingUpdates, setCheckingUpdates] = useState(false);
    const [updatesHistory, setUpdatesHistory] = useState([]);
    const [loadingUpdatesHistory, setLoadingUpdatesHistory] = useState(false);
    // Decoupled pre-update safety controls (both default to true)
    const [preUpdateBackup, setPreUpdateBackup] = useState(true);
    const [qualityChecks, setQualityChecks] = useState(true);
    const [clearedCaches, setClearedCaches] = useState([]);

    const loadUpdates = async (force = false) => {
        setCheckingUpdates(true);
        try {
            let data = await api.checkUpdates(siteName, force);
            if (!force && !data) {
                try {
                    data = await api.checkUpdates(siteName, true);
                } catch (e) {
                    console.debug("Auto updates-check backfill failed in SiteDetails for", siteName, e);
                }
            }
            setUpdateOffers(data);
            if (data && sitesContext?.setSiteUpdates) {
                sitesContext.setSiteUpdates(siteName, data);
            }
        } catch (error) {
            console.error("Failed to check updates:", error);
            showToast(`Failed to check updates: ${error.message}`, "error");
        } finally {
            setCheckingUpdates(false);
        }
    };

    const loadUpdatesHistory = async () => {
        setLoadingUpdatesHistory(true);
        try {
            setUpdatesHistory(await api.getUpdateHistory(siteName));
        } catch (error) {
            console.error("Failed to load updates history:", error);
        } finally {
            setLoadingUpdatesHistory(false);
        }
    };

    const finishUpdate = (kind) => (result) => {
        onUpdated();
        const caches = clearedCachesFrom(kind, result);
        if (caches) {
            setClearedCaches(caches);
        }
    };

    const runUpdate = async (kind) => {
        const spec = UPDATE_KINDS[kind];
        const unprotected = !preUpdateBackup && !qualityChecks;
        const ok = await confirm({
            title: spec.title,
            message: unprotected
                ? `Pre-update backup and quality checks are both disabled, so a failed update cannot be rolled back automatically. Proceed with ${spec.subject}?`
                : `Proceed with ${spec.subject}?`,
            confirmLabel: spec.confirmLabel,
            destructive: unprotected,
        });
        if (!ok) {
            return;
        }
        try {
            const task = await spec.start(siteName, preUpdateBackup, qualityChecks);
            pollTask(task.task_id, spec.successMsg, finishUpdate(kind));
        } catch (error) {
            showToast(`Failed to trigger ${spec.failureLabel}: ${error.message}`, "error");
        }
    };

    // An update still running when the page opens is picked up again with the
    // outcome it would have had if started here.
    const resumableTasks = ["all", "core", "plugins", "themes"].map((kind) => ({
        match: UPDATE_KINDS[kind].taskName,
        successMsg: UPDATE_KINDS[kind].successMsg,
        callback: finishUpdate(kind),
    }));

    const hasOffers = Boolean(updateOffers && (
        updateOffers.core?.update_available || updateOffers.plugins?.updates_available || updateOffers.themes?.updates_available
    ));

    const reset = () => {
        setUpdateOffers(null);
        setUpdatesHistory([]);
    };

    return {
        updateOffers, hasOffers, checkingUpdates, updatesHistory, loadingUpdatesHistory,
        preUpdateBackup, setPreUpdateBackup, qualityChecks, setQualityChecks,
        clearedCaches, setClearedCaches,
        loadUpdates, loadUpdatesHistory, runUpdate, resumableTasks, reset,
    };
}

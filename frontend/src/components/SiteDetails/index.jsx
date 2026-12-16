import React, { useState, useEffect } from "react";
import api from "../../services/api";
import { useTaskPolling } from "../../hooks/useTaskPolling";
import { useConfirm } from "../../hooks/useConfirm";
import { useSitesContext } from "../../context/SitesContext";
import { isTaskForSite, isStaticSite, isWordPress as isWordPressSite } from "../../utils/siteHelpers";

import UserManagementTab from "../UserManagementTab";
import SecurityScanTab from "../SecurityScanTab";
import ImageLightbox from "../ImageLightbox";
import SiteDetailsHeader from "./SiteDetailsHeader";
import SiteDetailsTabs from "./SiteDetailsTabs";
import OverviewTab from "./OverviewTab";
import UpdatesTab from "./UpdatesTab";
import BackupsTab from "./BackupsTab";
import { useSiteDetailsTab } from "./useSiteDetailsTab";
import { useSiteSnapshot } from "./useSiteSnapshot";
import { useSiteServerStatus } from "./useSiteServerStatus";
import { useSiteBackups } from "./useSiteBackups";
import { useSiteUpdates } from "./useSiteUpdates";
import { useSiteMail } from "./useSiteMail";
import { useEdition } from "../../hooks/useEdition";
import MailTab from "./MailTab";
import "../../styles/_site-details.scss";

/**
 * One site's page: loads the site, then hands each tab the slice of state it
 * shows. The data and actions live in the use* hooks beside this file.
 */
export default function SiteDetails({ siteName, onBack, onEditClick, onCloneClick }) {
    const sitesContext = useSitesContext();
    const { confirm, confirmDialog } = useConfirm();
    const { pollTask, activeTasks } = useTaskPolling();
    const [site, setSite] = useState(null);
    const [loadingDetails, setLoadingDetails] = useState(true);
    const [loadError, setLoadError] = useState(null);
    const [lightboxImage, setLightboxImage] = useState(null);
    const [activeTab, changeTab] = useSiteDetailsTab(siteName, isStaticSite(site));

    // A restore or an update can change anything on the page, so both reload it all.
    const reload = () => load();
    const snapshot = useSiteSnapshot(siteName, { pollTask, activeTasks });
    const server = useSiteServerStatus(siteName, { pollTask });
    const backups = useSiteBackups(siteName, { pollTask, confirm, onRestored: reload });
    const updates = useSiteUpdates(siteName, { pollTask, confirm, onUpdated: reload, sitesContext });
    const mail = useSiteMail(siteName);
    const { edition } = useEdition();

    const siteTasks = Object.values(activeTasks).filter((task) => isTaskForSite(task, siteName));
    const hasRunningTask = siteTasks.some((task) => task.status === "running");

    async function load(isCancelled = () => false) {
        setLoadingDetails(true);
        try {
            const siteData = await api.getSite(siteName);
            if (isCancelled()) return;
            setSite(siteData);
            backups.setIncludeMedia(false);
            setLoadingDetails(false);

            if (siteData.status === "Ready") {
                // Independent loads, each writing its own state slice and
                // handling its own errors.
                const loads = [snapshot.loadHistory(), backups.loadBackups(), snapshot.loadSnapshot()];
                if (isWordPressSite(siteData)) {
                    // Server-side git is WordPress-era: no static site uses it.
                    loads.push(updates.loadUpdates(), updates.loadUpdatesHistory(), server.loadGitStatus());
                } else {
                    loads.push(server.loadServerHealth());
                }
                await Promise.all(loads);
            } else {
                await snapshot.loadHistory();
                if (isCancelled()) return;
                backups.reset();
                updates.reset();
                snapshot.reset();
                server.reset();
            }
        } catch (error) {
            if (!isCancelled()) {
                setLoadError(error.message);
                setLoadingDetails(false);
            }
        }
    }

    useEffect(() => {
        let cancelled = false;
        load(() => cancelled);
        return () => {
            cancelled = true;
        };
    }, [siteName]);

    // A task for this site still running when the page opens is polled again,
    // with the outcome it would have had if started here. First match wins.
    useEffect(() => {
        const resumable = [...server.resumableTasks, ...updates.resumableTasks, ...backups.resumableTasks];
        let ignore = false; // this page stays mounted when only the site changes: a late answer is for the old one
        (async () => {
            try {
                const systemStatus = await api.getSystemStatus();
                if (ignore) return;
                (systemStatus?.tasks || []).forEach((task) => {
                    if (task.status !== "running" || !isTaskForSite(task, siteName)) return;
                    const outcome = resumable.find((r) => task.name.includes(r.match));
                    if (outcome) pollTask(task.task_id, outcome.successMsg, outcome.callback);
                });
            } catch (error) {
                console.error("Failed to resume active tasks:", error);
            }
        })();
        return () => {
            ignore = true;
        };
    }, [siteName]);

    // Re-reads just the site record, after actions that only change its
    // config (a vulnerability scan), rather than reloading everything.
    const refreshSite = async () => {
        try {
            setSite(await api.getSite(siteName));
        } catch (error) {
            console.error("Failed to refresh site:", error);
        }
    };

    if (loadError) {
        // Stays on the address that was opened. A failed load used to toast
        // and bounce to the home page, so a stale bookmark or a renamed site
        // looked like the link had simply gone home, with nothing to retry.
        return (
            <div id="detailView" className="view sd-load-error" role="alert">
                <h2>Couldn't load {siteName}</h2>
                <p className="sd-muted">{loadError}</p>
                <div className="sd-load-error__actions">
                    <button type="button" className="md-button md-button-tonal" onClick={onBack}>
                        <span className="material-symbols-outlined" aria-hidden="true">arrow_back</span> Back
                    </button>
                    <button type="button" className="md-button md-button-primary" onClick={() => { setLoadError(null); load(); }}>
                        <span className="material-symbols-outlined" aria-hidden="true">refresh</span> Try again
                    </button>
                </div>
            </div>
        );
    }

    if (loadingDetails || !site) {
        return (
            <div style={{ textAlign: "center", padding: "4rem 0" }}>
                <span className="material-symbols-outlined animate-spin" style={{ fontSize: "3rem" }}>
                    sync
                </span>
                <p style={{ marginTop: "1rem" }}>Loading site details...</p>
            </div>
        );
    }

    const isWordPress = isWordPressSite(site);
    // The mail record is read off a static site's server, and only the estate edition has that connection.
    const showMail = edition === "estate" && !isWordPress && site.status === "Ready";
    const { clearedCaches, setClearedCaches } = updates;

    return (
        <div id="detailView" className="view compact-rows">
            <SiteDetailsHeader
                site={site}
                snapshot={snapshot}
                hasRunningTask={hasRunningTask}
                onBack={onBack}
                onEditClick={onEditClick}
                onCloneClick={onCloneClick}
            />
            <SiteDetailsTabs
                site={site}
                activeTab={activeTab}
                onChange={changeTab}
                hasUpdateOffers={updates.hasOffers}
                backupCount={backups.backups.length}
                showMail={showMail}
            />

            {clearedCaches.length > 0 && (
                <div className="alert alert-info" style={{ marginBottom: "1.5rem", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <div>
                        <strong>Cache Cleared:</strong> Flushed object/page caches: {clearedCaches.join(", ")}
                    </div>
                    <button className="btn-icon" onClick={() => setClearedCaches([])}>
                        <span className="material-symbols-outlined">close</span>
                    </button>
                </div>
            )}

            {activeTab === "overview" && (
                <OverviewTab
                    site={site}
                    siteName={siteName}
                    snapshot={snapshot}
                    server={server}
                    hasRunningTask={hasRunningTask}
                    onEnlarge={setLightboxImage}
                />
            )}
            {activeTab === "updates" && isWordPress && (
                <UpdatesTab updates={updates} siteTasks={siteTasks} hasRunningTask={hasRunningTask} />
            )}
            {activeTab === "mail" && showMail && <MailTab key={siteName} mail={mail} />}
            {activeTab === "backups" && (
                <BackupsTab site={site} backups={backups} hasRunningTask={hasRunningTask} />
            )}
            {activeTab === "users" && isWordPress && <UserManagementTab siteName={siteName} />}
            {activeTab === "security" && isWordPress && <SecurityScanTab site={site} onScanComplete={refreshSite} />}

            {confirmDialog}

            {lightboxImage && (
                <ImageLightbox src={lightboxImage.src} alt={lightboxImage.alt} onClose={() => setLightboxImage(null)} />
            )}
        </div>
    );
}

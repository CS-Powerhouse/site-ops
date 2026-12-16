import React, { useState, useEffect } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";
import AddSiteForm from "../AddSiteForm";
import { useConfirm } from "../../hooks/useConfirm";
import { useEdition } from "../../hooks/useEdition";
import DiscoveredSitesTab from "./DiscoveredSitesTab";
import ConfiguredSitesTab from "./ConfiguredSitesTab";
import { pushUrl } from "../../utils/navigation";

// In the order they are used: the sites there are, adding one, then finding
// WordPress installs -- last, and only where the edition offers WordPress.
const TABS = [
    { key: "configured", icon: "inventory_2", label: "Configured Sites" },
    { key: "add", icon: "add_circle", label: "Add Site" },
    { key: "discovered", icon: "radar", label: "Discover WordPress", wordpressOnly: true },
];

// Reads the active tab from the URL path (/manage-sites/{tab}), so tab state
// survives a refresh and Back/Forward move between tabs instead of exiting
// the whole view. Mirrors the ?tab= pattern in SiteDetails.
function tabFromLocation() {
    const match = window.location.pathname.match(/^\/manage-sites\/([^/]+)\/?$/);
    return match && TABS.some((t) => t.key === match[1]) ? match[1] : null;
}

/**
 * The Manage Sites hub: discover WordPress installs by SSH account (where the
 * edition offers WordPress), add a site by hand, or archive, edit and delete
 * configured ones. Every tab change
 * reloads the configured list, and every reload refreshes the dashboard's own
 * list through `onSitesUpdated`.
 */
export default function ManageSitesView({ initialTab = "configured", onBackToDashboard, onSitesUpdated }) {
    const { confirm, confirmDialog } = useConfirm();
    const [activeTab, setActiveTabState] = useState(() => tabFromLocation() || initialTab);
    const [configuredSites, setConfiguredSites] = useState([]);
    const [loadingConfigured, setLoadingConfigured] = useState(false);
    const edition = useEdition();
    const tabs = TABS.filter((tab) => !tab.wordpressOnly || edition.offersWordPress);
    // A WordPress-only tab asked for where WordPress is not offered opens Add
    // instead. Nothing is shown until the edition is known, so the estate's
    // Discovered tab, when asked for, does not open as Add for a moment first.
    const offeredTab = tabs.some((tab) => tab.key === activeTab) ? activeTab : "add";
    const shownTab = edition.loaded ? offeredTab : null;

    const setActiveTab = (tabName) => {
        setActiveTabState(tabName);
        pushUrl(`/manage-sites/${tabName}`);
    };

    useEffect(() => {
        const syncTabFromUrl = () => {
            const tab = tabFromLocation();
            if (tab) setActiveTabState(tab);
        };
        window.addEventListener("popstate", syncTabFromUrl);
        return () => window.removeEventListener("popstate", syncTabFromUrl);
    }, []);

    const loadConfiguredSites = async () => {
        setLoadingConfigured(true);
        try {
            setConfiguredSites((await api.getSites()) || []);
            onSitesUpdated?.();
        } catch (err) {
            showToast(`Failed to load configured sites: ${err.message}`, "error");
        } finally {
            setLoadingConfigured(false);
        }
    };

    useEffect(() => {
        loadConfiguredSites();
    }, [activeTab]);

    return (
        <div className="manage-sites-container">
            {confirmDialog}

            <div className="manage-sites-header">
                <div>
                    <div className="manage-sites-title-row">
                        <button className="md-button md-button-outlined manage-sites-back" onClick={onBackToDashboard}>
                            <span className="material-symbols-outlined">arrow_back</span> Site Cards
                        </button>
                        <h2 className="manage-sites-title">
                            <span className="material-symbols-outlined manage-sites-title-icon">tune</span>
                            Manage Sites
                        </h2>
                    </div>
                    <p className="manage-sites-description">
                        {edition.offersWordPress
                            ? "Manage the configured sites, add one, or discover WordPress installs on a server by SSH account."
                            : "Manage the configured sites, or add one by its address."}
                    </p>
                </div>
            </div>

            <div className="md-tabs manage-sites-tabs" role="tablist" aria-label="Manage sites sections">
                {tabs.map((tab) => (
                    <button
                        key={tab.key}
                        className={`md-tab ${shownTab === tab.key ? "active" : ""}`}
                        role="tab"
                        aria-selected={shownTab === tab.key}
                        onClick={() => setActiveTab(tab.key)}
                    >
                        <span className="material-symbols-outlined">{tab.icon}</span> {tab.label}
                        {tab.key === "configured" && ` (${configuredSites.length})`}
                    </button>
                ))}
            </div>

            {shownTab === "discovered" && <DiscoveredSitesTab onImported={loadConfiguredSites} />}
            {shownTab === "add" && (
                <div className="panel-card">
                    <AddSiteForm
                        // A site page's Clone button opens /manage-sites/add?clone=<site>.
                        // Nothing passed this on before, so Clone opened an empty form.
                        cloneFrom={new URLSearchParams(window.location.search).get("clone")}
                        onCancel={() => setActiveTab("configured")}
                        onSuccess={() => {
                            loadConfiguredSites();
                            setActiveTab("configured");
                        }}
                    />
                </div>
            )}
            {shownTab === "configured" && (
                <ConfiguredSitesTab sites={configuredSites} loading={loadingConfigured} onChanged={loadConfiguredSites} confirm={confirm} />
            )}
        </div>
    );
}

import React from "react";
import api from "../../services/api";
import { followInApp } from "../../utils/navigation";
import { showToast } from "../../services/toast";
import AdminProfilesTab from "./AdminProfilesTab";
import AdminBackupsTab from "./AdminBackupsTab";
import AdminMaintenanceTab from "./AdminMaintenanceTab";
import AdminNotesTab from "./AdminNotesTab";
import AdminLogsTab from "./AdminLogsTab";
import { useCredentialProfiles } from "./useCredentialProfiles";
import { useSystemBackups } from "./useSystemBackups";

const TABS = [
    // Activity first: a newcomer opening Admin sees what the app has done, not a
    // form asking for SSH credentials most sites never need (fresh-reviewer pass, 11/27/2026).
    { key: "logs", icon: "terminal", label: "Activity Logs" },
    { key: "profiles", icon: "key", label: "Server Logins" },
    { key: "backups", icon: "backup", label: "Configuration Backups" },
    { key: "notes", icon: "description", label: "Admin Notes" },
    { key: "maintenance", icon: "delete_sweep", label: "Disk Maintenance" },
];

// The two tabs whose state is a hook rather than a self-contained component,
// mounted only while open so each loads on opening, as every tab does.
function ProfilesTab({ confirm }) {
    return <AdminProfilesTab {...useCredentialProfiles({ confirm })} />;
}

function BackupsTab({ confirm, onRestored }) {
    return <AdminBackupsTab {...useSystemBackups({ confirm, onRestored })} />;
}

/**
 * This app's Settings area, so the design-system page's entry lives here
 * (the design-system standard, "One switch turns the page on"), shown only
 * while DESIGN_SYSTEM_PAGE is on.
 */
function DesignSystemLink() {
    return (
        <a
            href="/design-system"
            className="md-button md-button-outlined"
            onClick={(event) => followInApp(event, "/design-system")}
        >
            <span className="material-symbols-outlined" aria-hidden="true">palette</span> Design system
        </a>
    );
}

/** The admin page: one tab open at a time, each loading its own data when opened. */
export default function AdminView({
    activeTab, onTabChange, sites, onSitesChanged, activity, confirm, showDesignSystemLink, onBack,
}) {
    const purgeHealthData = async (siteName, displayName) => {
        const ok = await confirm({
            title: "Purge all health data?",
            message: `Every health history log and screenshot for "${displayName}" will be deleted. This frees disk space but cannot be undone.`,
            requireTyped: siteName,
            confirmLabel: "Purge health data",
            destructive: true,
        });
        if (!ok) return;
        try {
            showToast((await api.purgeHealthData(siteName)).message, "success");
        } catch (error) {
            showToast(`Failed to purge health data: ${error.message}`, "error");
        }
    };

    return (
        <div className="view">
            <div className="page-title-section page-title-dashboard">
                <div className="page-title-heading">
                    <button className="md-button md-button-tonal md-button-icon" onClick={onBack}>
                        <span className="material-symbols-outlined">arrow_back</span>
                    </button>
                    <h2>Admin Settings</h2>
                </div>
                {showDesignSystemLink && (
                    <div className="page-title-actions">
                        <DesignSystemLink />
                    </div>
                )}
            </div>

            <div className="md-tabs admin-tabs" role="tablist" aria-label="Admin sections">
                {TABS.map((tab) => (
                    <button
                        key={tab.key}
                        type="button"
                        className={`md-tab ${activeTab === tab.key ? "active" : ""}`}
                        role="tab"
                        aria-selected={activeTab === tab.key}
                        onClick={() => onTabChange(tab.key)}
                    >
                        <span className="material-symbols-outlined">{tab.icon}</span> {tab.label}
                    </button>
                ))}
            </div>

            {activeTab === "profiles" && <ProfilesTab confirm={confirm} />}
            {activeTab === "notes" && <AdminNotesTab />}
            {activeTab === "backups" && <BackupsTab confirm={confirm} onRestored={onSitesChanged} />}
            {activeTab === "logs" && (
                <AdminLogsTab activityHistory={activity.history} onClearActivity={activity.clear} confirm={confirm} />
            )}
            {activeTab === "maintenance" && <AdminMaintenanceTab sites={sites} handlePurgeHealthData={purgeHealthData} />}
        </div>
    );
}

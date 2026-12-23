import React from "react";
import { Badge } from "../Badge";
import { isWordPress as isWordPressSite } from "../../utils/siteHelpers";

function Tab({ name, icon, activeTab, onChange, children }) {
    return (
        <button
            className={`md-tab ${activeTab === name ? "active" : ""}`}
            role="tab"
            aria-selected={activeTab === name}
            onClick={() => onChange(name)}
        >
            <span className="material-symbols-outlined">{icon}</span> {children}
        </button>
    );
}

/** The tab bar. WordPress-only tabs are absent for a static site, and so is the bar when Overview would be its only tab. */
export default function SiteDetailsTabs({ site, activeTab, onChange, hasUpdateOffers, backupCount, showMail = false }) {
    const isWordPress = isWordPressSite(site);
    const tabProps = { activeTab, onChange };
    // A bar holding Overview alone chooses nothing: a static site with no
    // leftover backups gets no bar at all (review 3.C).
    if (!isWordPress && !(backupCount > 0) && !showMail) return null;

    return (
        <div className="md-tabs" role="tablist" aria-label="Site sections" style={{ marginBottom: "1.5rem" }}>
            <Tab name="overview" icon="dashboard" {...tabProps}>Overview</Tab>
            {isWordPress && (
                <Tab name="updates" icon="update" {...tabProps}>
                    Updates
                    {hasUpdateOffers && (
                        <Badge tone="warning" size="sm" lowercase style={{ marginLeft: "0.4rem" }}>New</Badge>
                    )}
                </Tab>
            )}
            {/* WordPress only, same as Updates above. A backup here is a
                database dump plus an asset archive, and a static site has
                neither -- its repository is its backup. The tab still
                appears for a static site that has WordPress-era archives
                left over from before it migrated, so those stay visible
                and deletable rather than being stranded behind a hidden
                tab; it disappears once they are gone. */}
            {/* A site's outbound mail record, read from its server: the estate edition's static sites only. */}
            {showMail && <Tab name="mail" icon="mail" {...tabProps}>Mail</Tab>}
            {(isWordPress || backupCount > 0) && (
                <Tab name="backups" icon="backup" {...tabProps}>Backups ({backupCount})</Tab>
            )}
            {/* WordPress only, same as Updates: both run WP-CLI over SSH.
                Opening User Management on a static site used to fire a
                request that opened an SSH session and then failed. */}
            {isWordPress && (
                <>
                    <Tab name="users" icon="group" {...tabProps}>User Management</Tab>
                    <Tab name="security" icon="security" {...tabProps}>Security Audit</Tab>
                </>
            )}
        </div>
    );
}

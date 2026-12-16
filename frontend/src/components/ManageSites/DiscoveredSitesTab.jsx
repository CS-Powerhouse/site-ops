import React, { useState } from "react";
import { formatDateTime } from "../../utils/formatDate";
import DiscoveredSiteGroup from "./DiscoveredSiteGroup";
import { useSiteDiscovery } from "./useSiteDiscovery";
import { filterDiscoveredSites } from "./siteSearch";

/** Discover WordPress installs on a server by SSH account, and import them. */
export default function DiscoveredSitesTab({ onImported }) {
    const discovery = useSiteDiscovery({ onImported });
    const { scanLoading, scans, sshTargets, selectedTarget, setSelectedTarget, searchRoot, setSearchRoot, lastScanned, isCached, loadScan } = discovery;
    const [search, setSearch] = useState("");

    const userKeys = Object.keys(scans).filter((key) => selectedTarget === "all" || key === selectedTarget);

    return (
        <div>
            <div className="scan-toolbar-panel">
                <div className="scan-toolbar-row">
                    <div className="scan-toolbar-field">
                        <label className="scan-toolbar-label">Target SSH Account</label>
                        {/* A select, not filter chips, on purpose: it names the one account the
                            scan runs against (docs/DESIGN_SYSTEM.md, "Filter exceptions"). */}
                        <select value={selectedTarget} onChange={(e) => setSelectedTarget(e.target.value)} className="form-control form-control-wide">
                            <option value="all">All Connected SSH Users & Profiles</option>
                            {sshTargets.map((t, idx) => (
                                <option key={idx} value={t.ssh_user || t.credential_profile}>
                                    👤 {t.ssh_user || t.credential_profile} ({t.ssh_host || "localhost"})
                                </option>
                            ))}
                        </select>
                    </div>
                    <div className="scan-toolbar-field wide-field">
                        <label className="scan-toolbar-label">Custom Search Root Path (Optional)</label>
                        <input
                            type="text"
                            placeholder="e.g. /home/username or $HOME"
                            value={searchRoot}
                            onChange={(e) => setSearchRoot(e.target.value)}
                            className="form-control form-control-wide"
                        />
                    </div>
                    <div className="toolbar-action">
                        <button className="md-button md-button-primary" onClick={() => loadScan(true)} disabled={scanLoading}>
                            <span className="material-symbols-outlined">sync</span> {scanLoading ? "Scanning Server..." : "Run Server Discovery Scan"}
                        </button>
                    </div>
                </div>
                <div className="scan-filter-row">
                    <div className="scan-filter-group">
                        <span className="material-symbols-outlined scan-filter-icon">search</span>
                        <input
                            type="text"
                            placeholder="Filter discovered sites by name, domain, path..."
                            value={search}
                            onChange={(e) => setSearch(e.target.value)}
                            className="form-control form-control-wide"
                        />
                    </div>
                    {lastScanned && (
                        <span className="scan-status-text">
                            {isCached ? "📁 Cached scan history: " : "⚡ Fresh scan timestamp: "}
                            <strong>{formatDateTime(lastScanned)}</strong>
                        </span>
                    )}
                </div>
            </div>

            {scanLoading && (
                <div className="status-panel">
                    <span className="material-symbols-outlined status-panel-icon spin">progress_activity</span>
                    <p className="status-panel-copy">
                        Scanning server directories for WordPress <code>wp-config.php</code> files...
                    </p>
                </div>
            )}

            {!scanLoading && userKeys.length === 0 && (
                <div className="status-panel status-panel-empty">
                    <span className="material-symbols-outlined status-panel-empty-icon">travel_explore</span>
                    <h4 className="status-panel-empty-title">No discovered sites in scan history.</h4>
                    <p className="status-panel-empty-copy">
                        Click "Run Server Discovery Scan" above to discover WordPress installations under your SSH accounts.
                    </p>
                </div>
            )}

            {!scanLoading && userKeys.map((userKey) => {
                const group = scans[userKey];
                if (!group) return null;
                const sites = filterDiscoveredSites(group.discovered || [], search);
                if (sites.length === 0 && search) return null;
                return <DiscoveredSiteGroup key={userKey} userKey={userKey} group={group} sites={sites} discovery={discovery} />;
            })}
        </div>
    );
}

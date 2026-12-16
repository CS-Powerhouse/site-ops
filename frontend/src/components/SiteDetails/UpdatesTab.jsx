import React, { useState } from "react";
import { Badge } from "../Badge";
import { formatDateTime } from "../../utils/formatDate";

const MUTED = { color: "var(--md-sys-color-outline)" };
const UP_TO_DATE = { color: "var(--md-sys-color-success)" };
// An offer sits on a tint of its own, not inside an outline (docs/DESIGN_SYSTEM.md, "Cards").
const OFFER_BOX = {
    padding: "1rem",
    backgroundColor: "var(--md-sys-color-surface-container)",
};
const TOGGLE_LABEL = { display: "flex", alignItems: "center", gap: "0.35rem", fontSize: "0.85rem", cursor: "pointer", userSelect: "none" };

function SafetyToggle({ checked, onChange, disabled, title, children }) {
    return (
        <label style={TOGGLE_LABEL} title={title}>
            <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} style={{ cursor: "pointer" }} disabled={disabled} />
            {children}
            <span className="material-symbols-outlined" style={{ fontSize: "14px", color: "var(--md-sys-color-outline)" }}>info</span>
        </label>
    );
}

/** Plugins and themes share one shape: a count, a button, and a chip per item. */
function ItemUpdatesOffer({ offer, items, heading, buttonLabel, upToDate, onUpdate, disabled }) {
    return (
        <div className="form-group" style={OFFER_BOX}>
            {offer?.updates_available ? (
                <div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1rem" }}>
                        <strong>{heading} ({items.length})</strong>
                        <button className="md-button md-button-primary" onClick={onUpdate} disabled={disabled}>
                            {buttonLabel}
                        </button>
                    </div>
                    <div className="update-items-grid">
                        {items.map((item) => (
                            <div key={item.name} className="update-item-chip">
                                <span>
                                    <strong>{item.name}</strong> ({item.version} → {item.update_version})
                                </span>
                            </div>
                        ))}
                    </div>
                </div>
            ) : (
                <span style={UP_TO_DATE}>{upToDate}</span>
            )}
        </div>
    );
}

function UpdateOffers({ updateOffers, runUpdate, hasRunningTask }) {
    return (
        <>
            <div className="form-group" style={OFFER_BOX}>
                {updateOffers.core?.update_available ? (
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <div>
                            <strong>WordPress Core Update Available</strong>
                            <br />
                            <span style={{ fontSize: "0.875rem", ...MUTED }}>
                                Version Offer: {updateOffers.core.details.version}
                            </span>
                        </div>
                        <button className="md-button md-button-primary" onClick={() => runUpdate("core")} disabled={hasRunningTask}>
                            Update Core
                        </button>
                    </div>
                ) : (
                    <span style={UP_TO_DATE}>✔ WordPress Core is up to date.</span>
                )}
            </div>
            <ItemUpdatesOffer
                offer={updateOffers.plugins}
                items={updateOffers.plugins?.plugins || []}
                heading="Plugin Updates"
                buttonLabel="Update All Plugins"
                upToDate="✔ All plugins are up to date."
                onUpdate={() => runUpdate("plugins")}
                disabled={hasRunningTask}
            />
            <ItemUpdatesOffer
                offer={updateOffers.themes}
                items={updateOffers.themes?.themes || []}
                heading="Theme Updates"
                buttonLabel="Update All Themes"
                upToDate="✔ All themes are up to date."
                onUpdate={() => runUpdate("themes")}
                disabled={hasRunningTask}
            />
        </>
    );
}

function UpdateHistoryCard({ updatesHistory, loadingUpdatesHistory }) {
    const [visibleCount, setVisibleCount] = useState(5);
    return (
        <div className="md-card">
            <div className="card-header">
                <h3>Update History</h3>
            </div>
            {loadingUpdatesHistory ? (
                <p style={{ marginTop: "1rem", ...MUTED }}>Loading update history...</p>
            ) : updatesHistory.length === 0 ? (
                <p style={{ marginTop: "1rem", ...MUTED }}>No updates recorded yet.</p>
            ) : (
                <div className="backup-list" style={{ marginTop: "1rem" }}>
                    {updatesHistory.slice(0, visibleCount).map((entry, idx) => (
                        <div key={entry.update_id || idx} className="backup-item">
                            <div>
                                <div style={{ fontWeight: 600 }}>
                                    {entry.type ? entry.type.toUpperCase() : "UPDATE"}: {entry.target || "system"}
                                </div>
                                <div style={{ fontSize: "0.8rem", ...MUTED, marginTop: "0.2rem" }}>
                                    {formatDateTime(entry.timestamp)}
                                </div>
                                {entry.git?.commit && (
                                    <div style={{ fontSize: "0.75rem", fontFamily: "monospace", color: "var(--md-sys-color-primary)", marginTop: "0.25rem" }}>
                                        git: {entry.git.commit.short_hash} {entry.git.push_success === false ? "(push pending/failed)" : "(pushed)"}
                                    </div>
                                )}
                                {entry.error && (
                                    <div style={{ color: "var(--md-sys-color-error)", fontSize: "0.85rem", marginTop: "0.3rem" }}>
                                        {entry.error}
                                    </div>
                                )}
                            </div>
                            <div>
                                <Badge tone={entry.status === "completed" ? "success" : entry.status === "rolled_back" ? "warning" : "error"}>
                                    {entry.status}
                                </Badge>
                            </div>
                        </div>
                    ))}
                    {updatesHistory.length > visibleCount && (
                        <button
                            className="md-button md-button-outlined"
                            onClick={() => setVisibleCount((prev) => prev + 5)}
                            style={{ alignSelf: "center", marginTop: "0.5rem" }}
                        >
                            Load More History
                        </button>
                    )}
                </div>
            )}
        </div>
    );
}

/** WordPress core, plugin and theme updates. Dormant: no registered site runs WordPress. */
export default function UpdatesTab({ updates, siteTasks, hasRunningTask }) {
    const {
        updateOffers, hasOffers, checkingUpdates, updatesHistory, loadingUpdatesHistory,
        preUpdateBackup, setPreUpdateBackup, qualityChecks, setQualityChecks, loadUpdates, runUpdate,
    } = updates;
    const busy = checkingUpdates || hasRunningTask;
    const updateAllTask = siteTasks.find((t) => t.name.includes("Update All"));

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "2rem" }}>
            <div className="md-card" style={{ boxShadow: "none" }}>
                <div className="admin-section-header">
                    <div>
                        <h3 style={{ margin: 0 }}>Updates Management</h3>
                        <span style={{ fontSize: "0.85rem", ...MUTED }}>
                            {checkingUpdates ? (
                                "Scanning WordPress for available updates..."
                            ) : updateOffers?.timestamp ? (
                                `Last scan: ${formatDateTime(updateOffers.timestamp)}${updateOffers.is_stale === false ? "" : " (Cached)"}`
                            ) : (
                                "No update scan on record. Click 'Scan Available Updates' to check for changes."
                            )}
                        </span>
                    </div>
                    <div style={{ display: "flex", gap: "1rem", alignItems: "center" }}>
                        {hasRunningTask && updateAllTask && (
                            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginRight: "0.5rem", fontSize: "0.8rem", color: "var(--md-sys-color-primary)" }}>
                                <span className="material-symbols-outlined animate-spin" style={{ fontSize: "1.1rem" }}>sync</span>
                                <span>{updateAllTask.progress}</span>
                            </div>
                        )}
                        <SafetyToggle
                            checked={preUpdateBackup}
                            onChange={setPreUpdateBackup}
                            disabled={busy}
                            title="Creates an automatic file and database backup snapshot before applying updates."
                        >
                            Create Pre-Update Backup
                        </SafetyToggle>
                        <SafetyToggle
                            checked={qualityChecks}
                            onChange={setQualityChecks}
                            disabled={busy}
                            title="Runs HTTP baseline check before updating and post-update health check after updating. Automatically rolls back if an update fails."
                        >
                            Perform Quality Checks
                        </SafetyToggle>
                        <button
                            className={`md-button md-button-outlined ${checkingUpdates ? "btn-throbbing" : ""}`}
                            onClick={() => loadUpdates(true)}
                            disabled={busy}
                            title="Perform a live WP-CLI scan for core, plugin, and theme updates"
                        >
                            <span className={`material-symbols-outlined ${checkingUpdates ? "spin-icon" : ""}`}>sync</span>
                            {checkingUpdates ? "Scanning Available Updates..." : "Scan Available Updates"}
                        </button>
                        <button className="md-button md-button-primary" onClick={() => runUpdate("all")} disabled={busy || !hasOffers}>
                            <span className="material-symbols-outlined">update</span> Update All
                        </button>
                    </div>
                </div>

                <div id="updatesContainer" style={{ display: "flex", flexDirection: "column", gap: "1rem", marginTop: "1rem" }}>
                    {checkingUpdates ? (
                        <p style={MUTED}>Checking updates...</p>
                    ) : updateOffers ? (
                        <UpdateOffers updateOffers={updateOffers} runUpdate={runUpdate} hasRunningTask={hasRunningTask} />
                    ) : (
                        <p style={MUTED}>
                            No update check results cached. Click 'Scan Available Updates' above to perform a live scan.
                        </p>
                    )}
                </div>
            </div>

            <UpdateHistoryCard updatesHistory={updatesHistory} loadingUpdatesHistory={loadingUpdatesHistory} />
        </div>
    );
}

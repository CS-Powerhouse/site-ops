import React, { useState } from "react";
import { formatDateTime } from "../../utils/formatDate";
import { isWordPress as isWordPressSite } from "../../utils/siteHelpers";

const MUTED = { color: "var(--md-sys-color-outline)" };
const BYTES_PER_MB = 1024 * 1024;

function CreateBackupCard({ backups, label, hasRunningTask }) {
    const { includeMedia, setIncludeMedia, createBackup } = backups;
    return (
        <div className="md-card">
            <div className="card-header">
                <h3>Create Manual Backup</h3>
            </div>
            <div style={{ display: "flex", gap: "1rem", alignItems: "center", marginTop: "1rem" }}>
                <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer", fontSize: "0.875rem" }}>
                    <input type="checkbox" checked={includeMedia} onChange={(e) => setIncludeMedia(e.target.checked)} />
                    Include wp-content/uploads (Media)
                </label>
                <button className="md-button md-button-primary" onClick={() => createBackup(label)} disabled={hasRunningTask}>
                    <span className="material-symbols-outlined">backup</span> Create Backup Now
                </button>
            </div>
        </div>
    );
}

/* Say why the button is absent rather than leaving a gap. A static site
   reaching this tab has archives from before it migrated, and the useful
   answer is what replaced the feature, not that it is missing. */
function StaticSiteBackupsNote() {
    return (
        <div className="md-card">
            <div className="card-header">
                <h3>Backups for this site live in its repository</h3>
            </div>
            <p style={{ marginTop: "1rem", ...MUTED }}>
                This is a static site, so its source is a git repository with a
                remote and a clone is already a full copy. Manual backups here
                are a WordPress database dump and an asset archive, neither of
                which applies. Anything listed below was taken before the site
                migrated and can be deleted once it is no longer wanted.
            </p>
        </div>
    );
}

/** A WordPress site's backups, or a static site's leftover WordPress-era archives. */
export default function BackupsTab({ site, backups, hasRunningTask }) {
    const { backups: list, loadingBackups, restoreBackup, deleteBackup } = backups;
    const [visibleCount, setVisibleCount] = useState(5);
    const isWordPress = isWordPressSite(site);

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "1.5rem" }}>
            {isWordPress
                ? <CreateBackupCard backups={backups} label={site.display_name} hasRunningTask={hasRunningTask} />
                : <StaticSiteBackupsNote />}

            <div className="md-card">
                <div className="card-header">
                    <h3>Available Backups ({list.length})</h3>
                </div>
                {loadingBackups ? (
                    <p style={{ marginTop: "1rem", ...MUTED }}>Loading backups...</p>
                ) : list.length === 0 ? (
                    <p style={{ marginTop: "1rem", ...MUTED }}>No backups found.</p>
                ) : (
                    <div className="backup-list" style={{ marginTop: "1rem" }}>
                        {list.slice(0, visibleCount).map((b) => (
                            <div key={b.backup_id} className="backup-item">
                                <div>
                                    <strong>{b.backup_id}</strong>
                                    <div style={{ fontSize: "0.8rem", ...MUTED }}>
                                        {formatDateTime(b.timestamp)} • {(b.size_bytes / BYTES_PER_MB).toFixed(2)} MB
                                    </div>
                                    <div style={{ fontSize: "0.85rem", marginTop: "0.25rem" }}>
                                        {b.description || "Manual backup"}
                                    </div>
                                </div>
                                <div style={{ display: "flex", gap: "0.5rem" }}>
                                    {/* Restore is refused by the API for a static
                                        site -- it would replay a WordPress database
                                        into a site that has none -- so it is not
                                        offered. Delete stays, because clearing these
                                        out is the whole reason the tab is still here. */}
                                    {isWordPress && (
                                        <button
                                            className="md-button md-button-outlined"
                                            onClick={() => restoreBackup(b.backup_id, site.display_name)}
                                            disabled={hasRunningTask}
                                        >
                                            Restore
                                        </button>
                                    )}
                                    <button
                                        className="md-button md-button-outlined"
                                        onClick={() => deleteBackup(b.backup_id)}
                                        disabled={hasRunningTask}
                                        style={{ color: "var(--md-sys-color-error)", borderColor: "var(--md-sys-color-error)" }}
                                    >
                                        Delete
                                    </button>
                                </div>
                            </div>
                        ))}
                        {list.length > visibleCount && (
                            <button
                                className="md-button md-button-outlined"
                                onClick={() => setVisibleCount((prev) => prev + 5)}
                                style={{ alignSelf: "center", marginTop: "0.5rem" }}
                            >
                                Load More Backups
                            </button>
                        )}
                    </div>
                )}
            </div>
        </div>
    );
}

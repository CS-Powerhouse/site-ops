import React from "react";

export default function AdminMaintenanceTab({ sites, handlePurgeHealthData }) {
    return (
        <div className="md-card admin-section-card">
            <div>
                <h3 className="admin-section-title">Disk Data & Screenshot Purging</h3>
                <span className="admin-section-copy">
                    Purge health checks history (JSONL files) and Playwright screenshots to reclaim server disk space.
                </span>
            </div>

            {sites.length === 0 ? (
                <div className="admin-status-panel">
                    No sites configured yet.
                </div>
            ) : (
                <div className="stack-table-wrap">
                    <table className="md-table stack-table">
                        <thead>
                            <tr><th>Site</th><th>Slug</th><th>Health check URL</th><th>Actions</th></tr>
                        </thead>
                        <tbody>
                            {sites.map((site) => (
                                <tr key={site.site_name}>
                                    <td data-label="Site"><strong>{site.display_name}</strong></td>
                                    <td data-label="Slug"><code>{site.site_name}</code></td>
                                    <td data-label="Health check URL">{site.health_check_url || "Not configured"}</td>
                                    <td>
                                        <button
                                            className="md-button md-button-outlined md-button-destructive"
                                            onClick={() => handlePurgeHealthData(site.site_name, site.display_name)}
                                        >
                                            <span className="material-symbols-outlined">delete_sweep</span> Purge Health History
                                        </button>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
}

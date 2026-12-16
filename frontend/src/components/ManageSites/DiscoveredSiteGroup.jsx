import React from "react";
import { plural } from "../../utils/plural";

function DiscoveredSiteRow({ site, selected, onToggle, onImport }) {
    return (
        <tr className={`site-table-row ${site.already_imported ? "site-table-row--imported" : ""}`}>
            <td className="site-table-cell site-table-cell-center">
                {!site.already_imported && <input type="checkbox" checked={selected} onChange={onToggle} />}
            </td>
            <td className="site-table-cell">
                <strong className="site-table-name">{site.name}</strong>
                {site.url ? (
                    <a href={site.url} target="_blank" rel="noopener noreferrer" className="site-link">{site.url}</a>
                ) : (
                    <span className="site-table-muted">No URL detected</span>
                )}
            </td>
            <td className="site-table-cell site-table-code">{site.wp_path}</td>
            <td className="site-table-cell site-table-cell-center">
                {site.already_imported ? (
                    <span className="badge badge-success" title={`Configured as ${site.existing_site_name}`}>
                        ✓ Configured ({site.existing_site_name})
                    </span>
                ) : (
                    <span className="badge badge-info">Ready to Import</span>
                )}
            </td>
            <td className="site-table-cell site-table-cell-right">
                {site.already_imported ? (
                    <button className="md-button md-button-outlined compact-button compact-disabled" disabled>Imported</button>
                ) : (
                    <button className="md-button md-button-outlined compact-button" onClick={onImport}>Import</button>
                )}
            </td>
        </tr>
    );
}

/** One SSH account's discovered installs: header with batch import, then a row per install. */
export default function DiscoveredSiteGroup({ userKey, group, sites, discovery }) {
    const { selectedPaths, bulkImporting, importOne, importSelected, toggleSelectSite, toggleSelectGroup } = discovery;
    const unimported = sites.filter((s) => !s.already_imported);
    const selectedHere = unimported.filter((s) => selectedPaths.includes(s.wp_path));
    const allSelected = unimported.length > 0 && selectedHere.length === unimported.length;

    return (
        <div className="site-group-card">
            <div className="site-group-header">
                <div className="site-group-meta">
                    <span className="material-symbols-outlined site-group-icon">person</span>
                    <strong className="site-group-title">SSH User Account: <code>{group.ssh_user || userKey}</code></strong>
                    {group.ssh_host && <span className="site-group-subtitle">({group.ssh_host})</span>}
                    {group.credential_profile && (
                        <span className="badge badge-neutral site-group-badge">Profile: {group.credential_profile}</span>
                    )}
                </div>
                <div className="site-group-actions">
                    <span className="site-group-count">{plural(sites.length, "site")} total ({unimported.length} unimported)</span>
                    {unimported.length > 0 && (
                        <button
                            className="md-button md-button-primary compact-button"
                            onClick={() => importSelected(selectedHere.map((s) => s.wp_path))}
                            disabled={selectedHere.length === 0 || bulkImporting}
                        >
                            Import Selected ({selectedHere.length})
                        </button>
                    )}
                </div>
            </div>

            <div className="site-table-wrapper">
                <table className="md-table site-table">
                    <thead>
                        <tr>
                            <th className="site-table-col-checkbox">
                                {unimported.length > 0 && (
                                    <input
                                        type="checkbox"
                                        checked={allSelected}
                                        onChange={() => toggleSelectGroup(sites)}
                                        title="Select all unimported sites in this group"
                                    />
                                )}
                            </th>
                            <th>Site Title & Domain</th>
                            <th>WordPress Directory Path</th>
                            <th className="site-table-col-center">Status</th>
                            <th className="site-table-col-action">Action</th>
                        </tr>
                    </thead>
                    <tbody>
                        {sites.map((site, idx) => (
                            <DiscoveredSiteRow
                                key={idx}
                                site={site}
                                selected={selectedPaths.includes(site.wp_path)}
                                onToggle={() => toggleSelectSite(site.wp_path)}
                                onImport={() => importOne(site)}
                            />
                        ))}
                    </tbody>
                </table>
            </div>
        </div>
    );
}

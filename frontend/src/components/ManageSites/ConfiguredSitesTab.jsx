import React, { useState } from "react";
import api from "../../services/api";
import FilterChips from "../filters/FilterChips";
import { useQueryListFilter } from "../../hooks/useQueryListFilter";
import { showToast } from "../../services/toast";
import { navigate } from "../../utils/navigation";
import { filterConfiguredSites } from "./siteSearch";
import { isStaticSite } from "../../utils/siteHelpers";

const STATUS_BADGE = { Archived: "badge-neutral" };
const STATUSES = ["Ready", "In Progress", "Archived"];

function ConfiguredSiteRow({ site, onToggleArchive, onDelete }) {
    const isArchived = site.status === "Archived";
    return (
        <tr className={`site-table-row ${isArchived ? "site-table-row--archived" : ""}`}>
            <td className="site-table-cell">
                <strong className="site-table-name">{site.display_name}</strong>
                <code className="site-table-meta">{site.site_name}</code>
                {site.ownership === "client" && (
                    <span className="badge badge-info badge-sm badge-lowercase site-ownership-badge" title="Hosted for a client">client</span>
                )}
                {/* Ready is the ordinary state, so only the others are said. */}
                {site.status !== "Ready" && (
                    <span className={`badge badge-sm site-ownership-badge ${STATUS_BADGE[site.status] || "badge-warning"}`}>{site.status || "Unknown"}</span>
                )}
            </td>
            <td className="site-table-cell" data-label="Address">
                {site.health_check_url ? (
                    <a href={site.health_check_url} target="_blank" rel="noopener noreferrer" className="site-link">{site.health_check_url}</a>
                ) : (
                    <span className="site-table-muted">Not configured</span>
                )}
            </td>
            <td className="site-table-cell site-table-code" data-label="Server login and folder">
                {/* The folder a site is served from: a static site has no
                    wp_path, so this column used to be blank for every site (3.L). */}
                {site.ssh_host ? (
                    <div>{site.ssh_user || site.credential_profile || "?"}@{site.ssh_host}</div>
                ) : (
                    <div className="site-table-muted">No server login</div>
                )}
                <div className="site-table-path">{isStaticSite(site) ? site.static_root : site.wp_path}</div>
            </td>
            <td className="site-table-cell site-table-cell-right">
                {/* Icons on one line, each named for screen readers and on
                    hover: three labelled buttons stacked made each row 76px tall (3.F). */}
                <div className="action-button-group action-button-group--inline">
                    <button
                        className="md-button md-button-outlined icon-button"
                        onClick={onToggleArchive}
                        title={isArchived ? "Restore site to Ready status" : "Archive site"}
                        aria-label={isArchived ? `Unarchive ${site.display_name}` : `Archive ${site.display_name}`}
                    >
                        <span className="material-symbols-outlined action-button-icon" aria-hidden="true">{isArchived ? "unarchive" : "archive"}</span>
                    </button>
                    <button
                        className="md-button md-button-outlined icon-button"
                        onClick={() => navigate(`/site/${site.site_name}/edit`)}
                        title="Edit site details"
                        aria-label={`Edit ${site.display_name}`}
                    >
                        <span className="material-symbols-outlined action-button-icon" aria-hidden="true">edit</span>
                    </button>
                    <button
                        className="md-button md-button-tonal icon-button md-button-danger"
                        onClick={onDelete}
                        title="Delete site configuration"
                        aria-label={`Delete ${site.display_name}`}
                    >
                        <span className="material-symbols-outlined action-button-icon" aria-hidden="true">delete</span>
                    </button>
                </div>
            </td>
        </tr>
    );
}

/** Every configured site, with search, a status filter, and archive / edit / delete. */
export default function ConfiguredSitesTab({ sites, loading, onChanged, confirm }) {
    const [statuses, setStatuses] = useQueryListFilter("status");
    const [search, setSearch] = useState("");
    const shown = filterConfiguredSites(sites, statuses, search);
    const statusOptions = STATUSES.map((s) => ({ id: s, label: s, count: sites.filter((site) => site.status === s).length }));

    const toggleArchive = async (site) => {
        const isArchived = site.status === "Archived";
        const newStatus = isArchived ? "Ready" : "Archived";
        const actionLabel = isArchived ? "Unarchive" : "Archive";
        const ok = await confirm({
            title: `${actionLabel} site?`,
            message: isArchived
                ? `"${site.display_name}" will return to Ready status and resume monitoring.`
                : `"${site.display_name}" will be archived and excluded from routine monitoring. You can unarchive it later.`,
            confirmLabel: actionLabel,
        });
        if (!ok) return;
        try {
            // The status alone: the whole record sent back would also rewrite every
            // other field with what this list loaded, over any change made since (review 2.L).
            await api.updateSite(site.site_name, { status: newStatus });
            showToast(`Site '${site.display_name}' has been set to ${newStatus}.`, "success");
            onChanged();
        } catch (err) {
            showToast(`Failed to update site status: ${err.message}`, "error");
        }
    };

    const remove = async (site) => {
        const ok = await confirm({
            title: "Permanently delete this site?",
            message: `"${site.display_name}" will be removed from Site Manager along with its configuration and stored credentials. This cannot be undone.`,
            requireTyped: site.site_name,
            confirmLabel: "Delete site",
            destructive: true,
        });
        if (!ok) return;
        try {
            await api.deleteSite(site.site_name);
            showToast(`Site '${site.display_name}' was successfully deleted.`, "success");
            onChanged();
        } catch (err) {
            showToast(`Failed to delete site: ${err.message}`, "error");
        }
    };

    return (
        <div>
            <div className="configured-toolbar">
                <div className="configured-search-field">
                    <span className="material-symbols-outlined configured-search-icon">search</span>
                    <input
                        type="text"
                        placeholder="Search by name, domain, path, user..."
                        aria-label="Search configured sites"
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        className="form-control form-control-wide"
                    />
                </div>
                <FilterChips
                    label="Filter by status"
                    options={statusOptions}
                    selected={statuses}
                    onChange={setStatuses}
                    shownCount={shown.length}
                    totalCount={sites.length}
                    noun="sites"
                />
            </div>

            {loading ? (
                <div className="status-panel status-panel-loading">
                    <span className="material-symbols-outlined status-panel-icon spin">progress_activity</span>
                </div>
            ) : (
                <div className="site-table-wrapper stack-table-wrap">
                    <table className="md-table site-table stack-table">
                        <thead>
                            <tr>
                                <th>Site Title & Slug</th>
                                <th>Health URL / Domain</th>
                                <th>Server login / Folder</th>
                                <th className="site-table-col-action">Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {shown.length === 0 ? (
                                <tr>
                                    <td colSpan="4" className="empty-table-message">No configured sites match your criteria.</td>
                                </tr>
                            ) : (
                                shown.map((site) => (
                                    <ConfiguredSiteRow
                                        key={site.site_name}
                                        site={site}
                                        onToggleArchive={() => toggleArchive(site)}
                                        onDelete={() => remove(site)}
                                    />
                                ))
                            )}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
}

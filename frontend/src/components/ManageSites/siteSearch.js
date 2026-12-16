/** Whether any of `fields` contains `term`, ignoring case. An empty term matches everything. */
export function matchesSearch(fields, term) {
    if (!term) return true;
    const needle = term.toLowerCase();
    return fields.some((value) => typeof value === "string" && value.toLowerCase().includes(needle));
}

/** The configured sites the pressed status chips (none pressed means every status) and search box leave. */
export function filterConfiguredSites(sites, statuses, term) {
    return sites.filter((s) => (statuses.length === 0 || statuses.includes(s.status))
        && matchesSearch([s.display_name, s.site_name, s.health_check_url, s.wp_path, s.ssh_user, s.credential_profile], term));
}

/** The discovered installs a search box leaves. */
export function filterDiscoveredSites(sites, term) {
    return sites.filter((s) => matchesSearch([s.name, s.wp_path, s.url], term));
}

/** A site_name slug from a discovered install's title. */
export function slugFromTitle(title) {
    return title.toLowerCase().replace(/[^a-z0-9]/g, "-").replace(/-+/g, "-").replace(/^-|-$/g, "") || "scanned-site";
}

import { useState, useEffect } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";
import { slugFromTitle } from "./siteSearch";
import { plural } from "../../utils/plural";

/** The site record a discovered WordPress install is imported as. */
function siteFromDiscovery(site) {
    const hasConnectionInfo = site.credential_profile || (site.ssh_host && site.ssh_user);
    return {
        site_name: slugFromTitle(site.name),
        display_name: site.name,
        status: hasConnectionInfo ? "Ready" : "In Progress",
        wp_path: site.wp_path,
        health_check_url: site.url || "",
        ssh_host: site.ssh_host || undefined,
        ssh_user: site.ssh_user || undefined,
        ssh_port: site.ssh_port || 22,
        db_name: site.db_name || undefined,
        db_user: site.db_user || undefined,
        credential_profile: site.credential_profile || undefined,
        clone_credentials_from: site.baseline_site_name || undefined,
        creation_source: "auto_discovered",
        created_by: "Admin User",
    };
}

/**
 * The server discovery scan (WordPress installs found by SSH account), the
 * selection, and importing one install or a selected batch. Loads the cached
 * scan on mount. `onImported` reloads the configured site list.
 */
export function useSiteDiscovery({ onImported }) {
    const [scanLoading, setScanLoading] = useState(false);
    const [scans, setScans] = useState({});
    const [flatResults, setFlatResults] = useState([]);
    const [sshTargets, setSshTargets] = useState([]);
    const [selectedTarget, setSelectedTarget] = useState("all");
    const [searchRoot, setSearchRoot] = useState("");
    const [lastScanned, setLastScanned] = useState(null);
    const [isCached, setIsCached] = useState(false);
    const [selectedPaths, setSelectedPaths] = useState([]);
    const [bulkImporting, setBulkImporting] = useState(false);

    const loadScan = async (forceRescan = false) => {
        setScanLoading(true);
        try {
            const resp = await api.scanSites({
                search_root: searchRoot || undefined,
                force_rescan: forceRescan,
                ssh_user: selectedTarget !== "all" ? selectedTarget : undefined,
            }, true);
            setScans(resp.scans || {});
            setFlatResults(resp.data || []);
            setSshTargets(resp.ssh_targets || []);
            setLastScanned(resp.last_scanned || null);
            setIsCached(!!resp.cached);
            setSelectedPaths([]);
            const total = resp.data ? resp.data.length : 0;
            // A rescan someone asked for is news; reading the cache on opening
            // the tab is not -- it toasted "Loaded 0 site(s)" on every visit (review 3.K).
            if (forceRescan) showToast(`Scan complete. Discovered ${plural(total, "site")}.`, "success");
        } catch (err) {
            showToast(`Scan failed: ${err.message}`, "error");
        } finally {
            setScanLoading(false);
        }
    };

    useEffect(() => {
        loadScan(false);
    }, []);

    const importOne = async (site) => {
        try {
            await api.addSite(siteFromDiscovery(site));
            showToast(`Site '${site.name}' imported successfully!`, "success");
            await onImported();
            loadScan(false);
        } catch (err) {
            showToast(`Import failed: ${err.message}`, "error");
        }
    };

    // Each item's own failure is counted, and the list and scan reload once
    // after the whole batch. This used to route through the single-site
    // import, which swallowed its errors -- "imported 10 site(s)" when 8 had
    // failed -- and reloaded both once per item.
    const importSelected = async (paths) => {
        if (!paths?.length) return;
        setBulkImporting(true);
        const failures = [];
        let successCount = 0;
        try {
            for (const path of paths) {
                const site = flatResults.find((r) => r.wp_path === path);
                if (!site || site.already_imported) continue;
                try {
                    await api.addSite(siteFromDiscovery(site));
                    successCount++;
                } catch (e) {
                    console.error("Bulk import item error:", e);
                    failures.push(`${site.name}: ${e.message}`);
                }
            }
        } finally {
            await onImported();
            loadScan(false);
            setBulkImporting(false);
        }
        if (failures.length === 0) {
            showToast(`Bulk import complete: ${plural(successCount, "site")} imported.`, "success");
        } else {
            showToast(`Bulk import finished with errors: ${successCount} imported, ${failures.length} failed.`, "error",
                { title: "Bulk import", details: failures.join(String.fromCharCode(10)) });
        }
    };

    const toggleSelectSite = (path) => {
        setSelectedPaths((prev) => (prev.includes(path) ? prev.filter((p) => p !== path) : [...prev, path]));
    };

    const toggleSelectGroup = (groupSites) => {
        const paths = groupSites.filter((s) => !s.already_imported).map((s) => s.wp_path);
        setSelectedPaths((prev) => (paths.every((p) => prev.includes(p))
            ? prev.filter((p) => !paths.includes(p))
            : Array.from(new Set([...prev, ...paths]))));
    };

    return {
        scanLoading, scans, sshTargets, selectedTarget, setSelectedTarget, searchRoot, setSearchRoot,
        lastScanned, isCached, selectedPaths, bulkImporting,
        loadScan, importOne, importSelected, toggleSelectSite, toggleSelectGroup,
    };
}

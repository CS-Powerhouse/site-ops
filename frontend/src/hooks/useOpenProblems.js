import { useEffect, useState } from "react";
import api from "../services/api";

/** Changes when any site gets a new check, so a finished check refreshes the list. */
const latestChecks = (sites) => (sites || []).map((site) => `${site.site_name}:${site.health_summary?.id || ""}`).join("|");

/**
 * The open problems across every site, read again whenever a site's latest
 * check changes. `failed` is true when they could not be read, which the
 * section says: a list nobody could load is not an all-clear.
 */
export function useOpenProblems(sites) {
    const [report, setReport] = useState(null);
    const [failed, setFailed] = useState(false);
    const checks = latestChecks(sites);

    useEffect(() => {
        if (!checks) return undefined;
        let live = true;
        api.getOpenProblems()
            .then((data) => {
                if (!live) return;
                setReport(data);
                setFailed(false);
            })
            .catch(() => live && setFailed(true));
        return () => {
            live = false;
        };
    }, [checks]);

    return { report, failed };
}

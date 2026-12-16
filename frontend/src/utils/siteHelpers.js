// Pure helpers shared by App.jsx, extracted to their own module so App.jsx
// only exports the component (keeps Fast Refresh working) and so this logic
// is unit-testable without rendering the app.

// Staleness thresholds live in siteStaleness.js so the dashboard chip, the card
// dot and the component badges cannot drift apart. These wrappers just adapt a
// whole `site` to the `updateInfo` shape those helpers take.
import {
    UPDATE_FRESH_HOURS,
    getHoursSinceLastUpdateCheck,
    isUpdateCheckStale,
} from "./siteStaleness";

export const STALE_THRESHOLD_HOURS = UPDATE_FRESH_HOURS;

export const getHoursSinceLastCheck = (site) => getHoursSinceLastUpdateCheck(site?.update_summary);

/** Is this a WordPress install? A record with no `kind` predates static sites. */
export const isWordPress = (site) => (site?.kind || "wordpress") === "wordpress";

/** Is this a static site? The other kind; same default as isWordPress. */
export const isStaticSite = (site) => !isWordPress(site);

/** Is this site's WordPress update check overdue? A static site has no update
 * check at all, so it is never stale on this clock: counting it made the
 * dashboard's "Stale (>24h)" chip read every static site as stale forever. */
export const isSiteStale = (site) => isWordPress(site) && isUpdateCheckStale(site?.update_summary);

// Strips scheme/www for a compact display label while callers keep the
// full URL as the link href (mirrors SiteConfigManager.get_site_domain()).
export const getDisplayDomain = (url) => {
    if (!url) return "";
    return url.replace(/^https?:\/\//i, "").replace(/^www\./i, "").replace(/\/$/, "");
};

export const arePathsEqual = (pathA, pathB, homeDir) => {
    if (!pathA || !pathB) return false;

    const norm = (p) => {
        let res = p.replace(/\\/g, "/").trim();
        if (homeDir) {
            if (res.startsWith("~/")) {
                res = homeDir.replace(/\\/g, "/") + res.substring(1);
            }
        }
        if (res.endsWith("/")) {
            res = res.slice(0, -1);
        }
        return res.toLowerCase();
    };

    return norm(pathA) === norm(pathB);
};

/** Whether a background task runs against this site: by the site it names, never by a substring of its title. */
export function isTaskForSite(task, siteName) {
    return Boolean(siteName) && task?.site_name === siteName;
}

/** The later of two update summaries by their timestamp; either may be missing. */
export function newerUpdateSummary(a, b) {
    if (!a || !b) return a || b || null;
    const time = (summary) => Date.parse(summary.timestamp) || 0;
    return time(b) > time(a) ? b : a;
}

// Presentation rules for the weekly live CSP browser check (the deploy tool
// writes the file; src/health/csp_browser_status.py reads it and decides the verdict).
// Pure, so the wording, the tones and the match to Site Ops' own sites are
// tested without mounting anything.

import { formatDateTime } from "./formatDate";
import { getDisplayDomain } from "./siteHelpers";
import { plural } from "./plural";

/** The verdict of an edition with no CSP browser check (the public one):
 * the notice and the CSP column are left out, not shown as "missing". */
export const NOT_OFFERED = "not_offered";

/** Whether to show the CSP browser check at all. True until the status says
 * otherwise, so the estate's column does not wait for the read. */
export const isCspCheckOffered = (status) => status?.verdict !== NOT_OFFERED;

const VERDICT_PRESENTATION = {
    ok: { label: "OK", tone: "ok" },
    attention: { label: "NEEDS ATTENTION", tone: "warn" },
    stale: { label: "STALE", tone: "warn" },
    missing: { label: "MISSING", tone: "muted" },
};

const SITE_OUTCOME_LABEL = {
    passed: "passed",
    findings: "findings",
    "could-not-run": "could not run",
    unreadable: "unreadable entry",
};

const MINUTE_MS = 60 * 1000;
const HOUR_MS = 60 * MINUTE_MS;
const DAY_MS = 24 * HOUR_MS;

/** The bare host of a URL or origin, for matching: no scheme, `www.` or path. */
const hostOf = (url) => getDisplayDomain(url || "").split("/")[0].toLowerCase();


export const presentVerdict = (verdict) => VERDICT_PRESENTATION[verdict] || VERDICT_PRESENTATION.missing;

export const presentSiteOutcome = (site) => ({
    label: SITE_OUTCOME_LABEL[site.outcome] || "unreadable entry",
    tone: site.state === "passed" ? "ok" : "danger",
});

/** How long ago the check ran, from its own timestamp: "40m ago", "19h ago",
 * "2 days ago". Falls back to the reader's whole-day `age_days` only when the
 * timestamp does not parse; a run 19 hours ago is not "today". */
export function describeAge(status, now = Date.now()) {
    const ran = Date.parse(status.generated_at || "");
    if (Number.isNaN(ran)) {
        if (status.age_days == null) return "never written";
        return status.age_days === 0 ? "under a day ago" : `${plural(status.age_days, "day")} ago`;
    }
    const elapsed = Math.max(0, now - ran);
    if (elapsed < HOUR_MS) return `${Math.floor(elapsed / MINUTE_MS)}m ago`;
    if (elapsed < DAY_MS) return `${Math.floor(elapsed / HOUR_MS)}h ago`;
    return `${plural(Math.floor(elapsed / DAY_MS), "day")} ago`;
}

/** "Last run 11/24/2026 12:30 PM (19h ago)", or "Never run" with no file. */
export function describeLastRun(status, now = Date.now()) {
    const at = formatDateTime(status.generated_at, "");
    if (!at) return "Never run";
    return `Last run ${at} (${describeAge(status, now)})`;
}

/** The notice's identity for dismissal: a new run, or a change of verdict, is
 * a new notice and shows again after an earlier one was dismissed. */
export const noticeSignature = (status) => `${status.verdict}|${status.generated_at || status.reason || ""}`;

/** The sites whose result needs a person: findings, could-not-run, unreadable. */
export const sitesNeedingAttention = (status) => (status?.sites || []).filter((site) => site.state !== "passed");

/**
 * Pair each CSP entry with a Site Ops site. The file names sites by the
 * deploy tool's keys (`examplesite`), not Site Ops' (`example-site`), so the
 * match is on the domain: the entry's `origin` against the site's health-check
 * URL, `www.` ignored. An entry no site matches is returned in `unmatched`,
 * never dropped, so the notice can still show it.
 */
export function matchCspToSites(status, sites) {
    const siteByDomain = new Map(
        (sites || [])
            .filter((site) => site.health_check_url)
            .map((site) => [hostOf(site.health_check_url), site.site_name]),
    );
    const bySite = {};
    const unmatched = [];
    for (const entry of status?.sites || []) {
        const domain = hostOf(entry.origin);
        const siteName = domain ? siteByDomain.get(domain) : undefined;
        if (siteName) bySite[siteName] = entry;
        else unmatched.push(entry);
    }
    return { bySite, unmatched };
}

/** One site's CSP result as a row cell: a short value, a tone and the detail
 * (counts, findings, notes) for the hover title. */
export function presentCspCell(entry) {
    if (!entry) return { value: "not in run", tone: "muted", title: "The weekly CSP browser check did not report this site" };
    const outcome = presentSiteOutcome(entry);
    const counts = `${plural(entry.pages_checked, "page")}, ${plural(entry.violations, "violation")}, ${entry.refused_requests} refused`;
    const value = entry.state === "passed"
        ? `${plural(entry.pages_checked, "page")}`
        : entry.outcome === "findings" ? plural(entry.findings.length, "finding") : outcome.label;
    const detail = [
        counts,
        entry.could_not_run ? `Could not run: ${entry.could_not_run}` : null,
        ...entry.findings.map((f) => `Finding: ${f.page ? `${f.page} ` : ""}${f.text}`),
        ...entry.notes.map((n) => `Note: ${n.page ? `${n.page} ` : ""}${n.text}`),
    ].filter(Boolean);
    return { label: outcome.label, value, tone: outcome.tone === "ok" ? "ok" : "danger", title: detail.join("\n") };
}

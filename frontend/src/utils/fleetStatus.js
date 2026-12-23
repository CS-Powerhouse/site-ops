// Derivation for the Site Cards health readout (the Details row and the
// attention strip above it; the standalone Fleet dashboard these were built
// for was retired into Site Cards): turns a raw site record from
// GET /api/sites into the handful of facts a row renders.
//
// It lives apart from the components for two reasons. It is the only place
// that decides what a *static* site is allowed to claim -- a static site has no
// core, no plugins, no themes and no vulnerability scan, and rendering those
// slots for it was how a site that stopped being WordPress in August kept
// advertising four pending plugin updates. And it is pure, so the rules can be
// tested without mounting the dashboard.

import { getDisplayDomain, isWordPress } from "./siteHelpers";
import {
    getDaysSinceHealthCheck,
    getHealthCheckedAgo,
    isHealthCheckStale,
} from "./siteStaleness";
import { formatDateTime } from "./formatDate";
import { plural } from "./plural";
import { HEALTHY_WITH_EXCEPTION, HEALTHY_WITH_EXCEPTION_LABEL } from "./healthyWithException";

export const FLEET_STATUS = {
    CRITICAL: "critical",
    DEGRADED: "degraded",
    NOTICE: "notice",
    EXCEPTION: "exception",
    HEALTHY: "healthy",
    UNKNOWN: "unknown",
};

// Worst first. A command centre that sorts alphabetically buries the one row
// that needed to be read.
const STATUS_RANK = {
    [FLEET_STATUS.CRITICAL]: 0,
    [FLEET_STATUS.DEGRADED]: 1,
    [FLEET_STATUS.NOTICE]: 2,
    [FLEET_STATUS.UNKNOWN]: 3,
    [FLEET_STATUS.EXCEPTION]: 4,
    [FLEET_STATUS.HEALTHY]: 5,
};

/**
 * The one name for a site no health check has read. It was "NO DATA" here,
 * "NOT CHECKED" on a card, "never checked" on a chip and "UNKNOWN" on a site
 * page -- four words for one state (review 3.G).
 */
export const NOT_CHECKED_LABEL = "NOT CHECKED";

// The same words the cards and the site page use: "OK" here and "HEALTHY"
// there read as two different verdicts.
const STATUS_PRESENTATION = {
    [FLEET_STATUS.CRITICAL]: { label: "CRITICAL", tone: "danger" },
    [FLEET_STATUS.DEGRADED]: { label: "DEGRADED", tone: "warn" },
    [FLEET_STATUS.NOTICE]: { label: "NOTICE", tone: "info" },
    [FLEET_STATUS.EXCEPTION]: { label: HEALTHY_WITH_EXCEPTION_LABEL, tone: "ok" },
    [FLEET_STATUS.HEALTHY]: { label: "HEALTHY", tone: "ok" },
    [FLEET_STATUS.UNKNOWN]: { label: NOT_CHECKED_LABEL, tone: "muted" },
};

export const normaliseStatus = (raw) => {
    switch ((raw || "").toLowerCase()) {
        case "critical":
        case "error":
        case "failed":
            return FLEET_STATUS.CRITICAL;
        case "degraded":
        case "warning":
            return FLEET_STATUS.DEGRADED;
        case "notice":
            return FLEET_STATUS.NOTICE;
        case HEALTHY_WITH_EXCEPTION:
            return FLEET_STATUS.EXCEPTION;
        case "healthy":
        case "ok":
        case "pass":
            return FLEET_STATUS.HEALTHY;
        default:
            return FLEET_STATUS.UNKNOWN;
    }
};

export { isWordPress };

/** A vital is one reading: a short label, a value, and how alarmed to be.
 * `group` clusters related vitals on the fleet row so they read as one unit
 * (traffic, quality, upkeep, network, git) instead of an undifferentiated
 * row of chips in call order. */
const vital = (id, label, value, tone = "muted", title = "", group = "general") => ({ id, label, value, tone, title, group });

const certTone = (days, status) => {
    if (status === "critical" || (typeof days === "number" && days <= 7)) return "danger";
    if (status === "degraded" || (typeof days === "number" && days <= 21)) return "warn";
    return "ok";
};

const httpTone = (code) => {
    if (!code) return "danger";
    if (code >= 400) return "danger";
    if (code >= 300) return "warn";
    return "ok";
};

const passTone = (status) => {
    if (status === "pass") return "ok";
    if (status === "fail" || status === "critical") return "danger";
    if (status === "degraded") return "warn";
    return "muted";
};

function httpVitals(vitals) {
    const out = [];
    const code = vitals.status_code;
    out.push(vital("http", "HTTP", code ? String(code) : "—", httpTone(code), "Status code of the last page load", "traffic"));

    // Prefer the median of 3 plain requests over the single Playwright
    // page-load figure -- see http_check.check_response_time_median. A
    // one-off 4488ms reading on a shared host was once
    // misread as a fact about the site rather than one unlucky request.
    // Older stored snapshots may not carry a median; the raw single sample
    // is still shown for those rather than hiding the vital.
    const median = vitals.response_time_median_ms;
    const single = vitals.response_time_ms;
    const usingMedian = typeof median === "number" && median > 0;
    const ms = usingMedian ? median : single;
    if (typeof ms === "number" && ms > 0) {
        const tone = ms > 5000 ? "danger" : ms > 2000 ? "warn" : "ok";
        const title = usingMedian
            ? `Median of 3 plain requests${typeof single === "number" ? ` (page load itself took ${single}ms)` : ""} -- a single reading of a shared host isn't trusted here`
            : "Time to the page's load event (single sample; no median reading available)";
        out.push(vital("rt", "RESP", `${ms}ms`, tone, title, "traffic"));
    }
    return out;
}

function assetVitals(vitals, errorSummary) {
    const out = [];
    const consoleCount = (errorSummary?.critical || 0) + (errorSummary?.warning || 0);
    out.push(vital(
        "console", "JS ERR", String(consoleCount),
        consoleCount > 0 ? "warn" : "ok",
        "Unacknowledged browser console errors on the last check",
        "quality",
    ));

    const assetCount = (vitals.broken_images || 0) + (vitals.failed_assets || 0);
    if (assetCount > 0) {
        out.push(vital("assets", "ASSETS", String(assetCount), "warn", "Broken images and failed asset requests", "quality"));
    }
    return out;
}

// Branch and working-tree state of the site's own repository, captured during
// the health check. Absent where this app tracks no repository for the site --
// a static site's source lives in the deploy tool, which this app does not own, and
// showing "clean" for it would be a claim nothing here can make.
// Response headers and canonical host routing. Kind-agnostic: the same
// questions apply whatever serves the site.
function headerVitals(vitals) {
    const out = [];
    if (vitals.headers_status && vitals.headers_status !== "skipped") {
        const missing = vitals.headers_missing || [];
        const staged = vitals.hsts_staged;
        const value = missing.length ? `${missing.length} missing` : staged ? "HSTS staged" : "set";
        out.push(vital(
            "hdrs", "HEADERS", value,
            missing.length ? "danger" : staged ? "warn" : "ok",
            missing.length
                ? `Not sent: ${missing.join(", ")}`
                : staged
                    ? "HSTS is still at its short staging value"
                    : "Security headers all present",
            "network",
        ));
    }
    if (vitals.routing_status && vitals.routing_status !== "skipped") {
        const issues = vitals.routing_issues || [];
        out.push(vital(
            "route", "ROUTING", issues.length ? plural(issues.length, "issue") : "clean",
            issues.length ? "warn" : "ok",
            issues.length ? issues.join("; ") : "www and apex, http and https, all reach one origin over TLS",
            "network",
        ));
    }
    return out;
}

/** The site's declared downloads. A paid file wrong is danger, a free one warn; a site with no manifest
 * is "n/a" and a manifest that could not be checked "not checked" -- never a pass. */
function downloadsVitals(vitals) {
    const status = vitals.downloads_status;
    if (!status) return [];
    const counts = vitals.downloads_counts || {};
    const title = "Every file the site's downloads manifest declares: reachable, the right bytes, the right type";
    if (status === "not_applicable") {
        return [vital("downloads", "DOWNLOADS", "n/a", "muted", "This site publishes no downloads manifest to check", "quality")];
    }
    if (status === "skipped") {
        return [vital("downloads", "DOWNLOADS", "not checked", "muted", "The downloads could not be checked this run", "quality")];
    }
    if (status === "fail") {
        const paid = counts.paid_failed || 0;
        const wrong = (counts.failed || 0);
        return [vital("downloads", "DOWNLOADS", `${wrong} wrong`, paid > 0 ? "danger" : "warn",
            paid > 0 ? `${plural(paid, "paid file")} wrong. ${title}` : title, "quality")];
    }
    return [vital("downloads", "DOWNLOADS", `${counts.passed ?? 0} ok`, "ok", title, "quality")];
}

function gitVitals(vitals) {
    if (!vitals.git_branch) return [];
    const dirty = vitals.git_uncommitted || 0;
    return [
        vital("branch", "BRANCH", vitals.git_branch, "muted", "Branch checked out in the site's repository", "git"),
        vital(
            "dirty", "UNCOMMITTED", String(dirty),
            dirty > 0 ? "warn" : "ok",
            dirty > 0
                ? `${plural(dirty, "file")} changed on the server and not committed`
                : "The site's working tree is clean",
            "git",
        ),
    ];
}

function staticVitals(vitals) {
    const out = [];
    const days = vitals.cert_days_remaining;
    if (typeof days === "number") {
        out.push(vital("ssl", "SSL", `${days}d`, certTone(days, vitals.cert_status), "Days until the TLS certificate expires", "upkeep"));
    }
    if (vitals.security_status) {
        const exposed = vitals.exposed_paths || [];
        const notLooked = vitals.security_status === "skipped";
        out.push(vital(
            "sec", "EXPOSED", exposed.length ? plural(exposed.length, "path") : (notLooked ? "not checked" : "none"),
            passTone(vitals.security_status),
            exposed.length ? `Exposed: ${exposed.join(", ")}` : (notLooked ? "The site could not be reached to probe it" : "Paths that should not be reachable are not"),
            "upkeep",
        ));
    }
    return out;
}

function wordpressVitals(site) {
    const out = [];
    const updates = site.update_summary;
    if (!updates || !updates.timestamp) {
        out.push(vital("wp", "UPDATES", "unchecked", "warn", "No WordPress update check has been run", "upkeep"));
        return out;
    }
    const pending =
        (updates.core?.update_available ? 1 : 0) +
        (updates.plugins?.plugins?.length || 0) +
        (updates.themes?.themes?.length || 0);
    out.push(vital(
        "wp", "UPDATES", pending > 0 ? `${pending} pending` : "current",
        pending > 0 ? "warn" : "ok",
        pending > 0 ? "Core, plugin and theme updates waiting to be applied" : "Core, plugins and themes are up to date",
        "upkeep",
    ));

    const vuln = site.vulnerability_status;
    const vulnTone = vuln === "red" ? "danger" : vuln === "yellow" ? "warn" : vuln === "green" ? "ok" : "muted";
    const vulnValue = vuln === "green" ? "clean" : vuln === "red" ? "vulnerable" : vuln === "yellow" ? "incomplete" : "no scan";
    out.push(vital("vuln", "VULN", vulnValue, vulnTone, "Latest WP-CLI vulnerability scan result", "upkeep"));
    return out;
}

export function deriveFleetState(site) {
    const summary = site.health_summary || null;
    const vitals = summary?.vitals || {};
    const status = summary ? normaliseStatus(summary.overall_status) : FLEET_STATUS.UNKNOWN;
    const presentation = STATUS_PRESENTATION[status];
    const reasons = summary?.status_reasons || [];
    const wordpress = isWordPress(site);

    const readings = [
        ...httpVitals(vitals),
        // A site never checked has no console errors to count: "0" would read as a clean result.
        ...(summary ? assetVitals(vitals, summary.error_summary) : []),
        ...(vitals.sitemap_status ? [vital("sitemap", "SITEMAP", vitals.sitemap_status, passTone(vitals.sitemap_status), "Sitemap and video-sitemap hygiene", "quality")] : []),
        ...(wordpress ? wordpressVitals(site) : staticVitals(vitals)),
        ...headerVitals(vitals),
        ...downloadsVitals(vitals),
        ...gitVitals(vitals),
    ];

    return {
        key: site.site_name,
        name: site.display_name || site.site_name,
        slug: site.site_name,
        url: site.health_check_url || "",
        domain: getDisplayDomain(site.health_check_url),
        kind: wordpress ? "wordpress" : "static",
        kindLabel: wordpress ? "WordPress" : "Static",
        ownership: site.ownership === "client" ? "client" : "internal",
        status,
        rank: STATUS_RANK[status],
        label: presentation.label,
        tone: presentation.tone,
        // The verdict on its own sends someone looking for the wrong thing.
        // The first reason is what the row actually leads with.
        headline: reasons[0] || (summary ? "All health checks passed cleanly" : "No health check has been run yet"),
        reasons,
        probeError: vitals.probe_error || null,
        checkId: summary?.id || null,
        // A check whose browser failed part-way stored no picture, so none is asked for.
        hasScreenshots: Boolean(vitals.has_screenshots),
        checkedAgo: getHealthCheckedAgo(summary),
        checkedAt: formatDateTime(summary?.timestamp, ""),
        daysSinceCheck: getDaysSinceHealthCheck(summary),
        // Never checked is its own state ("not checked"), not an old check.
        isStale: summary ? isHealthCheckStale(summary) : false,
        vitals: readings,
    };
}

export function summariseFleet(states) {
    return {
        total: states.length,
        critical: states.filter((s) => s.status === FLEET_STATUS.CRITICAL).length,
        degraded: states.filter((s) => s.status === FLEET_STATUS.DEGRADED).length,
        notice: states.filter((s) => s.status === FLEET_STATUS.NOTICE).length,
        unknown: states.filter((s) => s.status === FLEET_STATUS.UNKNOWN).length,
        stale: states.filter((s) => s.isStale).length,
        wordpress: states.filter((s) => s.kind === "wordpress").length,
        static: states.filter((s) => s.kind === "static").length,
    };
}

/** The Site Cards opening line's numbers: how many sites, and only the counts that are not zero. */
export function describeFleet(sites) {
    const counts = summariseFleet((sites || []).map(deriveFleetState));
    const troubled = counts.critical + counts.degraded + counts.notice;
    const facts = [plural(counts.total, "site")];
    if (troubled > 0) facts.push(`${troubled} with a problem`);
    if (counts.unknown > 0) facts.push(`${counts.unknown} not checked`);
    if (counts.stale > 0) facts.push(`${plural(counts.stale, "check")} out of date`);
    if (counts.total > 0 && troubled + counts.unknown + counts.stale === 0) facts.push("all healthy");
    return facts.join(" · ");
}

const worstFirst = (a, b) => a.rank - b.rank || a.name.localeCompare(b.name);

export const sortFleet = (states) => [...states].sort(worstFirst);

/** The attention strip's one non-verdict filter: health check older than
 * HEALTH_CHECK_STALE_DAYS. */
export const STALE_FILTER = "stale";

const KNOWN_FILTERS = new Set([...Object.values(FLEET_STATUS), STALE_FILTER]);

/** Is `filter` something the attention strip can narrow to? An unknown value
 * (a hand-typed or outdated ?status=) is ignored. */
export const isKnownFilter = (filter) => KNOWN_FILTERS.has(filter);

/**
 * The sites the Site Cards view shows: narrowed to the attention strip's
 * filter, and worst verdict first when `sortWorstFirst` -- the order the retired
 * Fleet dashboard used, so the row that needed reading is never buried.
 */
export function selectFleetSites(sites, { filter = null, sortWorstFirst = false } = {}) {
    const rows = (sites || []).map((site) => ({ site, state: deriveFleetState(site) }));
    // One filter or several pressed chips; a site matching any of them stays.
    const filters = (Array.isArray(filter) ? filter : [filter]).filter(isKnownFilter);
    const matchesOne = (state, wanted) => (wanted === STALE_FILTER ? state.isStale : state.status === wanted);
    const matches = ({ state }) => filters.some((wanted) => matchesOne(state, wanted));
    const filtered = filters.length > 0 ? rows.filter(matches) : rows;
    // A filter that matches nothing shows nothing: the grid says "No sites
    // match these filters" with a way out. Dropping it showed every site under
    // a pressed chip that said otherwise (review 3.H).
    const ordered = sortWorstFirst ? [...filtered].sort((a, b) => worstFirst(a.state, b.state)) : filtered;
    return ordered.map(({ site }) => site);
}

/** Cluster a row's vitals into their `group`s, preserving first-seen group
 * order, so the row can render one visual cluster per group (with a divider
 * between clusters) instead of one flat wrapped list. */
export function groupVitals(vitalsList) {
    const order = [];
    const byGroup = new Map();
    for (const v of vitalsList) {
        const key = v.group || "general";
        if (!byGroup.has(key)) {
            byGroup.set(key, []);
            order.push(key);
        }
        byGroup.get(key).push(v);
    }
    return order.map((key) => ({ group: key, items: byGroup.get(key) }));
}

/** The Details table's reading columns, in order: each a heading and the vital
 * groups whose readings sit under it. Git readings share Security, since only a
 * WordPress site with a tracked repository has them and a column of dashes on
 * every static row would say nothing. A vital in no listed group is never
 * dropped: it lands in the last column. */
export const READING_COLUMNS = [
    { key: "traffic", label: "Traffic", groups: ["traffic"] },
    { key: "quality", label: "Quality", groups: ["quality"] },
    { key: "upkeep", label: "Security", groups: ["upkeep", "git"] },
    { key: "network", label: "Network", groups: ["network"] },
];

/** A row's vitals sorted under READING_COLUMNS: `[{ key, label, items }]`, one
 * entry per column whether or not it has readings, so every row's cells line
 * up under the same headings. */
export function vitalsByColumn(vitalsList) {
    const columns = READING_COLUMNS.map((column) => ({ key: column.key, label: column.label, items: [] }));
    const last = columns[columns.length - 1];
    for (const v of vitalsList) {
        const index = READING_COLUMNS.findIndex((column) => column.groups.includes(v.group));
        (index === -1 ? last : columns[index]).items.push(v);
    }
    return columns;
}

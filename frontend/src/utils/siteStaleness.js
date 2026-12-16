// Pure staleness/badge helpers extracted from SiteCard.jsx so they can be
// unit tested without rendering the component. All take `updateInfo` (the
// site's cached update-check summary, or null/undefined) explicitly rather
// than closing over component state.
import { formatDate } from "./formatDate";
import { HEALTHY_WITH_EXCEPTION, HEALTHY_WITH_EXCEPTION_LABEL } from "./healthyWithException";

// ---------------------------------------------------------------------------
// One scale for update-check age.
//
// Three surfaces used to disagree about the same fact: the dashboard chip
// counted a site stale after 24h, while the card dot stayed green for 7 days
// and the component badges said "ok" alongside it. A site checked 30 hours ago
// was simultaneously "Stale (>24h): 1" and green/"core ok", which made the
// dashboard's own summary look wrong.
//
// Everything below derives from these thresholds, so the chip, the dot, the
// badges and the tooltip always agree.
// ---------------------------------------------------------------------------
export const UPDATE_FRESH_HOURS = 24;   // fresh          -> stale
export const UPDATE_STALE_DAYS = 7;     // stale          -> very stale
export const UPDATE_VERY_STALE_DAYS = 30; // very stale   -> critical

export const UPDATE_TIER = {
    FRESH: "fresh",
    STALE: "stale",
    VERY_STALE: "very-stale",
    CRITICAL: "critical",
};

export const getHoursSinceLastUpdateCheck = (updateInfo) => {
    if (!updateInfo || !updateInfo.timestamp) return Infinity;
    const checkDate = new Date(updateInfo.timestamp);
    if (isNaN(checkDate.getTime())) return Infinity;
    return Math.max(0, (Date.now() - checkDate.getTime()) / (1000 * 60 * 60));
};

/** Which tier an update-check age falls into. The single branch point. */
export const getUpdateTier = (updateInfo) => {
    const hours = getHoursSinceLastUpdateCheck(updateInfo);
    if (hours === Infinity) return UPDATE_TIER.CRITICAL;
    if (hours <= UPDATE_FRESH_HOURS) return UPDATE_TIER.FRESH;
    if (hours <= UPDATE_STALE_DAYS * 24) return UPDATE_TIER.STALE;
    if (hours <= UPDATE_VERY_STALE_DAYS * 24) return UPDATE_TIER.VERY_STALE;
    return UPDATE_TIER.CRITICAL;
};

/** True when the dashboard chip should count this site. Matches "dot is not green". */
export const isUpdateCheckStale = (updateInfo) => getUpdateTier(updateInfo) !== UPDATE_TIER.FRESH;

export const getDaysSinceLastUpdateCheck = (updateInfo) => {
    if (!updateInfo || !updateInfo.timestamp) return Infinity;
    const checkDate = new Date(updateInfo.timestamp);
    if (isNaN(checkDate.getTime())) return Infinity;
    const diffMs = Date.now() - checkDate.getTime();
    return Math.max(0, Math.floor(diffMs / (1000 * 60 * 60 * 24)));
};

// Compact, always-visible "last checked" label (the tooltip only shows on hover,
// which isn't enough for at-a-glance staleness scanning across many cards).
export const getLastCheckedLabel = (updateInfo) => {
    if (!updateInfo || !updateInfo.timestamp) return "Never checked";
    const checkDate = new Date(updateInfo.timestamp);
    if (isNaN(checkDate.getTime())) return "Never checked";
    const diffMinutes = Math.floor((Date.now() - checkDate.getTime()) / (1000 * 60));
    if (diffMinutes < 1) return "Checked just now";
    if (diffMinutes < 60) return `Checked ${diffMinutes}m ago`;
    const diffHours = Math.floor(diffMinutes / 60);
    if (diffHours < 24) return `Checked ${diffHours}h ago`;
    return `Checked ${getDaysSinceLastUpdateCheck(updateInfo)}d ago`;
};

export const getUpdateStalenessTooltip = (updateInfo) => {
    const daysSinceCheck = getDaysSinceLastUpdateCheck(updateInfo);
    if (!updateInfo || !updateInfo.timestamp || daysSinceCheck === Infinity) {
        return "Last update check: Never run. Update status is unverified.";
    }
    const formattedDate = formatDate(updateInfo.timestamp);
    const age = daysSinceCheck === 0 ? 'today' : `${daysSinceCheck}d ago`;
    const tier = getUpdateTier(updateInfo);
    if (tier === UPDATE_TIER.FRESH) {
        return `Last update check: ${formattedDate} (${age}) - Fresh`;
    }
    if (tier === UPDATE_TIER.STALE) {
        return `Last update check: ${formattedDate} (${age}) - Stale (>${UPDATE_FRESH_HOURS} hours)`;
    }
    if (tier === UPDATE_TIER.VERY_STALE) {
        return `Last update check: ${formattedDate} (${age}) - Stale (>${UPDATE_STALE_DAYS} days)`;
    }
    return `Last update check: ${formattedDate} (${age}) - Very Stale (>${UPDATE_VERY_STALE_DAYS} days)`;
};

const UPDATE_TIER_DOT = {
    [UPDATE_TIER.FRESH]: "status-circle-green",
    [UPDATE_TIER.STALE]: "status-circle-yellow",
    [UPDATE_TIER.VERY_STALE]: "status-circle-orange",
    [UPDATE_TIER.CRITICAL]: "status-circle-red",
};

export const getStatusDotClass = (updateInfo) => UPDATE_TIER_DOT[getUpdateTier(updateInfo)];

/** Badge colour for a per-component (core/plugins/themes) staleness chip. */
const UPDATE_TIER_BADGE = {
    [UPDATE_TIER.FRESH]: "badge-success",
    [UPDATE_TIER.STALE]: "badge-stale-yellow",
    [UPDATE_TIER.VERY_STALE]: "badge-stale-orange",
    [UPDATE_TIER.CRITICAL]: "badge-error",
};

export const getUpdateTierBadgeClass = (updateInfo) => UPDATE_TIER_BADGE[getUpdateTier(updateInfo)];

/** Short suffix describing the tier, e.g. "stale (>7d)". */
const UPDATE_TIER_SUFFIX = {
    [UPDATE_TIER.FRESH]: "ok",
    [UPDATE_TIER.STALE]: `stale (>${UPDATE_FRESH_HOURS}h)`,
    [UPDATE_TIER.VERY_STALE]: `stale (>${UPDATE_STALE_DAYS}d)`,
    [UPDATE_TIER.CRITICAL]: `stale (>${UPDATE_VERY_STALE_DAYS}d)`,
};

export const getUpdateTierSuffix = (updateInfo) => UPDATE_TIER_SUFFIX[getUpdateTier(updateInfo)];

// Health-check staleness (Production Health dashboard): a separate, shorter
// scale from the update-check staleness above, since a stale health check
// means "we haven't looked at the live site/console errors recently" rather
// than "we haven't checked for WP updates recently".
export const getDaysSinceHealthCheck = (healthSummary) => {
    if (!healthSummary || !healthSummary.timestamp) return Infinity;
    const checkDate = new Date(healthSummary.timestamp);
    if (isNaN(checkDate.getTime())) return Infinity;
    const diffMs = Date.now() - checkDate.getTime();
    return Math.max(0, Math.floor(diffMs / (1000 * 60 * 60 * 24)));
};

// Minute-accurate under an hour (an operator deciding whether a just-finished
// check already covers a change wants to know "3m ago", not "<1h ago"),
// hourly increments after that -- matches the granularity a glance actually
// needs once "recent" stops being the question.
export const getHealthCheckedAgo = (healthSummary) => {
    if (!healthSummary || !healthSummary.timestamp) return "never";
    const checkDate = new Date(healthSummary.timestamp);
    if (isNaN(checkDate.getTime())) return "never";
    const diffMinutes = Math.floor((Date.now() - checkDate.getTime()) / (1000 * 60));
    if (diffMinutes < 1) return "just now";
    if (diffMinutes < 60) return `${diffMinutes}m ago`;
    const diffHours = Math.floor(diffMinutes / 60);
    if (diffHours < 24) return `${diffHours}h ago`;
    return `${getDaysSinceHealthCheck(healthSummary)}d ago`;
};

export const getHealthCheckedLabel = (healthSummary) => {
    const ago = getHealthCheckedAgo(healthSummary);
    return ago === "never" ? "Never checked" : `Checked ${ago}`;
};

// Named so "Check overdue sites" and its toast can say what the button actually means,
// rather than "recently" -- three separate literal 3s used to answer that
// question with no way to point at a single source for the number.
export const HEALTH_CHECK_STALE_DAYS = 3;

// green <3d, yellow 3-7d, red >7d (or never checked)
export const getHealthStatusDotClass = (healthSummary) => {
    const daysSinceCheck = getDaysSinceHealthCheck(healthSummary);
    if (daysSinceCheck === Infinity) return "status-circle-red";
    if (daysSinceCheck < HEALTH_CHECK_STALE_DAYS) return "status-circle-green";
    if (daysSinceCheck <= 7) return "status-circle-yellow";
    return "status-circle-red";
};

export const isHealthCheckStale = (healthSummary) => getDaysSinceHealthCheck(healthSummary) >= HEALTH_CHECK_STALE_DAYS;

// Health badge keeps UPPERCASE. Returns a bare tone (for the shared Badge
// component, frontend/src/components/Badge.jsx) rather than a class string --
// was getHealthBadgeClass, returning "badge badge-{tone}" directly, before
// the five independent badge implementations were consolidated into one.
//
// This is also now the single status-to-tone mapping for the three other
// places that used to each carry their own copy: SiteDetails' own site-header
// health badge, SiteDetails' Server Health advisory card (pass/fail --
// "fail" is aliased to the same "error" tone as "failed"/"critical" below),
// and HealthCheckDetails' overall-status badge. Those four had drifted --
// most agreed that "critical" is an error and "unknown"/absent is neutral,
// but one of them (HealthCheckDetails, until the four were unified here)
// answered "any other unrecognised value" with neutral where the rest
// answered error, and the Server Health card answered it with warning. A
// value this function has never heard of is now always an error everywhere
// -- an unrecognised status is far more likely a bug or a not-yet-themed new
// value than something worth staying quiet about, which is a different
// question from "there is no data yet" (explicitly neutral, below).
export const getHealthTone = (status) => {
    switch ((status || "").toLowerCase()) {
        case "healthy":
        case HEALTHY_WITH_EXCEPTION_LABEL.toLowerCase():
        case HEALTHY_WITH_EXCEPTION:
        case "ok":
        case "success":
        case "pass":
            return "success";
        case "notice":
        case "minor issues":
        case "info":
            return "info";
        case "checking...":
        case "loading":
        case "warning":
        case "degraded":
        case "in progress":
            return "warning";
        case "archived":
        case "neutral":
        // "not checked" is an absence of data, not a failure -- it used to fall
        // through to the default and render as a red error badge.
        case "not checked":
        case "unknown":
        case "":
            return "neutral";
        case "error":
        case "failed":
        case "fail":
        case "critical":
        default:
            return "error";
    }
};

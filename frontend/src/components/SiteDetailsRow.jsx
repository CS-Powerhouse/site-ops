import React, { useState } from "react";
import { Badge } from "./Badge";
import SiteShot from "./SiteShot";
import { READING_COLUMNS, deriveFleetState, vitalsByColumn } from "../utils/fleetStatus";
import { presentCspCell } from "../utils/cspBrowserStatus";
import { navigate } from "../utils/navigation";

// fleetStatus.js's tone vocabulary (danger/warn/info/ok/muted) is shared with
// the row's other tone-mixin elements (the row border, the dot, the readings)
// -- only the verdict badge is the shared Badge component, so only it needs
// translating to Badge's tone names.
const FLEET_BADGE_TONE = { danger: "error", warn: "warning", info: "info", ok: "success", muted: "neutral" };

/** The Details table's headings, in cell order. The last column (the row's
 * actions) is named for screen readers only. */
const HEADINGS = [
    { key: "shots", label: "Screens" },
    { key: "site", label: "Site" },
    { key: "health", label: "Health" },
    { key: "checked", label: "Last checked" },
    ...READING_COLUMNS.map((column) => ({ key: column.key, label: column.label })),
    { key: "csp", label: "CSP" },
    { key: "actions", label: "Actions", hidden: true },
];

const headingLabel = (key) => HEADINGS.find((h) => h.key === key).label;

/** The row class that drops the CSP track, for an edition without the check. */
const withoutCspClass = (showCsp) => (showCsp ? "" : " fleet-row--without-csp");

/** The one heading row above a section's Details rows. */
export function SiteDetailsHeadingRow({ showCsp = true }) {
    return (
        <div className={`fleet-row fleet-row--heading${withoutCspClass(showCsp)}`} role="row">
            {HEADINGS.filter((heading) => showCsp || heading.key !== "csp").map((heading) => (
                <span
                    key={heading.key}
                    role="columnheader"
                    className={`fleet-heading fleet-cell--${heading.key}${heading.hidden ? " sr-only" : ""}`}
                >
                    {heading.label}
                </span>
            ))}
        </div>
    );
}

/** A reading cell: its column's readings, one per line, or a dash. */
const ReadingCell = ({ column }) => (
    <ul className={`fleet-cell fleet-vitals fleet-cell--${column.key}`} role="cell" data-label={column.label}>
        {column.items.length === 0 ? (
            <li className="fleet-vital-none">—</li>
        ) : column.items.map((v) => (
            <li key={v.id} className={`fleet-vital fleet-vital--${v.tone}`} title={v.title}>
                <span className="fleet-vital-label">{v.label}</span>
                <span className="fleet-vital-value">{v.value}</span>
            </li>
        ))}
    </ul>
);

const CspCell = ({ entry }) => {
    const cell = presentCspCell(entry);
    return (
        <ul className="fleet-cell fleet-vitals fleet-cell--csp" role="cell" data-label={headingLabel("csp")}>
            <li className={`fleet-vital fleet-vital--${cell.tone}`} title={cell.title}>
                {cell.label && <span className="fleet-vital-label">{cell.label.toUpperCase()}</span>}
                <span className="fleet-vital-value">{cell.value}</span>
            </li>
        </ul>
    );
};

/**
 * One site as a row of the Details table: screenshots, the site, its health
 * verdict and the reason, when it was last checked, its readings under named
 * columns, its weekly CSP result, and an on-demand Check. Leads with the
 * health verdict, not update-check staleness. The site's kind is shown only
 * for WordPress: every registered site is static, so "static" said nothing.
 */
export default function SiteDetailsRow({ site, cspEntry, showCsp = true, onViewDetails, onEnlarge, onRequestCheck }) {
    const [checkingHealth, setCheckingHealth] = useState(false);
    const fleetState = deriveFleetState(site);
    const columns = vitalsByColumn(fleetState.vitals);

    const openLatestReport = () => {
        if (fleetState.checkId) {
            navigate(`/site/${site.site_name}/health-check/${fleetState.checkId}`);
        } else {
            onViewDetails(site.site_name);
        }
    };

    // The same path as a card's Run check, which reloads the list the dashboard
    // draws from. The row once wrote its result into a second copy of the list
    // that nothing on screen read, so its verdict stayed NO DATA until a reload
    // (found by the public edition's smoke test, 11/27/2026).
    const runHealthCheckNow = () => {
        setCheckingHealth(true);
        onRequestCheck(site.site_name, () => setCheckingHealth(false));
    };

    return (
        <article
            className={`fleet-row fleet-row--${fleetState.tone} site-card${withoutCspClass(showCsp)}`}
            role="row"
            aria-label={`${fleetState.name}: ${fleetState.label}`}
        >
            <div className="fleet-cell fleet-row-shots fleet-cell--shots" role="cell">
                <SiteShot
                    siteName={fleetState.slug}
                    checkId={fleetState.checkId}
                    hasScreenshots={fleetState.hasScreenshots}
                    device="desktop"
                    probeError={fleetState.probeError}
                    onEnlarge={onEnlarge}
                    className="fleet-shot--desktop"
                />
                <SiteShot
                    siteName={fleetState.slug}
                    checkId={fleetState.checkId}
                    hasScreenshots={fleetState.hasScreenshots}
                    device="mobile"
                    probeError={fleetState.probeError}
                    onEnlarge={onEnlarge}
                    className="fleet-shot--mobile"
                />
            </div>

            <div className="fleet-cell fleet-row-identity fleet-cell--site" role="cell">
                <div className="fleet-row-name">
                    <span className={`fleet-dot fleet-dot--${fleetState.tone}`} aria-hidden="true" />
                    <button type="button" className="fleet-name-btn" onClick={() => onViewDetails(site.site_name)}>
                        {fleetState.name}
                    </button>
                    {fleetState.kind === "wordpress" && (
                        <span className="fleet-kind fleet-kind--wordpress">{fleetState.kindLabel}</span>
                    )}
                    {site.ownership === "client" && (
                        <Badge size="sm" lowercase tone="info" title="Hosted for a client">client</Badge>
                    )}
                </div>
                {fleetState.url ? (
                    <a href={fleetState.url} target="_blank" rel="noopener noreferrer" className="fleet-domain">
                        {fleetState.domain}
                    </a>
                ) : (
                    <span className="fleet-domain fleet-domain--none">no URL configured</span>
                )}
            </div>

            <div className="fleet-cell fleet-row-verdict fleet-cell--health" role="cell">
                <Badge
                    as="button"
                    variant="tinted"
                    tone={FLEET_BADGE_TONE[fleetState.tone] || "neutral"}
                    onClick={openLatestReport}
                    title={fleetState.reasons.join("\n") || "Open the full health report"}
                >
                    {fleetState.label}
                </Badge>
                <p className="fleet-headline" title={fleetState.reasons.join("\n")}>{fleetState.headline}</p>
            </div>

            <div
                className={`fleet-cell fleet-cell--checked ${fleetState.isStale ? "fleet-age--stale" : ""}`}
                role="cell"
                data-label={headingLabel("checked")}
            >
                <span className="fleet-age">{fleetState.checkedAgo}</span>
                {fleetState.checkedAt && <span className="fleet-age-exact">{fleetState.checkedAt}</span>}
            </div>

            {columns.map((column) => <ReadingCell key={column.key} column={column} />)}

            {showCsp && <CspCell entry={cspEntry} />}

            <div className="fleet-cell fleet-row-actions fleet-cell--actions" role="cell">
                <button
                    type="button"
                    className="fleet-action fleet-action--primary"
                    onClick={runHealthCheckNow}
                    disabled={checkingHealth}
                    title="Run a health check now"
                >
                    <span className={`material-symbols-outlined ${checkingHealth ? "spin-icon" : ""}`} aria-hidden="true">
                        {checkingHealth ? "progress_activity" : "refresh"}
                    </span>
                    {checkingHealth ? "Checking" : "Check"}
                </button>
                <button
                    type="button"
                    className="fleet-action"
                    onClick={() => onViewDetails(site.site_name)}
                    title="Open this site's full record"
                    aria-label={`Open ${fleetState.name}'s full record`}
                >
                    <span className="material-symbols-outlined" aria-hidden="true">chevron_right</span>
                </button>
            </div>
        </article>
    );
}

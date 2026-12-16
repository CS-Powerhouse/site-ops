import React from "react";
import { Badge } from "./Badge";
import {
    describeLastRun,
    presentSiteOutcome,
    presentVerdict,
    sitesNeedingAttention,
} from "../utils/cspBrowserStatus";

const VERDICT_BADGE_TONE = { ok: "success", warn: "warning", muted: "neutral" };

const SiteResultTable = ({ caption, sites }) => (
    <table className="md-table notice-table">
        <caption>{caption}</caption>
        <thead>
            <tr>
                <th scope="col">Site</th>
                <th scope="col">Result</th>
                <th scope="col">Pages</th>
                <th scope="col">Violations</th>
                <th scope="col">Refused</th>
                <th scope="col">Detail</th>
            </tr>
        </thead>
        <tbody>
            {sites.map((site) => {
                const outcome = presentSiteOutcome(site);
                return (
                    <tr key={site.site}>
                        <td>{site.site}{site.origin ? <div className="notice-table-sub">{site.origin}</div> : null}</td>
                        <td><Badge size="sm" lowercase tone={outcome.tone === "ok" ? "success" : "error"}>{outcome.label}</Badge></td>
                        <td>{site.pages_checked}</td>
                        <td>{site.violations}</td>
                        <td>{site.refused_requests}</td>
                        <td>{site.could_not_run || "—"}</td>
                    </tr>
                );
            })}
        </tbody>
    </table>
);

const FindingTable = ({ sites }) => {
    const rows = sites.flatMap((site) => site.findings.map((finding, i) => ({ key: `${site.site}-${i}`, site: site.site, ...finding })));
    if (rows.length === 0) return null;
    return (
        <table className="md-table notice-table">
            <caption>Findings</caption>
            <thead>
                <tr>
                    <th scope="col">Site</th>
                    <th scope="col">Page</th>
                    <th scope="col">Finding</th>
                </tr>
            </thead>
            <tbody>
                {rows.map((row) => (
                    <tr key={row.key}>
                        <td>{row.site}</td>
                        <td>{row.page ? <code>{row.page}</code> : "—"}</td>
                        <td>{row.text}</td>
                    </tr>
                ))}
            </tbody>
        </table>
    );
};

const DismissButton = ({ onDismiss }) => (
    <button
        type="button"
        className="notice-dismiss"
        onClick={onDismiss}
        title="Dismiss until the next run or a change of result"
        aria-label="Dismiss the CSP browser check notice"
    >
        <span className="material-symbols-outlined" aria-hidden="true">close</span>
    </button>
);

/**
 * The weekly live CSP / Permissions-Policy / COOP browser check as a dashboard
 * notice: the verdict and when the run happened, and a table for anything a
 * person has to act on. Each site's own result lives on its row (the CSP
 * column), so a clean run is one line. Read-only and runs nothing; a stale or
 * missing file is said so rather than hidden -- a check that stopped is not an
 * all-clear.
 */
export default function CspBrowserCheck({ status, failed, unmatched = [], onDismiss }) {
    if (failed) {
        return (
            <section className="dashboard-notice" aria-label="CSP browser check">
                <div className="dashboard-notice-header">
                    <h3>CSP browser check</h3>
                    <span className="dashboard-notice-text">Could not read the status.</span>
                    <DismissButton onDismiss={onDismiss} />
                </div>
            </section>
        );
    }
    if (!status) return null;

    const verdict = presentVerdict(status.verdict);
    const attention = sitesNeedingAttention(status);
    return (
        <section className={`dashboard-notice dashboard-notice--${verdict.tone}`} aria-label="CSP browser check">
            <div className="dashboard-notice-header">
                <h3>CSP browser check</h3>
                <Badge variant="tinted" tone={VERDICT_BADGE_TONE[verdict.tone] || "neutral"}>{verdict.label}</Badge>
                <span className="dashboard-notice-text">{describeLastRun(status)}</span>
                {status.reason && <span className="dashboard-notice-text">· {status.reason}</span>}
                <DismissButton onDismiss={onDismiss} />
            </div>
            {attention.length > 0 && <SiteResultTable caption="Sites needing attention" sites={attention} />}
            <FindingTable sites={attention} />
            {unmatched.length > 0 && <SiteResultTable caption="Not matched to a site below" sites={unmatched} />}
        </section>
    );
}

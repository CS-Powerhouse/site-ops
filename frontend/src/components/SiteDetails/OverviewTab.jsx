import React from "react";
import { Badge } from "../Badge";
import { getHealthTone } from "../../utils/siteStaleness";
import { formatDateTime } from "../../utils/formatDate";
import { GitIntegrationCard, ServerHealthCard } from "./ServerCards";
import LatestSnapshotCard from "./LatestSnapshotCard";
import { followInApp } from "../../utils/navigation";
import { isStaticSite, isWordPress } from "../../utils/siteHelpers";

const MUTED = { color: "var(--md-sys-color-outline)" };
const TWO_COLUMNS = { display: "grid", gridTemplateColumns: "1fr 1fr", gap: "1rem", marginTop: "1rem" };

function Field({ label, children }) {
    return (
        <div>
            <strong style={MUTED}>{label}:</strong>
            <div>{children}</div>
        </div>
    );
}

function SiteConfigurationCard({ site, server }) {
    const { gitStatus, loadingGit } = server;
    return (
        <div className="md-card">
            <div className="card-header">
                <h3>Site Configuration</h3>
            </div>
            <div style={TWO_COLUMNS}>
                <Field label="Kind">{isStaticSite(site) ? "Static" : "WordPress"}</Field>
                <Field label="Status">{site.status}</Field>
                <Field label="SSH Host">{site.ssh_host || "n/a"}</Field>
                {/* A static site has no WordPress path, database or server-side git
                    branch; showing them as n/a read to a newcomer as something missing. */}
                {isWordPress(site) && <Field label="WP Path">{site.wp_path || "n/a"}</Field>}
                {isWordPress(site) && <Field label="Database Name">{site.db_name || "n/a"}</Field>}
            </div>

            {/* Its own row, explicitly two columns, so Health Check URL and the
                production branch/release always land side by side regardless
                of how many fields render above (WP Path is conditional, so the
                grid above it can hold an odd or even count of cells). */}
            <div style={TWO_COLUMNS}>
                <Field label="Health Check URL">
                    <a href={site.health_check_url} target="_blank" rel="noopener noreferrer" style={{ color: "var(--md-sys-color-primary)" }}>
                        {site.health_check_url}
                    </a>
                </Field>
                {isWordPress(site) && <Field label="Production Branch">
                    {loadingGit ? (
                        <span style={MUTED}>Loading…</span>
                    ) : gitStatus?.initialized ? (
                        <>
                            <code>{gitStatus.branch || "main"}</code>
                            {gitStatus.last_commit?.date && (
                                <span style={{ marginLeft: "0.5rem", fontSize: "0.8rem", ...MUTED }}>
                                    released {formatDateTime(gitStatus.last_commit.date)}
                                </span>
                            )}
                        </>
                    ) : (
                        <span style={MUTED}>n/a</span>
                    )}
                </Field>}
            </div>
        </div>
    );
}

function RecentHealthChecksCard({ siteName, snapshot }) {
    const { healthHistory, loadingHistory } = snapshot;
    return (
        <div className="md-card">
            <div className="card-header">
                <h3>Recent Health Checks</h3>
            </div>
            {loadingHistory ? (
                <p style={{ marginTop: "1rem", ...MUTED }}>Loading history...</p>
            ) : healthHistory.length === 0 ? (
                <p style={{ marginTop: "1rem", ...MUTED }}>No health checks recorded yet.</p>
            ) : (
                <div className="sd-history-list">
                    {/* Real links, one line each: the verdict, when, and its
                        first reason -- every row used to say "HTTP 200", which
                        told nothing apart (review 3.E). */}
                    {healthHistory.slice(0, 5).map((check) => {
                        const href = `/site/${siteName}/health-check/${check.id}`;
                        const reasons = check.status_reasons || [];
                        const code = check.checks?.http?.status_code;
                        return (
                            <a
                                key={check.id}
                                href={href}
                                className="sd-history-row"
                                onClick={(e) => followInApp(e, href)}
                                title={reasons.join(" · ") || "View the full health report"}
                            >
                                <Badge size="sm" tone={getHealthTone(check.overall_status)}>
                                    {check.overall_status || "unknown"}
                                </Badge>
                                <span className="sd-history-row__when">{formatDateTime(check.timestamp)}</span>
                                <span className="sd-history-row__reason">
                                    <span className="sd-history-row__reason-text">
                                        {code && code !== 200 ? `HTTP ${code}${reasons.length ? " · " : ""}` : ""}
                                        {reasons[0] || ""}
                                    </span>
                                    {reasons.length > 1 && <span className="sd-history-row__more">+{reasons.length - 1} more</span>}
                                </span>
                                <span className="material-symbols-outlined sd-history-row__go" aria-hidden="true">chevron_right</span>
                            </a>
                        );
                    })}
                </div>
            )}
        </div>
    );
}

/** What the checks said on the left, above the settings that rarely change; the latest snapshot on the right. */
export default function OverviewTab({ site, siteName, snapshot, server, hasRunningTask, onEnlarge }) {
    const isReady = site.status === "Ready";
    return (
        <div className="split-2-1">
            <div className="stack-column">
                <RecentHealthChecksCard siteName={siteName} snapshot={snapshot} />
                {isReady && isWordPress(site) && <GitIntegrationCard server={server} hasRunningTask={hasRunningTask} />}
                {isReady && isStaticSite(site) && <ServerHealthCard server={server} hasRunningTask={hasRunningTask} />}
                <SiteConfigurationCard site={site} server={server} />
            </div>
            <div>
                <LatestSnapshotCard site={site} siteName={siteName} snapshot={snapshot} hasRunningTask={hasRunningTask} onEnlarge={onEnlarge} />
            </div>
        </div>
    );
}

import React, { useState } from "react";
import { Badge } from "../Badge";
import { getHealthTone } from "../../utils/siteStaleness";
import { formatDateTime } from "../../utils/formatDate";

const MUTED = { color: "var(--md-sys-color-outline)" };

function RefreshButton({ onClick, disabled, title }) {
    return (
        <button className="btn-icon" onClick={onClick} disabled={disabled} title={title}>
            <span className="material-symbols-outlined" style={{ fontSize: "18px" }}>refresh</span>
        </button>
    );
}

/** Per-site git on the server: WordPress-era, no static site uses it. */
export function GitIntegrationCard({ server, hasRunningTask }) {
    const { gitStatus, loadingGit, loadGitStatus, initGit, pushGit } = server;
    return (
        <div className="md-card">
            <div className="card-header" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h3>Git Integration</h3>
                <div style={{ display: "flex", gap: "0.5rem" }}>
                    {gitStatus?.initialized && (
                        <button
                            className="md-button md-button-tonal md-button-sm"
                            disabled={hasRunningTask || loadingGit}
                            onClick={pushGit}
                            title="Push committed updates to remote GitHub repository"
                        >
                            <span className="material-symbols-outlined" style={{ fontSize: "16px" }}>upload</span> Push Remote
                        </button>
                    )}
                    {gitStatus && !gitStatus.initialized && (
                        <button
                            className="md-button md-button-primary md-button-sm"
                            disabled={hasRunningTask || loadingGit}
                            onClick={initGit}
                            title="Initialize Git repository and GitHub remote"
                        >
                            <span className="material-symbols-outlined" style={{ fontSize: "16px" }}>add_circle</span> Initialize Repo
                        </button>
                    )}
                    <RefreshButton onClick={loadGitStatus} disabled={loadingGit} title="Refresh Git status" />
                </div>
            </div>
            <div style={{ marginTop: "1rem" }}>
                {loadingGit ? (
                    <p style={MUTED}>Loading Git status...</p>
                ) : gitStatus?.initialized ? (
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem", fontSize: "0.875rem" }}>
                        <div>
                            <strong style={MUTED}>Branch:</strong>
                            <div><code>{gitStatus.branch || "main"}</code></div>
                        </div>
                        <div>
                            <strong style={MUTED}>Remote:</strong>
                            <div style={{ wordBreak: "break-all" }}>
                                {gitStatus.remote_url ? (
                                    <a href={gitStatus.remote_url.replace(/\.git$/, "")} target="_blank" rel="noopener noreferrer" style={{ color: "var(--md-sys-color-primary)" }}>
                                        {gitStatus.remote_url}
                                    </a>
                                ) : "None configured"}
                            </div>
                        </div>
                        {gitStatus.last_commit && (
                            <div style={{ gridColumn: "1 / -1", marginTop: "0.25rem", padding: "0.5rem", backgroundColor: "var(--md-sys-color-surface-variant)", borderRadius: "var(--md-sys-shape-corner-none)" }}>
                                <strong style={{ ...MUTED, display: "block", fontSize: "0.75rem" }}>Latest Commit:</strong>
                                <div style={{ fontFamily: "monospace", fontSize: "0.8rem", marginTop: "0.2rem" }}>
                                    [{gitStatus.last_commit.short_hash}] {gitStatus.last_commit.message}
                                </div>
                                <div style={{ fontSize: "0.75rem", ...MUTED, marginTop: "0.2rem" }}>
                                    {gitStatus.last_commit.author} • {formatDateTime(gitStatus.last_commit.date)}
                                </div>
                            </div>
                        )}
                    </div>
                ) : (
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <p style={{ ...MUTED, margin: 0 }}>
                            Git tracking is not yet initialized for this site.
                        </p>
                    </div>
                )}
            </div>
        </div>
    );
}

/**
 * Server Health (mail queue / .htaccess drift / unexpected .php) -- advisory
 * checks that need shell access to the site's deploy target, owned by
 * the deploy tool.
 */
export function ServerHealthCard({ server, hasRunningTask }) {
    const { serverHealth, loadingServerHealth, loadServerHealth, runServerHealthCheck } = server;
    const [outputExpanded, setOutputExpanded] = useState(false);
    return (
        <div className="md-card">
            <div className="card-header" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h3>Server Health</h3>
                <div style={{ display: "flex", gap: "0.5rem" }}>
                    <button
                        className="md-button md-button-primary md-button-sm"
                        disabled={hasRunningTask || loadingServerHealth || (serverHealth && !serverHealth.available)}
                        onClick={runServerHealthCheck}
                        title="Check mail queue depth, .htaccess drift, and unexpected .php files on the deploy target"
                    >
                        <span className="material-symbols-outlined" style={{ fontSize: "16px" }}>play_circle</span> Run Now
                    </button>
                    <RefreshButton onClick={loadServerHealth} disabled={loadingServerHealth} title="Refresh server health status" />
                </div>
            </div>
            <div style={{ marginTop: "1rem" }}>
                {loadingServerHealth ? (
                    <p style={MUTED}>Loading server health status...</p>
                ) : serverHealth && !serverHealth.available ? (
                    <p style={{ ...MUTED, margin: 0 }}>
                        Not available for this site — the server health checks read the server itself, so they need a server login and the site’s folder on it (Edit, then Server Login).
                    </p>
                ) : serverHealth?.result ? (
                    <div>
                        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", marginBottom: "0.5rem" }}>
                            <Badge variant="solid" size="lg" tone={getHealthTone(serverHealth.result.status)}>
                                {serverHealth.result.status}
                            </Badge>
                            <span style={{ ...MUTED, fontSize: "0.875rem" }}>
                                Checked {formatDateTime(serverHealth.result.checked_at)}
                                {serverHealth.stale && " — stale, consider re-running"}
                            </span>
                        </div>
                        <button
                            type="button"
                            onClick={() => setOutputExpanded((v) => !v)}
                            className="hcd-explain-card__list-item"
                            style={{ background: "none", border: "none", color: "var(--md-sys-color-primary)", cursor: "pointer", padding: 0, fontSize: "0.875rem" }}
                        >
                            {outputExpanded ? "Hide output" : "View output"}
                        </button>
                        {outputExpanded && (
                            <pre style={{ marginTop: "0.5rem", padding: "0.75rem", backgroundColor: "var(--md-sys-color-surface-variant)", borderRadius: "var(--md-sys-shape-corner-none)", fontSize: "0.8rem", whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
                                {serverHealth.result.output}
                            </pre>
                        )}
                    </div>
                ) : (
                    <p style={{ ...MUTED, margin: 0 }}>
                        Never checked. Mail queue depth, .htaccess drift, and unexpected .php files haven't been checked on this site's deploy target yet.
                    </p>
                )}
            </div>
        </div>
    );
}

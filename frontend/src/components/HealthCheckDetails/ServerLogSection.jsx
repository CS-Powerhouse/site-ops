import React from "react";
import { plural } from "../../utils/plural";

function StatusIcon({ status }) {
    if (status === "pass") {
        return <span className="material-symbols-outlined hcd-text-success">check_circle</span>;
    }
    if (status === "skipped") {
        return <span className="material-symbols-outlined hcd-text-muted">remove_circle</span>;
    }
    return <span className="material-symbols-outlined hcd-text-error">cancel</span>;
}

function SampleLines({ lines }) {
    if (!lines || lines.length === 0) return null;
    return (
        <pre className="hcd-mt-1r" style={{ padding: "0.75rem", backgroundColor: "var(--md-sys-color-surface-variant)", borderRadius: "var(--md-sys-shape-corner-none)", fontSize: "0.75rem", whiteSpace: "pre-wrap", wordBreak: "break-word", margin: "0.5rem 0 0 0" }}>
            {lines.join("\n")}
        </pre>
    );
}

export function ServerLogSection({ serverLog }) {
    if (!serverLog) {
        return null;
    }

    const access = serverLog.access_log || {};
    const error = serverLog.error_log || {};
    const counts = access.counts || {};

    return (
        <div className="hcd-col hcd-gap-lg">
            <div className="hcd-col hcd-gap-sm">
                <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                    <StatusIcon status={access.status} />
                    <strong>Access Log</strong>
                    {access.status === "skipped" ? (
                        <span className="hcd-text-muted">{access.reason}</span>
                    ) : (
                        <span className="hcd-text-muted">
                            {counts["5xx"] || 0} × 5xx, {counts["403"] || 0} × 403, {counts["404"] || 0} × 404 ({access.window})
                        </span>
                    )}
                </div>
                {(counts["5xx"] > 0) && (
                    <div>
                        <div className="hcd-asset-issue-heading">Sample 5xx requests</div>
                        <SampleLines lines={access.samples?.["5xx"]} />
                    </div>
                )}
                {(counts["403"] || 0) >= 20 && (
                    <div>
                        <div className="hcd-asset-issue-heading">Sample 403 requests</div>
                        <SampleLines lines={access.samples?.["403"]} />
                    </div>
                )}
                {(counts["404"] || 0) >= 100 && (
                    <div>
                        <div className="hcd-asset-issue-heading">Sample 404 requests</div>
                        <SampleLines lines={access.samples?.["404"]} />
                    </div>
                )}

                <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                    <StatusIcon status={error.status} />
                    <strong>Error Log</strong>
                    {error.status === "skipped" ? (
                        <span className="hcd-text-muted">{error.reason}</span>
                    ) : (
                        <span className="hcd-text-muted">
                            {plural(error.fatal_error_count || 0, "PHP fatal error")} ({error.window})
                        </span>
                    )}
                </div>
                {(error.fatal_error_count > 0) && (
                    <div>
                        <div className="hcd-asset-issue-heading">Sample fatal errors</div>
                        <SampleLines lines={error.samples} />
                    </div>
                )}
            </div>
        </div>
    );
}

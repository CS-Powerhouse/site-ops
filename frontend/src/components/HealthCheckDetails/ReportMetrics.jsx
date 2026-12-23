import React from "react";

const LAST_GOOD_STATUS = 302;

/** No reading is muted, not red. A 0 is a real result -- nothing answered -- so it is a failure. */
function statusTone(code) {
    if (code == null) return "muted";
    return code > 0 && code <= LAST_GOOD_STATUS ? "good" : "bad";
}

function statusText(code) {
    if (code == null) return "N/A";
    return code === 0 ? "No response" : code;
}

function Metric({ label, tone, children }) {
    return (
        <div>
            <div className="hcd-metric-label">{label}</div>
            <div className={`hcd-metric-value ${tone ? `hcd-metric-value--${tone}` : ""}`}>{children}</div>
        </div>
    );
}

/** The report's key numbers, read before any picture of the page. */
export default function ReportMetrics({ http, activeErrorCount, ignoredErrorCount }) {
    return (
        <div id="httpMetricsCard" className="md-card hcd-metrics-grid">
            <Metric label="HTTP Response Code" tone={statusTone(http.status_code)}>{statusText(http.status_code)}</Metric>
            <Metric label="Response Time">{http.response_time_ms ? `${http.response_time_ms} ms` : "N/A"}</Metric>
            <Metric label="Active Errors" tone={activeErrorCount > 0 ? "bad" : "good"}>{activeErrorCount}</Metric>
            {ignoredErrorCount > 0 && <Metric label="Ignored / Accepted" tone="muted">{ignoredErrorCount}</Metric>}
        </div>
    );
}

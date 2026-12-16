import React from "react";
import { formatDate } from "../../utils/formatDate";
import { plural } from "../../utils/plural";

const CHECK_LABELS = {
    sitemap: "Sitemap",
    video_sitemap: "Video Sitemap",
    feed: "RSS/Atom Feed",
    json_ld: "Structured Data (JSON-LD)",
    security_probes: "Security Probes",
    soft_404: "Soft-404 Detection",
    certificate: "SSL Certificate",
    // contact_form moved to the dedicated Forms section (index.jsx), which
    // shows it per form alongside defenses, enforcement and reCAPTCHA
    // rather than as one row here with no room for any of that.
};

function StatusIcon({ status }) {
    if (status === "pass") {
        return <span className="material-symbols-outlined hcd-text-success">check_circle</span>;
    }
    if (status === "skipped") {
        return <span className="material-symbols-outlined hcd-text-muted">remove_circle</span>;
    }
    return <span className="material-symbols-outlined hcd-text-error">cancel</span>;
}

function describeResult(key, result) {
    if (!result) return null;
    switch (key) {
        case "sitemap":
        case "video_sitemap":
            if (result.status === "pass") return `${plural(result.url_count ?? 0, "URL")} found`;
            if (result.status === "skipped") return result.reason;
            return result.error;
        case "feed":
            if (result.status === "pass") return result.url;
            if (result.status === "skipped") return result.reason;
            return result.error;
        case "json_ld":
            if (result.status === "pass") return `${plural(result.pages?.length ?? 0, "page")} checked`;
            return result.pages?.find((p) => p.status === "fail")?.error || "Invalid or missing structured data";
        case "security_probes":
            if (result.status === "pass") return "No sensitive paths exposed";
            if (result.status === "skipped") return result.reason;
            return `Exposed: ${(result.exposed_paths || []).join(", ")}`;
        case "soft_404":
            if (result.status === "pass") return "Nonexistent page correctly returns 404";
            if (result.status === "skipped") return result.reason;
            return result.error;
        case "certificate":
            if (result.status === "fail") return result.error;
        {
            // No expiry date on record rendered as "Expires in 61 day(s) ()".
            const expires = formatDate(result.expires_at);
            return `Expires in ${plural(result.days_remaining, "day")}${expires ? ` (${expires})` : ""}`;
        }
        default:
            return null;
    }
}

export function StaticChecksSection({ staticChecks }) {
    if (!staticChecks) {
        return null;
    }

    const rows = Object.keys(CHECK_LABELS)
        .map((key) => ({ key, label: CHECK_LABELS[key], result: staticChecks[key] }))
        .filter((row) => row.result);

    const ancillaryFiles = staticChecks.ancillary_files || {};

    return (
        <div className="hcd-col hcd-gap-lg">
            <div className="hcd-col hcd-gap-sm">
                {rows.map(({ key, label, result }) => (
                    <div key={key} className="hcd-row hcd-gap-sm hcd-static-check-row">
                        <StatusIcon status={result.status} />
                        <strong>{label}</strong>
                        <span className="hcd-text-muted">{describeResult(key, result)}</span>
                    </div>
                ))}
            </div>

            {Object.keys(ancillaryFiles).length > 0 && (
                <div>
                    <div className="hcd-asset-issue-heading">Ancillary Files</div>
                    <div className="hcd-col hcd-gap-xs">
                        {Object.entries(ancillaryFiles).map(([filename, result]) => (
                            <div key={filename} className="hcd-row hcd-gap-sm hcd-static-check-row">
                                <StatusIcon status={result.status} />
                                <span>{filename}</span>
                                {result.error && <span className="hcd-text-muted">{result.error}</span>}
                                {result.reason && <span className="hcd-text-muted">{result.reason}</span>}
                            </div>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
}

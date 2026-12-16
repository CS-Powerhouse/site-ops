import React from "react";

const SCREENSHOT_STYLE = { borderRadius: "var(--md-sys-shape-corner-none)", cursor: "zoom-in" };
const CAPTION_STYLE = { fontSize: "0.8rem", color: "var(--md-sys-color-outline)", display: "block", marginBottom: "0.25rem" };

/** A screenshot that opens in the lightbox on click, Enter or Space. */
function ZoomableScreenshot({ src, view, label, width, onEnlarge }) {
    const enlarge = () => onEnlarge({ src, alt: `${label} ${view} View` });
    return (
        <div>
            <span style={CAPTION_STYLE}>{view} View</span>
            <img
                src={src}
                alt={`${view} View`}
                onClick={enlarge}
                role="button"
                tabIndex={0}
                aria-label={`Enlarge ${view.toLowerCase()} screenshot`}
                onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        enlarge();
                    }
                }}
                style={{ width, ...SCREENSHOT_STYLE }}
                title="Click to enlarge & magnify"
            />
        </div>
    );
}

/** The latest stored desktop and mobile screenshots, and the button that runs a live check. */
export default function LatestSnapshotCard({ site, siteName, snapshot, hasRunningTask, onEnlarge }) {
    const { latestSnapshot, desktopUrl, mobileUrl, loadingSnapshot, healthCheckRunning, runHealthCheck } = snapshot;
    const label = site?.display_name || siteName;

    return (
        <div className="md-card">
            <div className="card-header" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h3>Latest Snapshot</h3>
                <button
                    type="button"
                    className="md-button md-button-tonal md-button-sm"
                    disabled={healthCheckRunning || hasRunningTask || site.status !== "Ready"}
                    onClick={() => runHealthCheck(label)}
                    title="Run a live health check now: loads the site in a headless browser and captures fresh desktop and mobile screenshots"
                >
                    <span className={`material-symbols-outlined ${healthCheckRunning ? "spin-icon" : ""}`} style={{ fontSize: "16px" }} aria-hidden="true">sync</span>
                    {healthCheckRunning ? "Checking…" : "Run health check"}
                </button>
            </div>
            <div style={{ marginTop: "1rem" }}>
                {desktopUrl ? (
                    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
                        <ZoomableScreenshot src={desktopUrl} view="Desktop" label={label} width="100%" onEnlarge={onEnlarge} />
                        {mobileUrl && (
                            <ZoomableScreenshot src={mobileUrl} view="Mobile" label={label} width="140px" onEnlarge={onEnlarge} />
                        )}
                    </div>
                ) : (
                    <div style={{ textAlign: "center", padding: "2rem 0", color: "var(--md-sys-color-outline)" }}>
                        <span className="material-symbols-outlined" style={{ fontSize: "2.5rem" }}>image_not_supported</span>
                        <p style={{ marginTop: "0.5rem", fontSize: "0.875rem" }}>
                            {loadingSnapshot
                                ? "Loading snapshot…"
                                : latestSnapshot
                                    ? "This check captured no screenshot."
                                    : "No health check has run yet. Use Run health check to take the first one."}
                        </p>
                    </div>
                )}
            </div>
        </div>
    );
}

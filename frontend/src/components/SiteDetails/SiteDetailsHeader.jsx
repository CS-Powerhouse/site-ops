import React from "react";
import { Badge } from "../Badge";
import { getHealthTone, getHealthCheckedAgo, isHealthCheckStale } from "../../utils/siteStaleness";
import { formatDateTime } from "../../utils/formatDate";
import { NOT_CHECKED_LABEL } from "../../utils/fleetStatus";
import { HEALTHY_WITH_EXCEPTION_LABEL, HEALTHY_WITH_EXCEPTION_TITLE, isHealthyWithException } from "../../utils/healthyWithException";

/**
 * Why the verdict is what it is, right under it: the page used to open on its
 * configuration, with the reasons two screens down in the report (review 3.D).
 * A healthy verdict needs no explaining, so nothing is shown for it.
 */
export function StatusReasons({ snapshot }) {
    const reasons = snapshot?.status_reasons || [];
    const status = (snapshot?.overall_status || "").toLowerCase();
    if (reasons.length === 0 || status === "healthy") return null;
    return (
        <ul className={`sd-status-reasons sd-status-reasons--${getHealthTone(status)}`} aria-label="Why this status">
            {reasons.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
    );
}

/** Back button, thumbnail, name, health verdict with its age and reasons, and Clone/Edit. */
export default function SiteDetailsHeader({ site, snapshot, hasRunningTask, onBack, onEditClick, onCloneClick }) {
    const { latestSnapshot, desktopUrl, loadingSnapshot } = snapshot;
    const withException = isHealthyWithException(latestSnapshot?.overall_status);
    const stale = latestSnapshot ? isHealthCheckStale(latestSnapshot) : false;

    return (
        <>
            {/* Top-Level Navigation Bar - Positioned above everything */}
            <div className="site-details-top-bar" style={{ marginBottom: "1rem" }}>
                <button id="backToDashboardBtn" className="md-button md-button-tonal" onClick={onBack}>
                    <span className="material-symbols-outlined">arrow_back</span> Back
                </button>
            </div>

            <div className="page-title-section" style={{ display: "flex", alignItems: "flex-start", gap: "1rem", marginBottom: "1.5rem" }}>
                <div className="site-details-header-thumb" style={{ width: "52px", height: "38px", flexShrink: 0 }}>
                    {desktopUrl ? (
                        <img
                            src={desktopUrl}
                            alt={`${site.display_name} thumbnail`}
                            className="detail-thumb-small"
                            style={{ width: "52px", height: "38px", objectFit: "cover", borderRadius: "var(--md-sys-shape-corner-none)", display: "block" }}
                        />
                    ) : (
                        <div style={{ width: "52px", height: "38px", borderRadius: "var(--md-sys-shape-corner-none)", backgroundColor: "var(--md-sys-color-surface-variant)", display: "flex", alignItems: "center", justifyContent: "center", color: "var(--md-sys-color-outline)" }}>
                            <span className="material-symbols-outlined" style={{ fontSize: "18px" }}>language</span>
                        </div>
                    )}
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.2rem", flex: 1 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                        <h2 id="detailSiteTitle" style={{ margin: 0 }}>{site.display_name}</h2>
                        {latestSnapshot && (
                            <Badge
                                size="sm"
                                tone={getHealthTone(latestSnapshot.overall_status)}
                                title={withException
                                    ? HEALTHY_WITH_EXCEPTION_TITLE
                                    : "Current Site Health Status"}
                            >
                                {withException ? HEALTHY_WITH_EXCEPTION_LABEL : (latestSnapshot.overall_status || NOT_CHECKED_LABEL)}
                            </Badge>
                        )}
                        {!latestSnapshot && !loadingSnapshot && (
                            <Badge size="sm" tone="neutral" title="No health check has been recorded for this site">
                                {NOT_CHECKED_LABEL}
                            </Badge>
                        )}
                        {/* A verdict with no age beside it can't answer "is this
                            site healthy now?" -- a five-day-old OK read exactly
                            like a five-minute-old one here. */}
                        {latestSnapshot?.timestamp && (
                            <span
                                className={`sd-checked-meta ${stale ? "sd-checked-meta--stale" : ""}`}
                                title={stale ? "Past the health-check stale window -- run a check for a current reading" : undefined}
                            >
                                Checked {formatDateTime(latestSnapshot.timestamp)} ({getHealthCheckedAgo(latestSnapshot)})
                                {stale ? " · stale" : ""}
                            </span>
                        )}
                    </div>
                    {/* Onboarding source used to be an emoji badge beside the
                        health verdict, competing with it for the eye. It is
                        metadata, so it sits with the slug. */}
                    <span style={{ fontSize: "0.85rem", color: "var(--md-sys-color-outline)" }}>
                        {site.site_name} · {site.creation_source === "auto_discovered" ? "auto-discovered" : "added manually"}
                    </span>
                    <StatusReasons snapshot={latestSnapshot} />
                </div>
                <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                    <button className="md-button md-button-outlined" onClick={() => onCloneClick(site)} disabled={hasRunningTask}>
                        <span className="material-symbols-outlined">content_copy</span> Clone
                    </button>
                    <button className="md-button md-button-outlined" onClick={() => onEditClick(site)} disabled={hasRunningTask}>
                        <span className="material-symbols-outlined">edit</span> Edit
                    </button>
                </div>
            </div>
        </>
    );
}

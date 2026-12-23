import React, { useState, useEffect } from "react";
import api from "../services/api";
import { useSitesContext } from "../context/SitesContext";
import { Badge } from "./Badge";
import {
    getLastCheckedLabel as getLastCheckedLabelFor,
    getUpdateStalenessTooltip as getUpdateStalenessTooltipFor,
    getStatusDotClass as getStatusDotClassFor,
    getUpdateTierBadgeClass,
    getUpdateTierSuffix,
    getHealthTone,
    getHealthCheckedLabel,
    getHealthStatusDotClass,
} from "../utils/siteStaleness";
import { isWordPress as isWordPressSite, newerUpdateSummary } from "../utils/siteHelpers";
import { NOT_CHECKED_LABEL } from "../utils/fleetStatus";
import { navigate } from "../utils/navigation";
import { HEALTHY_WITH_EXCEPTION_LABEL, HEALTHY_WITH_EXCEPTION_TITLE, isHealthyWithException } from "../utils/healthyWithException";

// getUpdateTierBadgeClass/getBadgeClassForComponent below return a
// "badge-{tone}" class name (including the app's two staleness-gradient
// tones, badge-stale-yellow/orange, which sit outside Badge's standard
// success/warning/error/info/neutral set but are still just interpolated
// straight into `badge-${tone}` for the "soft" variant) -- this strips the
// "badge-" prefix back off so it can be passed as Badge's `tone` prop.
const toneFromClass = (cls) => cls.replace(/^badge-/, "");

/** One site in the Full card or Compact view (the Details view is SiteDetailsRow). */
export default function SiteCard({ site, viewMode = "grid", onViewDetails, onRequestCheck }) {
    const sitesContext = useSitesContext();
    const contextUpdates = sitesContext?.updatesBySite?.[site.site_name];
    const isCheckingUpdates = Boolean(sitesContext?.inFlightChecks?.has(site.site_name));

    // GET /api/sites already returns `health_summary` (id, timestamp,
    // overall_status) and `update_summary` for every site, so the card renders
    // from props alone.
    //
    // This card used to fire three requests per site on mount -- health history,
    // latest snapshot and an update check -- and two of those fell back to
    // api.runHealthCheck(), the *synchronous* endpoint that opens SSH and drives
    // a headless browser. A dashboard of N sites launched up to 2N live checks
    // at once, which saturated the backend (cascading 409s, then SSH banner
    // timeouts). The only per-card request left is the screenshot image itself,
    // which needs an authenticated blob fetch.
    const healthSummary = site.health_summary || null;
    const latestCheckId = healthSummary?.id || null;
    const hasScreenshots = Boolean(healthSummary?.vitals?.has_screenshots);
    // Whichever is newer: a background check this session, or the summary a
    // reload of the site list brought. The card used to keep the first value it
    // saw, so a reload never replaced a stale summary (review 2.I).
    const updateInfo = newerUpdateSummary(contextUpdates, site.update_summary);
    const [screenshotUrl, setScreenshotUrl] = useState(null);

    // Load the screenshot for the most recent check via an authenticated
    // request (Full card only: Compact shows no screenshot).
    useEffect(() => {
        let cancelled = false;
        let createdUrl = null;

        if (!latestCheckId || !hasScreenshots || viewMode !== "grid") {
            setScreenshotUrl(null);
            return undefined;
        }

        (async () => {
            try {
                const blob = await api.getScreenshotBlob(site.site_name, latestCheckId, "desktop");
                if (!cancelled) {
                    createdUrl = URL.createObjectURL(blob);
                    setScreenshotUrl(createdUrl);
                }
            } catch (e) {
                console.debug("No screenshot for", site.site_name, e);
                if (!cancelled) setScreenshotUrl(null);
            }
        })();

        return () => {
            cancelled = true;
            if (createdUrl) URL.revokeObjectURL(createdUrl);
        };
    }, [site.site_name, latestCheckId, hasScreenshots, viewMode]);

    // A static site has no core, no plugins, no themes and no WP-CLI, so it has
    // no update or vulnerability state to report. Rendering those slots for it
    // was not merely noise: the update cache written while a site was still
    // WordPress outlives the switch to `kind: static`, so the card kept
    // advertising pending plugin updates for an install that no longer exists.
    const isWordPress = isWordPressSite(site);

    // Staleness calculations. Which clock the dot reads depends on the kind:
    // a WordPress site's dot is about how old its update check is, and a static
    // site has no update check -- its equivalent question is how long since
    // anything looked at the live page.
    const getLastCheckedLabel = () => (isWordPress
        ? getLastCheckedLabelFor(updateInfo)
        : getHealthCheckedLabel(healthSummary));
    const getUpdateStalenessTooltip = () => (isWordPress
        ? getUpdateStalenessTooltipFor(updateInfo)
        : `Last health check: ${getHealthCheckedLabel(healthSummary)}`);
    // How old the last check is. It was a coloured dot beside the name, which
    // read as the site's health: a green dot beside DEGRADED (review 3.I). The
    // badge is the verdict; the age line alone turns amber when it is old.
    const checkIsOld = (isWordPress
        ? getStatusDotClassFor(updateInfo)
        : getHealthStatusDotClass(healthSummary)) !== "status-circle-green";

    // All other tags are smaller & lowercase
    const renderVulnerabilityStatus = () => {
        const status = site.vulnerability_status;
        if (!status) {
            return <Badge size="sm" lowercase tone="neutral" title="No vulnerability scan history">no scan</Badge>;
        }
        if (status === "green") {
            return <Badge size="sm" lowercase tone="success" title="Clean - No vulnerabilities detected">clean</Badge>;
        }
        if (status === "yellow") {
            return <Badge size="sm" lowercase tone="warning" title="WP-CLI Vulnerability extension missing or check incomplete">vuln pkg missing</Badge>;
        }
        if (status === "red") {
            return <Badge size="sm" lowercase tone="error" title="Security vulnerabilities detected!">vulnerable</Badge>;
        }
        return <Badge size="sm" lowercase tone="neutral">{status.toLowerCase()}</Badge>;
    };

    const renderMaintenanceTags = () => {
        return (
            <React.Fragment>
                {renderUpdateStatus()}
                {renderVulnerabilityStatus()}
            </React.Fragment>
        );
    };

    const renderUpdateStatus = () => {
        if (isCheckingUpdates) {
            return (
                <Badge size="sm" lowercase tone="info" title="Background update check in progress">
                    <span className="material-symbols-outlined spin-icon" style={{ fontSize: "12px", marginRight: "4px", verticalAlign: "middle" }}>sync</span>
                    checking...
                </Badge>
            );
        }

        const tooltipText = getUpdateStalenessTooltip();

        if (!updateInfo || !updateInfo.timestamp) {
            return (
                <Badge size="sm" lowercase tone="error" title={tooltipText}>updates unchecked</Badge>
            );
        }

        const coreAvailable = updateInfo.core?.update_available;
        const pluginsCount = updateInfo.plugins?.plugins?.length ?? 0;
        const themesCount = updateInfo.themes?.themes?.length ?? 0;

        // An available update is a warning regardless of age; otherwise the
        // badge reflects how old the check itself is, on the shared scale that
        // also drives the status dot and the dashboard chip.
        const staleBadgeClass = getUpdateTierBadgeClass(updateInfo);
        const staleSuffix = getUpdateTierSuffix(updateInfo);
        const getBadgeClassForComponent = (hasUpdate) => (hasUpdate ? "badge-warning" : staleBadgeClass);

        const getLabel = (type, countOrAvail) => {
            if (type === "Core") {
                return countOrAvail ? "core update" : `core ${staleSuffix}`;
            }
            if (type === "Plugins") {
                return countOrAvail > 0 ? `plugins (${countOrAvail})` : `plugins ${staleSuffix}`;
            }
            if (type === "Themes") {
                return countOrAvail > 0 ? `themes (${countOrAvail})` : `themes ${staleSuffix}`;
            }
            return "";
        };

        return (
            <React.Fragment>
                <Badge size="sm" lowercase tone={toneFromClass(getBadgeClassForComponent(coreAvailable))} title={tooltipText}>
                    {getLabel("Core", coreAvailable)}
                </Badge>
                <Badge size="sm" lowercase tone={toneFromClass(getBadgeClassForComponent(pluginsCount > 0))} title={tooltipText}>
                    {getLabel("Plugins", pluginsCount)}
                </Badge>
                <Badge size="sm" lowercase tone={toneFromClass(getBadgeClassForComponent(themesCount > 0))} title={tooltipText}>
                    {getLabel("Themes", themesCount)}
                </Badge>
            </React.Fragment>
        );
    };

    const rawStatus = healthSummary?.overall_status || "";
    const healthDisplay = rawStatus
        ? (isHealthyWithException(rawStatus) ? HEALTHY_WITH_EXCEPTION_LABEL : rawStatus.toUpperCase())
        : NOT_CHECKED_LABEL;
    const healthTone = getHealthTone(healthDisplay);
    const healthTitle = healthDisplay === HEALTHY_WITH_EXCEPTION_LABEL
        ? HEALTHY_WITH_EXCEPTION_TITLE
        : latestCheckId
            ? "Click to view latest health check details"
            : "No health check has been run for this site yet. Click to open site details.";

    const openLatestReport = () => {
        if (latestCheckId) {
            navigate(`/site/${site.site_name}/health-check/${latestCheckId}`);
        } else {
            onViewDetails(site.site_name);
        }
    };

    const compactView = viewMode === "compact";
    const defaultView = viewMode === "grid";

    // Default / Grid view or Compact view rendering - Clean single CTA
    return (
        <article className={`md-card site-card ${compactView ? "site-card-compact" : "site-card-default"}`} aria-labelledby={`${site.site_name}-title`}>
            {/* Header sits on top above thumbnail */}
            <div className="card-header">
                <div className="card-title">
                    <div className="card-title-group" title={getUpdateStalenessTooltip()}>
                        <h3 id={`${site.site_name}-title`}>{site.display_name}</h3>
                        {site.ownership === "client" && (
                            <Badge size="sm" lowercase tone="info" title="Hosted for a client">client</Badge>
                        )}
                    </div>
                    <span className="site-slug">{site.site_name}</span>
                    <span className={`last-checked-label ${checkIsOld ? "last-checked-label--old" : ""}`} title={getUpdateStalenessTooltip()}>{getLastCheckedLabel()}</span>
                </div>
                <Badge
                    as="button"
                    tone={healthTone}
                    className="site-health-badge"
                    onClick={openLatestReport}
                    title={healthTitle}
                >
                    {healthDisplay}
                </Badge>
            </div>

            {/* Thumbnail below header for default grid view */}
            {defaultView && (
                <div className="site-card-thumb">
                    {screenshotUrl ? (
                        <img src={screenshotUrl} alt={`${site.display_name} snapshot`} />
                    ) : (
                        <div className="thumb-loading-placeholder">
                            {latestCheckId ? (
                                <span className="material-symbols-outlined">language</span>
                            ) : (
                                <div className="thumb-capturing-msg">
                                    <span className="material-symbols-outlined">photo_camera</span>
                                    <span>No snapshot yet</span>
                                    {onRequestCheck && (
                                        <button
                                            type="button"
                                            className="md-button md-button-tonal md-button-sm"
                                            onClick={() => onRequestCheck(site.site_name)}
                                            title="Run a health check now and capture a screenshot"
                                        >
                                            Run check
                                        </button>
                                    )}
                                </div>
                            )}
                        </div>
                    )}
                </div>
            )}

            {isWordPress && (
                <div className="site-card-main">
                    <div className="site-card-tags">
                        {renderMaintenanceTags()}
                    </div>
                </div>
            )}

            <div className="card-actions site-card-actions">
                <button type="button" className="md-button md-button-primary btn-sm view-details" onClick={() => onViewDetails(site.site_name)}>
                    Details <span className="material-symbols-outlined" aria-hidden="true">arrow_forward</span>
                </button>
            </div>
        </article>
    );
}

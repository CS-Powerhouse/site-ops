import React, { useState, useEffect } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";
import ImageLightbox from "../ImageLightbox";
import { Badge } from "../Badge";
import { getDisplayDomain } from "../../utils/siteHelpers";
import { getHealthTone } from "../../utils/siteStaleness";
import { formatDateTime } from "../../utils/formatDate";
import { useObjectUrl } from "../../hooks/useObjectUrl";
import { statusModifier } from "./statusModifier";
import { ConsoleErrorsSection } from "./ConsoleErrorsSection";
import { AssetIssuesSection } from "./AssetIssuesSection";
import { StaticChecksSection } from "./StaticChecksSection";
import { FormsSection } from "./FormsSection";
import { ServerLogSection } from "./ServerLogSection";
import { SitemapSection } from "./SitemapSection";
import { UncommittedWorkSection } from "./UncommittedWorkSection";
import { loadHealthReport } from "./reportLoader";
import { ReportSection } from "./ReportSection";
import { hasProblem, orderProblemsFirst } from "./reportSections";

const DEFAULT_DIFF_REASON = "Accepted design update";

export default function HealthCheckDetails({ siteName, healthCheckId, onBack }) {
    const [check, setCheck] = useState(null);
    const [errors, setErrors] = useState([]);
    const [loading, setLoading] = useState(true);
    const [fetchError, setFetchError] = useState(null);
    const [desktopImgUrl, setDesktopImgUrl] = useObjectUrl();
    const [mobileImgUrl, setMobileImgUrl] = useObjectUrl();
    const [desktopDiffUrl, setDesktopDiffUrl] = useObjectUrl();
    const [mobileDiffUrl, setMobileDiffUrl] = useObjectUrl();
    const [isDiffAccepted, setIsDiffAccepted] = useState(false);
    const [acceptingDiff, setAcceptingDiff] = useState(false);
    const [lightboxImage, setLightboxImage] = useState(null);
    const [site, setSite] = useState(null);

    useEffect(() => {
        let isMounted = true;
        api.getSite(siteName)
            .then((data) => { if (isMounted) setSite(data); })
            .catch((e) => console.error("Failed to load site details", e));
        return () => { isMounted = false; };
    }, [siteName]);

    useEffect(() => {
        let isMounted = true;

        async function fetchDetails() {
            setLoading(true);
            // A report opened after one that failed must not keep showing that failure.
            setFetchError(null);
            // Clear the previous report's images so a check that lacks, say, a
            // mobile screenshot doesn't keep showing the last one.
            setDesktopImgUrl(null);
            setMobileImgUrl(null);
            setDesktopDiffUrl(null);
            setMobileDiffUrl(null);
            try {
                const report = await loadHealthReport(api, siteName, healthCheckId);
                if (!isMounted) return;
                setCheck(report.check);
                setErrors(report.check.checks?.http?.console_errors || []);
                setIsDiffAccepted(report.isDiffAccepted);
                const toUrl = (blob) => (blob ? URL.createObjectURL(blob) : null);
                setDesktopImgUrl(toUrl(report.screenshots.desktop));
                setMobileImgUrl(toUrl(report.screenshots.mobile));
                setDesktopDiffUrl(toUrl(report.screenshots.desktop_diff));
                setMobileDiffUrl(toUrl(report.screenshots.mobile_diff));
            } catch (err) {
                if (isMounted) setFetchError(err.message);
            } finally {
                if (isMounted) setLoading(false);
            }
        }

        fetchDetails();
        return () => { isMounted = false; };
    }, [siteName, healthCheckId, setDesktopImgUrl, setMobileImgUrl, setDesktopDiffUrl, setMobileDiffUrl]);

    if (loading) {
        return (
            <div className="hcd-loading">
                <h2>Loading Health Check Details...</h2>
                <div className="hcd-loading__subtext">Retrieving report data...</div>
            </div>
        );
    }

    if (fetchError) {
        return (
            <div className="md-card hcd-fetch-error-card">
                <h3 className="hcd-text-error">Error Loading Health Check</h3>
                <p>{fetchError}</p>
                <button className="md-button md-button-primary hcd-mt-1r" onClick={onBack}>
                    Back to Site Details
                </button>
            </div>
        );
    }

    const http = check.checks?.http || {};
    const overallStatus = check.overall_status || "unknown";
    // Counted from the live list, not the stored error_summary: accepting an
    // error below updates `errors`, and a count read from the stored summary
    // kept saying "Active Errors 2" beside a list showing none -- the page
    // contradicting itself until a reload.
    const activeErrorCount = errors.filter((e) => e.severity !== "ignored").length;
    const ignoredErrorCount = errors.filter((e) => e.severity === "ignored").length;
    const statusMod = statusModifier(overallStatus);
    // Distinct from statusMod: that catch-all of "healthy" is right for the
    // explanation card below (its colour just means "nothing else flagged"),
    // but reusing it for the badge painted "unknown" the same green as a
    // genuinely healthy site -- see site-ops UI review, 2026-09-08.
    // getHealthTone is the shared mapping (siteStaleness.js) also used by
    // SiteDetails' two badges and Site Cards' health badge -- this used to be
    // its own copy, one of four that had quietly drifted from each other.
    const statusTone = getHealthTone(overallStatus);

    const checks = check.checks || {};
    const brokenImages = http.broken_images || [];
    const failedAssets = http.failed_asset_requests || [];
    // Every section the report can show, with whether it found a problem; a
    // check this run did not make is left out.
    const sections = [
        {
            key: "console", id: "consoleErrorsCard", title: "Console Errors", problem: activeErrorCount > 0,
            body: (
                <>
                    {ignoredErrorCount > 0 && activeErrorCount === 0 && (
                        <p className="hcd-console-errors-suppressed-note">All errors are suppressed — site is healthy</p>
                    )}
                    <ConsoleErrorsSection errors={errors} siteName={siteName} onErrorsChanged={setErrors} />
                </>
            ),
        },
        {
            key: "assets", id: "assetIssuesCard", title: "Broken Images & Assets",
            problem: brokenImages.length + failedAssets.length > 0,
            body: <AssetIssuesSection brokenImages={brokenImages} failedAssetRequests={failedAssets} />,
        },
        checks.static && {
            key: "forms", id: "formsCard", title: "Forms",
            problem: hasProblem(
                checks.static.contact_form?.status, checks.static.form_defences?.status,
                checks.form_enforcement?.status, checks.captcha?.status, checks.form_canary?.status,
            ),
            body: (
                <FormsSection
                    staticChecks={checks.static}
                    formEnforcement={checks.form_enforcement}
                    captcha={checks.captcha}
                    canary={checks.form_canary}
                />
            ),
        },
        checks.static && {
            key: "static", id: "staticChecksCard", title: "Static Site Checks", problem: hasProblem(checks.static.status),
            body: <StaticChecksSection staticChecks={checks.static} />,
        },
        checks.server_log && {
            key: "server-log", id: "serverLogCard", title: "Server Logs", problem: hasProblem(checks.server_log.status),
            body: <ServerLogSection serverLog={checks.server_log} />,
        },
        checks.sitemap && {
            key: "sitemap", id: "sitemapCard", title: "Sitemap", problem: hasProblem(checks.sitemap.status),
            body: <SitemapSection sitemap={checks.sitemap} />,
        },
        checks.uncommitted_work && {
            key: "uncommitted", id: "uncommittedWorkCard", title: "Uncommitted Site Files",
            problem: hasProblem(checks.uncommitted_work.status),
            body: <UncommittedWorkSection uncommittedWork={checks.uncommitted_work} />,
        },
    ].filter(Boolean);

    const scrollToRootCause = () => {
        if (activeErrorCount > 0) {
            const el = document.getElementById("consoleErrorsCard");
            if (el) {
                el.scrollIntoView({ behavior: "smooth", block: "start" });
                return;
            }
        }
        if (check.checks?.http?.screenshot_diffs && !check.checks.http.screenshot_diffs.matched) {
            const el = document.getElementById("visualDiffCard");
            if (el) {
                el.scrollIntoView({ behavior: "smooth", block: "start" });
                return;
            }
        }
        if (http.status_code > 302 || http.status_code === 0) {
            const el = document.getElementById("httpMetricsCard");
            if (el) {
                el.scrollIntoView({ behavior: "smooth", block: "start" });
                return;
            }
        }
        const firstCard = document.querySelector(".md-card");
        if (firstCard) {
            firstCard.scrollIntoView({ behavior: "smooth", block: "start" });
        }
    };

    return (
        <div className="stack-column hcd-page-pad">
            <div className="hcd-row hcd-justify-between">
                <div className="hcd-row hcd-gap-lg">
                    <button
                        type="button"
                        className="md-button md-button-tonal md-button-icon"
                        onClick={onBack}
                        aria-label="Back to site details"
                        title="Back to site details"
                    >
                        <span className="material-symbols-outlined" aria-hidden="true">arrow_back</span>
                    </button>
                    <div>
                        <h2 className="hcd-m0">Health Check Report</h2>
                        {site?.health_check_url && (
                            <div>
                                <a
                                    href={site.health_check_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="hcd-domain-link"
                                >
                                    {getDisplayDomain(site.health_check_url)}
                                </a>
                            </div>
                        )}
                        <span className="hcd-text-muted">
                            ID: {healthCheckId} • Checked: {formatDateTime(check.timestamp)}
                        </span>
                    </div>
                </div>
                <Badge
                    variant="solid"
                    size="lg"
                    tone={statusTone}
                    onClick={scrollToRootCause}
                    title="Click to jump to root cause of this health status"
                >
                    {overallStatus}
                    {(overallStatus === "critical" || overallStatus === "degraded" || activeErrorCount > 0) && (
                        <span className="material-symbols-outlined badge-solid__icon">south</span>
                    )}
                </Badge>
            </div>

            {/* Status Breakdown & Explanation Banner */}
            <div className={`md-card hcd-explain-card hcd-explain-card--${statusMod}`}>
                <div className="hcd-explain-card__header">
                    <span className={`material-symbols-outlined hcd-explain-card__icon--${statusMod}`}>info</span>
                    <strong className="hcd-explain-card__title">Status Summary & Explanation</strong>
                </div>
                {check.status_reasons && check.status_reasons.length > 0 ? (
                    <ul className="hcd-explain-card__list">
                        {check.status_reasons.map((reason, idx) => (
                            <li key={idx} className="hcd-explain-card__list-item">{reason}</li>
                        ))}
                    </ul>
                ) : (
                    <p className="hcd-explain-card__text">
                        {overallStatus === "healthy" && "All automated checks, response times, and baseline visual comparisons passed cleanly."}
                        {overallStatus === "degraded" && `Response time was ${http.response_time_ms || 0} ms (exceeding standard performance threshold).`}
                        {overallStatus === "notice" && "Site is fully functional, but browser console emitted active JavaScript errors."}
                        {overallStatus === "critical" && (
                            http.status_code >= 400
                                ? `HTTP response status error ${http.status_code}.`
                                : http.status_code === 0
                                    ? "Site connection failed (unreachable)."
                                    : activeErrorCount > 0
                                        ? "Active critical errors detected."
                                        : "Critical site issue detected."
                        )}
                    </p>
                )}
            </div>

            {/* Only screenshots that exist: two empty frames saying "No
                screenshot available" took a screen of their own (review 3.J). */}
            {(desktopImgUrl || mobileImgUrl) && (
                <div className="md-card hcd-card-pad">
                    <h3>Captured Screenshots</h3>
                    <div className="split-2-1 hcd-mt-1r">
                        {desktopImgUrl && (
                            <div className="hcd-col hcd-gap-sm">
                                <strong className="hcd-text-muted">Desktop View (1280x800)</strong>
                                <div className="hcd-screenshot-frame">
                                    <img src={desktopImgUrl} alt="Desktop View" onClick={() => setLightboxImage({ src: desktopImgUrl, alt: "Desktop View (1280x800)" })} title="Click to enlarge & magnify" />
                                </div>
                            </div>
                        )}
                        {mobileImgUrl && (
                            <div className="hcd-col hcd-gap-sm">
                                <strong className="hcd-text-muted">Mobile View (375x667)</strong>
                                <div className="hcd-screenshot-frame">
                                    <img src={mobileImgUrl} alt="Mobile View" onClick={() => setLightboxImage({ src: mobileImgUrl, alt: "Mobile View (375x667)" })} title="Click to enlarge & magnify" />
                                </div>
                            </div>
                        )}
                    </div>
                </div>
            )}

            {check.checks?.http?.screenshot_diffs && !check.checks.http.screenshot_diffs.matched && (
                <div id="visualDiffCard" className={`md-card hcd-card-pad ${isDiffAccepted ? "hcd-diff-card--accepted" : "hcd-diff-card--rejected"}`}>
                    <div className="hcd-diff-card__header">
                        <div>
                            <h3 className={`hcd-diff-card__title ${isDiffAccepted ? "hcd-diff-card__title--accepted" : "hcd-diff-card__title--rejected"}`}>
                                <span className="material-symbols-outlined">difference</span>
                                Visual Differences from the Baseline
                            </h3>
                            <p className="hcd-diff-card__subtitle">
                                {isDiffAccepted
                                    ? "Visual difference has been accepted by an admin and will not block site updates or health status."
                                    : "The page no longer matches its accepted baseline. Differences are highlighted in magenta below."
                                }
                            </p>
                        </div>
                        <div className="hcd-diff-card__actions">
                            {isDiffAccepted ? (
                                <button
                                    className="md-button md-button-outlined hcd-diff-card__reject-btn"
                                    disabled={acceptingDiff}
                                    onClick={async () => {
                                        setAcceptingDiff(true);
                                        try {
                                            await api.unacceptVisualDiff(siteName, healthCheckId);
                                            setIsDiffAccepted(false);
                                            const updated = await api.getHealthCheck(siteName, healthCheckId);
                                            if (updated) setCheck(updated);
                                            showToast("Visual diff re-rejected.", "info");
                                        } catch (e) {
                                            showToast(`Failed to re-reject diff: ${e.message}`, "error");
                                        } finally {
                                            setAcceptingDiff(false);
                                        }
                                    }}
                                >
                                    <span className="material-symbols-outlined">cancel</span> Re-reject Difference
                                </button>
                            ) : (
                                <button
                                    className="md-button md-button-primary"
                                    disabled={acceptingDiff}
                                    onClick={async () => {
                                        setAcceptingDiff(true);
                                        try {
                                            await api.acceptVisualDiff(siteName, healthCheckId, DEFAULT_DIFF_REASON);
                                            setIsDiffAccepted(true);
                                            const updated = await api.getHealthCheck(siteName, healthCheckId);
                                            if (updated) setCheck(updated);
                                            showToast("Visual diff accepted by admin!", "success");
                                        } catch (e) {
                                            showToast(`Failed to accept diff: ${e.message}`, "error");
                                        } finally {
                                            setAcceptingDiff(false);
                                        }
                                    }}
                                >
                                    <span className="material-symbols-outlined">check_circle</span> Accept Difference
                                </button>
                            )}
                        </div>
                    </div>

                    <div className="split-2-1">
                        <div className="hcd-col hcd-gap-sm">
                            <strong className="hcd-text-muted">Desktop Visual Diff (1280x800)</strong>
                            <div className="hcd-screenshot-frame">
                                {desktopDiffUrl
                                    ? <img src={desktopDiffUrl} alt="Desktop Visual Diff" onClick={() => setLightboxImage({ src: desktopDiffUrl, alt: "Desktop Visual Diff (1280x800)" })} title="Click to enlarge & magnify" />
                                    : <div className="hcd-screenshot-frame__empty">No diff image available</div>
                                }
                            </div>
                        </div>
                        <div className="hcd-col hcd-gap-sm">
                            <strong className="hcd-text-muted">Mobile Visual Diff (375x667)</strong>
                            <div className="hcd-screenshot-frame">
                                {mobileDiffUrl
                                    ? <img src={mobileDiffUrl} alt="Mobile Visual Diff" onClick={() => setLightboxImage({ src: mobileDiffUrl, alt: "Mobile Visual Diff (375x667)" })} title="Click to enlarge & magnify" />
                                    : <div className="hcd-screenshot-frame__empty">No diff image available</div>
                                }
                            </div>
                        </div>
                    </div>
                </div>
            )}

            <div id="httpMetricsCard" className="md-card hcd-metrics-grid">
                <div>
                    <div className="hcd-metric-label">HTTP Response Code</div>
                    {/* No reading is muted, not red: "N/A" used to take the
                        failure colour because undefined <= 302 is false. A 0
                        is a real result -- nothing answered -- so it stays red. */}
                    <div className={`hcd-metric-value ${
                        http.status_code == null
                            ? "hcd-metric-value--muted"
                            : http.status_code > 0 && http.status_code <= 302
                                ? "hcd-metric-value--good"
                                : "hcd-metric-value--bad"
                    }`}>
                        {http.status_code == null ? "N/A" : http.status_code === 0 ? "No response" : http.status_code}
                    </div>
                </div>
                <div>
                    <div className="hcd-metric-label">Response Time</div>
                    <div className="hcd-metric-value">
                        {http.response_time_ms ? `${http.response_time_ms} ms` : "N/A"}
                    </div>
                </div>
                <div>
                    <div className="hcd-metric-label">Active Errors</div>
                    <div className={`hcd-metric-value ${activeErrorCount > 0 ? "hcd-metric-value--bad" : "hcd-metric-value--good"}`}>
                        {activeErrorCount}
                    </div>
                </div>
                {ignoredErrorCount > 0 && (
                    <div>
                        <div className="hcd-metric-label">Ignored / Accepted</div>
                        <div className="hcd-metric-value hcd-metric-value--muted">
                            {ignoredErrorCount}
                        </div>
                    </div>
                )}
            </div>

            {orderProblemsFirst(sections).map(({ key, id, title, problem, body }) => (
                <ReportSection key={key} id={id} title={title} problem={problem}>{body}</ReportSection>
            ))}

            {lightboxImage && (
                <ImageLightbox
                    src={lightboxImage.src}
                    alt={lightboxImage.alt}
                    onClose={() => setLightboxImage(null)}
                />
            )}
        </div>
    );
}

import React, { useEffect } from "react";
import SiteGrid from "./SiteGrid";
import AttentionStrip from "./AttentionStrip";
import SiteStatusSummary from "./SiteStatusSummary";
import CspBrowserCheck from "./CspBrowserCheck";
import OpenProblems from "./OpenProblems";
import { isSiteStale, isWordPress } from "../utils/siteHelpers";
import { isCspCheckOffered, matchCspToSites, noticeSignature } from "../utils/cspBrowserStatus";
import { formatDate } from "../utils/formatDate";
import { useCspBrowserStatus } from "../hooks/useCspBrowserStatus";
import { useOpenProblems } from "../hooks/useOpenProblems";
import { useDismissedNotices } from "../hooks/useDismissedNotices";
import { HEALTH_CHECK_STALE_DAYS } from "../utils/siteStaleness";
import { describeFleet, selectFleetSites } from "../utils/fleetStatus";
import { useQueryListFilter } from "../hooks/useQueryListFilter";
import { navigate } from "../utils/navigation";

const VIEW_MODE_KEY = "wp_mgr_site_view_mode";
const CSP_NOTICE_ID = "csp-browser-check";
const VIEW_MODES = [
    { key: "details", label: "Details" },
    { key: "grid", label: "Full card" },
    { key: "compact", label: "Compact" },
];

const isViewMode = (key) => VIEW_MODES.some((mode) => mode.key === key);

function rememberedViewMode() {
    try {
        const stored = localStorage.getItem(VIEW_MODE_KEY);
        return isViewMode(stored) ? stored : "details";
    } catch {
        return "details";
    }
}

/**
 * Site Cards: counts, the stale and health filters, the view-mode switch and
 * the grid. Every one of them is in the address -- ?status=, ?updates=stale
 * and ?view= -- so a reload, Back from a site's page or a shared link shows
 * the same list (review 3.H). The view mode is also remembered as this
 * browser's default for an address that names none.
 */
export default function DashboardView({ sites, loading, onRefresh, onCheckStale, onRequestCheck }) {
    const [viewParam, setViewParam] = useQueryListFilter("view");
    const viewMode = isViewMode(viewParam[0]) ? viewParam[0] : rememberedViewMode();
    const setViewMode = (mode) => setViewParam([mode]);
    const [updatesFilter, setUpdatesFilter] = useQueryListFilter("updates");
    const staleOnly = updatesFilter.includes("stale");
    const onToggleStale = () => setUpdatesFilter(staleOnly ? [] : ["stale"]);
    const [healthFilter, applyHealthFilter] = useQueryListFilter("status");
    const csp = useCspBrowserStatus();
    const problems = useOpenProblems(sites);
    const notices = useDismissedNotices();
    const cspMatch = matchCspToSites(csp.status, sites);
    // A read failure is one notice a day, so dismissing it does not hide the next day's.
    const cspSignature = csp.failed ? `failed|${formatDate(new Date())}` : csp.status ? noticeSignature(csp.status) : null;
    const cspOffered = isCspCheckOffered(csp.status);
    const showCspNotice = cspOffered && cspSignature !== null && !notices.isDismissed(CSP_NOTICE_ID, cspSignature);
    const wordpressCount = sites.filter(isWordPress).length;

    useEffect(() => {
        try {
            localStorage.setItem(VIEW_MODE_KEY, viewMode);
        } catch {
            // A blocked store only costs remembering the choice.
        }
    }, [viewMode]);

    // Worst verdict first in every view: Compact and Full card used to keep
    // the registry's order, so the same sites moved when the view changed.
    const shown = selectFleetSites(staleOnly ? sites.filter(isSiteStale) : sites, {
        filter: healthFilter,
        sortWorstFirst: true,
    });

    return (
        <div id="dashboardView">
            <div className="page-title-section page-title-dashboard">
                <div>
                    <h2>Site Cards</h2>
                    {/* The kind split is only news once a WordPress site is registered again. */}
                    <div className="page-subtitle">
                        Which of your sites need attention, worst first: {describeFleet(sites)}
                        {wordpressCount > 0 && ` · ${wordpressCount} WordPress · ${sites.length - wordpressCount} static`}
                    </div>
                </div>
                <div className="page-title-actions">
                    <div className="view-toggle-group" role="group" aria-label="Site view mode">
                        {VIEW_MODES.map((option) => (
                            <button
                                key={option.key}
                                type="button"
                                className={`md-button ${viewMode === option.key ? "md-button-primary" : "md-button-outlined"}`}
                                aria-pressed={viewMode === option.key}
                                onClick={() => setViewMode(option.key)}
                            >
                                {option.label}
                            </button>
                        ))}
                    </div>
                    <button
                        type="button"
                        className="md-button md-button-tonal"
                        onClick={onCheckStale}
                        title={`Health-checks every site not checked in the last ${HEALTH_CHECK_STALE_DAYS} days`}
                    >
                        <span className="material-symbols-outlined" aria-hidden="true">fact_check</span> Check overdue sites
                    </button>
                    <button type="button" className="md-button md-button-tonal" onClick={onRefresh}>
                        <span className="material-symbols-outlined" aria-hidden="true">refresh</span> Refresh
                    </button>
                </div>
            </div>
            <div className="dashboard-status-row">
                <SiteStatusSummary sites={sites} staleOnly={staleOnly} onToggleStale={onToggleStale} />
                <AttentionStrip sites={sites} shownCount={shown.length} selected={healthFilter} onChange={applyHealthFilter} />
            </div>
            <OpenProblems report={problems.report} failed={problems.failed} />
            {showCspNotice && (
                <CspBrowserCheck
                    status={csp.status}
                    failed={csp.failed}
                    unmatched={loading ? [] : cspMatch.unmatched}
                    onDismiss={() => notices.dismiss(CSP_NOTICE_ID, cspSignature)}
                />
            )}
            <SiteGrid
                sites={shown}
                totalSites={sites.length}
                loading={loading}
                onClearFilters={() => {
                    applyHealthFilter([]);
                    setUpdatesFilter([]);
                }}
                viewMode={viewMode}
                cspBySite={cspMatch.bySite}
                showCsp={cspOffered}
                onViewDetails={(siteName) => navigate(`/site/${siteName}/details`)}
                onAddSiteClick={() => navigate("/manage-sites/add")}
                onRequestCheck={onRequestCheck}
            />
        </div>
    );
}

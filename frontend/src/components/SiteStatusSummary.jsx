import React from "react";
import { visibleLifecycleCounts } from "../utils/siteLifecycleSummary";
import { STALE_THRESHOLD_HOURS, isSiteStale } from "../utils/siteHelpers";

/**
 * The Site Cards summary chips: lifecycle counts that carry signal, and the
 * update-staleness filter toggle. The toggle stays while it is on, so a
 * narrowed list always shows its way out, and hides only when it would both
 * be off and match nothing.
 */
export default function SiteStatusSummary({ sites, staleOnly, onToggleStale }) {
    const counts = visibleLifecycleCounts(sites);
    const staleCount = (sites || []).filter(isSiteStale).length;
    const showStale = staleOnly || staleCount > 0;
    if (counts.length === 0 && !showStale) return null;

    return (
        <div className="dashboard-summary-chips" aria-label="Site status summary">
            {counts.map((c) => (
                <span key={c.status} className={`badge badge-${c.tone}`}>{c.status}: {c.count}</span>
            ))}
            {showStale && (
                <button
                    type="button"
                    className={`badge badge-clickable ${staleOnly ? "badge-stale-orange" : "badge-neutral"}`}
                    onClick={onToggleStale}
                    title={`Sites whose last update check was more than ${STALE_THRESHOLD_HOURS}h ago. Click to ${staleOnly ? "clear" : "apply"} this filter.`}
                    aria-pressed={staleOnly}
                >
                    <span className="material-symbols-outlined" aria-hidden="true">
                        {staleOnly ? "filter_alt" : "filter_alt_off"}
                    </span>
                    Stale (&gt;{STALE_THRESHOLD_HOURS}h): {staleCount}
                </button>
            )}
        </div>
    );
}

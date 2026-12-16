import React, { useMemo } from "react";
import FilterChips from "./filters/FilterChips";
import { FLEET_STATUS, STALE_FILTER, deriveFleetState, summariseFleet } from "../utils/fleetStatus";
import { HEALTH_CHECK_STALE_DAYS } from "../utils/siteStaleness";

// Only a non-zero problem is shown, coloured, and every count filters the list
// down to itself (the site and kind totals are already in the page subtitle). A summary you
// cannot act on is a row of tiles reporting the absence of problems.
// Moved here from the retired Fleet dashboard's strip.
const FILTERS = [
    { id: FLEET_STATUS.CRITICAL, key: "critical", label: "critical", tone: "danger" },
    { id: FLEET_STATUS.DEGRADED, key: "degraded", label: "degraded", tone: "warn" },
    { id: FLEET_STATUS.NOTICE, key: "notice", label: "notice", tone: "info" },
    { id: FLEET_STATUS.UNKNOWN, key: "unknown", label: "not checked", tone: "muted" },
    { id: STALE_FILTER, key: "stale", label: `stale (>${HEALTH_CHECK_STALE_DAYS}d)`, tone: "warn" },
];

/** The problem counts above Site Cards as toggle chips; `selected` is kept in ?status= by the caller. */
export default function AttentionStrip({ sites, shownCount, selected, onChange }) {
    const counts = useMemo(() => summariseFleet((sites || []).map(deriveFleetState)), [sites]);
    const options = FILTERS.map((f) => ({ id: f.id, label: f.label, count: counts[f.key], tone: f.tone }));
    const problems = options.filter((option) => option.count > 0 || selected.includes(option.id));

    // "All clear" about no sites is a claim about nothing: a first run shows no strip.
    if (!(sites || []).length) return null;

    return (
        <div className="fleet-strip" aria-label="Site health summary">
            <div className="fleet-strip-problems">
                {problems.length === 0 ? (
                    <span className="fleet-strip-allclear">
                        <span className="material-symbols-outlined" aria-hidden="true">check_circle</span>
                        all clear
                    </span>
                ) : problems.length === 1 && selected.length === 0 ? (
                    // FilterChips offers no single chip (it would filter to the
                    // whole problem list), which left this strip an empty bar.
                    <span className={`fleet-strip-single fleet-strip-single--${problems[0].tone}`}>
                        {problems[0].count} {problems[0].count === 1 ? "site" : "sites"}: {problems[0].label}
                    </span>
                ) : (
                    <FilterChips
                        label="Filter sites by health"
                        options={problems}
                        selected={selected}
                        onChange={onChange}
                        shownCount={shownCount}
                        totalCount={(sites || []).length}
                        noun="sites"
                    />
                )}
            </div>
        </div>
    );
}

import React, { useState, useEffect } from "react";
import api from "../../services/api";
import { formatDateTime } from "../../utils/formatDate";
import { ACTIVITY_LEVELS, countActivityLevels, filterActivity } from "../../utils/activityFilter";
import FilterChips from "../filters/FilterChips";
import { useQueryListFilter } from "../../hooks/useQueryListFilter";

const DEFAULT_LIMIT = 200;
const LEVEL_LABEL = { info: "info / success", warning: "warning", error: "error", process: "process" };
const LEVEL_TONE = { warning: "warn", error: "danger", info: "info", process: "muted" };
// app.log writes these three; "process" is an activity-history level only.
const SYSTEM_LEVELS = ["info", "warning", "error"];

const levelOptions = (levels, counts) => levels.map((level) => ({
    id: level, label: LEVEL_LABEL[level], tone: LEVEL_TONE[level], count: counts[level] ?? 0,
}));
const ACTIVITY_CLASS = {
    success: "log-entry-success",
    error: "log-entry-error",
    warning: "log-entry-warning",
    process: "log-entry-process",
};
const SYSTEM_CLASS = { ERROR: "system-log-item-error", WARNING: "system-log-item-warning" };

function ActivityList({ entries }) {
    if (entries.length === 0) {
        return <div className="log-empty-state">No activity logs match the selected filter criteria.</div>;
    }
    return (
        <div className="log-list">
            {entries.map((entry) => (
                <div key={entry.id || Math.random()} className={`log-item ${ACTIVITY_CLASS[entry.type] || "log-entry-info"}`}>
                    <div className="log-item-header">
                        <div className="log-entry-title">
                            <span className="log-entry-tag">{entry.type || "INFO"}</span>
                            {entry.title && <span className="log-entry-summary">{entry.title}</span>}
                        </div>
                        <span className="log-entry-time">{entry.timestamp ? formatDateTime(entry.timestamp) : "N/A"}</span>
                    </div>
                    <div className="log-entry-message">{entry.message}</div>
                    {entry.details && <pre className="log-item-details">{entry.details}</pre>}
                </div>
            ))}
        </div>
    );
}

/**
 * A failed read says so, with Retry, rather than looking like an empty log;
 * a log not written yet says that rather than "nothing matches" (review 2.K).
 */
function SystemLogList({ entries, loading, loadError, logFileFound, onRetry }) {
    if (loading) return <div className="log-empty-state">Loading system logs...</div>;
    if (loadError) {
        return (
            <div className="log-empty-state" role="alert">
                <p>The system log could not be read: {loadError}</p>
                <button type="button" className="md-button md-button-outlined" onClick={onRetry}>Retry</button>
            </div>
        );
    }
    if (!logFileFound) return <div className="log-empty-state">The backend has not written a log this month yet.</div>;
    if (entries.length === 0) return <div className="log-empty-state">No system log entries found matching criteria.</div>;
    return (
        <div className="log-list system-log-list">
            {entries.map((entry, index) => (
                <div key={index} className={`system-log-item ${SYSTEM_CLASS[entry.level] || "system-log-item-normal"}`}>
                    <span className="system-log-time">{entry.timestamp ? formatDateTime(entry.timestamp) : "N/A"}</span>
                    <span className="system-log-level">{entry.level}</span>
                    <span className="system-log-message">{entry.message}</span>
                </div>
            ))}
        </div>
    );
}

/**
 * This browser's activity history (the status banners' own record) and the
 * backend's app.log, behind one search and level filter.
 */
export default function AdminLogsTab({ activityHistory, onClearActivity, confirm }) {
    const [source, setSource] = useState("activity");
    const [query, setQuery] = useState("");
    const [levels, setLevels] = useQueryListFilter("level");
    // The system log is asked only for levels app.log writes, so a pressed
    // "process" chip from the activity view does not empty it.
    const systemLevels = levels.filter((lvl) => SYSTEM_LEVELS.includes(lvl));
    const levelParam = systemLevels.join(",");
    const [limit, setLimit] = useState(DEFAULT_LIMIT);
    const [systemEntries, setSystemEntries] = useState([]);
    const [systemCounts, setSystemCounts] = useState({});
    const [loading, setLoading] = useState(false);
    const [loadError, setLoadError] = useState(null);
    const [logFileFound, setLogFileFound] = useState(true);
    const activityShown = filterActivity(activityHistory, levels, query);

    const loadSystemLogs = async (filters = { limit, level: levelParam, query }) => {
        setLoading(true);
        setLoadError(null);
        try {
            const data = await api.getSystemLogs(filters.limit, filters.level, filters.query);
            setLogFileFound(Boolean(data.log_file_found));
            setSystemEntries(data.log_file_found ? data.entries || [] : []);
            // The backend counts by its own upper-case level names.
            const counts = data.level_counts || {};
            setSystemCounts(Object.fromEntries(SYSTEM_LEVELS.map((lvl) => [lvl, counts[lvl.toUpperCase()] ?? 0])));
        } catch (error) {
            console.error("Failed to load logs:", error);
            setLoadError(error.message || "the backend did not say why.");
            setSystemEntries([]);
            setSystemCounts({});
        } finally {
            setLoading(false);
        }
    };

    // On opening the tab and whenever the pressed levels change, as before.
    useEffect(() => {
        loadSystemLogs();
    }, [levelParam]);

    const resetSystemFilters = () => {
        setQuery("");
        setLevels([]);
        setLimit(DEFAULT_LIMIT);
        loadSystemLogs({ limit: DEFAULT_LIMIT, level: "", query: "" });
    };

    const clearActivity = async () => {
        const ok = await confirm({
            title: "Clear activity history?",
            message: "All locally recorded activity entries will be removed from this browser.",
            confirmLabel: "Clear history",
            destructive: true,
        });
        if (ok) onClearActivity();
    };

    return (
        <div className="md-card admin-log-card">
            <div className="admin-log-header">
                <div>
                    <h3>System Activity & Event Logs</h3>
                    <span className="admin-log-subtitle">
                        View recorded system activities, status updates, process start/end indicators, and backend system logs.
                    </span>
                </div>
                <div className="admin-log-toggle-group view-toggle-group" role="group" aria-label="Log source">
                    <button
                        type="button"
                        className={`md-button ${source === "activity" ? "md-button-primary" : "md-button-outlined"}`}
                        onClick={() => setSource("activity")}
                    >
                        <span className="material-symbols-outlined">history</span> Activity History ({activityHistory.length})
                    </button>
                    <button
                        type="button"
                        className={`md-button ${source === "system" ? "md-button-primary" : "md-button-outlined"}`}
                        onClick={() => {
                            setSource("system");
                            loadSystemLogs();
                        }}
                    >
                        <span className="material-symbols-outlined">terminal</span> System Log File
                    </button>
                </div>
            </div>

            <form onSubmit={(e) => { e.preventDefault(); if (source === "system") loadSystemLogs(); }} className="log-filter-panel">
                <div className="log-filter-group log-filter-search">
                    <label htmlFor="logsSearch">Search Filter</label>
                    <input
                        id="logsSearch"
                        type="text"
                        className="form-control form-control-wide"
                        placeholder="Filter activity history or search terms..."
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                    />
                </div>

                {(source !== "activity" || activityHistory.length > 0) && (
                <div className="log-filter-group log-filter-levels">
                    <span className="log-filter-label">Log level</span>
                    {source === "activity" ? (
                        <FilterChips
                            label="Filter by log level"
                            options={levelOptions(ACTIVITY_LEVELS, countActivityLevels(activityHistory, query))}
                            selected={levels}
                            onChange={setLevels}
                            shownCount={activityShown.length}
                            totalCount={activityHistory.length}
                            noun="entries"
                        />
                    ) : (
                        <FilterChips
                            label="Filter by log level"
                            options={levelOptions(SYSTEM_LEVELS, systemCounts)}
                            selected={systemLevels}
                            onChange={setLevels}
                        />
                    )}
                </div>
                )}

                {source === "system" && (
                    <div className="log-filter-group log-filter-limit">
                        <label htmlFor="logsLimit">Limit</label>
                        <input
                            id="logsLimit"
                            type="number"
                            className="form-control form-control-short"
                            min="10"
                            max="1000"
                            value={limit}
                            onChange={(e) => setLimit(parseInt(e.target.value) || DEFAULT_LIMIT)}
                        />
                    </div>
                )}

                <div className="log-filter-actions">
                    {source === "system" ? (
                        <>
                            <button type="submit" className="md-button md-button-primary" disabled={loading}>
                                <span className="material-symbols-outlined">search</span> Fetch Logs
                            </button>
                            <button type="button" className="md-button md-button-outlined" onClick={resetSystemFilters} disabled={loading}>
                                Reset
                            </button>
                        </>
                    ) : (
                        <>
                            <button
                                type="button"
                                className="md-button md-button-outlined"
                                onClick={() => {
                                    setQuery("");
                                    setLevels([]);
                                }}
                            >
                                Reset Filters
                            </button>
                            {activityHistory.length > 0 && (
                                <button type="button" className="md-button md-button-tonal md-button-destructive" onClick={clearActivity}>
                                    Clear Activity Logs
                                </button>
                            )}
                        </>
                    )}
                </div>
            </form>

            {source === "activity" && <ActivityList entries={activityShown} />}
            {source === "system" && <SystemLogList
                entries={systemEntries}
                loading={loading}
                loadError={loadError}
                logFileFound={logFileFound}
                onRetry={() => loadSystemLogs()}
            />}
        </div>
    );
}

import React, { useState, useEffect } from "react";
import StatusBanner from "./StatusBanner";
import { PHONE_MEDIA_QUERY, useMediaQuery } from "../hooks/useMediaQuery";
import { useStaleBackendWarning } from "../hooks/useStaleBackendWarning";

export default function TopStatusContainer({ onActivityLogged }) {
    // A backend older than its code posts its own banner here (see the hook).
    useStaleBackendWarning();
    const isPhone = useMediaQuery(PHONE_MEDIA_QUERY);
    const [statusList, setStatusList] = useState([]);
    const [expandedIds, setExpandedIds] = useState(new Set());
    // A banner's action button runs while its own banner is still showing --
    // this tracks which ones are mid-flight so the button can disable and
    // relabel itself rather than firing twice on a double click.
    const [busyActionIds, setBusyActionIds] = useState(new Set());

    // Errors and warnings stay until dismissed; routine success/info banners
    // expire on their own. Previously every event was sticky, so loading a
    // dashboard of N sites left a wall of "Health check complete for ..."
    // banners above the content that had to be cleared by hand.
    const AUTO_DISMISS_MS = 8000;

    useEffect(() => {
        const timers = new Set();

        const handleStatusEvent = (e) => {
            const item = e.detail;
            if (!item || !item.message) return;

            // Notify parent / activity logger if callback provided
            if (onActivityLogged) {
                onActivityLogged(item);
            }

            // Add to top status list (latest on top). Deduped by title+message,
            // not just id: showToast stamps a fresh random id on every call, so
            // a caller that fires twice in quick succession (loadSites() runs
            // from several places, and React's StrictMode double-invokes mount
            // effects in dev) produced two visually identical banners stacked
            // on top of each other instead of one.
            setStatusList((prev) => [
                item,
                ...prev.filter((i) => i.id !== item.id && !(i.title === item.title && i.message === item.message)),
            ]);

            const isTransient = item.type === "success" || item.type === "info" || item.type === "process";
            if (isTransient && !item.details) {
                const timer = setTimeout(() => {
                    timers.delete(timer);
                    setStatusList((prev) => prev.filter((i) => i.id !== item.id));
                }, AUTO_DISMISS_MS);
                timers.add(timer);
            }
        };

        window.addEventListener("app-toast", handleStatusEvent);
        return () => {
            window.removeEventListener("app-toast", handleStatusEvent);
            timers.forEach(clearTimeout);
            timers.clear();
        };
    }, [onActivityLogged]);

    const handleDismiss = (id) => {
        setStatusList((prev) => prev.filter((item) => item.id !== id));
        setExpandedIds((prev) => {
            const next = new Set(prev);
            next.delete(id);
            return next;
        });
    };

    const handleClearAll = () => {
        setStatusList([]);
        setExpandedIds(new Set());
    };

    const runAction = async (item) => {
        if (!item.action || busyActionIds.has(item.id)) return;
        setBusyActionIds((prev) => new Set(prev).add(item.id));
        try {
            await item.action.onClick();
            // The fix ran; the banner named a problem that no longer applies.
            // Its own onClick is responsible for reporting the outcome (a
            // fresh success/error toast), same as every other action button
            // in this app.
            handleDismiss(item.id);
        } finally {
            setBusyActionIds((prev) => {
                const next = new Set(prev);
                next.delete(item.id);
                return next;
            });
        }
    };

    const toggleExpand = (id) => {
        setExpandedIds((prev) => {
            const next = new Set(prev);
            if (next.has(id)) {
                next.delete(id);
            } else {
                next.add(id);
            }
            return next;
        });
    };

    if (statusList.length === 0) return null;

    return (
        <div className="top-status-container" id="topStatusContainer">
            <div className="top-status-header">
                <div className="top-status-title">
                    <span className="material-symbols-outlined top-status-title-icon">notifications_active</span>
                    System Status & Notifications ({statusList.length})
                </div>
                {statusList.length > 1 && (
                    <button
                        className="md-button md-button-tonal top-status-clear"
                        onClick={handleClearAll}
                    >
                        Dismiss All
                    </button>
                )}
            </div>

            <div className="top-status-list">
                {statusList.map((item) => (
                    <StatusBanner
                        key={item.id}
                        item={item}
                        isExpanded={expandedIds.has(item.id)}
                        compact={isPhone}
                        isBusy={busyActionIds.has(item.id)}
                        onToggle={() => toggleExpand(item.id)}
                        onDismiss={() => handleDismiss(item.id)}
                        onAction={() => runAction(item)}
                    />
                ))}
            </div>
        </div>
    );
}

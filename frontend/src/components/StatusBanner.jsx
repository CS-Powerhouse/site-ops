import React from "react";
import { formatTime } from "../utils/formatDate";

const TRUNCATE_AT = 120;

// Only the border colour is inline (it varies per banner and has no fixed set
// of classes worth naming). The status tint itself is a CSS class
// (top-status-banner--<type>) rendered as a background *image* rather than
// background-color, so the alternating-row background-color can still show
// through underneath it -- an inline backgroundColor would always win.
const BORDER_BY_TYPE = {
    success: "var(--md-sys-color-success)",
    error: "var(--md-sys-color-error)",
    warning: "var(--md-sys-color-warning)",
    process: "var(--md-sys-color-primary)",
    // A notice: the one calm info blue (D5A), not the faint outline it fell back to.
    info: "var(--md-sys-color-info)",
};
const ICON_BY_TYPE = { success: "check_circle", error: "error", warning: "warning", process: "sync" };

/**
 * One notification in the status area. `compact` (phone width) shows a
 * collapsed banner as a single tappable line -- icon, title, time, close --
 * so three notifications no longer take most of a phone screen before the
 * page itself starts; tapping it opens the full banner.
 */
export default function StatusBanner({ item, isExpanded, compact, isBusy, onToggle, onDismiss, onAction }) {
    const type = item.type || "default";
    const isTruncatable = Boolean(item.message && item.message.length > TRUNCATE_AT);
    // Truncation and expandability are separate: a short message that carries
    // details still needs a toggle, but must not get a trailing ellipsis.
    const isExpandable = compact || isTruncatable || Boolean(item.details);
    const displayMsg = isTruncatable && !isExpanded ? `${item.message.substring(0, TRUNCATE_AT)}...` : item.message;
    const icon = <span className="material-symbols-outlined top-status-banner-icon">{ICON_BY_TYPE[item.type] || "info"}</span>;

    return (
        <div
            className={`top-status-banner top-status-banner--${type}`}
            style={{ borderColor: BORDER_BY_TYPE[item.type] || "var(--md-sys-color-outline-variant)" }}
        >
            <div className="top-status-banner-row">
                {compact && !isExpanded ? (
                    <button type="button" className="top-status-banner-peek" aria-expanded="false" onClick={onToggle}>
                        {icon}
                        <span className="top-status-banner-peek-text">{item.title || item.message}</span>
                        <span className="material-symbols-outlined top-status-banner-toggle-icon" aria-hidden="true">expand_more</span>
                    </button>
                ) : (
                    <div className="top-status-banner-summary">
                        {icon}
                        <div className="top-status-banner-body">
                            {item.title && <div className="top-status-banner-title">{item.title}</div>}
                            <div className="top-status-banner-text">{displayMsg}</div>

                            {item.action && (
                                <button
                                    type="button"
                                    onClick={onAction}
                                    disabled={isBusy}
                                    className="md-button md-button-primary md-button-sm top-status-banner-action"
                                >
                                    <span className={`material-symbols-outlined ${isBusy ? "spin-icon" : ""}`}>
                                        {isBusy ? "progress_activity" : "play_circle"}
                                    </span>
                                    {isBusy ? (item.action.busyLabel || "Working…") : item.action.label}
                                </button>
                            )}

                            {isExpanded && item.details && (
                                <pre className="top-status-banner-details">{item.details}</pre>
                            )}

                            {isExpandable && (
                                <button type="button" onClick={onToggle} className="top-status-banner-toggle" aria-expanded={isExpanded}>
                                    <span className="material-symbols-outlined top-status-banner-toggle-icon">
                                        {isExpanded ? "expand_less" : "expand_more"}
                                    </span>
                                    {isExpanded ? "Hide Details" : "View Full Details"}
                                </button>
                            )}
                        </div>
                    </div>
                )}

                <div className="top-status-banner-meta">
                    <span className="top-status-banner-time">{formatTime(item.timestamp || Date.now())}</span>
                    <button type="button" onClick={onDismiss} title="Dismiss notification" className="top-status-banner-close">
                        <span className="material-symbols-outlined top-status-banner-close-icon">close</span>
                    </button>
                </div>
            </div>
        </div>
    );
}

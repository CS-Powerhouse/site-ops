import React, { useState, useCallback } from "react";
import api from "../../services/api";
import { ConsoleErrorCard } from "./ConsoleErrorCard";

export function ConsoleErrorsSection({ errors, siteName, onErrorsChanged }) {
    const [ignoredOpen, setIgnoredOpen] = useState(false);
    const [bulkBusy, setBulkBusy] = useState(false);
    const [bulkError, setBulkError] = useState(null);

    const activeErrors = errors.filter((e) => e.severity !== "ignored");
    const ignoredErrors = errors.filter((e) => e.severity === "ignored");
    const unacceptedActive = activeErrors.filter(
        (e) => e.suppression_source !== "acknowledged" && e.suppression_source !== "global"
    );
    const criticalCount = activeErrors.filter((e) => e.severity === "critical").length;
    const warningCount = activeErrors.filter((e) => e.severity === "warning").length;

    const markAcknowledged = (e, reason) => ({
        ...e,
        // Remembered so Unaccept can put back what it was. It used to reset
        // every error to "critical", promoting a warning on the way back.
        previous_severity: e.severity,
        severity: "ignored",
        suppression_source: "acknowledged",
        suppression_reason: reason || "Acknowledged by operator",
        acknowledged_at: new Date().toISOString(),
    });

    const handleAcknowledged = useCallback((fingerprint, reason) => {
        onErrorsChanged((prev) =>
            prev.map((e) => (e.fingerprint === fingerprint ? markAcknowledged(e, reason) : e))
        );
    }, [onErrorsChanged]);

    const handleUnacknowledged = useCallback((fingerprint) => {
        onErrorsChanged((prev) =>
            prev.map((e) =>
                e.fingerprint === fingerprint
                    ? {
                          ...e,
                          // An error that arrived already acknowledged has no
                          // remembered severity; "critical" is what it was
                          // before this change, and the next check re-classifies it.
                          severity: e.previous_severity || "critical",
                          previous_severity: undefined,
                          suppression_source: undefined,
                          suppression_reason: undefined,
                          acknowledged_at: undefined,
                      }
                    : e
            )
        );
    }, [onErrorsChanged]);

    const handleAcknowledgeAll = useCallback(async () => {
        setBulkBusy(true);
        setBulkError(null);
        // One at a time, and only the ones the server actually accepted are
        // marked: the old loop stopped at the first failure with no message and
        // left the list claiming nothing had been accepted, even though some had.
        const accepted = new Set();
        let failure = null;
        for (const err of unacceptedActive) {
            try {
                await api.acknowledgeConsoleError(siteName, err.fingerprint, "Bulk accepted");
                accepted.add(err.fingerprint);
            } catch (e) {
                failure = e;
                break;
            }
        }
        if (accepted.size > 0) {
            onErrorsChanged((prev) =>
                prev.map((e) => (accepted.has(e.fingerprint) ? markAcknowledged(e, "Bulk accepted") : e))
            );
        }
        if (failure) {
            setBulkError(
                `Accepted ${accepted.size} of ${unacceptedActive.length}; stopped at a failure: ${failure.message}`
            );
        }
        setBulkBusy(false);
    }, [siteName, unacceptedActive, onErrorsChanged]);

    if (errors.length === 0) {
        return (
            <div className="hcd-empty-success">
                <span className="material-symbols-outlined" aria-hidden="true">check_circle</span>
                <span>No console errors found.</span>
            </div>
        );
    }

    return (
        <div className="hcd-col hcd-gap-xl">
            <div className="hcd-row hcd-justify-between hcd-wrap hcd-gap-sm">
                <div className="hcd-row hcd-gap-md hcd-wrap">
                    {criticalCount > 0 && (
                        <span className="hcd-count hcd-count--critical">{criticalCount} critical</span>
                    )}
                    {warningCount > 0 && (
                        <span className="hcd-count hcd-count--warning">{warningCount} warning</span>
                    )}
                    {ignoredErrors.length > 0 && (
                        <span className="hcd-count hcd-count--ignored">{ignoredErrors.length} ignored</span>
                    )}
                </div>
                {unacceptedActive.length > 1 && (
                    <button
                        type="button"
                        className="md-button md-button-tonal hcd-btn-sm"
                        onClick={handleAcknowledgeAll}
                        disabled={bulkBusy}
                        title="Accept all — errors still shown but won't block health checks"
                    >
                        {bulkBusy ? "Accepting…" : `Accept all ${unacceptedActive.length} active errors`}
                    </button>
                )}
            </div>
            {bulkError && (
                <div className="hcd-error-card__local-error" role="alert">
                    {bulkError}
                </div>
            )}

            {activeErrors.length > 0 && (
                <div className="hcd-col hcd-gap-md">
                    {activeErrors.map((err) => (
                        <ConsoleErrorCard
                            key={err.fingerprint || err.text}
                            error={err}
                            siteName={siteName}
                            onAcknowledged={handleAcknowledged}
                            onUnacknowledged={handleUnacknowledged}
                        />
                    ))}
                </div>
            )}

            {ignoredErrors.length > 0 && (
                <div>
                    <button
                        type="button"
                        onClick={() => setIgnoredOpen((o) => !o)}
                        className={`hcd-ignored-toggle ${ignoredOpen ? "hcd-ignored-toggle--open" : ""}`}
                        aria-expanded={ignoredOpen}
                    >
                        <span
                            className={`material-symbols-outlined hcd-ignored-toggle__icon ${ignoredOpen ? "hcd-ignored-toggle__icon--open" : ""}`}
                            aria-hidden="true"
                        >
                            chevron_right
                        </span>
                        {ignoredOpen ? "Hide" : "Show"} {ignoredErrors.length} ignored error{ignoredErrors.length > 1 ? "s" : ""}
                    </button>
                    {ignoredOpen && (
                        <div className="hcd-col hcd-gap-md">
                            {ignoredErrors.map((err) => (
                                <ConsoleErrorCard
                                    key={err.fingerprint || err.text}
                                    error={err}
                                    siteName={siteName}
                                    onAcknowledged={handleAcknowledged}
                                    onUnacknowledged={handleUnacknowledged}
                                />
                            ))}
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}

import React from "react";
import { formatDate } from "../../utils/formatDate";

export function SuppressionLabel({ error }) {
    if (error.suppression_source === "global") {
        return (
            <span className="hcd-suppression-label">
                🤖 Auto-suppressed: {error.suppression_reason}
            </span>
        );
    }
    if (error.suppression_source === "acknowledged") {
        const date = formatDate(error.acknowledged_at);
        return (
            <span className="hcd-suppression-label">
                ✅ Accepted{date ? ` on ${date}` : ""}: {error.suppression_reason}
            </span>
        );
    }
    return null;
}

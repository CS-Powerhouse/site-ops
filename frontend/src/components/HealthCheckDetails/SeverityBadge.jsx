import React from "react";
import { Badge } from "../Badge";

export function SeverityBadge({ severity }) {
    const tone = severity === "critical" ? "error" : severity === "warning" ? "warning" : "neutral";
    return (
        <Badge variant="solid" size="xs" tone={tone}>
            {severity}
        </Badge>
    );
}

import { useCallback, useState } from "react";

const STORAGE_KEY = "site_ops_dismissed_notices";

function readDismissed() {
    try {
        const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
        return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
    } catch {
        // A blocked or corrupt store only means dismissed notices show again.
        return {};
    }
}

function writeDismissed(dismissed) {
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(dismissed));
    } catch {
        // A blocked store only costs remembering the dismissal past this page.
    }
}

/**
 * Which dashboard notices this browser has dismissed, remembered across
 * visits. A notice is dismissed by its id together with its signature (what
 * it currently says); when the signature changes -- a new run, a new verdict --
 * it is a new notice and shows again.
 */
export function useDismissedNotices() {
    const [dismissed, setDismissed] = useState(readDismissed);

    const isDismissed = useCallback((id, signature) => dismissed[id] === signature, [dismissed]);

    const dismiss = useCallback((id, signature) => {
        setDismissed((prev) => {
            const next = { ...prev, [id]: signature };
            writeDismissed(next);
            return next;
        });
    }, []);

    return { isDismissed, dismiss };
}

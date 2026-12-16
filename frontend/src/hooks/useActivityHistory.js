import { useState } from "react";

const STORAGE_KEY = "wp_mgr_activity_history";
const MAX_ENTRIES = 500;

function readStored() {
    try {
        const saved = localStorage.getItem(STORAGE_KEY);
        return saved ? JSON.parse(saved) : [];
    } catch {
        return [];
    }
}

/**
 * The status banners' record of what happened, newest first, kept in this
 * browser only (up to 500 entries). The admin Logs tab shows and clears it.
 */
export function useActivityHistory() {
    const [history, setHistory] = useState(readStored);

    const record = (eventItem) => {
        setHistory((prev) => {
            const updated = [eventItem, ...prev.slice(0, MAX_ENTRIES - 1)];
            try {
                localStorage.setItem(STORAGE_KEY, JSON.stringify(updated));
            } catch {
                // A full or blocked store only costs the history surviving a reload.
            }
            return updated;
        });
    };

    const clear = () => {
        setHistory([]);
        try {
            localStorage.removeItem(STORAGE_KEY);
        } catch {
            // As above.
        }
    };

    return { history, record, clear };
}

import { useEffect, useRef } from "react";
import api from "../services/api";
import { showToast } from "../services/toast";

// The backend re-reads its checkout's commit at most once a minute
// (src/api/running_code.py), so polling faster than that learns nothing.
export const STALE_BACKEND_POLL_MS = 5 * 60 * 1000;

/**
 * The banner for a backend running older code than its checkout, or null when
 * there is nothing to say. A backend left running across a commit fails in
 * ways that look like bad data -- on 2026-09-27 it showed no sites at all --
 * so the banner names the cause and the one command that clears it.
 */
export function staleBackendNotice(runningCode) {
    if (runningCode?.freshness !== "stale") return null;
    const loaded = runningCode.loaded_commit.slice(0, 7);
    const checkout = runningCode.checkout_commit.slice(0, 7);
    return {
        key: `${runningCode.loaded_commit}->${runningCode.checkout_commit}`,
        message: `This backend is still running commit ${loaded}, but the code is now at ${checkout}. Anything changed since may misbehave until it is restarted.`,
        options: {
            title: "Backend is running older code",
            details: `Restart it from Windows cmd:\n${runningCode.restart_command}`,
        },
    };
}

/** Warns once per backend/checkout pair when the backend falls behind its code. */
export function useStaleBackendWarning() {
    const warnedKey = useRef(null);

    useEffect(() => {
        const check = async () => {
            if (!api.hasToken()) return;
            let status;
            try {
                status = await api.getSystemStatus();
            } catch (error) {
                // The status call failing is its own, louder problem; this
                // banner only speaks when the backend answered.
                console.debug("Stale-backend check could not read system status:", error);
                return;
            }
            const notice = staleBackendNotice(status?.running_code);
            if (!notice || notice.key === warnedKey.current) return;
            warnedKey.current = notice.key;
            showToast(notice.message, "warning", notice.options);
        };

        check();
        const timer = setInterval(check, STALE_BACKEND_POLL_MS);
        return () => clearInterval(timer);
    }, []);
}

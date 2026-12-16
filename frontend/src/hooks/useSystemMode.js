import { useEffect, useState } from "react";
import api from "../services/api";

/** Until the backend answers: the full app, and the design-system page not yet known. */
const UNKNOWN = Object.freeze({ appMode: "full", designSystemPage: null });

/**
 * What this backend process shows, asked once signed in: `appMode` ("full", or
 * "health-dashboard" for the standalone dashboard, which has no navigation) and
 * `designSystemPage`, the DESIGN_SYSTEM_PAGE switch (true or false, null until
 * the backend has said). While it is null neither the page nor its entry in
 * Admin Settings is shown, so a switched-off page never appears even briefly.
 */
export function useSystemMode(isAuthenticated) {
    const [state, setState] = useState(UNKNOWN);

    useEffect(() => {
        if (!isAuthenticated) return undefined;
        let live = true;
        api.getSystemMode()
            .then((data) => {
                if (!live) return;
                setState({ appMode: data?.mode || "full", designSystemPage: data?.design_system_page ?? null });
            })
            .catch((error) => console.debug("Failed to load app mode:", error));
        return () => {
            live = false;
        };
    }, [isAuthenticated]);

    return state;
}

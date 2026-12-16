import { useEffect, useState } from "react";
import api from "../services/api";

/**
 * The deploy tool's weekly CSP browser check, read once per mount. `failed` is
 * true when the status could not be read at all, which the notice says rather
 * than showing nothing: a check nobody can see is not an all-clear.
 */
export function useCspBrowserStatus() {
    const [status, setStatus] = useState(null);
    const [failed, setFailed] = useState(false);

    useEffect(() => {
        let live = true;
        api.getCspBrowserStatus()
            .then((data) => live && setStatus(data))
            .catch(() => live && setFailed(true));
        return () => {
            live = false;
        };
    }, []);

    return { status, failed };
}

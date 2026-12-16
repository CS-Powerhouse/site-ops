import { useCallback, useEffect, useState } from "react";
import { readQueryList, withQueryList } from "../utils/queryFilter";

/**
 * [selected, setSelected]: a toggle-chip filter's selection, kept in `?<param>=`
 * (utils/queryFilter.js says why) and read back on load and on back/forward.
 */
export function useQueryListFilter(param) {
    const [selected, setSelectedState] = useState(() => readQueryList(param));

    useEffect(() => {
        const onPop = () => setSelectedState(readQueryList(param));
        window.addEventListener("popstate", onPop);
        return () => window.removeEventListener("popstate", onPop);
    }, [param]);

    const setSelected = useCallback((next) => {
        const search = withQueryList(window.location.search, param, next);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${search}${window.location.hash}`);
        setSelectedState(next);
    }, [param]);

    return [selected, setSelected];
}

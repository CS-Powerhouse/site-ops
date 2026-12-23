import { useRef, useState } from "react";
import api from "../../services/api";

const NO_FILTERS = Object.freeze({ kind: "", outcome: "", since: "" });
const LIMIT = 100;

const isUnfiltered = (filters) => !filters.kind && !filters.outcome && !filters.since;

/** The kinds a whole record holds; null when it was not all read, so none can be ruled out. */
function kindsInWholeRecord(answer) {
    if (answer?.state !== "ok" || answer.total > answer.shown) return null;
    return [...new Set(answer.rows.map((row) => row.kind))].sort();
}

/**
 * A site's outbound mail record (the Mail tab): the newest messages, masked, or one exact address looked up with a reason.
 * A lookup is its own POST request, so the address never sits in a URL, and the backend logs it; nothing here keeps an
 * address whole beyond the answer shown. Only the newest question's answer is shown: an older one that arrives late, or one
 * for the site the page has just left, is dropped.
 */
export function useSiteMail(siteName) {
    const [filters, setFilters] = useState(NO_FILTERS);
    const [result, setResult] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState("");
    const [shownSite, setShownSite] = useState(siteName);
    const [seenKinds, setSeenKinds] = useState(null);
    const latest = useRef(0);

    const reset = () => {
        latest.current += 1;
        setResult(null);
        setError("");
        setLoading(false);
        setFilters(NO_FILTERS);
        setSeenKinds(null);
    };

    // The page stays mounted when only the site changes. Reset while rendering, not in an effect, so the Mail tab that
    // mounts for the new site reads it with no filters, and the old site's messages are never shown under the new name.
    if (shownSite !== siteName) {
        setShownSite(siteName);
        reset();
    }

    const run = async (ask, onAccepted) => {
        const request = ++latest.current;
        setLoading(true);
        setError("");
        try {
            const answer = await ask();
            if (request !== latest.current) return;
            setResult(answer);
            onAccepted?.(answer);
        } catch (failure) {
            if (request !== latest.current) return;
            setResult(null);
            setError(failure.message);
        } finally {
            if (request === latest.current) setLoading(false);
        }
    };

    /** The newest messages under the filters (masked). */
    const load = (next = filters) => run(
        () => api.getSiteMail(siteName, { ...next, limit: LIMIT }),
        (answer) => isUnfiltered(next) && setSeenKinds(kindsInWholeRecord(answer)),
    );
    /** A chip pressed or released: it takes effect at once. */
    const choose = (change) => {
        const next = { ...filters, ...change };
        setFilters(next);
        return load(next);
    };
    /** What one exact address was mailed; `reveal` shows that address whole. */
    const lookup = ({ to, reason, reveal }) => run(() => api.lookupSiteMail(siteName, { ...filters, to, reason, reveal, limit: LIMIT }));

    /** The kinds worth a chip, or null when the record may hold more than was read. */
    const kindsOffered = seenKinds && (filters.kind && !seenKinds.includes(filters.kind) ? [...seenKinds, filters.kind] : seenKinds);

    return { filters, setFilters, choose, kindsOffered, result, loading, error, load, lookup, reset };
}

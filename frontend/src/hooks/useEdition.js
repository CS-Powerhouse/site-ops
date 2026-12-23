import { useEffect, useState } from "react";
import api from "../services/api";

/** What is offered until the backend answers, and if it never does: static sites only. */
const STATIC_ONLY = Object.freeze({ edition: null, site_kinds: ["static"], process_view: null });

// One request per page load: the edition cannot change while the backend runs.
let pending = null;

function loadEdition() {
    // A failure is answered for this mount but not kept: the next mount asks
    // again, so one dropped request no longer hides WordPress until a reload.
    pending ??= api.getEdition().catch(() => {
        pending = null;
        return STATIC_ONLY;
    });
    return pending;
}

/** For a test: forget the cached answer so the next mount asks again. */
export function resetEditionCache() {
    pending = null;
}

/**
 * Which edition the backend is and the kinds of site it offers, default first.
 * `loaded` is false until it has answered. Until then, and when it cannot be
 * read, only static sites are offered, so the public edition never shows a
 * WordPress choice even for a moment (D42A); the estate shows its WordPress
 * parts once the answer arrives.
 */
export function useEdition() {
    const [state, setState] = useState({ ...STATIC_ONLY, loaded: false });

    useEffect(() => {
        let live = true;
        loadEdition().then((data) => live && setState({ ...STATIC_ONLY, ...data, loaded: true }));
        return () => {
            live = false;
        };
    }, []);

    return { ...state, offersWordPress: state.site_kinds.includes("wordpress") };
}

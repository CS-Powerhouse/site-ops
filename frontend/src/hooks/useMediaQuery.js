import { useEffect, useState } from "react";

// The phone breakpoint index.scss uses for its `max-width: 640px` rules --
// one place for JS that has to agree with that CSS.
export const PHONE_MEDIA_QUERY = "(max-width: 640px)";

const matches = (query) => Boolean(window.matchMedia?.(query).matches);

/** Whether a CSS media query currently matches, kept live as the viewport changes. */
export function useMediaQuery(query) {
    const [isMatch, setIsMatch] = useState(() => matches(query));

    useEffect(() => {
        const list = window.matchMedia?.(query);
        if (!list) return undefined;
        const handleChange = () => setIsMatch(list.matches);
        handleChange();
        list.addEventListener("change", handleChange);
        return () => list.removeEventListener("change", handleChange);
    }, [query]);

    return isMatch;
}

// Theme state, kept out of the component so main.jsx can apply the stored
// choice before the first render without importing a component (which would
// also cost that component its Fast Refresh).

export const THEME_STORAGE_KEY = "site_ops_theme";

// Three states, not two. "System" is the default and *removes* the attribute
// rather than storing a resolved value, so a machine that switches theme at
// sunset is still followed. A two-way switch would have to write one of the two
// values at first click and would strand anyone who wanted the OS to decide
// again.
export const THEME_ORDER = ["system", "light", "dark"];

export function readTheme() {
    try {
        const stored = localStorage.getItem(THEME_STORAGE_KEY);
        return THEME_ORDER.includes(stored) ? stored : "system";
    } catch {
        // A browser refusing site data is a reason to render, not to fail.
        return "system";
    }
}

export function storeTheme(theme) {
    try {
        if (theme === "system") {
            localStorage.removeItem(THEME_STORAGE_KEY);
        } else {
            localStorage.setItem(THEME_STORAGE_KEY, theme);
        }
    } catch {
        // The theme still applies for this session; it just will not persist.
    }
}

export function applyTheme(theme) {
    const root = document.documentElement;
    if (theme === "system") {
        root.removeAttribute("data-theme");
    } else {
        root.setAttribute("data-theme", theme);
    }
}

/** Apply the stored choice before first paint, so a chosen theme never flashes
 *  the other one on load. */
export function initTheme() {
    applyTheme(readTheme());
}

export const nextTheme = (theme) =>
    THEME_ORDER[(THEME_ORDER.indexOf(theme) + 1) % THEME_ORDER.length];

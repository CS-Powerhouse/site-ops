import React, { useCallback, useEffect, useState } from "react";
import { applyTheme, nextTheme, readTheme, storeTheme } from "../utils/theme";

// One icon, two shapes -- a bulb for light, a moon for dark -- rather than a
// single glyph that only changes fill. "System" reuses whichever shape the
// OS currently resolves to; the existing .theme-system/.theme-light/
// .theme-dark colour rule in index.scss is what already marks it as a third
// position rather than a fourth glyph. Estate-wide reference for this pairing:
// the hub's standards/DESIGN_SYSTEM.md, "Iconography".
const LABEL = { system: "follows this machine", light: "light", dark: "dark" };
const ICON = { light: "lightbulb", dark: "bedtime" };

function resolvedAppearance() {
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export default function ThemeToggle() {
    const [theme, setTheme] = useState(readTheme);

    useEffect(() => {
        applyTheme(theme);
        storeTheme(theme);
    }, [theme]);

    const cycle = useCallback(() => setTheme(nextTheme), []);

    const appearance = theme === "system" ? resolvedAppearance() : theme;
    const label = LABEL[theme];

    return (
        <button
            type="button"
            className={`md-button md-button-outlined header-theme-toggle theme-${theme}`}
            onClick={cycle}
            title={`Theme: ${label}. Click for ${LABEL[nextTheme(theme)]}.`}
            aria-label={`Theme: ${label}`}
        >
            <span className="material-symbols-outlined" aria-hidden="true">{ICON[appearance]}</span>
        </button>
    );
}

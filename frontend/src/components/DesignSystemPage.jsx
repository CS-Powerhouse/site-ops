import React, { useEffect, useState } from "react";
import ThemeToggle from "./ThemeToggle";
import FilterChips from "./filters/FilterChips";

/**
 * A live catalog of this app's own tokens and components, in the estate-wide
 * canonical section order (see the hub's DESIGN_SYSTEM.md). Color and
 * spacing values are read from getComputedStyle at render time rather than
 * hand-typed, so this page cannot drift from index.scss without the drift
 * being visible on the page itself.
 */

const COLOR_ROLES = [
    "--md-sys-color-primary", "--md-sys-color-secondary",
    "--md-sys-color-surface", "--md-sys-color-surface-variant",
    "--md-sys-color-background", "--md-sys-color-outline",
    "--md-sys-color-error", "--md-sys-color-success", "--md-sys-color-warning",
    "--md-sys-color-caution", "--md-sys-color-info", "--md-sys-color-info-container",
    "--md-sys-color-scrim", "--row-stripe", "--row-hover",
];
// The shape and motion tokens, read live like the colors.
const SHAPE_ROLES = ["--radius-container", "--radius-control", "--radius-pill", "--transition", "--target-min"];
const SAMPLE_CHIPS = [
    { id: "critical", label: "critical", count: 1, tone: "danger" },
    { id: "degraded", label: "degraded", count: 2, tone: "warn" },
    { id: "notice", label: "notice", count: 3, tone: "info" },
];
const SAMPLE_ROWS = ["example-shop", "example-blog", "example-studio", "example-agency"];

function useComputedTokens(roles) {
    const [values, setValues] = useState({});
    useEffect(() => {
        const root = getComputedStyle(document.documentElement);
        const next = {};
        for (const role of roles) next[role] = root.getPropertyValue(role).trim();
        setValues(next);
    }, [roles]);
    return values;
}

const SECTION_STYLE = { padding: "24px", borderBottom: "1px solid var(--md-sys-color-outline-variant)" };
const ROW_STYLE = { display: "flex", flexWrap: "wrap", gap: "12px", alignItems: "center", margin: "12px 0" };

export default function DesignSystemPage() {
    const colors = useComputedTokens(COLOR_ROLES);
    const shapes = useComputedTokens(SHAPE_ROLES);
    const [sampleFilter, setSampleFilter] = useState(["degraded"]);

    return (
        <div className="view" id="designSystemView">
            <div className="page-title-section page-title-dashboard">
                <h2>Design system</h2>
            </div>

            <nav style={{ ...ROW_STYLE, position: "sticky", top: 0, background: "var(--md-sys-color-surface)", zIndex: 1, padding: "8px 0" }}>
                {["Overview", "Color", "Typography", "Iconography", "Buttons", "Forms", "Status", "Containers", "Navigation", "Motion"].map((s) => (
                    <a key={s} href={`#ds-${s.toLowerCase()}`} style={{ fontSize: "13px", color: "var(--md-sys-color-on-surface-variant)" }}>{s}</a>
                ))}
            </nav>

            <section id="ds-overview" style={SECTION_STYLE}>
                <h3>Overview &amp; principles</h3>
                <p>Own palette: Material Design 3, with the estate's role names
                aliased onto it -- <code>--bg</code>, <code>--accent</code>,
                <code>--ok</code>/<code>--warn</code>/<code>--danger</code>,
                <code>--info</code> and the rest resolve onto these MD3 roles
                in <code>_theme.scss</code>, documented in
                <code>docs/DESIGN_SYSTEM.md</code>.</p>
                <p>A container is square, a control takes 4px, a pill is round.
                Cards and rows are separated by their ground and by a stripe,
                never an outline. An input is a line under its text. A filter
                is a row of toggle chips. Nothing decorative moves.</p>
                <div style={ROW_STYLE}>
                    {SHAPE_ROLES.map((role) => (
                        <code key={role} style={{ fontSize: "12px" }}>{role}: {shapes[role]}</code>
                    ))}
                </div>
            </section>

            <section id="ds-color" style={SECTION_STYLE}>
                <h3>Color</h3>
                <p>Read from <code>getComputedStyle</code> at render time -- never hand-typed.</p>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(160px, 1fr))", gap: "12px" }}>
                    {COLOR_ROLES.map((role) => (
                        <div key={role} style={{ backgroundColor: "var(--md-sys-color-surface)", overflow: "hidden" }}>
                            <div style={{ height: "44px", background: `var(${role})` }} />
                            <div style={{ padding: "8px", fontSize: "11px", fontFamily: "monospace" }}>
                                {role}<br /><span style={{ color: "var(--md-sys-color-on-surface-variant)" }}>{colors[role]}</span>
                            </div>
                        </div>
                    ))}
                </div>
            </section>

            <section id="ds-typography" style={SECTION_STYLE}>
                <h3>Typography</h3>
                <p style={{ fontFamily: "var(--font-family-base, inherit)" }}>Body face: Outfit (see $font-family-base)</p>
                <p style={{ fontFamily: "var(--font-family-mono, monospace)" }}>Mono face: JetBrains Mono (see $font-family-mono)</p>
            </section>

            <section id="ds-iconography" style={SECTION_STYLE}>
                <h3>Iconography</h3>
                <p>One icon in this app's chrome: the theme toggle. Cycles
                system → light → dark; a bulb marks light, a moon
                (<code>bedtime</code>) marks dark, and the existing
                <code> .theme-system</code> colour rule marks "system" as a
                third position rather than a fourth glyph. Material Symbols
                stays this app's icon system elsewhere -- this is the closest
                built-in equivalent to the estate's shared bulb/moon
                reference (the hub's DESIGN_SYSTEM.md).</p>
                <div style={ROW_STYLE}>
                    <ThemeToggle />
                    <span style={{ fontSize: "12px", color: "var(--md-sys-color-on-surface-variant)" }}>
                        Click to cycle -- the real control, same storage key as the header.
                    </span>
                </div>
            </section>

            <section id="ds-buttons" style={SECTION_STYLE}>
                <h3>Buttons &amp; actions</h3>
                <div style={ROW_STYLE}>
                    <button className="md-button md-button-primary">Primary</button>
                    <button className="md-button md-button-outlined">Outlined</button>
                    <button className="md-button md-button-tonal">Tonal</button>
                    <button className="md-button md-button-error">Error</button>
                    <button className="md-button md-button-destructive">Destructive</button>
                    <button className="md-button md-button-outlined" disabled>Disabled</button>
                </div>
                <p style={{ margin: "8px 0", fontSize: "13px", color: "var(--md-sys-color-on-surface-variant)" }}>
                    Every control, buttons and form fields alike, takes the 4px control corner. A container is square; a full pill means status.
                </p>
                <div style={ROW_STYLE}>
                    <button className="md-button md-button-tonal md-button-sm">Small</button>
                    <button className="md-button md-button-outlined btn-micro">Micro</button>
                    <button className="md-button md-button-tonal md-button-icon" aria-label="Icon button"><span className="material-symbols-outlined" aria-hidden="true">refresh</span></button>
                    <button className="btn-icon" aria-label="Borderless icon button"><span className="material-symbols-outlined" aria-hidden="true">close</span></button>
                    <div className="status-toggle-group" role="group" aria-label="Segmented control">
                        <button className="md-button status-toggle-pill active">One</button>
                        <button className="md-button status-toggle-pill">Two</button>
                    </div>
                </div>
            </section>

            <section id="ds-forms" style={SECTION_STYLE}>
                <h3>Forms &amp; inputs</h3>
                <div className="form-fields" style={{ maxWidth: "720px" }}>
                    <div className="form-group">
                        <label htmlFor="ds-input-name">Name (default width)</label>
                        <input id="ds-input-name" className="form-control" placeholder="Site title" />
                    </div>
                    <div className="form-group">
                        <label htmlFor="ds-input-port">Port (short)</label>
                        <input id="ds-input-port" type="number" className="form-control form-control-short" placeholder="22" />
                    </div>
                    <div className="form-group">
                        <label htmlFor="ds-input-url">URL (wide)</label>
                        <input id="ds-input-url" className="form-control form-control-wide" placeholder="https://example.com/health" />
                    </div>
                    <div className="form-group">
                        <label htmlFor="ds-select">Select (a value to save, not a filter)</label>
                        <select id="ds-select" className="form-control"><option>Profile</option></select>
                    </div>
                </div>
                <p style={{ margin: "8px 0", fontSize: "13px", color: "var(--md-sys-color-on-surface-variant)" }}>
                    A filter is toggle chips: pressing several shows any of them, and the row offers a tally and Clear filters.
                </p>
                <FilterChips label="Sample filter" options={SAMPLE_CHIPS} selected={sampleFilter} onChange={setSampleFilter} shownCount={2} totalCount={6} noun="sites" />
            </section>

            <section id="ds-status" style={SECTION_STYLE}>
                <h3>Status, badges &amp; chips</h3>
                <div style={ROW_STYLE}>
                    <span className="badge badge-success">Success</span>
                    <span className="badge badge-warning">Warning</span>
                    <span className="badge badge-error">Error</span>
                    <span className="badge badge-neutral">Neutral</span>
                    <span className="badge badge-info">Info</span>
                    <span className="badge-solid badge-solid-success badge-solid-xs">Solid success</span>
                    <span className="badge-solid badge-solid-warning badge-solid-xs">Solid warning</span>
                    <span className="badge-solid badge-solid-error badge-solid-xs">Solid error</span>
                </div>
                <p style={{ margin: "8px 0", fontSize: "13px", color: "var(--md-sys-color-on-surface-variant)" }}>
                    Two pill sizes: status (12px text) and small (11.2px, the floor for any text in a pill).
                </p>
                <div style={ROW_STYLE}>
                    <span className="badge badge-success">Status</span>
                    <span className="badge-tinted badge-tinted-warning">Degraded</span>
                    <span className="badge badge-neutral badge-sm badge-lowercase">static site</span>
                    <span className="fleet-kind">Static</span>
                    <span className="fleet-vital"><span className="fleet-vital-label">HTTP</span> <span className="fleet-vital-value">200</span></span>
                    <span className="badge-solid badge-solid-success badge-solid-lg">Headline</span>
                </div>
            </section>

            <section id="ds-containers" style={SECTION_STYLE}>
                <h3>Cards, panels &amp; containers</h3>
                <div className="md-card" style={{ maxWidth: "260px", padding: "16px" }}>
                    <strong>md-card</strong>
                    <p style={{ margin: "4px 0 0", fontSize: "13px", color: "var(--md-sys-color-on-surface-variant)" }}>
                        Square, no outline: told from the page by its ground and the space around it.
                    </p>
                </div>
                <p style={{ margin: "12px 0 4px", fontSize: "13px", color: "var(--md-sys-color-on-surface-variant)" }}>
                    A row list: no borders, even rows striped, the row under the pointer a step darker.
                </p>
                <div className="backup-list" style={{ maxWidth: "420px", backgroundColor: "var(--md-sys-color-surface)" }}>
                    {SAMPLE_ROWS.map((name) => (
                        <div key={name} className="backup-item"><code>{name}</code><span style={{ color: "var(--md-sys-color-outline)" }}>outline text</span></div>
                    ))}
                </div>
            </section>

            <section id="ds-navigation" style={SECTION_STYLE}>
                <h3>Navigation</h3>
                <div className="md-tabs" role="tablist" aria-label="Example tabs">
                    <button className="md-tab active" role="tab" aria-selected="true">Tab one</button>
                    <button className="md-tab" role="tab" aria-selected="false">Tab two</button>
                </div>
                <div className="view-toggle-group" role="group" aria-label="Example segmented choice" style={{ marginTop: "12px" }}>
                    <button className="md-button md-button-primary">Default</button>
                    <button className="md-button md-button-outlined">Compact</button>
                </div>
            </section>

            <section id="ds-motion" style={SECTION_STYLE}>
                <h3>Motion</h3>
                <p>One duration, <code>--transition</code> (read live above:
                {" "}<code>{shapes["--transition"]}</code>), smooths a hover or focus
                change and drops to 0ms under reduced motion. No hover lift, no
                slide-ins, no glass; the spinner and the running-task pulse stay
                because they report work in progress.</p>
            </section>
        </div>
    );
}

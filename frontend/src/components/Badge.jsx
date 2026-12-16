import React from "react";

/**
 * One status/tag badge, replacing several independent implementations that
 * had grown up separately: SeverityBadge's per-finding chip, the health-check
 * report's own overall-status badge, the generic `.badge` family used across
 * Site Cards, and Site Cards' own health badge.
 *
 * This consolidates the *implementation*, not the look -- each kept its own
 * existing visual treatment via `variant`, since they were genuinely
 * different contexts. See docs/DESIGN_SYSTEM.md.
 *
 * - variant="soft" (default): the generic `.badge` family -- soft container
 *   colour. `size`: "md" (default), "sm", or "micro" ("micro" is currently
 *   unused but kept as a supported option).
 * - variant="solid": opaque colour, bolder. `size`: "xs" (a per-item chip)
 *   or "lg" (a page's own headline status).
 * - variant="tinted": translucent tone-coloured fill with a matching border
 *   and text colour -- the Details row's verdict pill (SiteCard.jsx).
 *
 * The default-size soft/tinted badge is deliberately the largest pill
 * wherever it appears: it is always the status pill (health/verdict), and
 * every other pill on the same card or row (`size="sm"`, `.fleet-kind`,
 * `.fleet-vital`) is sized down so it stays what the eye lands on first.
 *
 * `onClick` makes the badge interactive regardless of `as`: some call sites
 * render a real `<button>` (Site Cards), one renders a `<span>` with its own
 * click handler (the health-check report's status badge) -- both are
 * preserved as they were rather than forced onto one element type.
 */
export function Badge({
    tone = "neutral",
    variant = "soft",
    size,
    lowercase = false,
    as = "span",
    onClick,
    title,
    className = "",
    style,
    children,
}) {
    const interactive = Boolean(onClick);

    let base, toneClass, sizeClass;
    if (variant === "solid") {
        base = "badge-solid";
        toneClass = `badge-solid-${tone}`;
        sizeClass = `badge-solid-${size || "xs"}`;
    } else if (variant === "tinted") {
        base = "badge-tinted";
        toneClass = `badge-tinted-${tone}`;
        sizeClass = "";
    } else {
        base = "badge";
        toneClass = `badge-${tone}`;
        sizeClass = size && size !== "md" ? `badge-${size}` : "";
    }

    const classes = [
        base,
        toneClass,
        sizeClass,
        lowercase ? "badge-lowercase" : "",
        variant === "soft" && interactive ? "badge-clickable" : "",
        variant === "solid" && interactive ? "badge-interactive" : "",
        className,
    ].filter(Boolean).join(" ");

    const Tag = as === "button" ? "button" : "span";

    return (
        <Tag
            type={as === "button" ? "button" : undefined}
            className={classes}
            onClick={onClick}
            title={title}
            style={style}
        >
            {children}
        </Tag>
    );
}

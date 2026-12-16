import React from "react";
import { toggleInList } from "../../utils/queryFilter";

/**
 * A row of toggle chips for one filter (docs/DESIGN_SYSTEM.md, "Filters"):
 * every option is a pill with aria-pressed and, when known, its count; pressing
 * several shows any of them. Options with nothing in them are left out unless
 * selected, so a chip never offers an empty list. While anything is selected
 * the row says "N of M <noun>" and offers "Clear filters".
 *
 * options: [{ id, label, count?, tone? }] -- tone is danger | warn | info | muted.
 */
export default function FilterChips({ label, options, selected, onChange, shownCount, totalCount, noun = "items", className = "" }) {
    const visible = options.filter((option) => option.count === undefined || option.count > 0 || selected.includes(option.id));
    const hasSelection = selected.length > 0;
    // One option and nothing pressed is not a choice: the chip would show the whole list.
    if (visible.length < 2 && !hasSelection) return null;

    return (
        <div className={`filter-chips ${className}`} role="group" aria-label={label}>
            {visible.map((option) => {
                const isPressed = selected.includes(option.id);
                return (
                    <button
                        key={option.id}
                        type="button"
                        className={`filter-chip ${option.tone ? `filter-chip--${option.tone}` : ""}`}
                        aria-pressed={isPressed}
                        onClick={() => onChange(toggleInList(selected, option.id))}
                    >
                        {option.count !== undefined && <span className="filter-chip-count">{option.count}</span>}{" "}
                        {option.label}
                    </button>
                );
            })}
            {hasSelection && (
                <span className="filter-chips-summary">
                    {shownCount !== undefined && totalCount !== undefined && (
                        <span className="filter-chips-tally" aria-live="polite">{shownCount} of {totalCount} {noun}</span>
                    )}
                    <button type="button" className="filter-chips-clear" onClick={() => onChange([])}>
                        Clear filters
                    </button>
                </span>
            )}
        </div>
    );
}

import React from "react";

// A field is as wide as what it holds (docs/DESIGN_SYSTEM.md, "Inputs"): the
// default suits a name, `wide` a URL or a path, `short` a number or a port.
const FIELD_WIDTH_CLASS = { default: "form-control", wide: "form-control form-control-wide", short: "form-control form-control-short" };

/** A labelled text input. `value` and `onChange` take the plain string; `width` is "default", "wide" or "short". */
export function TextField({ id, label, value, onChange, type = "text", width = "default", ...inputProps }) {
    return (
        <div className="form-group">
            <label htmlFor={id}>{label}</label>
            <input type={type} id={id} className={FIELD_WIDTH_CLASS[width]} value={value} onChange={(e) => onChange(e.target.value)} {...inputProps} />
        </div>
    );
}

/** A card with a title and a one-line description. */
export function FormCard({ title, subtitle, titleClassName, children, className = "md-card" }) {
    return (
        <div className={className}>
            <div className="card-header">
                <div className="card-title">
                    <h3 className={titleClassName}>{title}</h3>
                    <span>{subtitle}</span>
                </div>
            </div>
            {children}
        </div>
    );
}

/** A collapsed help panel under a card's fields. */
export function HelpAccordion({ summary, children }) {
    return (
        <details className="help-accordion">
            <summary>{summary}</summary>
            <div className="help-content">{children}</div>
        </details>
    );
}

/** A labelled row of pills, one active. Each option is { value, label, disabled?, title?, className? }. */
export function PillToggle({ label, value, options, onChange }) {
    return (
        <div className="status-toggle-container">
            <span className="status-toggle-label">{label}</span>
            <div className="status-toggle-group">
                {options.map((option) => (
                    <button
                        key={option.value}
                        type="button"
                        className={`md-button status-toggle-pill${option.className ? ` ${option.className}` : ""}${value === option.value ? " active" : ""}`}
                        disabled={option.disabled}
                        title={option.title}
                        onClick={option.disabled ? undefined : () => onChange(option.value)}
                    >
                        {option.label}
                    </button>
                ))}
            </div>
        </div>
    );
}

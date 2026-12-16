import React from "react";

/** One report section: open when it found a problem, one line when it passed. */
export function ReportSection({ id, title, problem, children }) {
    return (
        <details id={id} className={`md-card hcd-section ${problem ? "hcd-section--problem" : ""}`} open={problem}>
            <summary className="hcd-section__summary">
                <h3 className="hcd-section__title">{title}</h3>
                <span className={`hcd-section__verdict ${problem ? "hcd-section__verdict--problem" : ""}`}>
                    {problem ? "Needs attention" : "Passed"}
                </span>
            </summary>
            <div className="hcd-section__body">{children}</div>
        </details>
    );
}

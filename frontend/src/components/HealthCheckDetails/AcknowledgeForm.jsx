import React, { useId, useState } from "react";

// A real <form>: Enter in the reason field accepts, and the label is tied to
// its input (it used to be a bare <label> with no htmlFor, so a screen reader
// announced an unnamed text box).
export function AcknowledgeForm({ onSubmit, onCancel, isBusy }) {
    const [reason, setReason] = useState("");
    const inputId = useId();
    return (
        <form
            className="hcd-ack-form"
            onSubmit={(e) => {
                e.preventDefault();
                if (!isBusy) onSubmit(reason);
            }}
        >
            <label htmlFor={inputId} className="hcd-ack-form__label">
                Optional reason (visible in future reports):
            </label>
            <input
                id={inputId}
                type="text"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="e.g. Third-party plugin limitation — accepted risk"
                className="form-control form-control-wide"
                autoFocus
            />
            <div className="hcd-row hcd-gap-sm">
                <button
                    type="submit"
                    className="md-button md-button-primary hcd-btn-sm"
                    disabled={isBusy}
                >
                    {isBusy ? "Saving…" : "Confirm Accept"}
                </button>
                <button
                    type="button"
                    className="md-button hcd-btn-sm"
                    onClick={onCancel}
                    disabled={isBusy}
                >
                    Cancel
                </button>
            </div>
        </form>
    );
}

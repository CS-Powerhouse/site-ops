import React, { useRef, useState } from "react";
import api from "../../services/api";
import { siteDraftFromAddress } from "../../utils/setupWalkthrough";

const SITE_DEFAULTS = { kind: "static", status: "Ready", ownership: "internal" };

/** Step 2: one address in, one site saved. Nothing is contacted until the next step's check. */
export default function FirstSiteStep({ siteName, onAdded, onNext }) {
    const [typed, setTyped] = useState("");
    const [failure, setFailure] = useState("");
    const [saving, setSaving] = useState(false);
    const inFlight = useRef(false); // a second press in the same instant cannot see the state change

    async function handleSubmit(event) {
        event.preventDefault();
        const parsed = siteDraftFromAddress(typed);
        if (!parsed.ok) {
            setFailure(parsed.error);
            return;
        }
        if (inFlight.current) return;
        inFlight.current = true;
        setFailure("");
        setSaving(true);
        try {
            await api.addSite({ ...SITE_DEFAULTS, ...parsed.draft });
            await onAdded(parsed.draft.site_name);
        } catch (error) {
            setFailure(error?.message || "The site could not be saved.");
        } finally {
            inFlight.current = false;
            setSaving(false);
        }
    }

    if (siteName) {
        return (
            <div className="setup-step">
                <p>
                    <strong>{siteName}</strong> is saved. Site Ops has not contacted it yet; the next step does.
                </p>
                <div className="setup-actions">
                    <button type="button" className="md-button md-button-primary" onClick={onNext}>Run its first check</button>
                </div>
            </div>
        );
    }

    return (
        <form className="setup-step" onSubmit={handleSubmit} noValidate>
            <p>Type the address people use to reach one of your sites. You can add the rest later in Manage Sites.</p>
            <div className="form-group">
                <label htmlFor="setupAddress">Site address</label>
                <input
                    id="setupAddress"
                    className="form-control form-control-wide"
                    placeholder="https://example.com"
                    value={typed}
                    onChange={(event) => setTyped(event.target.value)}
                    disabled={saving}
                    autoComplete="url"
                    aria-invalid={failure ? "true" : undefined}
                    aria-describedby={failure ? "setupAddressError" : undefined}
                />
                {failure && <p id="setupAddressError" className="form-error" role="alert">{failure}</p>}
            </div>
            <div className="setup-actions">
                <button type="submit" className="md-button md-button-primary" disabled={saving}>
                    {saving ? "Saving..." : "Save this site"}
                </button>
            </div>
        </form>
    );
}

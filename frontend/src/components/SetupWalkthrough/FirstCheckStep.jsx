import React, { useState } from "react";
import { Badge } from "../Badge";
import { deriveFleetState } from "../../utils/fleetStatus";
import { explainFirstResult } from "../../utils/setupWalkthrough";

/**
 * Step 3: run the first check and say what the result means. `finished` turns true when the check
 * ends, so a check that read nothing is reported as that and never as a quiet all-clear.
 */
export default function FirstCheckStep({ site, onRequestCheck, onNext }) {
    const [running, setRunning] = useState(false);
    const [finished, setFinished] = useState(false);

    function handleRun() {
        setRunning(true);
        setFinished(false);
        onRequestCheck(site.site_name, () => {
            setRunning(false);
            setFinished(true);
        });
    }

    const state = site ? deriveFleetState(site) : null;
    const result = explainFirstResult(state, { finished });

    return (
        <div className="setup-step">
            <p>
                Site Ops will load <strong>{state?.url || "your site"}</strong> in a browser, check its certificate,
                redirects, links and security headers, and score the result. It reads the site and changes nothing on it.
                This usually takes under a minute.
            </p>
            {!result && (
                <div className="setup-actions">
                    <button type="button" className="md-button md-button-primary" onClick={handleRun} disabled={running || !site}>
                        {running ? "Checking..." : "Run the first check"}
                    </button>
                </div>
            )}
            {running && <p role="status">Looking at the site now.</p>}
            {result && (
                <section className="setup-result" aria-live="polite">
                    <Badge tone={result.tone} variant="solid" size="lg">{result.label}</Badge>
                    <h3>{result.headline}</h3>
                    <p>{result.meaning}</p>
                    {result.reasons.length > 0 && (
                        <ul className="setup-reasons">
                            {result.reasons.map((reason) => <li key={reason}>{reason}</li>)}
                        </ul>
                    )}
                    <p>{result.next}</p>
                    <div className="setup-actions">
                        <button type="button" className="md-button md-button-outlined" onClick={handleRun} disabled={running}>
                            Run it again
                        </button>
                        <button type="button" className="md-button md-button-primary" onClick={onNext}>Continue</button>
                    </div>
                </section>
            )}
        </div>
    );
}

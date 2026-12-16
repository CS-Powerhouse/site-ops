import React, { useReducer } from "react";
import { STEPS, INITIAL_STATE, walkthroughReducer, stepStatus } from "./walkthroughSteps";
import FirstSiteStep from "./FirstSiteStep";
import FirstCheckStep from "./FirstCheckStep";
import { WelcomeStep, OptionalStep, DoneStep } from "./StepScreens";

const STATUS_WORDS = { done: "done", skipped: "skipped", current: "current step", upcoming: "" };

function Progress({ state }) {
    return (
        <ol className="setup-progress" aria-label="Setup steps">
            {STEPS.map((step, index) => {
                const status = stepStatus(state, index);
                return (
                    <li key={step.id} className={`setup-progress-item setup-progress-${status}`} aria-current={status === "current" ? "step" : undefined}>
                        <span>{step.title}</span>
                        {STATUS_WORDS[status] && <span className="setup-progress-state sr-only"> ({STATUS_WORDS[status]})</span>}
                    </li>
                );
            })}
        </ol>
    );
}

/**
 * The first-run walkthrough: what Site Ops does, the first site, the first check explained, then the
 * optional extras. `sites` is the shell's list, so the check's result appears here as soon as it is stored.
 */
export default function SetupWalkthrough({ sites, onSiteAdded, onRequestCheck, onFinish }) {
    const [state, dispatch] = useReducer(walkthroughReducer, INITIAL_STATE);
    const step = STEPS[state.index];
    const site = sites.find((candidate) => candidate.site_name === state.siteName) || null;
    const next = () => dispatch({ type: "next" });

    async function handleAdded(siteName) {
        await onSiteAdded();
        dispatch({ type: "siteAdded", siteName });
        next();
    }

    return (
        <div className="view setup-walkthrough">
            <div className="page-title-section page-title-dashboard">
                <h2>{step.id === "done" ? "You are set" : "Set up Site Ops"}</h2>
            </div>
            <Progress state={state} />
            <section className="setup-panel" aria-labelledby="setupStepTitle">
                <h3 id="setupStepTitle">{step.title}</h3>
                {step.id === "welcome" && <WelcomeStep onNext={next} />}
                {step.id === "first-site" && <FirstSiteStep siteName={state.siteName} onAdded={handleAdded} onNext={next} />}
                {step.id === "first-check" && <FirstCheckStep site={site} onRequestCheck={onRequestCheck} onNext={next} />}
                {step.optional && (
                    <OptionalStep step={step} site={site} onNext={next} onSkip={() => dispatch({ type: "skip" })} />
                )}
                {step.id === "done" && <DoneStep onFinish={onFinish} onRestart={() => dispatch({ type: "restart" })} />}
            </section>
            <div className="setup-footer">
                {state.index > 0 && step.id !== "done" && (
                    <button type="button" className="md-button md-button-outlined" onClick={() => dispatch({ type: "back" })}>Back</button>
                )}
                {step.id !== "done" && (
                    <button type="button" className="md-button md-button-outlined" onClick={onFinish}>Leave setup</button>
                )}
            </div>
        </div>
    );
}

import React from "react";
import { formatDateTime } from "../../utils/formatDate";
import { formResultsByName } from "../../utils/formsReport";

// Same convention as StaticChecksSection/SitemapSection: red means a
// checked, failed state, muted means "nothing to check" (skipped or not
// applicable) rather than a problem.
function StatusIcon({ status }) {
    if (status === "pass") {
        return <span className="material-symbols-outlined hcd-text-success" aria-label="pass">check_circle</span>;
    }
    if (status === "fail") {
        return <span className="material-symbols-outlined hcd-text-error" aria-label="fail">cancel</span>;
    }
    return <span className="material-symbols-outlined hcd-text-muted" aria-label="not assessed">remove_circle</span>;
}

function describeContactForm(result) {
    if (!result) return "Not checked";
    if (result.status === "skipped") return result.reason || "Skipped";
    if (result.status === "pass") {
        return result.reused
            ? `Reused previous check from ${formatDateTime(result.checked_at)}`
            : `Preview submission accepted (${formatDateTime(result.checked_at)})`;
    }
    return result.error || "Preview submission was not accepted as expected";
}

function describeDefences(result) {
    if (!result) return "Not checked";
    if (result.status === "skipped") return result.reason || "Skipped";
    if (result.status === "pass") return "Honeypot and timestamp fields render correctly";
    return result.reason || "A required anti-spam field is missing";
}

function describeEnforcement(result) {
    if (!result) return "Not checked";
    if (result.status === "skipped") return result.reason || "Skipped";
    if (result.status === "pass") return "A honeypot submission was correctly rejected";
    return result.reason || "A honeypot submission was accepted";
}

function describeCaptcha(result) {
    if (!result) return "Not checked";
    if (result.status === "not_applicable") return result.reason || "Not applicable";
    if (result.status === "skipped") return result.reason || "Skipped";
    if (result.status === "pass") return "Rendered with a live site key";
    return result.reason || "reCAPTCHA presence does not match what is declared";
}

function describeCanary(result) {
    if (!result) return "Not checked";
    if (result.status === "not_applicable") return result.reason || "Not applicable";
    if (result.status === "pass") {
        return result.reused
            ? `Reused previous check from ${formatDateTime(result.checked_at)}`
            : `Confirmed delivered (${formatDateTime(result.found_at || result.checked_at)})`;
    }
    if (result.status === "fail") return result.reason || "A submitted canary was never found in the mailbox";
    // "skipped" covers three different things -- not yet rolled out to this
    // site, a submission still awaiting delivery, and a submit/poll error --
    // and `reason` is what tells them apart, so it is always shown rather
    // than collapsed to a bare "Skipped" the way the simpler checks above do.
    return result.reason || "Skipped";
}

/**
 * The inventory the operator asked for: every form this site declares, what kind it
 * is, where a relay form's mail goes, which defenses are declared, and
 * whether each of the checks this repo already runs found it in the state it
 * claims.
 */
export function FormsSection({ staticChecks, formEnforcement, captcha, canary }) {
    const declared = staticChecks?.forms_declared || {};
    const { contactForms, defencesByForm, enforcementByForm } = formResultsByName(staticChecks, formEnforcement);
    const captchaByForm = captcha?.forms || {};
    const canaryByForm = canary?.forms || {};

    const names = Array.from(new Set([
        ...Object.keys(declared),
        ...Object.keys(contactForms),
        ...Object.keys(defencesByForm),
        ...Object.keys(enforcementByForm),
        ...Object.keys(captchaByForm),
        ...Object.keys(canaryByForm),
    ]));

    if (names.length === 0) {
        return (
            <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                <StatusIcon status="not_applicable" />
                <span className="hcd-text-muted">
                    No public-facing form declared for this site.
                </span>
            </div>
        );
    }

    return (
        <div className="hcd-col hcd-gap-lg">
            {names.map((name) => {
                const info = declared[name] || {};
                const isEmbed = info.kind === "embed";
                const defenses = info.defenses || [];
                return (
                    <div key={name} className="hcd-col hcd-gap-sm">
                        <div className="hcd-row hcd-gap-sm hcd-justify-between">
                            <strong>{name}</strong>
                            <span className="hcd-text-muted">
                                {info.kind ? `${info.kind}${info.route ? ` — ${info.route}` : ""}` : ""}
                            </span>
                        </div>

                        {(info.alert_to || info.alert_from) && (
                            <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                                <span className="material-symbols-outlined hcd-text-muted" aria-hidden="true">mail</span>
                                <span className="hcd-text-muted">
                                    {info.alert_to ? `Alerts to ${info.alert_to}` : ""}
                                    {info.alert_from ? ` (sent from ${info.alert_from})` : ""}
                                </span>
                            </div>
                        )}

                        {defenses.length > 0 && (
                            <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                                <span className="material-symbols-outlined hcd-text-muted" aria-hidden="true">shield</span>
                                <span className="hcd-text-muted">Declared defenses: {defenses.join(", ")}</span>
                            </div>
                        )}

                        {isEmbed ? (
                            <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                                <StatusIcon status="not_applicable" />
                                <span className="hcd-text-muted">
                                    Provider-hosted embed — its own page cannot be checked from here.
                                </span>
                            </div>
                        ) : (
                            <>
                                <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                                    <StatusIcon status={contactForms[name]?.status} />
                                    <span>Delivery</span>
                                    <span className="hcd-text-muted">{describeContactForm(contactForms[name])}</span>
                                </div>
                                <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                                    <StatusIcon status={defencesByForm[name]?.status} />
                                    <span>Page defenses</span>
                                    <span className="hcd-text-muted">{describeDefences(defencesByForm[name])}</span>
                                </div>
                                <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                                    <StatusIcon status={enforcementByForm[name]?.status} />
                                    <span>Server enforcement</span>
                                    <span className="hcd-text-muted">{describeEnforcement(enforcementByForm[name])}</span>
                                </div>
                                <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                                    <StatusIcon status={canaryByForm[name]?.status} />
                                    <span>Delivery canary</span>
                                    <span className="hcd-text-muted">{describeCanary(canaryByForm[name])}</span>
                                </div>
                            </>
                        )}

                        <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                            <StatusIcon status={captchaByForm[name]?.status} />
                            <span>reCAPTCHA</span>
                            <span className="hcd-text-muted">{describeCaptcha(captchaByForm[name])}</span>
                        </div>
                    </div>
                );
            })}
        </div>
    );
}

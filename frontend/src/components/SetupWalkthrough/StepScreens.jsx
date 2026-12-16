import React from "react";
import { followInApp } from "../../utils/navigation";

export function WelcomeStep({ onNext }) {
    return (
        <div className="setup-step">
            <p>
                Site Ops watches the websites you run and tells you, in plain words, when something is wrong: the site
                is down, a certificate is about to expire, a page is broken or a security setting is missing.
            </p>
            <p>
                <strong>It changes nothing on your sites.</strong> It only visits them the way a browser would, and
                reads what they send back. The sites you add and the results it finds stay on this computer.
            </p>
            <div className="setup-actions">
                <button type="button" className="md-button md-button-primary" onClick={onNext}>Add my first site</button>
            </div>
        </div>
    );
}

/** The server login, one short part per question a cautious owner asks: how, what it reads, what is lost, what is safest. */
const SERVER_LOGIN_PARTS = [
    ["How", "Open the site in Manage Sites, choose Edit, and fill in Server Login: the server's address and your login. Site Ops keeps it encrypted on this computer."],
    ["What it reads", "It connects over SSH and runs only a short, fixed list of look-only commands. Nothing on your server is edited, uploaded or deleted."],
    ["Without it", "No server health, server-log, deploy-manifest or redirects checks. Every other check still runs."],
    ["Safest", "A separate login made just for Site Ops. A password, a key file or your ssh-agent all work."],
];

function ServerLoginParts({ site }) {
    const editPath = site ? `/site/${site.site_name}/edit` : null;
    return (
        <>
            <ul className="setup-parts" aria-label="About the server login">
                {SERVER_LOGIN_PARTS.map(([label, text]) => (
                    <li key={label}><strong>{label}:</strong> {text}</li>
                ))}
            </ul>
            <p>
                The README's "The server login (SSH)" has the details.
                {site && (
                    <>
                        {" "}
                        <a href={editPath} onClick={(event) => followInApp(event, editPath)}>
                            Open {site.display_name || site.site_name}'s settings
                        </a>
                        .
                    </>
                )}
            </p>
        </>
    );
}

/** An optional step: what it adds, how to do it, and a plain way to leave it for later. */
export function OptionalStep({ step, site, onNext, onSkip }) {
    return (
        <div className="setup-step">
            <p><strong>What this adds:</strong> {step.adds}</p>
            {step.id === "server-login" && <ServerLoginParts site={site} />}
            {step.id === "alert-email" && (
                <>
                    <p>Alerts are set up once, from a terminal in the Site Ops folder:</p>
                    <p><code>python manage.py set-alert-email</code></p>
                    <p>It asks for the mailbox that should send the alerts and checks the login without sending anything.</p>
                </>
            )}
            <p>Site Ops works without it. You can come back from Help whenever you like.</p>
            <div className="setup-actions">
                <button type="button" className="md-button md-button-outlined" onClick={onSkip}>Skip for now</button>
                <button type="button" className="md-button md-button-primary" onClick={onNext}>I have done this</button>
            </div>
        </div>
    );
}

export function DoneStep({ onFinish, onRestart }) {
    return (
        <div className="setup-step">
            <p>
                Your site is on Site Cards now, worst result first. Site Ops checks it again by itself while it is open,
                and you can run a check any time from the site's card.
            </p>
            <p>Help in the header opens this walkthrough again.</p>
            <div className="setup-actions">
                <button type="button" className="md-button md-button-outlined" onClick={onRestart}>Go through it again</button>
                <button type="button" className="md-button md-button-primary" onClick={onFinish}>Go to Site Cards</button>
            </div>
        </div>
    );
}

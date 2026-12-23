import React, { useEffect, useState } from "react";
import { Badge } from "../Badge";
import { formatDateTime } from "../../utils/formatDate";
import { plural } from "../../utils/plural";
import FilterChips from "../filters/FilterChips";

const MUTED = { color: "var(--md-sys-color-outline)" };
const OUTCOME_TONE = { accepted: "success", failed: "error", refused: "warning" };
const OUTCOMES = ["accepted", "failed", "refused"];
const KINDS = ["form-alert", "form-confirmation", "booking-invite", "resume-link", "follow-up-alert", "quote-alert", "receipt", "sale-alert", "portal-verify", "portal-reset", "portal-code", "portal-invite", "portal-delete-link", "portal-email-change", "portal-notice", "unclassified"];

/** One message's row: when, outcome, kind, who (masked unless looked up whole), subject, and what caused it. */
function MailRow({ row }) {
    const pointer = row.trigger_type ? `${row.trigger_type}${row.trigger_ref ? `: ${row.trigger_ref}` : ""}` : "";
    return (
        <tr>
            <td data-label="Sent (UTC)">{formatDateTime(new Date(row.sent_epoch * 1000), "?")}</td>
            <td data-label="Outcome"><Badge tone={OUTCOME_TONE[row.outcome] || "neutral"} size="sm" lowercase>{row.outcome}</Badge></td>
            <td data-label="Kind">{row.kind}{row.source === "portal" ? <span style={MUTED}> (portal)</span> : null}</td>
            <td data-label="To">{row.recipient_erased ? <em style={MUTED}>erased</em> : row.recipient}</td>
            <td data-label="Subject">{row.subject}</td>
            <td data-label="Caused by" style={MUTED}>{pointer}</td>
            <td data-label="Problem" style={MUTED}>{row.error}</td>
        </tr>
    );
}

/** The server's export takes one kind and one outcome, so a chip pressed replaces the one before it. */
function FilterRow({ label, values, chosen, onChoose }) {
    return (
        <FilterChips
            label={label}
            options={values.map((value) => ({ id: value, label: value }))}
            selected={chosen ? [chosen] : []}
            onChange={(next) => onChoose(next.at(-1) || "")}
        />
    );
}

function Filters({ mail }) {
    const { filters, choose, setFilters, load, loading, kindsOffered } = mail;
    return (
        <div className="mail-filters">
            <FilterRow label="Outcome" values={OUTCOMES} chosen={filters.outcome} onChoose={(outcome) => choose({ outcome })} />
            <FilterRow label="Kind" values={kindsOffered || KINDS} chosen={filters.kind} onChoose={(kind) => choose({ kind })} />
            <div className="mail-filters-since">
                <label className="form-group compact">Since
                    <input className="form-control" type="date" value={filters.since} onChange={(event) => setFilters({ ...filters, since: event.target.value })} />
                </label>
                <button className="md-button md-button-primary" onClick={() => load()} disabled={loading}>
                    <span className="material-symbols-outlined">refresh</span> Show messages
                </button>
            </div>
        </div>
    );
}

/** An exact address, with why: the only way to see one whole. The backend logs each lookup. */
function AddressLookup({ mail }) {
    const [to, setTo] = useState("");
    const [reason, setReason] = useState("");
    const [reveal, setReveal] = useState(false);
    const ready = to.includes("@") && reason.trim() !== "";
    return (
        <div className="md-card">
            <div className="card-header"><h3>Look up one address</h3></div>
            <p style={{ marginTop: "0.75rem", ...MUTED }}>
                Addresses are masked everywhere else. An exact lookup needs a reason and is written to the run log
                (the address masked, with its hash).
            </p>
            <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", alignItems: "flex-end" }}>
                <label className="form-group compact">Address
                    <input className="form-control" type="email" value={to} onChange={(e) => setTo(e.target.value)} placeholder="person@example.com" />
                </label>
                <label className="form-group compact">Reason
                    <input className="form-control" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="why you are looking" maxLength={200} />
                </label>
                <label style={{ display: "flex", gap: "0.4rem", alignItems: "center", fontSize: "0.875rem" }}>
                    <input type="checkbox" checked={reveal} onChange={(e) => setReveal(e.target.checked)} /> Show the address whole
                </label>
                <button className="md-button md-button-outlined" disabled={!ready || mail.loading} onClick={() => mail.lookup({ to, reason, reveal })}>
                    <span className="material-symbols-outlined">search</span> Look up
                </button>
            </div>
        </div>
    );
}

function Answer({ mail }) {
    const { result, loading, error } = mail;
    if (loading) return <p style={MUTED}>Reading the site's mail record...</p>;
    if (error) return <p role="alert" style={{ color: "var(--md-sys-color-error)" }}>{error}</p>;
    if (!result) return <p style={MUTED}>Press "Show messages" to read the newest.</p>;
    if (result.state !== "ok") return <p role="status">{result.message}</p>;
    if (result.rows.length === 0) return <p style={MUTED}>This site has recorded no matching messages.</p>;
    return (
        <>
            <p style={MUTED}>
                {result.shown} of {plural(result.total, "message")}, newest first{result.masked ? "" : " (addresses shown whole)"}.
            </p>
            {(result.notes || []).map((note) => <p key={note} role="status" style={MUTED}>{note}</p>)}
            <div className="stack-table-wrap stack-table-wrap--wide">
                <table className="md-table stack-table">
                    <thead>
                        <tr><th>Sent (UTC)</th><th>Outcome</th><th>Kind</th><th>To</th><th>Subject</th><th>Caused by</th><th>Problem</th></tr>
                    </thead>
                    <tbody>{result.rows.map((row) => <MailRow key={row.id} row={row} />)}</tbody>
                </table>
            </div>
        </>
    );
}

/**
 * What a site has emailed (the outbound mail record the site keeps on its own server): who, when, which kind
 * of message, and what the mail server said. "Accepted" means the mail server took it, not that it arrived.
 */
export default function MailTab({ mail }) {
    useEffect(() => {
        mail.load();
        // Opening the tab reads once; the filters and the lookup ask again.
    }, []);
    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "1.5rem" }}>
            <div className="md-card">
                <div className="card-header"><h3>Outgoing mail</h3></div>
                <p style={{ marginTop: "0.75rem", ...MUTED }}>
                    "Accepted" means the mail server took the message. It does not mean it arrived in an inbox.
                </p>
                <Filters mail={mail} />
                <div style={{ marginTop: "1rem" }}><Answer mail={mail} /></div>
            </div>
            <AddressLookup mail={mail} />
        </div>
    );
}

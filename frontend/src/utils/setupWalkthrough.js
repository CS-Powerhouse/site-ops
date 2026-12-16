// The setup walkthrough's rules, apart from its screens: what a typed address becomes, and what a first
// result means in plain words. Pure, so each rule is tested without mounting anything.

import { FLEET_STATUS } from "./fleetStatus";

const PUBLIC_HOST = /^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;
const ADDRESS_HELP = "Type the address people use to reach the site, such as https://example.com.";
const MAX_SLUG_LENGTH = 60;

/** A site's identifier: lowercase letters, numbers and hyphens, from its host name ("www.My-Site.com" -> "my-site-com"). */
export function slugFromHost(host) {
    return host
        .toLowerCase()
        .replace(/^www\./, "")
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+|-+$/g, "")
        .slice(0, MAX_SLUG_LENGTH)
        .replace(/-+$/, "");
}

/**
 * What the first-site step saves for a typed address: `{ ok: true, draft }` or `{ ok: false, error }`.
 * A bare "example.com" is read as https. Only a public-looking host name is accepted (letters, numbers, hyphens
 * and a final label of letters), so a typo is caught before a check reports the site as down.
 */
export function siteDraftFromAddress(typed) {
    const text = (typed || "").trim();
    if (!text) return { ok: false, error: ADDRESS_HELP };
    if (/\s/.test(text)) return { ok: false, error: `An address has no spaces. ${ADDRESS_HELP}` };
    const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `https://${text}`;
    let url;
    try {
        url = new URL(withScheme);
    } catch {
        return { ok: false, error: `That does not look like a web address. ${ADDRESS_HELP}` };
    }
    if (url.protocol !== "https:" && url.protocol !== "http:") {
        return { ok: false, error: `Only http and https addresses can be checked. ${ADDRESS_HELP}` };
    }
    const host = url.hostname.toLowerCase();
    if (!PUBLIC_HOST.test(host)) {
        return { ok: false, error: `"${url.hostname}" is not a site name Site Ops can look up. ${ADDRESS_HELP}` };
    }
    const name = host.replace(/^www\./, "");
    return {
        ok: true,
        draft: {
            site_name: slugFromHost(host),
            display_name: name,
            health_check_url: `${url.protocol}//${url.host}${url.pathname === "/" ? "" : url.pathname}`,
            domain: name,
        },
    };
}

const MEANINGS = {
    [FLEET_STATUS.HEALTHY]: {
        headline: "Everything Site Ops looked at is fine.",
        meaning: "The page loaded, the certificate is valid, and nothing a visitor would hit turned up.",
        next: "Nothing to fix. Site Ops will check again by itself every six hours while it is open.",
    },
    [FLEET_STATUS.EXCEPTION]: {
        headline: "Fine, apart from what you chose to accept.",
        meaning: "Nothing new turned up; the only findings are ones you marked as expected.",
        next: "Nothing to fix.",
    },
    [FLEET_STATUS.NOTICE]: {
        headline: "Worth tidying, but no visitor is affected right now.",
        meaning: "A notice is the mildest result: a missing security header is a typical one.",
        next: "Fix it when you next work on the site. It is not urgent.",
    },
    [FLEET_STATUS.DEGRADED]: {
        headline: "The site works, but something is measurably wrong for visitors.",
        meaning: "Degraded means a real problem a visitor could notice: a broken link, a slow page, no redirect from http to https.",
        next: "Start with the first reason below. Most sites have a few of these the first time they are checked; that is normal, and the list is the point.",
    },
    [FLEET_STATUS.CRITICAL]: {
        headline: "Visitors may not be able to use the site, or something unsafe is exposed.",
        meaning: "Critical is the worst result: the site did not answer, or a private path is reachable.",
        next: "Look at the first reason below before anything else. If the address was mistyped, you can fix it in Manage Sites.",
    },
};

const NOT_FINISHED = {
    headline: "The check did not produce a result.",
    meaning: "Site Ops could not finish looking at the site, so it has said nothing about it either way.",
    next: "Check that this computer is online and the address is right, then run the check again.",
};

const MAX_REASON_LENGTH = 140;

/** One reason on a line a new person can read: a long one (a library's own error text, say) is cut at a word with "...". */
export function shortenReason(reason) {
    const text = String(reason).replace(/\s+/g, " ").trim();
    if (text.length <= MAX_REASON_LENGTH) return text;
    const cut = text.slice(0, MAX_REASON_LENGTH);
    return `${cut.slice(0, Math.max(cut.lastIndexOf(" "), MAX_REASON_LENGTH / 2))}...`;
}

/**
 * A first result in plain words, from a site's fleet state (`deriveFleetState`).
 * `finished` says whether a check has ended: a site no check has read, after one ended, is "did not finish",
 * never a quiet all-clear.
 */
export function explainFirstResult(state, { finished }) {
    if (!state || state.status === FLEET_STATUS.UNKNOWN) {
        return finished ? { ...NOT_FINISHED, tone: "danger", label: "NOT CHECKED", reasons: [] } : null;
    }
    const words = MEANINGS[state.status] || NOT_FINISHED;
    const probe = state.probeError ? [`The check itself was cut short: ${state.probeError}`] : [];
    return { ...words, tone: state.tone, label: state.label, reasons: [...state.reasons.slice(0, 4).map(shortenReason), ...probe] };
}

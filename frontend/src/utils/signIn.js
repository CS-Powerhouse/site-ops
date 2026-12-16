/** Where the token comes from, said wherever the overlay asks for it or refuses one. */
export const TOKEN_COMMAND = "python manage.py dashboard-token";

/** What a failed sign-in means: only a 401 is a wrong token. */
export function signInFailure(error) {
    if (error?.status === 401) {
        return `That token was refused. Print the right one with ${TOKEN_COMMAND} in the Site Ops folder.`;
    }
    return error?.message || "Sign-in failed for a reason the backend did not give.";
}

const TOKEN_FRAGMENT = /^#token=(.+)$/;

/**
 * The installer opens the dashboard at `/#token=<token>` so a first-time user never copies a token.
 * Returns that token and removes it from the address bar and the history entry, so it is not left in a
 * bookmark, a screenshot or the browser's history; null when the address carries none.
 */
export function takeTokenFromAddress(win = window) {
    const match = TOKEN_FRAGMENT.exec(win.location.hash || "");
    if (!match) return null;
    win.history.replaceState({}, "", `${win.location.pathname}${win.location.search}`);
    try {
        return decodeURIComponent(match[1]);
    } catch {
        return match[1];
    }
}

/**
 * Moves the app to `path`: a new history entry, then the popstate event the
 * router (useAppRoute) listens for. Always pushes, even to the current path --
 * a query-string change such as `?clone=` on the same page has to land too.
 */
export function navigate(path) {
    pushUrl(path);
    window.dispatchEvent(new Event("popstate"));
}

/**
 * Records `path` as a new history entry WITHOUT asking the router to re-read
 * it: for a caller that has already put its own state in step (a tab it just
 * switched to, a view it is about to show).
 */
export function pushUrl(path) {
    window.history.pushState({}, "", path);
}

/**
 * A link's click, followed in place: a plain left click navigates inside the
 * app; a modified or middle click keeps the browser's own behavior (new tab).
 */
export function followInApp(event, href) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault();
    navigate(href);
}

export function showToast(message, type = "info", options = {}) {
    let opts = typeof options === "object" && options !== null ? options : {};
    let isProcess = opts.isProcess || type === "process";
    let details = opts.details || null;
    let title = opts.title || null;
    // A banner that names a fixable problem can carry its own fix: { label,
    // busyLabel, onClick } renders as a button on the banner itself, so a
    // warning is a place to resolve the thing it names, not just a place to
    // hear about it. `onClick` may return a promise -- TopStatusContainer
    // awaits it before dismissing the banner.
    let action = opts.action || null;

    const detailObj = {
        id: Date.now() + Math.random().toString(36).substr(2, 9),
        message: typeof message === "string" ? message : JSON.stringify(message),
        type,
        isProcess,
        details,
        title,
        action,
        timestamp: new Date().toISOString()
    };

    const event = new CustomEvent("app-toast", {
        detail: detailObj
    });
    window.dispatchEvent(event);
}


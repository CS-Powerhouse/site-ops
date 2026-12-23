/**
 * Everything one health report page shows, fetched at once.
 *
 * The report itself must load; the accepted-diff list and each screenshot are
 * extras whose failure is logged and shown as absent. They used to be fetched
 * one after another, so four screenshots cost four round trips in series
 * (review 2.H).
 */
export const SCREENSHOT_KINDS = ["desktop", "mobile", "desktop_diff", "mobile_diff"];

async function optional(label, load) {
    try {
        return await load();
    } catch (error) {
        console.error(`Failed to load ${label}`, error);
        return null;
    }
}

export async function loadHealthReport(api, siteName, checkId) {
    const check = await api.getHealthCheck(siteName, checkId);
    // Only what the check recorded: one whose browser failed part-way has none.
    const stored = { ...check.checks?.http?.screenshots, ...check.checks?.http?.screenshot_diffs };
    const wanted = SCREENSHOT_KINDS.filter((kind) => stored[kind]);

    const [acceptedDiffs, ...blobs] = await Promise.all([
        optional("accepted visual diffs", () => api.getAcceptedVisualDiffs(siteName)),
        ...wanted.map((kind) => optional(`${kind} screenshot`, () => api.getScreenshotBlob(siteName, checkId, kind))),
    ]);

    const screenshots = Object.fromEntries(SCREENSHOT_KINDS.map((kind) => [kind, null]));
    wanted.forEach((kind, i) => { screenshots[kind] = blobs[i]; });

    return {
        check,
        isDiffAccepted: (acceptedDiffs || []).some((d) => d.check_id === checkId),
        screenshots,
    };
}

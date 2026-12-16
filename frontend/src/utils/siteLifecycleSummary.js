/**
 * Which lifecycle-status counts (Ready / In Progress / Archived) the Site
 * Cards summary row is worth showing.
 *
 * A count renders only when it carries signal (drive-wide DESIGN_SYSTEM.md,
 * "A control renders only when it carries signal"): a zero count is omitted,
 * and when every site shares one status the whole set is omitted -- "Ready: 5"
 * beside "5 registered" says nothing the subtitle does not.
 */
export const LIFECYCLE_STATUSES = [
    { status: "Ready", tone: "success" },
    { status: "In Progress", tone: "warning" },
    { status: "Archived", tone: "neutral" },
];

export const visibleLifecycleCounts = (sites) => {
    const list = sites || [];
    const counts = LIFECYCLE_STATUSES
        .map((entry) => ({ ...entry, count: list.filter((s) => s.status === entry.status).length }))
        .filter((entry) => entry.count > 0);
    return counts.length > 1 ? counts : [];
};

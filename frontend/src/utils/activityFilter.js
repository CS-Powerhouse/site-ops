// The Logs tab's levels, as its toggle chips name them. "info" also covers
// "success": a success is an informational outcome, not a level of its own.
export const ACTIVITY_LEVELS = ["info", "warning", "error", "process"];

/** The chip level an activity entry counts under. */
export const levelOfActivity = (item) => (item.type === "success" ? "info" : item.type || "info");

const matchesQuery = (item, needle) => !needle
    || [item.message, item.title, item.details].some((text) => (text || "").toLowerCase().includes(needle));

/** The activity entries the pressed levels (none pressed means every level) and search leave. */
export function filterActivity(history, levels, query) {
    const needle = query.toLowerCase();
    return history.filter((item) => (levels.length === 0 || levels.includes(levelOfActivity(item))) && matchesQuery(item, needle));
}

/** Entries per level among those the search leaves -- what each chip would add, whatever else is pressed. */
export function countActivityLevels(history, query) {
    const needle = query.toLowerCase();
    const counts = Object.fromEntries(ACTIVITY_LEVELS.map((level) => [level, 0]));
    for (const item of history) {
        const level = levelOfActivity(item);
        if (level in counts && matchesQuery(item, needle)) counts[level] += 1;
    }
    return counts;
}

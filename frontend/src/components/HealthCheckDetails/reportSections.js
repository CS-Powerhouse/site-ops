// A check that ran and found nothing, or did not apply, is quiet. Anything
// else -- fail, warning, degraded, error, a status this page has never seen --
// is shown open, so a new kind of failure is never folded away.
const QUIET_STATUSES = new Set(["pass", "passed", "ok", "healthy", "skipped", "not_applicable", "n/a"]);

/** Whether any of these statuses asks to be read. A missing status asks nothing. */
export function hasProblem(...statuses) {
    return statuses.some((status) => Boolean(status) && !QUIET_STATUSES.has(String(status).toLowerCase()));
}

/**
 * Problem sections first, then the rest, each group in the order given: the
 * report used to list every section at full height in a fixed order, so a
 * failing check could sit under a screen of passing ones (review 3.J).
 */
export function orderProblemsFirst(sections) {
    return [...sections.filter((s) => s.problem), ...sections.filter((s) => !s.problem)];
}

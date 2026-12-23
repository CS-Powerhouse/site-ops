// Words for the "What changed" section of Site Cards (OpenProblems.jsx): how long a problem has been there,
// and the one-line summary. The backend decides what is new (src/health/open_problems.py); nothing here does.
import { plural } from "./plural";

const HOUR_MS = 60 * 60 * 1000;
const HOURS_SHOWN_UP_TO = 48;

/** "under an hour", "5 hours", "12 days"; "at least" when the oldest stored check already had the problem. */
export function describeProblemAge(problem, now = new Date()) {
    const hours = Math.max(0, Math.floor((now - new Date(problem.since)) / HOUR_MS));
    const age = hours < 1 ? "under an hour" : hours < HOURS_SHOWN_UP_TO ? plural(hours, "hour") : plural(Math.floor(hours / 24), "day");
    return problem.since_is_earliest_check && hours >= 1 ? `at least ${age}` : age;
}

const problemsIn = (groups) => groups.flatMap((group) => group.problems);

/** The problem that has been there longest. */
const oldestOf = (groups) => problemsIn(groups)
    .reduce((oldest, problem) => (new Date(problem.since) < new Date(oldest.since) ? problem : oldest));

/** The header line: how many problems are new (each site's counts, though several may share a title), or that nothing is, and how many sites that was read from. */
export function summariseOpenProblems(report) {
    const unread = report.sites_not_checked > 0 ? `; ${plural(report.sites_not_checked, "site")} not checked yet` : "";
    const newCount = problemsIn(report.new).filter((problem) => problem.is_new).length;
    const newest = newCount > 0
        ? `${plural(newCount, "new problem")} in the last ${report.new_within_hours} hours`
        : `Nothing new in the last ${report.new_within_hours} hours`;
    return `${newest}, from ${plural(report.sites_checked, "checked site")}${unread}`;
}

/** The folded list's label: "3 long-standing problems, the oldest there for 17 days". */
export const summariseOngoing = (groups, now = new Date()) =>
    `${plural(problemsIn(groups).length, "long-standing problem")}, the oldest there for ${describeProblemAge(oldestOf(groups), now)}`;

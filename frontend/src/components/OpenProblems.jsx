import React from "react";
import { Badge } from "./Badge";
import { describeProblemAge, summariseOngoing, summariseOpenProblems } from "../utils/openProblems";
import { formatDateTime } from "../utils/formatDate";
import { followInApp } from "../utils/navigation";
import { plural } from "../utils/plural";

const SEVERITY_TONE = { critical: "error", degraded: "warning", notice: "info" };

const ProblemRow = ({ problem, badge }) => {
    const href = `/site/${problem.site_name}/health-check/${problem.check_id}`;
    return (
        <tr>
            <td>{badge}{problem.text}</td>
            <td data-label="Site">
                <a href={href} onClick={(event) => followInApp(event, href)} title="Open the check that found this">
                    {problem.display_name}
                </a>
            </td>
            <td data-label="There for" title={`First seen ${formatDateTime(problem.since)}`}>{describeProblemAge(problem)}</td>
        </tr>
    );
};

const SeverityMark = ({ severity }) => (
    <><Badge size="sm" lowercase tone={SEVERITY_TONE[severity] || "neutral"}>{severity}</Badge>{" "}</>
);

/** One kind of problem: a single row, or its name once and a row for each site that has it. */
const ProblemGroupRows = ({ group }) => {
    const mark = <SeverityMark severity={group.severity} />;
    if (group.problems.length === 1) return <ProblemRow problem={group.problems[0]} badge={mark} />;
    const siteCount = new Set(group.problems.map((problem) => problem.site_name)).size;
    return (
        <>
            <tr>
                <th scope="rowgroup" colSpan={3} className="problem-group-title">{mark}{group.title} · {plural(siteCount, "site")}</th>
            </tr>
            {group.problems.map((problem) => <ProblemRow key={`${problem.site_name}|${problem.text}`} problem={problem} />)}
        </>
    );
};

const ProblemTable = ({ label, groups }) => (
    <div className="stack-table-wrap">
    <table className="md-table notice-table problem-table stack-table" aria-label={label}>
        <thead>
            <tr>
                <th scope="col">Problem</th>
                <th scope="col">Site</th>
                <th scope="col">There for</th>
            </tr>
        </thead>
        {groups.map((group) => (
            <tbody key={`${group.title}|${group.problems[0].site_name}|${group.problems[0].text}`}>
                <ProblemGroupRows group={group} />
            </tbody>
        ))}
    </table>
    </div>
);

/** Green is an all-clear, so it needs every site read and nothing new. */
function toneOf(report, failed) {
    if (failed || report.new.length > 0 || report.sites_checked === 0) return "warn";
    return report.sites_not_checked > 0 ? "neutral" : "ok";
}

/**
 * What changed across every site: problems that began recently first, and the
 * long-standing ones folded under one line saying how old the oldest is. A
 * problem several sites share is named once, with each site and its age.
 */
export default function OpenProblems({ report, failed }) {
    if (!report && !failed) return null;
    return (
        <section className={`dashboard-notice dashboard-notice--${toneOf(report, failed)}`} aria-label="What changed">
            <div className="dashboard-notice-header">
                <h3>What changed</h3>
                <span className="dashboard-notice-text">
                    {failed ? "Could not read the open problems; the list may be out of date." : summariseOpenProblems(report)}
                </span>
            </div>
            {report?.new.length > 0 && <ProblemTable label="New problems" groups={report.new} />}
            {report?.ongoing.length > 0 && (
                <details className="problem-fold">
                    <summary>{summariseOngoing(report.ongoing)}</summary>
                    <ProblemTable label="Long-standing problems" groups={report.ongoing} />
                </details>
            )}
        </section>
    );
}

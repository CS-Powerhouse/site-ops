import React from "react";

// Site files left staged, modified or untracked in the site's local checkout.
// Every pending file is listed, oldest first; the ones past the threshold are
// what raised the notice, so they are marked rather than listed separately.
// Draft posts are held in the content app's database and have no file in a live
// site's folder, so an untracked draft file is listed here as a fault of its own;
// a tracked draft (a post taken back from live) is only counted, never a warning.

function formatAge(hours) {
    if (hours === null || hours === undefined) return "age unknown";
    if (hours < 48) return `${Math.round(hours)}h`;
    return `${(hours / 24).toFixed(1)} days`;
}

export function UncommittedWorkSection({ uncommittedWork }) {
    if (!uncommittedWork) return null;

    const { status, reason, files = [], max_age_hours: maxAge, draft_posts_excluded: drafts = 0, draft_post_files: draftFiles = [] } = uncommittedWork;

    if (status === "skipped" || status === "error") {
        return <p className="hcd-text-muted hcd-m0">{reason}</p>;
    }

    if (files.length === 0) {
        return (
            <div>
                <div className="hcd-empty-success">
                    <span className="material-symbols-outlined">check_circle</span>
                    <span>No uncommitted site files in the local checkout.</span>
                </div>
                <DraftFilesFault paths={draftFiles} />
                <DraftPostsNote count={drafts} />
            </div>
        );
    }

    const overdue = files.filter((f) => f.age_hours !== null && f.age_hours > maxAge).length;

    return (
        <div>
            <div className="hcd-asset-issue-heading">
                {files.length} uncommitted file{files.length === 1 ? "" : "s"}
                {overdue > 0 ? `, ${overdue} left over ${formatAge(maxAge)}` : ""}
            </div>
            <div className="hcd-col hcd-gap-xs">
                {files.map((f) => (
                    <div key={f.path} className={`hcd-asset-issue-item ${f.age_hours > maxAge ? "hcd-text-error" : ""}`}>
                        [{f.state}] {f.path} ({formatAge(f.age_hours)})
                    </div>
                ))}
            </div>
            <DraftFilesFault paths={draftFiles} />
            <DraftPostsNote count={drafts} />
        </div>
    );
}

function DraftFilesFault({ paths }) {
    if (!paths.length) return null;
    return (
        <div>
            <div className="hcd-asset-issue-heading">
                {paths.length} draft post file{paths.length === 1 ? "" : "s"} in the checkout: a draft lives in the database and has no file here
            </div>
            <div className="hcd-col hcd-gap-xs">
                {paths.map((path) => (
                    <div key={path} className="hcd-asset-issue-item hcd-text-error">{path}</div>
                ))}
            </div>
        </div>
    );
}

function DraftPostsNote({ count }) {
    if (!count) return null;
    return (
        <p className="hcd-text-muted hcd-m0">
            {count} draft post{count === 1 ? "" : "s"}, held in the content app, not counted
        </p>
    );
}

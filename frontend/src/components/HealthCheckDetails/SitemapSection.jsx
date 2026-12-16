import React from "react";
import { plural } from "../../utils/plural";

// Red means a failure, and only a failure. Any other status -- absent,
// "skipped", a value this page has not been taught -- used to fall through to
// the red cancel icon, so "No video content detected on the homepage", which
// is not a problem, was drawn as one.
function StatusIcon({ status }) {
    if (status === "pass") {
        return <span className="material-symbols-outlined hcd-text-success" aria-label="pass">check_circle</span>;
    }
    if (status === "fail" || status === "error") {
        return <span className="material-symbols-outlined hcd-text-error" aria-label="fail">cancel</span>;
    }
    return <span className="material-symbols-outlined hcd-text-muted" aria-label="not assessed">remove_circle</span>;
}

export function SitemapSection({ sitemap }) {
    if (!sitemap) {
        return null;
    }

    const sitemaps = sitemap.sitemaps || {};
    const videoCoverage = sitemap.video_coverage || {};
    const regular = sitemaps.regular_sitemaps || [];
    const video = sitemaps.video_sitemaps || [];
    const indexes = sitemaps.sitemap_indexes || [];
    const errors = sitemaps.errors || [];

    return (
        <div className="hcd-col hcd-gap-lg">
            {errors.length > 0 && (
                <div>
                    <div className="hcd-asset-issue-heading">Discovery Issues</div>
                    <div className="hcd-col hcd-gap-xs">
                        {errors.map((err, i) => (
                            <div key={i} className="hcd-row hcd-gap-sm hcd-static-check-row">
                                <StatusIcon status="fail" />
                                <span className="hcd-text-muted">{err}</span>
                            </div>
                        ))}
                    </div>
                </div>
            )}

            {indexes.length > 0 && (
                <div>
                    <div className="hcd-asset-issue-heading">Sitemap Indexes</div>
                    <div className="hcd-col hcd-gap-xs">
                        {indexes.map((idx, i) => (
                            <div key={i} className="hcd-row hcd-gap-sm hcd-static-check-row">
                                <StatusIcon status="pass" />
                                <span>{idx.url}</span>
                                <span className="hcd-text-muted">{plural(idx.sub_sitemap_count, "sub-sitemap")}</span>
                            </div>
                        ))}
                    </div>
                </div>
            )}

            {regular.length > 0 && (
                <div>
                    <div className="hcd-asset-issue-heading">Sitemaps</div>
                    <div className="hcd-col hcd-gap-xs">
                        {regular.map((sm, i) => (
                            <div key={i} className="hcd-row hcd-gap-sm hcd-static-check-row">
                                <StatusIcon status={sm.status} />
                                <span>{sm.url}</span>
                                <span className="hcd-text-muted">
                                    {plural(sm.url_count, "URL")}{sm.issues?.length > 0 ? ` — ${sm.issues.join("; ")}` : ""}
                                </span>
                            </div>
                        ))}
                    </div>
                </div>
            )}

            {video.length > 0 && (
                <div>
                    <div className="hcd-asset-issue-heading">Video Sitemaps</div>
                    <div className="hcd-col hcd-gap-xs">
                        {video.map((sm, i) => (
                            <div key={i} className="hcd-row hcd-gap-sm hcd-static-check-row">
                                <StatusIcon status={sm.status} />
                                <span>{sm.url}</span>
                                <span className="hcd-text-muted">
                                    {sm.video_entry_count} video entr{sm.video_entry_count === 1 ? "y" : "ies"}
                                    {sm.invalid_entries?.length > 0 ? ` — ${sm.invalid_entries.join("; ")}` : ""}
                                </span>
                            </div>
                        ))}
                    </div>
                </div>
            )}

            <div className="hcd-row hcd-gap-sm hcd-static-check-row">
                <StatusIcon status={videoCoverage.status} />
                <strong>Video Content Coverage</strong>
                <span className="hcd-text-muted">
                    {videoCoverage.status === "fail"
                        ? videoCoverage.error
                        : videoCoverage.homepage_has_video
                            ? "Homepage video content is covered by a video sitemap"
                            : "No video content detected on the homepage"}
                </span>
            </div>
        </div>
    );
}

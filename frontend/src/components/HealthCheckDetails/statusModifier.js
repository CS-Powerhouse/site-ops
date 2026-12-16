// Maps overall_status to the modifier suffix for the explanation banner's
// border/icon colour classes. Used to also feed the status badge's own
// colour -- that moved to getHealthTone (siteStaleness.js) when the app's
// five separate badge implementations were consolidated into one, since the
// badge and this banner disagree on what an unrecognised status means (the
// badge treats it as an error; this banner's "healthy" catch-all just means
// "nothing else flagged", which is a different, correct default here).
export function statusModifier(overallStatus) {
    if (overallStatus === "critical") return "critical";
    if (overallStatus === "degraded") return "degraded";
    if (overallStatus === "notice") return "notice";
    return "healthy";
}

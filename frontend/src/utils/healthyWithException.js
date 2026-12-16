// "Healthy with exception": every functional check passed, but an admin
// accepted a visual diff or a console error. The one place that knows the raw
// status string, the short label every badge shows for it and the explanation
// on hover -- four files used to spell each of these out for themselves.

/** The overall_status the backend stores for it (src/health/severity.py, EXCEPTION). */
export const HEALTHY_WITH_EXCEPTION = "healthy with exception";

/** The label a badge shows for it. */
export const HEALTHY_WITH_EXCEPTION_LABEL = "HEALTHY*";

/** The hover text that explains the asterisk. */
export const HEALTHY_WITH_EXCEPTION_TITLE =
    "Healthy with Exceptions: All functional checks passed, but visual diffs or console errors were accepted by an admin.";

/** Is this raw overall_status the healthy-with-exception verdict? */
export const isHealthyWithException = (status) => (status || "").toLowerCase() === HEALTHY_WITH_EXCEPTION;

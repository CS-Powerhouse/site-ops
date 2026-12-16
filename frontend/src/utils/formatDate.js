// One shared date renderer, per the drive-wide rule (the hub's
// DESIGN_SYSTEM.md): every date shown to a person renders as mm/dd/YYYY,
// through one shared helper per project rather than a format string --
// or a locale-dependent toLocaleString()/toLocaleDateString()/
// toLocaleTimeString() call -- at each call site. A survey behind that rule
// found thirteen different date formats across one app's templates, two of
// them on the same page, and not one of them was the requested format.
//
// Display only. Storage stays ISO 8601 -- nothing here touches how a
// timestamp is sent to the API or kept in state, only how it's rendered.

function pad2(n) {
    return String(n).padStart(2, "0");
}

function parse(value) {
    if (!value) return null;
    const d = value instanceof Date ? value : new Date(value);
    return isNaN(d.getTime()) ? null : d;
}

/** mm/dd/yyyy, e.g. "09/06/2026". `fallback` is returned for a missing or
 * unparseable value, matching whatever placeholder text the call site
 * already showed ("N/A", "Never checked", ""). */
export function formatDate(value, fallback = "") {
    const d = parse(value);
    if (!d) return fallback;
    return `${pad2(d.getMonth() + 1)}/${pad2(d.getDate())}/${d.getFullYear()}`;
}

/** h:mm AM/PM, e.g. "7:41 PM" -- the hour is deliberately unpadded; "07:41 PM"
 * reads as a timetable rather than a time. */
export function formatTime(value, fallback = "") {
    const d = parse(value);
    if (!d) return fallback;
    const hour24 = d.getHours();
    const ampm = hour24 >= 12 ? "PM" : "AM";
    const hour = hour24 % 12 || 12;
    return `${hour}:${pad2(d.getMinutes())} ${ampm}`;
}

/** mm/dd/yyyy h:mm AM/PM, e.g. "09/06/2026 7:41 PM" -- a date carrying a time
 * keeps the same date part, with the hour unpadded. */
export function formatDateTime(value, fallback = "") {
    const d = parse(value);
    if (!d) return fallback;
    return `${formatDate(d)} ${formatTime(d)}`;
}

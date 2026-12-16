// A filter qualifies a view rather than choosing one, so its selection lives
// in a query parameter (`?status=critical,degraded`): a filtered list is
// shareable, survives a reload, and a link means the same thing to whoever
// opens it. Written with replaceState, so narrowing a list never buries the
// back button.

const SEPARATOR = ",";

/** The values a list parameter holds in `search`, in order, without blanks or repeats. */
export function readQueryList(param, search = window.location.search) {
    const raw = new URLSearchParams(search).get(param) || "";
    return [...new Set(raw.split(SEPARATOR).map((value) => value.trim()).filter(Boolean))];
}

/** The `search` string with `param` set to `values`, or removed when there are none. */
export function withQueryList(search, param, values) {
    const params = new URLSearchParams(search);
    if (values.length > 0) {
        params.set(param, values.join(SEPARATOR));
    } else {
        params.delete(param);
    }
    const query = params.toString();
    return query ? `?${query.replaceAll("%2C", SEPARATOR)}` : "";
}

/** `list` with `value` added, or removed if it was already there. */
export function toggleInList(list, value) {
    return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

// A count with its noun in the form that agrees with it: "1 path", "2 paths". One copy, so no reading on the
// dashboard says "1 paths" or "2 issue" again (both did, until 12/12/2026).

/** `count` followed by `noun`, with an "s" unless the count is exactly one. */
export const plural = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;

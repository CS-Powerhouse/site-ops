// Which sites are the operator's own and which are hosted for a client.
//
// `ownership` is "internal" by default and "client" for a site hosted for
// someone else (src/config/loader.py). The landing view shows the two as
// separate sections rather than a filter, because he wants to see both at
// once -- a rule that began on the retired Fleet dashboard (09/19/2026) and
// moved with it into Site Cards.

export const OWNERSHIP_CLIENT = "client";
export const OWNERSHIP_INTERNAL = "internal";

export const OWNERSHIP_SECTIONS = [
    { key: OWNERSHIP_INTERNAL, title: "My sites" },
    { key: OWNERSHIP_CLIENT, title: "Client sites" },
];

/** A site's ownership, reading anything other than "client" as internal. */
export const ownershipOf = (site) => (site?.ownership === OWNERSHIP_CLIENT ? OWNERSHIP_CLIENT : OWNERSHIP_INTERNAL);

/**
 * The sites split into ownership sections, in display order, keeping each
 * section's sites in the order given. An empty section is left out, so a
 * portfolio with no client sites renders one section, not a heading over
 * nothing.
 */
export const groupSitesByOwnership = (sites) =>
    OWNERSHIP_SECTIONS
        .map((section) => ({ ...section, sites: (sites || []).filter((site) => ownershipOf(site) === section.key) }))
        .filter((section) => section.sites.length > 0);

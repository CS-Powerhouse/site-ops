/**
 * Per-form results from a report's static checks, whichever shape the report
 * was saved in.
 *
 * Reports saved before forms became a list (09/22/2026) carry one
 * `contact_form` and one `form_defences` result instead of the by-name maps,
 * and the Forms panel read only the maps -- so every older report said the
 * site had no form. Those single results are filed under the name the
 * backend has always used for a site's one legacy form, which is also the
 * name its other checks' results carry.
 */

/** forms_manifest.LEGACY_FORM_NAME on the backend. */
export const LEGACY_FORM_NAME = "contact_form";

/** What the old single-form check answered for a site with no form at all. */
const NOT_CONFIGURED_REASON = "not configured";

function isPlaceholder(result) {
    return !result?.status
        || result.status === "not_applicable"
        || (result.status === "skipped" && result.reason === NOT_CONFIGURED_REASON);
}

function byName(map, legacyResult) {
    if (map) return map;
    return isPlaceholder(legacyResult) ? {} : { [LEGACY_FORM_NAME]: legacyResult };
}

export function formResultsByName(staticChecks, formEnforcement) {
    return {
        contactForms: byName(staticChecks?.contact_forms, staticChecks?.contact_form),
        defencesByForm: byName(staticChecks?.form_defences_by_form, staticChecks?.form_defences),
        enforcementByForm: byName(formEnforcement?.forms, formEnforcement),
    };
}

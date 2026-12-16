import { useState, useEffect } from "react";

const MANAGE_SITES_TABS = {
    // Opens on the sites already configured: the WordPress scan used to be
    // first, on an estate with no WordPress site (review 3.B).
    "/manage-sites": "configured",
    "/manage-sites/discovered": "discovered",
    "/manage-sites/add": "add",
    "/manage-sites/configured": "configured",
};

// Old addresses that still open the admin page on a given tab.
const ADMIN_TAB_ALIASES = { "/logs": "logs", "/profiles": "profiles" };

const DASHBOARD = { view: "dashboard", siteName: null, healthCheckId: null };

/**
 * What the address bar says to show: the view, the site and health check it
 * names, and the tab it opens. Re-read on every popstate, which navigate()
 * dispatches. `manageSitesTab` and `adminTab` keep their last value when the
 * address does not name one, as they always have.
 */
export function routeFor(path) {
    if (path in MANAGE_SITES_TABS) {
        return { ...DASHBOARD, view: "manage-sites", manageSitesTab: MANAGE_SITES_TABS[path] };
    }
    const edit = path.match(/^\/site\/([^/]+)\/edit\/?$/);
    if (edit) {
        return { view: "edit", siteName: edit[1] };
    }
    const details = path.match(/^\/site\/([^/]+)\/details/);
    if (details) {
        return { view: "details", siteName: details[1], healthCheckId: null };
    }
    const healthCheck = path.match(/^\/site\/([^/]+)\/health-check\/([^/]+)\/?$/);
    if (healthCheck) {
        return { view: "health-check-details", siteName: healthCheck[1], healthCheckId: healthCheck[2] };
    }
    if (path === "/setup") {
        return { ...DASHBOARD, view: "setup" };
    }
    if (path === "/design-system") {
        return { ...DASHBOARD, view: "design-system" };
    }
    if (path === "/production-health") {
        // The Fleet dashboard this address used to open was retired as a
        // duplicate of the Site Cards Details view, which now carries the same
        // health indicators -- see site-ops UI review, 2026-09-11. The old
        // address still resolves -- bookmarks and the standalone
        // health-dashboard mode both used it -- but it rewrites itself so what
        // is on screen and what is in the address bar stay the same thing.
        window.history.replaceState({}, "", "/");
        return DASHBOARD;
    }
    if (path in ADMIN_TAB_ALIASES) {
        return { ...DASHBOARD, view: "admin", adminTab: ADMIN_TAB_ALIASES[path] };
    }
    if (path === "/admin") {
        return { ...DASHBOARD, view: "admin" };
    }
    // "/", "/sites", and anything unrecognised -- including a /site/ address
    // that matches none of the patterns above.
    return DASHBOARD;
}

export function useAppRoute() {
    const [route, setRoute] = useState({ ...DASHBOARD, manageSitesTab: "configured", adminTab: "logs" });

    useEffect(() => {
        const follow = () => setRoute((prev) => ({ ...prev, ...routeFor(window.location.pathname) }));
        follow();
        window.addEventListener("popstate", follow);
        return () => window.removeEventListener("popstate", follow);
    }, []);

    const setAdminTab = (adminTab) => setRoute((prev) => ({ ...prev, adminTab }));
    const showDashboard = () => setRoute((prev) => ({ ...prev, ...DASHBOARD }));

    return { route, setAdminTab, showDashboard };
}

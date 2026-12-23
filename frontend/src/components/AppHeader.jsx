import React from "react";
import ThemeToggle from "./ThemeToggle";
import { useEdition } from "../hooks/useEdition";
import { followInApp } from "../utils/navigation";

/**
 * The main navigation, in the order a person uses it: the sites, then
 * managing them, then the admin settings. `views` lists every route view a
 * destination counts as current for, so a site's own pages keep "Site Cards"
 * lit and the header always says where you are.
 */
export const NAV_ITEMS = [
    { href: "/", icon: "grid_view", label: "Site Cards", views: ["dashboard", "details", "health-check-details", "edit"] },
    { href: "/manage-sites", icon: "tune", label: "Manage Sites", views: ["manage-sites"] },
    // The design-system page is reached from Admin Settings, so Admin stays lit on it.
    { href: "/admin", icon: "settings", label: "Admin", views: ["admin", "design-system"] },
    // Help is the setup walkthrough, reopened any time.
    { href: "/setup", icon: "help", label: "Help", views: ["setup"] },
];

function NavLink({ item, current }) {
    return (
        <a
            href={item.href}
            className={`md-button ${current ? "md-button-primary" : "md-button-outlined"}`}
            aria-current={current ? "page" : undefined}
            onClick={(event) => followInApp(event, item.href)}
        >
            <span className="material-symbols-outlined" aria-hidden="true">{item.icon}</span>{" "}
            <span className="header-action-label">{item.label}</span>
        </a>
    );
}

/**
 * Out of this app, to the program that lists and ends what is running on this
 * machine; nothing in an edition that has none. It asks for itself, so the
 * question goes out only once signed in: asked before, it is refused and the
 * link would stay missing until a reload.
 */
function RunningLink() {
    const { process_view: view } = useEdition();
    if (!view) return null;
    return (
        <a
            href={view.url}
            target="_blank"
            rel="noreferrer"
            className="md-button md-button-outlined header-action-running"
            title={`See or end what is running on this machine (opens ${view.name})`}
        >
            <span className="material-symbols-outlined" aria-hidden="true">memory</span>{" "}
            <span className="header-action-label">Running</span>
        </a>
    );
}

/**
 * The brand (home), and once signed in the main navigation, theme switch and
 * Forget token. A standalone health-dashboard process shows no navigation.
 */
export default function AppHeader({ isAuthenticated, appMode, currentView, onLogout }) {
    const showNavigation = appMode !== "health-dashboard";
    return (
        <header className="app-header">
            <a className="brand" href="/" title="Site Cards" onClick={(event) => followInApp(event, "/")}>
                <span className="material-symbols-outlined logo-icon" aria-hidden="true">dns</span>
                <h1>Site Ops</h1>
            </a>
            {isAuthenticated && (
                <nav className="header-actions" aria-label="Main">
                    {showNavigation &&
                        NAV_ITEMS.map((item) => (
                            <NavLink key={item.href} item={item} current={item.views.includes(currentView)} />
                        ))}
                    {showNavigation && <RunningLink />}
                    <ThemeToggle />
                    <button
                        type="button"
                        className="md-button md-button-outlined header-action-logout"
                        onClick={onLogout}
                        title="Forget the API token stored in this browser. Nothing on the server changes."
                    >
                        <span className="material-symbols-outlined" aria-hidden="true">key_off</span>{" "}
                        <span className="header-action-label">Forget token</span>
                    </button>
                </nav>
            )}
        </header>
    );
}

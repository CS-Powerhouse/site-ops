import { useState, useEffect } from "react";
import { pushUrl } from "../../utils/navigation";

const WORDPRESS_ONLY_TABS = ["updates", "users", "security"];

const tabFromUrl = () => new URLSearchParams(window.location.search).get("tab") || "overview";

/** The open tab, kept in the address bar's `?tab=` so it survives a reload and Back. */
export function useSiteDetailsTab(siteName, isStaticSite) {
    const [activeTab, setActiveTab] = useState(tabFromUrl);

    useEffect(() => {
        const followUrl = () => setActiveTab(tabFromUrl());
        followUrl();
        window.addEventListener("popstate", followUrl);
        return () => window.removeEventListener("popstate", followUrl);
    }, [siteName]);

    // Updates, User Management and Security Audit run WP-CLI over SSH, so they
    // mean nothing for a static site -- and every registered site is static
    // today. Their tabs are hidden for one; this puts a bookmarked ?tab=users
    // or ?tab=security back on Overview instead of rendering a panel whose
    // only possible result is an error.
    useEffect(() => {
        if (isStaticSite && WORDPRESS_ONLY_TABS.includes(activeTab)) {
            setActiveTab("overview");
            window.history.replaceState({}, "", `/site/${siteName}/details`);
        }
    }, [isStaticSite, activeTab, siteName]);

    const changeTab = (tabName) => {
        setActiveTab(tabName);
        const url = tabName === "overview" ? `/site/${siteName}/details` : `/site/${siteName}/details?tab=${tabName}`;
        pushUrl(url);
    };

    return [activeTab, changeTab];
}

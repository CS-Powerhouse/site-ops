import React, { useState, useEffect } from "react";
import api from "./services/api";
import { showToast } from "./services/toast";
import { useSitesContext } from "./context/SitesContext";
import { useTaskPolling } from "./hooks/useTaskPolling";
import { useConfirm } from "./hooks/useConfirm";
import { useAppRoute } from "./hooks/useAppRoute";
import { useActivityHistory } from "./hooks/useActivityHistory";
import { useBackgroundSiteChecks } from "./hooks/useBackgroundSiteChecks";
import { useSystemMode } from "./hooks/useSystemMode";
import { navigate, pushUrl } from "./utils/navigation";
import { takeTokenFromAddress } from "./utils/signIn";
import ErrorBoundary from "./components/ErrorBoundary";
import ToastContainer from "./components/ToastContainer";
import TopStatusContainer from "./components/TopStatusContainer";
import AuthOverlay from "./components/AuthOverlay";
import AppHeader from "./components/AppHeader";
import AppFooter from "./components/AppFooter";
import DashboardView from "./components/DashboardView";
import DesignSystemPage from "./components/DesignSystemPage";
import NotFoundView from "./components/NotFoundView";
import SiteDetails from "./components/SiteDetails";
import AddSiteForm from "./components/AddSiteForm";
import HealthCheckDetails from "./components/HealthCheckDetails";
import ManageSitesView from "./components/ManageSites";
import AdminView from "./components/admin/AdminView";
import SetupWalkthrough from "./components/SetupWalkthrough";

/** Signed in already, or by the token the installer put in the address (utils/signIn.js). */
function startSignedIn() {
    const fromAddress = takeTokenFromAddress();
    if (fromAddress) api.setToken(fromAddress);
    return api.hasToken();
}

/**
 * The shell: sign-in, the site list every view shares, and which view the
 * address bar says to show. Each view owns its own state; the background
 * checks the dashboard starts live in useBackgroundSiteChecks.
 */
export default function App() {
    const sitesContext = useSitesContext();
    const { pollTaskWithDelay } = useTaskPolling();
    const { confirm, confirmDialog } = useConfirm();
    const { route, setAdminTab, showDashboard } = useAppRoute();
    const activity = useActivityHistory();
    const [isAuthenticated, setIsAuthenticated] = useState(startSignedIn);
    const { appMode, designSystemPage } = useSystemMode(isAuthenticated);
    const [sites, setSites] = useState([]);
    const [loadingSites, setLoadingSites] = useState(false);
    // The walkthrough opens by itself when the first list comes back empty, and stays open while the
    // first site is added: the list is no longer empty then, but the person is not finished.
    const [sitesLoaded, setSitesLoaded] = useState(false);
    const [setupOpened, setSetupOpened] = useState(false);
    const [setupDismissed, setSetupDismissed] = useState(false);

    async function loadSites() {
        if (!api.hasToken()) return;
        setLoadingSites(true);
        try {
            const data = await api.getSites();
            setSites(data);
            setSitesLoaded(true);
            sitesContext?.setSites?.(data);
            checks.scanStaleUpdates(data);
            checks.remindStaleServerHealth(data);
        } catch (error) {
            // A 401 also fires the "unauthorized" event handled below.
            console.error("Failed to load sites:", error);
        } finally {
            setLoadingSites(false);
        }
    }

    const checks = useBackgroundSiteChecks({ sitesContext, pollTaskWithDelay, onCheckFinished: loadSites });

    useEffect(() => {
        if (isAuthenticated) {
            loadSites();
        }

        const handleUnauthorized = () => {
            setIsAuthenticated(false);
            navigate("/");
        };
        window.addEventListener("unauthorized", handleUnauthorized);
        return () => window.removeEventListener("unauthorized", handleUnauthorized);
    }, [isAuthenticated]);

    useEffect(() => {
        if (isAuthenticated && sitesLoaded && sites.length === 0 && !setupDismissed) setSetupOpened(true);
    }, [isAuthenticated, sitesLoaded, sites.length, setupDismissed]);

    const finishSetup = () => {
        setSetupDismissed(true);
        setSetupOpened(false);
        navigate("/");
    };

    // Just the auth flag: the [isAuthenticated] effect above reacts to it and
    // does the loading. Loading here too made every fresh login run two rounds
    // of every site's server-health status request and two near-simultaneous
    // "Server health check due" reminders for the same stale sites.
    const handleAuthenticated = () => setIsAuthenticated(true);

    const handleLogout = async () => {
        const ok = await confirm({
            title: "Forget the API token?",
            message:
                "This browser will forget the stored API token and ask for it again next time. "
                + "Nothing on the server or on any site changes.",
            confirmLabel: "Forget token",
        });
        if (!ok) return;
        api.clearToken();
        setIsAuthenticated(false);
        setSites([]);
        setSitesLoaded(false);
        pushUrl("/");
        showDashboard();
        showToast("Logged out successfully.", "success");
    };

    const goHomeAndReload = () => {
        navigate("/");
        loadSites();
    };

    const { view, siteName, healthCheckId } = route;
    const showSetup = isAuthenticated && (view === "setup" || (view === "dashboard" && setupOpened && !setupDismissed));

    return (
        <div className="app-wrapper">
            <AuthOverlay isOpen={!isAuthenticated} onAuthenticated={handleAuthenticated} />
            <AppHeader isAuthenticated={isAuthenticated} appMode={appMode} currentView={view} onLogout={handleLogout} />

            <main className="app-container app-container--wide">
                {isAuthenticated && <TopStatusContainer onActivityLogged={activity.record} />}
                {/* Scoped per view: navigating to another view clears a caught error. */}
                <ErrorBoundary key={`${view}:${siteName || ""}:${route.adminTab}`}>
                    {/* DESIGN_SYSTEM_PAGE: shown while on, not found while off, nothing until the backend says. */}
                    {isAuthenticated && view === "design-system" && designSystemPage === true && <DesignSystemPage />}
                    {isAuthenticated && view === "design-system" && designSystemPage === false && <NotFoundView />}
                    {isAuthenticated && view === "manage-sites" && (
                        <ManageSitesView initialTab={route.manageSitesTab} onBackToDashboard={() => navigate("/")} onSitesUpdated={loadSites} />
                    )}
                    {showSetup && (
                        <SetupWalkthrough
                            sites={sites}
                            onSiteAdded={loadSites}
                            onRequestCheck={checks.requestSiteCheck}
                            onFinish={finishSetup}
                        />
                    )}
                    {isAuthenticated && view === "dashboard" && !showSetup && (
                        <DashboardView
                            sites={sites}
                            loading={loadingSites}
                            onRefresh={loadSites}
                            onCheckStale={() => checks.checkStaleHealth(sites)}
                            onRequestCheck={checks.requestSiteCheck}
                        />
                    )}
                    {isAuthenticated && view === "details" && siteName && (
                        <SiteDetails
                            siteName={siteName}
                            onBack={goHomeAndReload}
                            onEditClick={(site) => navigate(`/site/${site.site_name}/edit`)}
                            onCloneClick={(site) => navigate(`/manage-sites/add?clone=${site.site_name}`)}
                        />
                    )}
                    {isAuthenticated && view === "health-check-details" && siteName && healthCheckId && (
                        <HealthCheckDetails
                            siteName={siteName}
                            healthCheckId={healthCheckId}
                            onBack={() => navigate(`/site/${siteName}/details`)}
                        />
                    )}
                    {isAuthenticated && view === "edit" && (
                        <AddSiteForm
                            siteNameFromUrl={siteName}
                            onCancel={() => navigate(siteName ? `/site/${siteName}/details` : "/")}
                            onSuccess={(editedName) => {
                                navigate(`/site/${editedName}/details`);
                                loadSites();
                            }}
                            onDeleteSuccess={() => {
                                pushUrl("/");
                                showDashboard();
                                loadSites();
                            }}
                            onManageProfiles={() => navigate("/profiles")}
                        />
                    )}
                    {isAuthenticated && view === "admin" && (
                        <AdminView
                            activeTab={route.adminTab}
                            onTabChange={setAdminTab}
                            sites={sites}
                            onSitesChanged={loadSites}
                            activity={activity}
                            confirm={confirm}
                            showDesignSystemLink={designSystemPage === true}
                            onBack={() => navigate("/")}
                        />
                    )}
                </ErrorBoundary>
            </main>

            {isAuthenticated && <AppFooter />}
            <ToastContainer />
            {confirmDialog}
        </div>
    );
}

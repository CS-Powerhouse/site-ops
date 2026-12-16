import { useState } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";

const GIT_TASKS = {
    init: { match: "Initialize Git", successMsg: "Git repository initialized successfully!" },
    push: { match: "Git push", successMsg: "Git repository pushed successfully!" },
};

/**
 * What the site's server says about it: per-site git (WordPress-era) and the
 * static-site server health checks (mail queue, .htaccess drift, stray .php).
 */
export function useSiteServerStatus(siteName, { pollTask }) {
    const [gitStatus, setGitStatus] = useState(null);
    const [loadingGit, setLoadingGit] = useState(false);
    const [serverHealth, setServerHealth] = useState(null);
    const [loadingServerHealth, setLoadingServerHealth] = useState(false);

    const loadGitStatus = async () => {
        setLoadingGit(true);
        try {
            setGitStatus(await api.getGitStatus(siteName));
        } catch (error) {
            console.error("Failed to load git status:", error);
        } finally {
            setLoadingGit(false);
        }
    };

    const loadServerHealth = async () => {
        setLoadingServerHealth(true);
        try {
            setServerHealth(await api.getServerHealthStatus(siteName));
        } catch (error) {
            console.error("Failed to load server health status:", error);
        } finally {
            setLoadingServerHealth(false);
        }
    };

    const runServerHealthCheck = async () => {
        try {
            const resp = await api.runServerHealthCheck(siteName);
            showToast("Server health check started (mail queue, .htaccess drift, unexpected .php files)...", "info");
            pollTask(resp.task_id, "Server health check completed.", loadServerHealth);
        } catch (error) {
            showToast(`Failed to start server health check: ${error.message}`, "error");
        }
    };

    const startGitTask = async (start, startedMsg, successMsg, failureLabel) => {
        try {
            const resp = await start(siteName);
            showToast(startedMsg, "info");
            pollTask(resp.task_id, successMsg, loadGitStatus);
        } catch (error) {
            showToast(`Failed to start ${failureLabel}: ${error.message}`, "error");
        }
    };

    const initGit = () => startGitTask(api.initGitRepo, "Git initialization started...", GIT_TASKS.init.successMsg, "Git initialization");
    const pushGit = () => startGitTask(api.pushGitRepo, "Git push started...", GIT_TASKS.push.successMsg, "Git push");

    // A git task still running when the page opens is picked up again with
    // the same outcome it would have had if started here.
    const resumableTasks = [
        { match: GIT_TASKS.init.match, successMsg: GIT_TASKS.init.successMsg, callback: loadGitStatus },
        { match: GIT_TASKS.push.match, successMsg: GIT_TASKS.push.successMsg, callback: loadGitStatus },
    ];

    const reset = () => setGitStatus(null);

    return {
        gitStatus, loadingGit, serverHealth, loadingServerHealth,
        loadGitStatus, loadServerHealth, runServerHealthCheck, initGit, pushGit,
        resumableTasks, reset,
    };
}

import { useState, useRef, useEffect, useCallback } from "react";
import api from "../services/api";
import { showToast } from "../services/toast";

export const POLL_INTERVAL_MS = 2000;
// A status request that fails this many times in a row ends the poll; one
// dropped request (a backend restart, a Wi-Fi blip) does not.
export const MAX_CONSECUTIVE_ERRORS = 3;

// What a person sees when a task starts and its caller said nothing more specific.
export const TASK_STARTED = "Working on it in the background. A note appears here when it is done.";

const PLACEHOLDER = { name: "Loading operation details...", status: "running", progress: "Initializing..." };

/**
 * Follows background tasks until they end, one status request at a time.
 *
 * The callback is the contract: it is called exactly once per task, with
 * `(result)` when the task completed and `(null, error)` when it failed or
 * could no longer be followed -- so a button a caller disabled while the task
 * ran is always released. Which tasks are followed is held in a ref, not in
 * render state, so a second request for the same task is refused even from a
 * closure rendered before the first one started.
 *
 * `messages` is `{ started, done }`, or just the `done` text, in which case the
 * start is announced with TASK_STARTED.
 */
export function useTaskPolling() {
    const [activeTasks, setActiveTasks] = useState({});
    const timersRef = useRef({});
    const followedRef = useRef(new Set());

    useEffect(() => {
        const timers = timersRef.current;
        return () => Object.values(timers).forEach(clearTimeout);
    }, []);

    const forget = useCallback((taskId) => {
        clearTimeout(timersRef.current[taskId]);
        delete timersRef.current[taskId];
        followedRef.current.delete(taskId);
        setActiveTasks((prev) => {
            const next = { ...prev };
            delete next[taskId];
            return next;
        });
    }, []);

    const pollTask = useCallback((taskId, messages, callback) => {
        if (followedRef.current.has(taskId)) return;
        followedRef.current.add(taskId);
        const { started = TASK_STARTED, done: successMsg } = typeof messages === "string" ? { done: messages } : messages;

        showToast(started, "info");
        setActiveTasks((prev) => ({ ...prev, [taskId]: { task_id: taskId, ...PLACEHOLDER } }));

        let consecutiveErrors = 0;
        const finish = (result, error) => {
            forget(taskId);
            callback?.(result, error);
        };

        const checkTask = async () => {
            if (!followedRef.current.has(taskId)) return;
            try {
                const task = await api.getTaskStatus(taskId);
                consecutiveErrors = 0;
                if (task.status === "completed") {
                    showToast(successMsg, "success");
                    finish(task.result);
                    return;
                }
                if (task.status === "failed") {
                    showToast(`Operation failed: ${task.error}`, "error");
                    finish(null, task.error);
                    return;
                }
                setActiveTasks((prev) => (prev[taskId] ? { ...prev, [taskId]: task } : prev));
            } catch (error) {
                consecutiveErrors += 1;
                if (consecutiveErrors >= MAX_CONSECUTIVE_ERRORS) {
                    showToast(`Lost track of a background task: ${error.message}`, "error");
                    finish(null, error.message);
                    return;
                }
            }
            timersRef.current[taskId] = setTimeout(checkTask, POLL_INTERVAL_MS);
        };

        checkTask();
    }, [forget]);

    const pollTaskWithDelay = useCallback((taskId, messages, callback, delayMs = 0) => {
        if (delayMs <= 0) {
            pollTask(taskId, messages, callback);
            return;
        }
        if (timersRef.current[taskId] || followedRef.current.has(taskId)) return;
        timersRef.current[taskId] = setTimeout(() => {
            delete timersRef.current[taskId];
            pollTask(taskId, messages, callback);
        }, delayMs);
    }, [pollTask]);

    return {
        pollTask,
        pollTaskWithDelay,
        isPolling: Object.keys(activeTasks).length > 0,
        activeTasks,
    };
}

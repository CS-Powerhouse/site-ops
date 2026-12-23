/** The Admin page's tabs, in order; each one's key is also its address, `/admin/<key>` (useAppRoute.js). */
export const ADMIN_TABS = Object.freeze([
    // Activity first: a newcomer opening Admin sees what the app has done, not a
    // form asking for SSH credentials most sites never need (fresh-reviewer pass, 11/27/2026).
    { key: "logs", icon: "terminal", label: "Activity Logs" },
    { key: "profiles", icon: "key", label: "Server Logins" },
    { key: "backups", icon: "backup", label: "Backups" },
    { key: "notes", icon: "description", label: "Notes" },
    { key: "maintenance", icon: "delete_sweep", label: "Disk Maintenance" },
]);

export const DEFAULT_ADMIN_TAB = ADMIN_TABS[0].key;

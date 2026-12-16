import { useState, useEffect, useRef } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";

export const SITE_KINDS = { static: "static", wordpress: "wordpress" };

// A new site starts as a static site, which needs only its address and can be
// Ready at once; a WordPress site is Ready only after its connection test.
export const EMPTY_SITE_FORM = {
    kind: SITE_KINDS.static,
    siteName: "",
    displayName: "",
    healthCheckUrl: "",
    domain: "",
    // True to match a new site's default; false made the checkbox visibly flip after mount.
    includeMedia: true,
    credentialProfile: "",
    sshHost: "",
    sshUser: "",
    staticRoot: "",
    wpPath: "",
    dbHost: "localhost",
    dbName: "",
    dbUser: "",
    dbPassword: "",
    status: "Ready",
    ownership: "internal",
    cloneCredentialsFrom: "",
};

export const isStatic = (form) => form.kind === SITE_KINDS.static;

/** The form's fields for an existing site; a clone gets a "-copy" slug and starts In Progress. */
export function formFromSite(site, { clone }) {
    return {
        ...EMPTY_SITE_FORM,
        // A stored site with no kind is a WordPress one (the site model's default).
        kind: site.kind || SITE_KINDS.wordpress,
        siteName: clone ? (site.site_name ? `${site.site_name}-copy` : "") : site.site_name || "",
        displayName: clone ? (site.display_name ? `${site.display_name} (Copy)` : "") : site.display_name || "",
        status: clone ? "In Progress" : site.status || "In Progress",
        cloneCredentialsFrom: clone ? site.site_name || "" : "",
        ownership: site.ownership || "internal",
        healthCheckUrl: site.health_check_url || "",
        includeMedia: site.include_media === true,
        credentialProfile: site.credential_profile || "",
        sshHost: site.ssh_host || "",
        sshUser: site.ssh_user || "",
        staticRoot: site.static_root || "",
        wpPath: site.wp_path || "",
        dbHost: site.db_host || "localhost",
        dbName: site.db_name || "",
        dbUser: site.db_user || "",
        domain: site.domain || "",
        // The stored password is never sent back; blank keeps it.
        dbPassword: "",
    };
}

/**
 * The add/update payload for the form's fields. A blank password is left out so
 * the stored one is kept; a static site sends no WordPress or database fields.
 */
export function payloadFromForm(form, { clone }) {
    const staticSite = isStatic(form);
    const payload = {
        kind: form.kind,
        display_name: form.displayName,
        status: form.status,
        ownership: form.ownership,
        health_check_url: form.healthCheckUrl || null,
        credential_profile: form.credentialProfile || null,
        ssh_host: form.sshHost || null,
        ssh_user: form.sshUser || null,
        static_root: staticSite ? form.staticRoot || null : null,
        wp_path: staticSite ? null : form.wpPath || null,
        // The site model holds a host for every site, so a static one keeps the default.
        db_host: staticSite ? "localhost" : form.dbHost || "localhost",
        db_name: staticSite ? null : form.dbName || null,
        db_user: staticSite ? null : form.dbUser || null,
        include_media: staticSite ? false : form.includeMedia,
        domain: form.domain || null,
    };
    if (form.dbPassword && !staticSite) payload.db_password = form.dbPassword;
    if (clone && form.cloneCredentialsFrom) payload.clone_credentials_from = form.cloneCredentialsFrom;
    return payload;
}

/**
 * One site's form: blank for a new site, loaded for an edit, or copied for a
 * clone. Also the credential profiles to pick from, the connection test that
 * marks a site Ready, save and delete.
 */
export function useSiteForm({ editName, cloneFrom, confirm, onSuccess, onDeleteSuccess }) {
    const isClone = Boolean(cloneFrom);
    const isEdit = Boolean(editName) && !isClone;
    const [form, setForm] = useState(EMPTY_SITE_FORM);
    const [profiles, setProfiles] = useState([]);
    const [submitting, setSubmitting] = useState(false);
    // State updates are not visible to a second click in the same instant, so a ref says a save is under way.
    const saving = useRef(false);
    const [testingConnection, setTestingConnection] = useState(false);

    const setField = (field) => (value) => setForm((prev) => ({ ...prev, [field]: value }));

    useEffect(() => {
        (async () => {
            try {
                setProfiles((await api.getProfiles()) || []);
            } catch (error) {
                console.error("Failed to load credential profiles:", error);
            }
        })();
    }, []);

    useEffect(() => {
        const sourceName = isClone ? cloneFrom : editName;
        if (!sourceName) {
            setForm(EMPTY_SITE_FORM);
            return;
        }
        let ignore = false; // a slower answer for a site no longer asked for must not overwrite the newer one
        (async () => {
            try {
                const site = await api.getSite(sourceName);
                if (!ignore) setForm(formFromSite(site, { clone: isClone }));
            } catch (err) {
                if (!ignore) showToast(`Failed to load site config: ${err.message}`, "error");
            }
        })();
        return () => {
            ignore = true;
        };
    }, [editName, cloneFrom, isClone]);

    // A WordPress site is Ready only once its connection test passes, so
    // switching a new site to WordPress takes back the static default.
    const selectKind = (kind) => {
        setForm((prev) => ({
            ...prev,
            kind,
            status: kind === SITE_KINDS.wordpress && prev.status === "Ready" && !isEdit ? "In Progress" : prev.status,
        }));
    };

    // Picking a shared profile fills the SSH host and user from it; clearing it clears them.
    const selectProfile = (profileId) => {
        setForm((prev) => {
            if (!profileId) return { ...prev, credentialProfile: "", sshHost: "", sshUser: "" };
            const profile = profiles.find((p) => p.id === profileId);
            return profile
                ? { ...prev, credentialProfile: profileId, sshHost: profile.ssh_host || "", sshUser: profile.ssh_user || "" }
                : { ...prev, credentialProfile: profileId };
        });
    };

    const testConnection = async () => {
        if (!form.sshHost) {
            showToast("Please fill in the SSH Host field first.", "error");
            return;
        }
        setTestingConnection(true);
        try {
            // Credentials are resolved server-side from the selected profile
            // (or the site's stored credentials) -- the form has no fields for them.
            const result = await api.testConnection({
                site_name: form.siteName || null,
                credential_profile: form.credentialProfile || null,
                ssh_host: form.sshHost,
                ssh_port: 22,
                ssh_user: form.sshUser,
                wp_path: form.wpPath,
            }, {});
            setField("status")("Ready");
            showToast(`Connection successful! Status set to Ready. (${result.wp_path_status})`, "success");
        } catch (error) {
            showToast(`Connection test failed: ${error.message}`, "error");
        } finally {
            setTestingConnection(false);
        }
    };

    const submit = async (e) => {
        e.preventDefault();
        if (saving.current) return;
        saving.current = true;
        setSubmitting(true);
        const payload = payloadFromForm(form, { clone: isClone });
        try {
            if (isEdit) {
                await api.updateSite(form.siteName, payload);
                showToast("Site updated successfully!", "success");
                onSuccess(form.siteName);
            } else {
                await api.addSite({ site_name: form.siteName, ...payload });
                showToast(isClone ? "Site cloned successfully!" : "Site added successfully!", "success");
                onSuccess();
            }
        } catch (error) {
            showToast(`Failed to save site: ${error.message}`, "error");
        } finally {
            saving.current = false;
            setSubmitting(false);
        }
    };

    const deleteSite = async () => {
        if (!editName) return;
        // The Danger Zone checkbox already gates this button; the dialog
        // restates exactly what is destroyed, and requires the slug typed.
        const ok = await confirm({
            title: "Delete and unmonitor this site?",
            message: `"${editName}" will be removed from the Sites list and its stored credentials deleted. Backups already taken by this manager are kept, but its configuration files are removed.`,
            requireTyped: editName,
            confirmLabel: "Delete site",
            destructive: true,
        });
        if (!ok) return;
        try {
            await api.deleteSite(editName);
            showToast("Site unmonitored.", "success");
            onDeleteSuccess?.();
        } catch (error) {
            showToast(`Failed to delete site: ${error.message}`, "error");
        }
    };

    return { form, setField, profiles, isEdit, isClone, submitting, testingConnection, selectKind, selectProfile, testConnection, submit, deleteSite };
}

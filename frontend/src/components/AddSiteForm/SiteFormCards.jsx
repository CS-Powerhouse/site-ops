import React from "react";
import { TextField, FormCard, HelpAccordion } from "./FormFields";
import { isStatic } from "./useSiteForm";

/** The backend's slug rule (src/config/loader.py, SLUG_REGEX), checked by the browser before the form is sent. */
export const SITE_NAME_PATTERN = "[a-z0-9]+(-[a-z0-9]+)*";

export function BasicCard({ form, setField, isEdit }) {
    return (
        <FormCard title="Basic Configuration" subtitle="Core identifier & address">
            <div className="form-fields">
            <TextField
                id="site_name"
                label="Identifier Slug (e.g. test-site)"
                required
                disabled={isEdit}
                placeholder="lowercase-letters-and-hyphens-only"
                pattern={SITE_NAME_PATTERN}
                title="Lowercase letters, numbers and hyphens, such as my-site"
                value={form.siteName}
                onChange={setField("siteName")}
            />
            <TextField id="display_name" label="Display Name" required placeholder="My Site" value={form.displayName} onChange={setField("displayName")} />
            <TextField
                id="health_check_url"
                label="Site Address"
                type="url"
                width="wide"
                required={form.status === "Ready"}
                placeholder="https://example.com"
                value={form.healthCheckUrl}
                onChange={setField("healthCheckUrl")}
            />
            <TextField
                id="domain"
                label="Domain (Optional)"
                placeholder="e.g. example.com (read from the address when blank)"
                value={form.domain}
                onChange={setField("domain")}
            />
            </div>
            <HelpAccordion summary="💡 Field Descriptions & Help">
                <p>
                    <strong>Identifier Slug</strong>: A unique, URL-friendly name using lowercase letters and
                    hyphens. This is used for directories and filenames on this manager.
                </p>
                <p>
                    <strong>Display Name</strong>: The name shown for the site across the dashboard.
                </p>
                <p>
                    <strong>Site Address</strong>: The public home page, starting with https://. Every check that
                    needs only the address runs from this alone.
                </p>
            </HelpAccordion>
        </FormCard>
    );
}

export function BackupCard({ form, setField }) {
    return (
        <FormCard title="Backup Settings" subtitle="Options for automated and manual backups">
            <div className="form-group inline">
                <input type="checkbox" id="include_media" checked={form.includeMedia} onChange={(e) => setField("includeMedia")(e.target.checked)} />
                <label htmlFor="include_media">Include uploads/media folder in backups</label>
            </div>
            <HelpAccordion summary="💡 Backup Info & Help">
                <p>
                    <strong>Include uploads/media</strong>: If checked, the backup will include media files
                    (images, PDF documents, videos). Unchecking this reduces backup file size and improves
                    execution time significantly.
                </p>
            </HelpAccordion>
        </FormCard>
    );
}

export function SshCard({ form, setField, profiles, selectProfile, testConnection, testingConnection, onManageProfiles }) {
    const staticSite = isStatic(form);
    return (
        <FormCard
            title={staticSite ? "Server Login (Optional)" : "SSH Credentials"}
            subtitle={staticSite ? "Adds the checks that read the server itself" : "Credentials for WordPress server access"}
        >
            <div className="form-group compact">
                <label htmlFor="credential_profile" className="highlight-label">Shared Login Profile</label>
                <select
                    id="credential_profile"
                    className="form-control form-control-wide"
                    value={form.credentialProfile}
                    required={form.status === "Ready" && !staticSite}
                    onChange={(e) => selectProfile(e.target.value)}
                >
                    <option value="">-- Select Shared SSH Profile --</option>
                    {profiles.map((p) => (
                        <option key={p.id} value={p.id}>🔑 {p.title} ({p.ssh_user}@{p.ssh_host})</option>
                    ))}
                </select>
                <span className="form-note">
                    {staticSite
                        ? "Leave this empty to check the site over the web only. With a login, Site Ops only reads from the server; without one you lose the server health, server-log, deploy-manifest and redirects checks."
                        : "Sites must use a credential profile for remote SSH connections."}
                </span>
            </div>
            {staticSite && form.credentialProfile && (
                <div className="form-fields">
                    <TextField
                        id="static_root"
                        label="Folder the site is served from"
                        width="wide"
                        required={form.status === "Ready"}
                        placeholder="/home/you/example.com"
                        value={form.staticRoot}
                        onChange={setField("staticRoot")}
                    />
                </div>
            )}
            <div className="button-row">
                <button type="button" className="md-button md-button-tonal full-width-button" onClick={onManageProfiles}>
                    <span className="material-symbols-outlined">manage_accounts</span>
                    Manage SSH Credentials
                </button>
            </div>
            <div className="button-row">
                <button
                    type="button"
                    className="md-button md-button-outlined full-width-button"
                    onClick={testConnection}
                    disabled={testingConnection || (staticSite && !form.credentialProfile)}
                >
                    <span className="material-symbols-outlined">network_check</span>
                    {testingConnection ? "Testing Connection..." : "Test Connection & Mark Ready"}
                </button>
            </div>
        </FormCard>
    );
}

export function DatabaseCard({ form, setField, isEdit }) {
    const requiredWhenReady = form.status === "Ready";
    return (
        <FormCard title="Database Connection" subtitle="Database details for backup & rollback operations">
            <div className="form-fields">
            <TextField id="wp_path" label="WordPress Absolute Path" width="wide" required={requiredWhenReady} placeholder="/var/www/html" value={form.wpPath} onChange={setField("wpPath")} />
            <TextField id="db_host" label="Database Host" required={requiredWhenReady} placeholder="localhost" value={form.dbHost} onChange={setField("dbHost")} />
            <TextField id="db_name" label="Database Name" required={requiredWhenReady} placeholder="wordpress_db" value={form.dbName} onChange={setField("dbName")} />
            <TextField id="db_user" label="Database User" required={requiredWhenReady} placeholder="db_user" value={form.dbUser} onChange={setField("dbUser")} />
            <TextField
                id="db_password"
                type="password"
                label={<>Database Password {isEdit && "(optional, leave blank to keep)"}</>}
                placeholder={isEdit ? "••••••••" : "db_password"}
                value={form.dbPassword}
                onChange={setField("dbPassword")}
            />
            </div>
            <HelpAccordion summary="💡 Database Info Help">
                <p>
                    <strong>WordPress Absolute Path</strong>: The folder containing <code>wp-config.php</code> on
                    the destination server.
                </p>
                <p>
                    <strong>Database Host</strong>: The host address of the MySQL/MariaDB database server (typically
                    <code>localhost</code> or <code>127.0.0.1</code>).
                </p>
                <p>
                    <strong>Credentials</strong>: Must have permissions to read and dump the configured database
                    name.
                </p>
            </HelpAccordion>
        </FormCard>
    );
}

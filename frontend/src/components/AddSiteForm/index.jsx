import React from "react";
import { useConfirm } from "../../hooks/useConfirm";
import { useEdition } from "../../hooks/useEdition";
import { PillToggle } from "./FormFields";
import { BasicCard, BackupCard, SshCard, DatabaseCard } from "./SiteFormCards";
import { DangerZone } from "./DangerZone";
import { useSiteForm, isStatic, SITE_KINDS } from "./useSiteForm";

/**
 * Add a site, edit one (`siteNameFromUrl`), or clone one (`cloneFrom`). The
 * fields, loading and saving live in useSiteForm; this lays them out.
 */
export default function AddSiteForm({ siteNameFromUrl, cloneFrom, onCancel, onSuccess, onDeleteSuccess, onManageProfiles }) {
    const { confirm, confirmDialog } = useConfirm();
    const site = useSiteForm({ editName: siteNameFromUrl, cloneFrom, confirm, onSuccess, onDeleteSuccess });
    const { form, setField, isEdit, isClone, submitting } = site;
    const staticSite = isStatic(form);
    // The public edition offers static sites only, so it has no kind to choose (D42A).
    const { offersWordPress } = useEdition();

    const kindOptions = [
        { value: SITE_KINDS.static, label: "Static site" },
        { value: SITE_KINDS.wordpress, label: "WordPress" },
    ];
    const statusOptions = [
        { value: "In Progress", label: "In Progress" },
        {
            value: "Ready",
            label: `Ready ${form.status === "Ready" ? "✓" : staticSite ? "" : "🔒"}`.trim(),
            className: "ready",
            // A static site is Ready on its address alone; WordPress waits for its connection test.
            disabled: !staticSite,
            title: staticSite ? "A static site needs only its address to be Ready" : "Set automatically when SSH connection test succeeds",
        },
        { value: "Archived", label: "Archived" },
    ];
    const ownershipOptions = [
        { value: "internal", label: "My Site" },
        { value: "client", label: "Client Site" },
    ];

    return (
        <div id="addSiteView" className="view">
            {confirmDialog}
            <div className="page-title-section">
                <div className="page-title-heading">
                    <button type="button" className="md-button md-button-tonal" onClick={onCancel}>
                        <span className="material-symbols-outlined">arrow_back</span> {isEdit ? "Cancel" : "Back"}
                    </button>
                    <h2>{isEdit ? "Edit Site Configuration" : isClone ? "Clone Site Configuration" : "Add New Site"}</h2>
                </div>
                {offersWordPress && <PillToggle label="Kind:" value={form.kind} options={kindOptions} onChange={site.selectKind} />}
                <PillToggle label="Status:" value={form.status} options={statusOptions} onChange={setField("status")} />
                <PillToggle label="Ownership:" value={form.ownership} options={ownershipOptions} onChange={setField("ownership")} />
            </div>

            {isClone && (
                <div className="md-card clone-info-card">
                    <span className="material-symbols-outlined">content_copy</span>
                    <div>
                        <strong>Cloning Site Configuration</strong>
                        <span className="clone-info-text">
                            You are cloning from <strong>{form.cloneCredentialsFrom}</strong>. Sensitive credentials (SSH passwords, private keys, database passwords) will be safely copied on the server. Please update the path, domain, and database name below to avoid conflicts with the original site.
                        </span>
                    </div>
                </div>
            )}

            <form id="addSiteForm" onSubmit={site.submit}>
                <div className="form-grid">
                    <div className="form-column">
                        <BasicCard form={form} setField={setField} isEdit={isEdit} />
                        {!staticSite && <BackupCard form={form} setField={setField} />}
                    </div>
                    <div className="form-column">
                        <SshCard
                            form={form}
                            setField={setField}
                            profiles={site.profiles}
                            selectProfile={site.selectProfile}
                            testConnection={site.testConnection}
                            testingConnection={site.testingConnection}
                            onManageProfiles={onManageProfiles}
                        />
                        {!staticSite && <DatabaseCard form={form} setField={setField} isEdit={isEdit} />}
                    </div>
                </div>

                {isEdit && <DangerZone siteName={siteNameFromUrl} onDelete={site.deleteSite} />}

                <div className="form-actions-bar">
                    <button type="button" className="md-button md-button-tonal" onClick={onCancel}>
                        Cancel
                    </button>
                    <button type="submit" className="md-button md-button-primary" disabled={submitting}>
                        {submitting ? "Saving..." : "Save Site"}
                    </button>
                </div>
            </form>
        </div>
    );
}

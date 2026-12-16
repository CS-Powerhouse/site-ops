import React, { useState } from "react";
import { FormCard } from "./FormFields";

/** Delete, behind a confirming checkbox and then a typed-slug dialog. */
export function DangerZone({ siteName, onDelete }) {
    const [confirmed, setConfirmed] = useState(false);
    return (
        <div className="danger-zone-container">
            <FormCard
                className="md-card danger-zone-card"
                titleClassName="danger-zone-title"
                title={<><span className="material-symbols-outlined">warning</span> Danger Zone</>}
                subtitle="Irreversible operations for this site"
            >
                <div className="danger-zone-content">
                    <p className="danger-zone-message">
                        Deleting this site will unmonitor it, remove it from the Sites list, and permanently delete sensitive credentials.
                        Backups stored on this manager will NOT be deleted, but configuration files will be.
                    </p>
                    <div className="danger-zone-checkbox-container" onClick={() => setConfirmed(!confirmed)}>
                        <input
                            type="checkbox"
                            id="confirmDeleteCheckbox"
                            className="danger-zone-checkbox"
                            checked={confirmed}
                            onChange={(e) => {
                                e.stopPropagation();
                                setConfirmed(e.target.checked);
                            }}
                        />
                        <label htmlFor="confirmDeleteCheckbox" className="checkbox-label" onClick={(e) => e.stopPropagation()}>
                            I confirm that I want to permanently delete <strong>{siteName}</strong>
                        </label>
                    </div>
                    <div>
                        <button
                            type="button"
                            className={`md-button danger-zone-button ${confirmed ? "danger-zone-button-active" : "danger-zone-button-disabled"}`}
                            disabled={!confirmed}
                            onClick={onDelete}
                        >
                            <span className="material-symbols-outlined">delete</span> Delete Site
                        </button>
                    </div>
                </div>
            </FormCard>
        </div>
    );
}

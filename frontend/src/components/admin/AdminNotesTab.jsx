import React, { useState, useEffect } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";
import { navigate } from "../../utils/navigation";

/** Free-text admin notes, kept in config/admin_notes.txt. Loads on mount; saving returns home. */
export default function AdminNotesTab() {
    const [notes, setNotes] = useState("");
    const [loading, setLoading] = useState(false);
    const [saving, setSaving] = useState(false);

    useEffect(() => {
        (async () => {
            setLoading(true);
            try {
                setNotes((await api.getNotes())?.notes || "");
            } catch (error) {
                showToast(`Failed to load admin notes: ${error.message}`, "error");
            } finally {
                setLoading(false);
            }
        })();
    }, []);

    const save = async () => {
        setSaving(true);
        try {
            await api.updateNotes(notes);
            showToast("Admin notes saved successfully!", "success");
            navigate("/");
        } catch (error) {
            showToast(`Failed to save admin notes: ${error.message}`, "error");
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className="md-card admin-note-card">
            {loading ? (
                <div>Loading notes...</div>
            ) : (
                <div className="admin-note-body">
                    <div className="form-group admin-note-group">
                        <label htmlFor="admin_notes" className="admin-note-label">
                            Useful Admin Notes (Versioned in config/admin_notes.txt)
                        </label>
                        <textarea
                            id="admin_notes"
                            className="form-control admin-note-textarea"
                            placeholder="Write admin notes, emails, tags, etc. to be saved in config/admin_notes.txt"
                            value={notes}
                            onChange={(e) => setNotes(e.target.value)}
                        />
                    </div>
                    <div className="admin-note-description">
                        💡 Admin notes are stored as plaintext and versioned separately from the system settings.
                    </div>
                    <div className="modal-footer admin-note-footer">
                        <button type="button" className="md-button md-button-tonal" onClick={() => navigate("/")}>
                            Cancel
                        </button>
                        <button type="button" className="md-button md-button-primary" disabled={saving} onClick={save}>
                            {saving ? "Saving..." : "Save Changes"}
                        </button>
                    </div>
                </div>
            )}
        </div>
    );
}

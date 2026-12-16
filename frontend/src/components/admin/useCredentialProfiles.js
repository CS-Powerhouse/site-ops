import { useState, useEffect } from "react";
import api from "../../services/api";
import { showToast } from "../../services/toast";
import { TYPED_DELETE } from "../../hooks/useConfirm";
import { arePathsEqual } from "../../utils/siteHelpers";

const EMPTY_FORM = { title: "", host: "", port: 22, user: "", password: "", privateKey: "" };

/** The home directory a discovered key lives under, for comparing key paths written as ~/.ssh/... */
function homeDirOf(keys) {
    const path = keys[0]?.path?.replace(/\\/g, "/") || "";
    const sshIdx = path.toLowerCase().indexOf("/.ssh");
    return sshIdx === -1 ? "" : path.substring(0, sshIdx);
}

/**
 * Credential profiles and the form that edits one, plus the SSH agent,
 * discovered keys and ~/.ssh/config hosts that help fill it in. Returns the
 * exact props AdminProfilesTab takes. Loads on mount.
 */
export function useCredentialProfiles({ confirm }) {
    const [profiles, setProfiles] = useState([]);
    const [loadingProfiles, setLoadingProfiles] = useState(false);
    const [savingProfile, setSavingProfile] = useState(false);
    const [editingProfile, setEditingProfile] = useState(null);
    const [form, setForm] = useState(EMPTY_FORM);
    const [sshAgentActive, setSshAgentActive] = useState(false);
    const [discoveredKeys, setDiscoveredKeys] = useState([]);
    const [selectedDiscoveredKey, setSelectedDiscoveredKey] = useState("");
    const [sshConfigProfiles, setSshConfigProfiles] = useState([]);
    const [selectedSshProfile, setSelectedSshProfile] = useState("");
    const [loadingKeys, setLoadingKeys] = useState(false);

    const setField = (field) => (value) => setForm((prev) => ({ ...prev, [field]: value }));

    const clearProfileForm = () => {
        setForm(EMPTY_FORM);
        setSelectedSshProfile("");
        setSelectedDiscoveredKey("");
    };

    const reloadProfiles = async () => setProfiles((await api.getProfiles()) || []);

    const loadKeys = async () => {
        const keyData = await api.getSSHKeys();
        setSshAgentActive(keyData.agent_active);
        setDiscoveredKeys(keyData.keys || []);
    };

    const loadAll = async () => {
        setLoadingProfiles(true);
        setEditingProfile(null);
        clearProfileForm();
        try {
            await reloadProfiles();
            setLoadingKeys(true);
            await loadKeys();
            setSshConfigProfiles((await api.getSSHConfig()).profiles || []);
        } catch (error) {
            showToast(`Failed to load profiles: ${error.message}`, "error");
        } finally {
            setLoadingProfiles(false);
            setLoadingKeys(false);
        }
    };

    useEffect(() => {
        loadAll();
    }, []);

    // Select the ~/.ssh/config host the form already matches, so the picker
    // reflects a profile typed in by hand or loaded for editing.
    useEffect(() => {
        if (sshConfigProfiles.length === 0 || !form.host) {
            setSelectedSshProfile("");
            return;
        }
        const homeDir = homeDirOf(discoveredKeys);
        const match = sshConfigProfiles.find((p) => p.hostname === form.host
            && (!form.user || p.user === form.user)
            && (!form.privateKey || arePathsEqual(p.identity_file, form.privateKey, homeDir)));
        setSelectedSshProfile(match ? match.host_alias : "");
    }, [sshConfigProfiles, form.host, form.user, form.privateKey, discoveredKeys]);

    const handleEditProfile = (profile) => {
        setEditingProfile(profile);
        setForm({
            title: profile.title || "",
            host: profile.ssh_host || "",
            port: profile.ssh_port || 22,
            user: profile.ssh_user || "",
            password: profile.ssh_password || "",
            privateKey: profile.ssh_private_key || "",
        });
    };

    const handleUseDiscoveredKeyPath = () => {
        const key = discoveredKeys.find((k) => k.name === selectedDiscoveredKey);
        if (key) {
            setField("privateKey")(key.path);
            showToast(`Set key path to ${key.path}!`, "success");
        }
    };

    const handleApplySshProfile = (alias) => {
        setSelectedSshProfile(alias);
        const profile = alias && sshConfigProfiles.find((p) => p.host_alias === alias);
        if (!profile) return;
        setForm((prev) => ({
            ...prev,
            host: profile.hostname || prev.host,
            user: profile.user || prev.user,
            privateKey: profile.identity_file || prev.privateKey,
        }));
        showToast(`Applied SSH settings from profile "${alias}"!`, "success");
    };

    const handleStartSSHAgent = async () => {
        setLoadingKeys(true);
        try {
            await api.startSSHAgent();
            showToast("SSH Agent started successfully!", "success");
            await loadKeys();
        } catch (error) {
            showToast(`Failed to start SSH Agent: ${error.message}`, "error");
        } finally {
            setLoadingKeys(false);
        }
    };

    const handleSaveProfile = async (e) => {
        e.preventDefault();
        if (!form.title.trim()) {
            showToast("Profile title is required", "error");
            return;
        }
        setSavingProfile(true);
        try {
            await api.saveProfile({
                id: editingProfile?.id || null,
                title: form.title,
                ssh_host: form.host,
                ssh_port: Number(form.port),
                ssh_user: form.user,
                ssh_password: form.password,
                ssh_private_key: form.privateKey,
            });
            showToast("Profile saved successfully!", "success");
            await reloadProfiles();
            setEditingProfile(null);
            clearProfileForm();
        } catch (error) {
            showToast(`Failed to save profile: ${error.message}`, "error");
        } finally {
            setSavingProfile(false);
        }
    };

    const handleDeleteProfile = async (profileId, profileTitle) => {
        const ok = await confirm({
            title: "Permanently delete this credential profile?",
            message: "Sites referencing this profile will lose their connection credentials. This cannot be undone.",
            requireTyped: profileTitle || TYPED_DELETE,
            confirmLabel: "Delete profile",
            destructive: true,
        });
        if (!ok) return;
        try {
            await api.deleteProfile(profileId);
            showToast("Profile deleted successfully.", "success");
            await reloadProfiles();
            if (editingProfile?.id === profileId) {
                setEditingProfile(null);
                clearProfileForm();
            }
        } catch (error) {
            showToast(`Failed to delete profile: ${error.message}`, "error");
        }
    };

    return {
        profiles, loadingProfiles, editingProfile, setEditingProfile, savingProfile,
        profileTitle: form.title, setProfileTitle: setField("title"),
        profileHost: form.host, setProfileHost: setField("host"),
        profilePort: form.port, setProfilePort: setField("port"),
        profileUser: form.user, setProfileUser: setField("user"),
        profilePassword: form.password, setProfilePassword: setField("password"),
        profilePrivateKey: form.privateKey, setProfilePrivateKey: setField("privateKey"),
        sshAgentActive, discoveredKeys, selectedDiscoveredKey, setSelectedDiscoveredKey,
        sshConfigProfiles, selectedSshProfile, loadingKeys,
        handleSaveProfile, handleEditProfile, handleDeleteProfile, clearProfileForm,
        handleStartSSHAgent, handleUseDiscoveredKeyPath, handleApplySshProfile,
    };
}

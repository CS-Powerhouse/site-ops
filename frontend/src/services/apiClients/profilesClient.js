// The credential-profile API calls: list, save and delete profiles.
import { apiPath } from "./httpClient";
import { ApiArea } from "./apiArea";

export class ProfilesClient extends ApiArea {
    // Profiles API endpoints
    getProfiles() {
        return this.http.request("/api/profiles");
    }

    saveProfile(profile) {
        return this.http.request("/api/profiles", {
            method: "POST",
            body: JSON.stringify(profile)
        });
    }

    deleteProfile(profileId) {
        return this.http.request(apiPath`/api/profiles/${profileId}`, {
            method: "DELETE"
        });
    }
}

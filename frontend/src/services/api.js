// The app's one API object: the shared HTTP client with every per-area client's calls attached to it.
import { HttpClient } from "./apiClients/httpClient";
import { SitesClient } from "./apiClients/sitesClient";
import { HealthClient } from "./apiClients/healthClient";
import { SystemClient } from "./apiClients/systemClient";
import { SettingsBackupsClient } from "./apiClients/settingsBackupsClient";
import { ProfilesClient } from "./apiClients/profilesClient";
import { WordPressClient } from "./apiClients/wordpressClient";

export { ApiError, apiPath } from "./apiClients/httpClient";

const AREA_CLIENTS = [SitesClient, HealthClient, SystemClient, SettingsBackupsClient, ProfilesClient, WordPressClient];

/**
 * Put each area client's methods on the HTTP client, so callers keep one
 * `api` object. Two areas naming the same method is a programming error,
 * refused at load rather than letting the later one win silently.
 */
function attachAreaClients(http, areaClasses) {
    for (const AreaClass of areaClasses) {
        const area = new AreaClass(http);
        for (const name of Object.getOwnPropertyNames(AreaClass.prototype)) {
            if (name === "constructor") continue;
            if (name in http) {
                throw new Error(`API method "${name}" is defined twice (${AreaClass.name}).`);
            }
            http[name] = area[name].bind(area);
        }
    }
    return http;
}

const api = attachAreaClients(new HttpClient(), AREA_CLIENTS);
export default api;

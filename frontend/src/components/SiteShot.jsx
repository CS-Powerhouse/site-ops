import React, { useEffect, useState } from "react";
import api from "../services/api";
import { useObjectUrl } from "../hooks/useObjectUrl";

/**
 * One screenshot from the latest health check. Screenshots need an
 * authenticated blob fetch, so they cannot be a plain <img src>.
 *
 * The empty state says *why* there is no image rather than "n/a": a check that
 * has never run and a check whose browser probe failed look identical in a
 * placeholder, and only one of them is fixed by pressing Check.
 */
export default function SiteShot({ siteName, checkId, hasScreenshots, device, probeError, onEnlarge, className = "" }) {
    const [url, setUrl] = useObjectUrl();
    // Until the fetch answers, "No image stored" would be a guess, and a screenshot of
    // a freshly checked site said it while the image was still on its way (11/27/2026).
    const [loading, setLoading] = useState(false);

    useEffect(() => {
        let cancelled = false;
        if (!checkId || !hasScreenshots) {
            setUrl(null);
            setLoading(false);
            return undefined;
        }
        setLoading(true);
        (async () => {
            try {
                const blob = await api.getScreenshotBlob(siteName, checkId, device);
                if (!cancelled) setUrl(URL.createObjectURL(blob));
            } catch {
                if (!cancelled) setUrl(null);
            } finally {
                if (!cancelled) setLoading(false);
            }
        })();
        return () => { cancelled = true; };
    }, [siteName, checkId, hasScreenshots, device, setUrl]);

    if (url) {
        return (
            <button
                type="button"
                className={`fleet-shot ${className}`}
                onClick={() => onEnlarge && onEnlarge(url, `${device} — ${siteName}`)}
                title={`Enlarge the ${device} screenshot`}
            >
                <img src={url} alt={`${siteName} ${device} screenshot`} />
            </button>
        );
    }

    const reason = loading
        ? "Loading"
        : probeError
            ? "Screenshot capture failed"
            : checkId
                ? "No image stored"
                : "Never checked";

    return (
        <div className={`fleet-shot fleet-shot--empty ${className}`} title={probeError || reason}>
            <span className="material-symbols-outlined" aria-hidden="true">
                {probeError ? "broken_image" : "photo_camera"}
            </span>
            <span className="fleet-shot-reason">{reason}</span>
        </div>
    );
}

import React, { useState } from "react";
import SiteCard from "./SiteCard";
import SiteDetailsRow, { SiteDetailsHeadingRow } from "./SiteDetailsRow";
import ImageLightbox from "./ImageLightbox";
import { groupSitesByOwnership } from "../utils/siteOwnership";

/**
 * The site list in its chosen view mode. `totalSites` is how many exist before
 * any filter, so an empty result can say "nothing matches" rather than
 * "nothing configured". A reload keeps the list on screen: only the first load,
 * with nothing to show yet, gets the spinner.
 */
export default function SiteGrid({ sites, totalSites = sites.length, loading, onViewDetails, onAddSiteClick, onClearFilters, onRequestCheck, viewMode = "grid", cspBySite = {}, showCsp = true }) {
    // One lightbox for the whole grid rather than one per card: enlarging a
    // screenshot from any row's Details view opens the same overlay, so only
    // one image is ever shown full-size at a time.
    const [lightbox, setLightbox] = useState(null);

    if (loading && totalSites === 0) {
        return (
            <div className="fleet-empty" role="status">
                <span className="material-symbols-outlined animate-spin fleet-empty-icon" aria-hidden="true">sync</span>
                <p>Loading monitored sites...</p>
            </div>
        );
    }

    if (sites.length === 0 && totalSites > 0) {
        return (
            <div className="fleet-empty">
                <span className="material-symbols-outlined fleet-empty-icon" aria-hidden="true">filter_alt_off</span>
                <h3>No sites match these filters</h3>
                <p>{totalSites} site{totalSites === 1 ? " is" : "s are"} hidden by the filters above.</p>
                {onClearFilters && (
                    <button type="button" className="md-button md-button-tonal" onClick={onClearFilters}>
                        Clear filters
                    </button>
                )}
            </div>
        );
    }

    if (sites.length === 0) {
        return (
            <div className="fleet-empty">
                <span className="material-symbols-outlined fleet-empty-icon" aria-hidden="true">explore_off</span>
                <h3>No sites configured yet</h3>
                <p>Add a site to start monitoring it.</p>
                <button type="button" className="md-button md-button-primary" onClick={onAddSiteClick}>
                    <span className="material-symbols-outlined" aria-hidden="true">add</span> Add your first site
                </button>
            </div>
        );
    }

    // My sites and client sites as their own sections, in every view mode --
    // carried over from the retired Fleet dashboard, which grouped them this
    // way because the operator wants to see both at once rather than filter between.
    return (
        <div className="fleet-sections">
            {groupSitesByOwnership(sites).map((section) => (
                <section key={section.key} className="fleet-section" aria-labelledby={`site-section-${section.key}`}>
                    <h3 id={`site-section-${section.key}`} className="fleet-section-title">{section.title}</h3>
                    {viewMode === "details" ? (
                        <div className="sites-grid details-view" role="table" aria-labelledby={`site-section-${section.key}`}>
                            <SiteDetailsHeadingRow showCsp={showCsp} />
                            {section.sites.map((site) => (
                                <SiteDetailsRow
                                    key={site.site_name}
                                    site={site}
                                    cspEntry={cspBySite[site.site_name]}
                                    showCsp={showCsp}
                                    onViewDetails={onViewDetails}
                                    onEnlarge={(src, alt) => setLightbox({ src, alt })}
                                    onRequestCheck={onRequestCheck}
                                />
                            ))}
                        </div>
                    ) : (
                        <div className={`sites-grid ${viewMode}-view`}>
                            {section.sites.map((site) => (
                                <SiteCard
                                    key={site.site_name}
                                    site={site}
                                    viewMode={viewMode}
                                    onViewDetails={onViewDetails}
                                    onRequestCheck={onRequestCheck}
                                />
                            ))}
                        </div>
                    )}
                </section>
            ))}
            {lightbox && (
                <ImageLightbox src={lightbox.src} alt={lightbox.alt} onClose={() => setLightbox(null)} />
            )}
        </div>
    );
}

import React from "react";
import { followInApp } from "../utils/navigation";

/** An address this app does not serve, with the way back to Site Cards. */
export default function NotFoundView() {
    return (
        <div className="view">
            <div className="page-title-section page-title-dashboard">
                <h2>Page not found</h2>
            </div>
            <p>
                This address is not a page in Site Ops.{" "}
                <a href="/" onClick={(event) => followInApp(event, "/")}>Back to Site Cards</a>
            </p>
        </div>
    );
}

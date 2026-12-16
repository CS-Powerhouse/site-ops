import React from "react";
import { useEdition } from "../hooks/useEdition";

/** The version of Site Ops, so a bug report can say which one it is about. Nothing until the backend has said. */
export default function AppFooter() {
    const { version } = useEdition();
    if (!version) return null;
    return (
        <footer className="app-footer">
            <small>Site Ops {version}</small>
        </footer>
    );
}

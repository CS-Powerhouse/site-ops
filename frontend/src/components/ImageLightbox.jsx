import React, { useState, useEffect } from "react";

export default function ImageLightbox({ src, alt, onClose }) {
    const [zoom, setZoom] = useState(1);

    useEffect(() => {
        const handleKeyDown = (e) => {
            if (e.key === "Escape") {
                onClose();
            }
        };
        window.addEventListener("keydown", handleKeyDown);
        return () => window.removeEventListener("keydown", handleKeyDown);
    }, [onClose]);

    if (!src) return null;

    const zoomIn = () => setZoom((prev) => Math.min(prev + 0.3, 3));
    const zoomOut = () => setZoom((prev) => Math.max(prev - 0.3, 0.5));
    const resetZoom = () => setZoom(1);

    return (
        <div
            style={{
                position: "fixed",
                top: 0,
                left: 0,
                width: "100vw",
                height: "100vh",
                backgroundColor: "color-mix(in srgb, var(--md-sys-color-scrim) 85%, transparent)",
                zIndex: 9999,
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
            }}
            role="dialog"
            aria-modal="true"
            aria-label={alt || "Image magnifier"}
            onClick={onClose}
        >
            {/* Control Bar */}
            <div
                style={{
                    position: "absolute",
                    top: "1.25rem",
                    right: "1.5rem",
                    display: "flex",
                    alignItems: "center",
                    gap: "0.75rem",
                    zIndex: 10000,
                    backgroundColor: "color-mix(in srgb, var(--md-sys-color-scrim) 80%, transparent)",
                    padding: "0.5rem 1rem",
                    borderRadius: "var(--md-sys-shape-corner-none)",
                }}
                onClick={(e) => e.stopPropagation()}
            >
                <span style={{ color: "var(--md-sys-color-on-scrim)", fontSize: "0.85rem", fontWeight: "bold", marginRight: "0.5rem" }}>
                    {alt || "Image Magnifier"} ({Math.round(zoom * 100)}%)
                </span>
                <button
                    type="button"
                    className="md-button md-button-tonal md-button-sm"
                    onClick={zoomOut}
                    title="Zoom Out"
                    aria-label="Zoom out"
                    style={{ color: "var(--md-sys-color-on-scrim)", borderColor: "color-mix(in srgb, var(--md-sys-color-on-scrim) 30%, transparent)" }}
                >
                    <span className="material-symbols-outlined" style={{ fontSize: "18px" }}>remove</span>
                </button>
                <button
                    type="button"
                    className="md-button md-button-tonal md-button-sm"
                    onClick={resetZoom}
                    title="Reset Zoom"
                    style={{ color: "var(--md-sys-color-on-scrim)", borderColor: "color-mix(in srgb, var(--md-sys-color-on-scrim) 30%, transparent)" }}
                >
                    Reset
                </button>
                <button
                    type="button"
                    className="md-button md-button-tonal md-button-sm"
                    onClick={zoomIn}
                    title="Zoom In"
                    aria-label="Zoom in"
                    style={{ color: "var(--md-sys-color-on-scrim)", borderColor: "color-mix(in srgb, var(--md-sys-color-on-scrim) 30%, transparent)" }}
                >
                    <span className="material-symbols-outlined" style={{ fontSize: "18px" }}>add</span>
                </button>
                <button
                    type="button"
                    className="md-button md-button-primary md-button-sm"
                    onClick={onClose}
                    title="Close (Esc)"
                    aria-label="Close"
                    style={{ marginLeft: "0.5rem" }}
                >
                    <span className="material-symbols-outlined" style={{ fontSize: "18px" }}>close</span>
                </button>
            </div>

            {/* Scrollable Zoom Container */}
            <div
                style={{
                    width: "90vw",
                    height: "85vh",
                    overflow: "auto",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                }}
                onClick={(e) => e.stopPropagation()}
            >
                <img
                    src={src}
                    alt={alt || "Magnified View"}
                    style={{
                        transform: `scale(${zoom})`,
                        transformOrigin: "center center",
                        transition: "transform var(--transition)",
                        maxWidth: "100%",
                        maxHeight: "100%",
                        objectFit: "contain",
                        borderRadius: "var(--md-sys-shape-corner-none)",
                        boxShadow: "0 8px 32px color-mix(in srgb, var(--md-sys-color-scrim) 50%, transparent)",
                    }}
                />
            </div>
        </div>
    );
}

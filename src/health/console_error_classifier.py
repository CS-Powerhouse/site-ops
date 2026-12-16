"""Classifies and fingerprints the browser console errors the page check collects."""
import hashlib
import re
from typing import Any, Dict, List, Optional


class ConsoleErrorClassifier:
    """Classifies browser console errors into severity tiers and fingerprints them.

    Severity tiers:
        - ``ignored``  : Known headless-browser artifact; safe to ignore automatically.
        - ``warning``  : Potentially problematic but not confirmed site-breaking.
        - ``critical`` : Unknown error; assumed site-breaking until acknowledged.

    The global suppression list targets errors that are not the site's to fix: ones
    provably impossible to reproduce in a real browser (e.g. reCAPTCHA iframe sandbox
    rejections), and the notices Google's own ad and reCAPTCHA frames log under
    Google's own report-only policy, where nothing is blocked and the policy is not
    the site's. Font-loading errors are *not* suppressed globally because they may be
    genuine.
    """

    # (pattern, human-readable reason) — matched against error text OR location URL
    GLOBAL_SUPPRESSION_PATTERNS: List[tuple[str, str]] = [
        (
            r"requestStorageAccess.*[Pp]ermission [Dd]enied",
            "reCAPTCHA iframe storage-access rejection — headless-only artifact",
        ),
        (
            r"Blocked.*access.*cross-origin frame",
            "Cross-origin iframe sandbox restriction — headless-only artifact",
        ),
        (
            r"Access to frame.*denied",
            "Frame access denied by sandbox — headless-only artifact",
        ),
        # Chrome logs this inside a frame that carries its own report-only
        # frame-ancestors policy, naming the page that framed it. Here the
        # framer is Google itself: the ad or reCAPTCHA frames AdSense injects.
        # It needs both halves -- Google as the framer AND "report-only" -- so a
        # report-only policy the site sets itself, or a violation that really
        # blocked something, still surfaces.
        (
            r"Framing 'https://(?:www\.)?google\.com/?' violates the following report-only Content Security Policy",
            "Google's own report-only frame policy on its ad/reCAPTCHA frames — nothing blocked, not the site's policy",
        ),
    ]

    # Fingerprint is always computed on the full text; stored/displayed text is capped at this length.
    MAX_ERROR_TEXT_LENGTH: int = 150

    @classmethod
    def compute_fingerprint(cls, error: Dict[str, Any]) -> str:
        """Return a short, stable SHA-1 fingerprint for an error.

        Args:
            error: Raw Playwright console error dict with ``text`` and ``location``.

        Returns:
            An 8-character hex string uniquely identifying this error class.
        """
        location_url = (error.get("location") or {}).get("url", "")
        raw = f"{error.get('text', '')}|{location_url}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]

    @classmethod
    def classify(cls, error: Dict[str, Any]) -> tuple[str, Optional[str]]:
        """Classify a console error and return its severity and suppression reason.

        Args:
            error: Raw Playwright console error dict.

        Returns:
            A tuple of (severity_str, suppression_reason_or_None).
        """
        error_text = error.get("text", "")
        location_url = (error.get("location") or {}).get("url", "")
        combined = f"{error_text} {location_url}"

        for pattern, reason in cls.GLOBAL_SUPPRESSION_PATTERNS:
            if re.search(pattern, combined, re.IGNORECASE):
                return "ignored", reason

        # Third-party analytics/tracking console errors are non-critical warnings
        warning_patterns = [
            r"google-analytics", r"googletagmanager", r"analytics\.js", r"ga\.js", r"gtag",
            r"facebook\.net", r"fbevents", r"doubleclick", r"quantserve", r"connect\.facebook"
        ]
        for wp in warning_patterns:
            if re.search(wp, combined, re.IGNORECASE):
                return "warning", "Third-party analytics / tracker script error"

        return "critical", None

    @classmethod
    def enrich(cls, raw_errors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Enrich a list of raw Playwright errors with severity, fingerprint, and suppression metadata.

        Args:
            raw_errors: List of raw console error dicts from Playwright.

        Returns:
            Enriched list with ``severity``, ``fingerprint``, and optionally
            ``suppression_source`` / ``suppression_reason`` keys added.
        """
        enriched = []
        for err in raw_errors:
            severity, reason = cls.classify(err)
            # Compute fingerprint on the FULL text before any truncation for stability.
            fingerprint = cls.compute_fingerprint(err)
            enriched_err = dict(err)
            # Truncate stored text so logs stay compact and UI never overflows.
            raw_text = enriched_err.get("text", "")
            if len(raw_text) > cls.MAX_ERROR_TEXT_LENGTH:
                enriched_err["text"] = raw_text[: cls.MAX_ERROR_TEXT_LENGTH] + "…"
            enriched_err["severity"] = severity
            enriched_err["fingerprint"] = fingerprint
            if reason:
                enriched_err["suppression_source"] = "global"
                enriched_err["suppression_reason"] = reason
            enriched.append(enriched_err)
        return enriched

import time
import requests
import urllib3
from typing import Any, Dict, List, Optional

from src.config.property_registry import AdvertisingPolicy
from src.health.browser_probe import _PLAYWRIGHT_LOCK, BrowserProbe  # noqa: F401 -- the one lock, re-exported
from src.health.console_error_classifier import ConsoleErrorClassifier  # noqa: F401 -- re-exported
from src.health.phase_timing import PhasedGetProbe
from src.health.probe_settings import PROBE_TIMEOUTS, TLS_VERIFY_DEFAULT, ProbeSettings
from src.health.site_requests import SiteRequests

# Suppress insecure request warnings for local/staging certificates when verify_ssl is False
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class HTTPHealthCheck:
    def __init__(self, url: str, verify_ssl: bool = TLS_VERIFY_DEFAULT,
                 advertising: Optional[AdvertisingPolicy] = None,
                 site_name: str = ""):
        self.url = url
        self.verify_ssl = verify_ssl
        self._http = SiteRequests({"site_name": site_name, "health_check_url": url},
                                  settings=ProbeSettings(verify_tls=verify_ssl))
        # The property's policy from the registry. Ads are expected
        # only where it says enabled -- otherwise "no ad request was made" would
        # be a finding against every site that has never run ads -- and are a
        # breach where it says not permitted. None, when the registry cannot
        # say, expects nothing either way.
        self.expect_adsense = bool(advertising and advertising.enabled)
        self.forbid_adsense = bool(advertising and not advertising.permitted)

    def check_status_code(self, expected: int = 200, timeout: int = PROBE_TIMEOUTS.quick) -> tuple[bool, int, Optional[str]]:
        """
        Check if URL returns the expected status code.
        Returns: (success, status_code, error_message)
        """
        try:
            response = self._http.get(self.url, timeout=timeout)
            return (response.status_code == expected), response.status_code, None
        except requests.exceptions.RequestException as e:
            return False, 0, str(e)

    def check_response_time(self, max_ms: int = 5000, timeout: int = PROBE_TIMEOUTS.quick) -> tuple[bool, int, Optional[str]]:
        """
        Check if response time is within the threshold.
        Returns: (success, response_time_ms, error_message)
        """
        start = time.perf_counter()
        try:
            self._http.get(self.url, timeout=timeout)
            duration_ms = int((time.perf_counter() - start) * 1000)
            return (duration_ms <= max_ms), duration_ms, None
        except requests.exceptions.RequestException as e:
            return False, 0, str(e)

    def check_response_time_median(self, samples: int = 3, timeout: int = PROBE_TIMEOUTS.quick) -> Dict[str, Any]:
        """Median of `samples` plain GETs, for the slow-response finding.

        A single sample of a shared host is a coin toss: once, a
        4488ms one-off reading on one site read as a fact
        about the site rather than as one unlucky request. This is a plain
        `requests.get` rather than another Playwright page load on purpose:
        the browser check already costs 16-28s per run (navigation, three
        viewports, an accessibility audit), and tripling that just to get a
        better timing sample would make the connection-reset problem (a
        request dropped at about ten seconds) worse, not better.

        A failed sample is recorded as an error rather than folded into the
        timing -- a timeout is not a slow response, it is no response.
        """
        durations_ms: List[int] = []
        errors: List[str] = []
        for _ in range(max(1, samples)):
            start = time.perf_counter()
            try:
                self._http.get(self.url, timeout=timeout)
                durations_ms.append(int((time.perf_counter() - start) * 1000))
            except requests.exceptions.RequestException as e:
                errors.append(str(e))
        if not durations_ms:
            return {"median_ms": None, "samples_ms": [], "errors": errors}
        return {
            "median_ms": sorted(durations_ms)[len(durations_ms) // 2],
            "samples_ms": durations_ms,
            "errors": errors,
        }

    def check_phase_timing(self, timeout: int = PROBE_TIMEOUTS.quick) -> Dict[str, Any]:
        """One GET timed by phase (DNS, connect, TLS, first byte, total), stored with the sweep.

        Beside the graded median samples, not part of them -- see phase_timing.py.
        """
        probe = PhasedGetProbe(self._http.headers_for, self.verify_ssl, timeout)
        return probe.probe(self.url).as_record()

    def check_content_contains(self, text: str, timeout: int = PROBE_TIMEOUTS.quick) -> tuple[bool, Optional[str]]:
        """
        Check if response text contains specific text.
        Returns: (success, error_message)
        """
        try:
            response = self._http.get(self.url, timeout=timeout)
            if text in response.text:
                return True, None
            return False, f"Expected content '{text}' not found in response page."
        except requests.exceptions.RequestException as e:
            return False, str(e)

    def run_full_check(self, timeout: int = PROBE_TIMEOUTS.quick) -> Dict[str, Any]:
        """
        Run basic HTTP health checks and return structured result.
        """
        start = time.perf_counter()
        try:
            response = self._http.get(self.url, timeout=timeout)
            duration_ms = int((time.perf_counter() - start) * 1000)

            # Simple content checking (look for basic HTML/WordPress clues)
            # WordPress site usually contains wp-content, wp-includes, or simply <html>
            is_wp = "wp-content" in response.text or "wp-includes" in response.text

            status = "pass" if response.status_code == 200 else "fail"

            return {
                "status_code": response.status_code,
                "response_time_ms": duration_ms,
                "status": status,
                "is_wordpress_detected": is_wp,
                "error": None
            }
        except requests.exceptions.RequestException as e:
            return {
                "status_code": 0,
                "response_time_ms": 0,
                "status": "fail",
                "is_wordpress_detected": False,
                "error": str(e)
            }
        except Exception as e:
            return {
                "status_code": 0,
                "response_time_ms": 0,
                "status": "fail",
                "is_wordpress_detected": False,
                "error": f"Unexpected error: {e}"
            }

    def run_browser_check(self, site_name: str, check_id: str, screenshots_dir: str, timeout_ms: int = 15000) -> Dict[str, Any]:
        """
        Run page check using Playwright to extract status code, console errors, and capture screenshots.
        """
        return BrowserProbe(
            self.url, self.verify_ssl, self._http,
            expect_adsense=self.expect_adsense, forbid_adsense=self.forbid_adsense,
            fallback=self.run_full_check,
        ).run(site_name, check_id, screenshots_dir, timeout_ms)

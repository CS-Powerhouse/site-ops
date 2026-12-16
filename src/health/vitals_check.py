"""Core Web Vitals as real visitors experienced them, not as a test rig did.

The last thing on the health checklist that measures the site rather than its
configuration, and the only one that cannot be answered by asking the server a
question: LCP, INP and CLS are what Chrome recorded on real people's phones and
laptops over the preceding 28 days. A synthetic run from this machine measures
this machine.

Read from the PageSpeed Insights response's `loadingExperience` and
`originLoadingExperience` blocks, which carry exactly that -- Chrome UX Report
field data -- alongside the lab scores the deploy tool already reads for other
purposes. So this needs no new service and no second credential: the API is the
one that repo already calls.

## The key is Site Ops' own

The key is stored with `manage.py set-vendor-key pagespeed`, which asks Google
before saving it into the encrypted store (`_vendors.pagespeed`). A
`PAGESPEED_API_KEY` line in Site Ops' own `config/.env` is still read when the
store holds none, so an install that set it that way keeps working; nobody is
told to edit that file any more (11/27/2026).

It was originally read out of the deploy tool's `.env` at run time, alongside the
SSH details `studio_ssh.py` borrowed from the same place, on the reasoning that
the deploy tool owns the credentials for the sites it deploys and a second copy here
is a second thing to rotate. That reasoning was already overruled:
A ruling went the opposite direction for exactly these
files -- Site Ops holds the connectivity, and the per-site `.env` copies are the
thing being deleted -- so borrowing a second kind of credential from them was
extending a pattern that was on its way out. Corrected 2026-09-07, in the same
pass that removed the SSH borrowing.

There is no second copy to rotate here either way: the key is issued by Google
Cloud, restricted to the PageSpeed service alone, and this is the only consumer
of it. `gcloud services api-keys list` is where it can be found or replaced.

## Why "no data" is the expected answer, and is not a failure

CrUX only reports an origin once it has enough samples, and these are
low-traffic sites. An origin below that threshold returns no
`originLoadingExperience` at all. That is reported as `skipped` with the reason,
never as a pass: "too few visitors to measure" and "fast for everyone" are
opposite findings and must not render the same.

If every site in the fleet reports no data, the honest conclusion is that this
check cannot work here, and the checklist item should be closed as *not
available* rather than left open as unfinished work.

## Cost

One request per site, and it is a slow one -- PSI runs a real Lighthouse pass
server-side, taking tens of seconds. It costs the site itself nothing: Google
fetches the page, not us. But it is rate-limited per key, so this runs on its
own cadence rather than on every health check, in the same shape as the
contact-form submission.
"""

import datetime
import os
from typing import Any, Dict, Optional

import requests

from src.config.vendor_keys import Vendor, VendorKeyStore

NO_KEY_REASON = "no PageSpeed key stored: run `python manage.py set-vendor-key pagespeed`"
PSI_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

#: PSI runs a real Lighthouse pass before answering, which is tens of seconds
#: and occasionally much longer under load. A short timeout here reports a
#: broken site when the truth is a busy analyser.
PSI_TIMEOUT = 120

#: How often this is worth re-asking. CrUX is a 28-day rolling window, so it
#: barely moves day to day, and the API is rate-limited per key -- re-running it
#: on every health check would spend the quota on an answer that has not
#: changed.
DEFAULT_INTERVAL_HOURS = 24

#: How long to wait before re-asking an origin that CrUX had no data for.
#:
#: Measured 2026-09-07 with a working key: all five sites in the fleet returned
#: no field metrics at all -- `loadingExperience` present but empty, and
#: `originLoadingExperience` absent entirely. Google publishes field data only
#: above a traffic threshold it does not disclose, and these sites are below it.
#:
#: So the daily interval would be a slow, quota-consuming request per site per
#: day for an answer already known. A week still catches the point at which a
#: site becomes eligible -- that is a change measured in months of traffic
#: growth, not days -- while costing almost nothing.
#:
#: Deliberately a back-off rather than a switch-off. Turning the check off
#: would need someone to notice and turn it back on, and nobody is watching for
#: the day a site crosses a threshold Google will not name.
NO_DATA_INTERVAL_HOURS = 24 * 7

#: Google's own thresholds. Kept as their names rather than ours, so a reader
#: can check them against Google's documentation rather than against a comment.
#: "good" / "needs improvement" / "poor" are the buckets CrUX itself assigns;
#: we do not re-derive them from the percentile, because Google changes the
#: boundaries occasionally and a stale copy here would quietly disagree.
METRICS = {
    "LARGEST_CONTENTFUL_PAINT_MS": "LCP",
    "INTERACTION_TO_NEXT_PAINT": "INP",
    "CUMULATIVE_LAYOUT_SHIFT_SCORE": "CLS",
}


def pagespeed_api_key() -> Optional[str]:
    """The stored PageSpeed key, else `PAGESPEED_API_KEY` from Site Ops' own environment, else None.

    `src/config/loader.py` loads `config/.env` on import, so the fallback reads
    whatever is set there without a second parse of the file.

    None is an ordinary answer -- no key configured on this machine -- and every
    caller reports it as skipped rather than as a failing site. That distinction
    is the whole point: "nobody asked Google" and "Google says this site is
    fine" must never render the same.
    """
    return VendorKeyStore().load(Vendor.PAGESPEED) or os.getenv("PAGESPEED_API_KEY") or None


def _summarise(block: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for google_name, short in METRICS.items():
        metric = (block.get("metrics") or {}).get(google_name)
        if metric:
            out[short] = {
                "percentile": metric.get("percentile"),
                "category": metric.get("category"),
            }
    return out


class WebVitalsCheck:
    """Field Core Web Vitals for one site.

    `state` is the caller's dict for remembering when this last ran, so the
    interval survives across runs. Passing None disables the interval, which is
    what the tests and a manual run want.
    """

    def __init__(self, site_config: Dict[str, Any], api_key: Optional[str] = None,
                 state: Optional[Dict[str, Any]] = None):
        self.site_config = site_config
        self.url = site_config.get("health_check_url") or ""
        self.site_name = site_config.get("site_name") or ""
        self.api_key = api_key if api_key is not None else pagespeed_api_key()
        self.state = state
        cfg = (site_config.get("static_checks") or {}).get("web_vitals") or {}
        self.interval_hours = cfg.get("interval_hours", DEFAULT_INTERVAL_HOURS)

    def _due(self) -> tuple:
        """(due now, the interval in hours that decision used).

        The interval is returned rather than assumed by the caller, because the
        backed-off path uses a different one and a skip message that said "24h"
        while enforcing a week would be a small false claim in the row.
        """
        if self.state is None:
            return True, self.interval_hours
        record = self.state.get(self.site_name) or {}
        previous = record.get("checked_at")
        if not previous:
            return True, self.interval_hours
        try:
            when = datetime.datetime.fromisoformat(previous)
        except ValueError:
            return True, self.interval_hours
        # An origin CrUX had nothing for is re-asked weekly rather than daily.
        # See NO_DATA_INTERVAL_HOURS: the whole fleet is in that state, and a
        # daily Lighthouse pass per site to re-learn it would be the check
        # costing more than it reports.
        hours = self.interval_hours if record.get("had_data") else NO_DATA_INTERVAL_HOURS
        age = datetime.datetime.now(datetime.timezone.utc) - when
        return age.total_seconds() >= hours * 3600, hours

    def _remember(self, had_data: bool) -> None:
        """Record when this ran and whether it found anything.

        `had_data` drives the interval: an origin with metrics is worth
        re-asking daily, one without is worth re-asking weekly.
        """
        if self.state is None:
            return
        self.state[self.site_name] = {
            "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "had_data": had_data,
        }

    def run_full_check(self) -> Dict[str, Any]:
        if not self.url:
            return {"status": "skipped", "reason": "no health_check_url configured"}
        if not self.api_key:
            # Named precisely, because "no field data" and "we have no key" are
            # different problems with different fixes and the row should say
            # which.
            return {"status": "skipped",
                    "reason": NO_KEY_REASON}
        due, interval = self._due()
        if not due:
            return {"status": "skipped", "reason": f"checked within the last {interval}h"}

        params = {"url": self.url, "strategy": "mobile", "key": self.api_key}
        try:
            res = requests.get(PSI_ENDPOINT, params=params, timeout=PSI_TIMEOUT)
        except requests.RequestException as e:
            return {"status": "skipped", "reason": f"PageSpeed request failed: {e}"}

        if res.status_code != 200:
            # The message is Google's, and it distinguishes an invalid key from
            # an exhausted quota -- both of which happened on 2026-09-07 and
            # look identical if only the status code is kept.
            detail = ""
            try:
                detail = (res.json().get("error") or {}).get("message", "")[:200]
            except ValueError:
                pass
            return {"status": "skipped",
                    "reason": f"PageSpeed API answered {res.status_code}: {detail}"}

        payload = res.json()
        page = _summarise(payload.get("loadingExperience") or {})
        origin = _summarise(payload.get("originLoadingExperience") or {})

        if not page and not origin:
            # The expected answer for a low-traffic site, and emphatically not
            # a pass. CrUX needs a minimum sample size before it will report an
            # origin at all.
            #
            # Recorded, so the next run backs off to a weekly cadence instead of
            # asking again tomorrow. Note the shape Google actually returns:
            # `loadingExperience` present but carrying no `metrics`, and
            # `originLoadingExperience` absent -- so an emptiness test on the
            # metrics is required, and a key check would report a false pass.
            self._remember(had_data=False)
            return {"status": "skipped",
                    "reason": "Chrome UX Report has no field data for this origin "
                              "-- too few real visitors to measure"}

        measured = page or origin
        scope = "page" if page else "origin"
        poor = [name for name, m in measured.items() if m.get("category") == "POOR"]
        improve = [name for name, m in measured.items()
                   if m.get("category") == "NEEDS_IMPROVEMENT"]

        if poor:
            status = "degraded"
        elif improve:
            status = "notice"
        else:
            status = "pass"

        self._remember(had_data=True)

        return {
            "status": status,
            "scope": scope,
            "metrics": measured,
            "poor": poor,
            "needs_improvement": improve,
            "overall": (payload.get("loadingExperience") or {}).get("overall_category")
                       or (payload.get("originLoadingExperience") or {}).get("overall_category"),
        }

"""Whether an embedded YouTube video is still ours and still plays --
checked on a schedule, between deploys, over the live site.

WHY THIS EXISTS AND WHAT IT DOES NOT DUPLICATE. The deploy tool's deploy-kit
(`packages/deploy-kit/video-ownership.mjs`) already asks
YouTube the same question at every deploy, and refuses to publish a video
sitemap entry for anything it cannot prove is the site's own. That catches
everything at the moment a site ships. It cannot catch what happens between
deploys, which for video is most of what can go wrong: a video is deleted,
made private, or has embedding switched off; a channel changes hands. None of
those touches the repository, so no deploy runs and the live sitemap keeps
the old claim indefinitely -- worse on a finished site, which may never
deploy again and is exactly the kind nobody is watching. This applies
the rule "match a check's cadence to the failure it catches" to video.

ONE DECISION, TWO IMPLEMENTATIONS, BY NECESSITY. The ownership call --
unavailable beats a ruling, a ruling beats the channel, the channel decides
otherwise -- is ported from `decide()` in video-ownership.mjs rather than
re-derived, because that function is already the pure, tested source of
truth. It could not be *reused* as code: that module is ES modules in a Node
package this app has no runtime for. `_decide` below is a line-for-line
translation, not a reinterpretation, kept in step by hand since nothing here
can import a `.mjs`. What IS shared rather than duplicated is the fact the
decision runs on: this reads `owned-videos.json` straight out of the site's
own repository, the same file the build reads, never a copy of it.

THREE OUTCOMES, NOT TWO. A video YouTube could not be asked about (a network
blip, a timeout, a 5xx) is neither "fine" nor "broken" -- it is unverified,
and reported as itself. A scheduled check that treats "could not check" as a
failure teaches people to ignore it the first time YouTube has a bad minute;
one that treats it as a pass hides a real drift for as long as the blip
lasts. Worse than either: if EVERY lookup in a run comes back unverified, the
run says so once, naming YouTube, rather than listing every video as broken --
see `_summarise`.

WHAT THIS DOES NOT DO. It does not touch owned-videos.json, does not re-run
the deploy-time gate, and does not crawl a page for embeds the sitemap does
not already know about: the video sitemap's own <url><loc> already names the
page each <video:player_loc> belongs to, so there is nothing a second page
fetch would add. And it is HTTP-only -- no SSH, no credential store -- so it
runs for every site regardless of kind or of whether a connection is
configured, the same as sitemap_check.py.
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests

from src.config import property_registry
from src.config.admin_data_updates import update_admin_data
from src.config.loader import SiteConfigManager
from src.logging.logger import logger
from src.health.probe_settings import PROBE_TIMEOUTS, ProbeSettings
from src.health.site_requests import SiteRequests
from src.display.counts import counted

#: How long a run's answer stays good for. A dead or reassigned video does not
#: heal itself, so this is about traffic, not freshness -- once a day is
#: plenty to catch either failure well before a "finished" site's next deploy,
#: which may be months away or may never come.
DEFAULT_INTERVAL_HOURS = 24

OEMBED_URL = "https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={id}&format=json"
RETRY_DELAY_SECONDS = 0.75

#: The embed URL video-sitemap.mjs actually publishes into player_loc --
#: matched here rather than re-scraping HTML, since the sitemap already names
#: both the video id and the page it is on. 11 characters, the fixed length
#: of a YouTube video id, so this cannot also match a channel or playlist
#: fragment that happens to share the prefix.
PLAYER_LOC_ID = re.compile(r"youtube(?:-nocookie)?\.com/embed/([A-Za-z0-9_-]{11})")

VIDEO_NS = "{http://www.google.com/schemas/sitemap-video/1.1}"

#: Ledger path relative to a site's own repository root -- the same constant
#: video-ownership.mjs exports as LEDGER_PATH, kept in step by hand since nothing
#: here can import a `.mjs`.
LEDGER_RELATIVE_PATH = ("docs", "owned-videos.json")


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _channel_key(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    return str(url).strip().lower().rstrip("/")


def _is_declared_channel(channels: List[str], author_url: Optional[str]) -> bool:
    key = _channel_key(author_url)
    if not key:
        return False
    return key in {_channel_key(c) for c in (channels or [])}


def _decide(ledger: Optional[Dict[str, Any]], video_id: str, lookup: Dict[str, Any]) -> Dict[str, Any]:
    """Port of `decide()` in the deploy tool's video-ownership.mjs. Order matters:

    1. A video that cannot be played is unavailable, whatever anyone ruled --
       a ruling can decide whether a video is ours, not make a deleted one play.
    2. A video that could not be checked is unverified. Never guessed.
    3. A ruling beats the channel.
    4. Otherwise the uploader decides.
    """
    if not lookup["ok"] and lookup["definitive"]:
        return {"id": video_id, "verdict": "unavailable", "status": lookup.get("status")}
    if not lookup["ok"]:
        return {"id": video_id, "verdict": "unverified", "status": lookup.get("status"),
                "error": lookup.get("error")}

    base = {"id": video_id, "author": lookup.get("author"), "author_url": lookup.get("author_url")}
    ruling = (ledger or {}).get("rulings", {}).get(video_id)
    if isinstance(ruling, dict) and isinstance(ruling.get("owned"), bool):
        return {**base, "verdict": "owned" if ruling["owned"] else "not-owned",
                "source": "ruling", "why": ruling.get("why")}

    owned = _is_declared_channel((ledger or {}).get("channels", []), lookup.get("author_url"))
    return {**base, "verdict": "owned" if owned else "not-owned", "source": "channel"}


class VideoOwnershipCheck:
    """Reads the live video sitemap, asks YouTube about every id in it, and
    reports what a deploy-time gate cannot: drift that happened after the
    last ship.
    """

    def __init__(self, site_config: Dict[str, Any], interval_hours: int = DEFAULT_INTERVAL_HOURS):
        self.site_config = site_config
        self.site_name = site_config.get("site_name") or ""
        self.property_key = site_config.get("property_key")
        self.base_url = (site_config.get("health_check_url") or "").rstrip("/")
        self._http = SiteRequests(site_config, settings=ProbeSettings.for_site(site_config))
        self.interval_hours = interval_hours

    # ------------------------------------------------------- sitemap reading

    def _get(self, url: str, timeout: int = PROBE_TIMEOUTS.quick):
        # Through SiteRequests, which calls module-level `requests.get` so every
        # test that patches it at that level still intercepts this, and which
        # signs only this site's own pages (site_requests.py).
        return self._http.get(url, timeout=timeout)

    def _sitemap_urls(self) -> List[str]:
        """Every sitemap robots.txt declares, falling back to the conventional
        path -- same discovery sitemap_check.py uses, kept separate rather
        than imported so this module has no dependency on that one's
        internals changing shape under it."""
        try:
            res = self._get(urljoin(self.base_url + "/", "robots.txt"))
        except requests.exceptions.RequestException:
            return [urljoin(self.base_url + "/", "sitemap.xml")]
        declared = []
        if res.status_code == 200:
            for line in res.text.splitlines():
                if line.strip().lower().startswith("sitemap:"):
                    url = line.split(":", 1)[1].strip()
                    if url:
                        declared.append(url)
        return declared or [urljoin(self.base_url + "/", "sitemap.xml")]

    def _fetch_xml(self, url: str) -> Tuple[Optional[ET.Element], Optional[str]]:
        try:
            res = self._get(url)
        except requests.exceptions.RequestException as e:
            return None, f"Could not fetch {url}: {e}"
        if res.status_code != 200:
            return None, f"{url} returned status {res.status_code}"
        try:
            return ET.fromstring(res.content), None
        except ET.ParseError as e:
            return None, f"{url} is not valid XML: {e}"

    def _video_entries(self) -> Tuple[List[Dict[str, str]], List[str]]:
        """Every (page, video id) pair in every video sitemap this site
        declares, following one level into a sitemap index the same way
        sitemap_check.py does."""
        entries: List[Dict[str, str]] = []
        errors: List[str] = []
        to_visit = list(self._sitemap_urls())
        seen: set = set()
        while to_visit:
            url = to_visit.pop(0)
            if url in seen:
                continue
            seen.add(url)
            root, error = self._fetch_xml(url)
            if error:
                errors.append(error)
                continue
            if _localname(root.tag) == "sitemapindex":
                for sitemap_el in root:
                    loc_el = next((c for c in sitemap_el if _localname(c.tag) == "loc"), None)
                    if loc_el is not None and loc_el.text:
                        to_visit.append(loc_el.text.strip())
                continue
            if _localname(root.tag) != "urlset":
                continue
            for url_el in root:
                if _localname(url_el.tag) != "url":
                    continue
                loc_el = next((c for c in url_el if _localname(c.tag) == "loc"), None)
                page = loc_el.text.strip() if loc_el is not None and loc_el.text else url
                for video_el in url_el:
                    if _localname(video_el.tag) != "video":
                        continue
                    player_loc_el = next(
                        (c for c in video_el if _localname(c.tag) == "player_loc"), None)
                    if player_loc_el is None or not player_loc_el.text:
                        continue
                    match = PLAYER_LOC_ID.search(player_loc_el.text)
                    if match:
                        entries.append({"id": match.group(1), "page": page})
        return entries, errors

    # ----------------------------------------------------------- ownership

    def _ledger(self) -> Optional[Dict[str, Any]]:
        """This site's owned-videos.json, read from its own repository -- the
        exact file the build reads, never a copy of it. Absent repository,
        absent file, or unreadable JSON are all the same answer here: no
        declaration, so nothing can be called ours. That is a report-worthy
        state (see `run_full_check`), not silently assumed."""
        if not self.property_key:
            return None
        repo_dir = property_registry.local_repo_dir(self.property_key)
        if not repo_dir:
            return None
        ledger_path = repo_dir.joinpath(*LEDGER_RELATIVE_PATH)
        try:
            return json.loads(ledger_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _lookup(self, video_id: str) -> Dict[str, Any]:
        """Port of `lookupVideo()`: one retry, and only for an answer about
        the network rather than about the video -- a 404 is a fact and asking
        twice will not change it."""
        url = OEMBED_URL.format(id=video_id)
        last: Dict[str, Any] = {"ok": False, "definitive": False, "status": None}
        for attempt in range(2):
            if attempt:
                time.sleep(RETRY_DELAY_SECONDS)
            try:
                res = requests.get(url, timeout=PROBE_TIMEOUTS.quick)
            except requests.exceptions.RequestException as e:
                last = {"ok": False, "definitive": False, "status": None, "error": str(e)}
                continue
            if res.status_code == 200:
                try:
                    data = res.json()
                except ValueError:
                    last = {"ok": False, "definitive": False, "status": res.status_code,
                             "error": "oembed response was not valid JSON"}
                    continue
                return {"ok": True, "author": data.get("author_name"),
                        "author_url": data.get("author_url")}
            transient = res.status_code == 429 or res.status_code >= 500
            last = {"ok": False, "definitive": not transient, "status": res.status_code}
            if not transient:
                return last
        return last

    # ---------------------------------------------------------- interval

    def _previous(self) -> Optional[Dict[str, Any]]:
        admin_data = SiteConfigManager.load_admin_data()
        return (admin_data.get("video_ownership_check") or {}).get(self.site_name)

    def _remember(self, result: Dict[str, Any]) -> None:
        try:
            def record(admin_data: Dict[str, Any]) -> None:
                admin_data.setdefault("video_ownership_check", {})[self.site_name] = result
            update_admin_data(record)
        except Exception as e:
            # Losing the interval marker costs a redundant run next time, not
            # a wrong answer, so it must not fail the check.
            logger.warning(f"Could not record video-ownership check time for '{self.site_name}': {e}")

    # -------------------------------------------------------------- report

    @staticmethod
    def _summarise(entries: List[Dict[str, str]], decisions: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        dead = []
        wrong_uploader = []
        could_not_check = []
        for entry in entries:
            decision = decisions.get(entry["id"])
            if decision is None:
                continue
            if decision["verdict"] == "unavailable":
                dead.append({"id": entry["id"], "page": entry["page"], "status": decision.get("status")})
            elif decision["verdict"] == "not-owned":
                wrong_uploader.append({
                    "id": entry["id"], "page": entry["page"],
                    "author": decision.get("author"), "author_url": decision.get("author_url"),
                    "ruled": decision.get("source") == "ruling",
                })
            elif decision["verdict"] == "unverified":
                could_not_check.append({"id": entry["id"], "page": entry["page"],
                                         "error": decision.get("error")})

        # If YouTube answered nothing at all, this is one finding about
        # YouTube, not N findings about N videos that were never actually
        # examined -- see the module docstring, "three outcomes, not two".
        if entries and len(could_not_check) == len(entries):
            return {
                "status": "notice",
                "youtube_unreachable": True,
                "reason": f"YouTube could not be asked about any of {counted(len(entries), 'embedded video')}; "
                          "nothing here is a finding about the videos themselves",
                "dead": [], "wrong_uploader": [], "could_not_check": [],
            }

        status = "fail" if dead or wrong_uploader else ("notice" if could_not_check else "pass")
        return {"status": status, "dead": dead, "wrong_uploader": wrong_uploader,
                "could_not_check": could_not_check}

    def run_full_check(self, force: bool = False) -> Dict[str, Any]:
        if not self.base_url:
            return {"status": "skipped", "reason": "no health_check_url configured"}

        if not force:
            previous = self._previous()
            if previous and previous.get("checked_at"):
                try:
                    last = datetime.fromisoformat(previous["checked_at"])
                    age_hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
                    if age_hours < self.interval_hours:
                        reused = dict(previous)
                        reused["reused"] = True
                        reused["reason"] = f"last checked {age_hours:.1f}h ago"
                        return reused
                except (ValueError, TypeError):
                    pass

        entries, sitemap_errors = self._video_entries()
        if not entries:
            result = {
                "status": "not_applicable",
                "reason": "sitemap errors" if sitemap_errors else "no embedded video in the live sitemap",
                "sitemap_errors": sitemap_errors,
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
            self._remember(result)
            return result

        ledger = self._ledger()
        decisions = {entry["id"]: self._decide_one(ledger, entry["id"]) for entry in
                     {e["id"]: e for e in entries}.values()}

        result = self._summarise(entries, decisions)
        result["video_count"] = len(entries)
        result["ledger_found"] = ledger is not None
        result["checked_at"] = datetime.now(timezone.utc).isoformat()
        self._remember(result)
        return result

    def _decide_one(self, ledger: Optional[Dict[str, Any]], video_id: str) -> Dict[str, Any]:
        return _decide(ledger, video_id, self._lookup(video_id))

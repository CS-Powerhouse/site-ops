"""Compares a health run against a baseline run: did anything break since then?

Used when a run names a baseline (a WordPress update's before-and-after; dormant
while no site runs WordPress). Three questions, each "is there anything new":
console errors, broken images and failed asset requests, and how the page looks.
Moved out of HealthCheckManager.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.logging.logger import logger

#: A pixel channel has to move more than this to count as changed.
PIXEL_TOLERANCE = 10
DEVICES = ("desktop", "mobile")


def no_new_items(before: List[Dict[str, Any]], after: List[Dict[str, Any]], key: str) -> bool:
    """True if nothing in `after` was missing from `before`, and there are no more of them.

    So an error or broken image that was already there before the update does
    not count against it.
    """
    if len(after) > len(before):
        return False
    seen = {item.get(key, "") for item in before}
    return all(item.get(key, "") in seen for item in after)


def no_screenshot_differences() -> Dict[str, Any]:
    """The "no comparison made" answer: matched, with no diff images."""
    return {"matched": True, "desktop_diff": None, "mobile_diff": None}


@dataclass(frozen=True)
class BaselineResult:
    console_errors_matched: bool = True
    asset_issues_matched: bool = True
    screenshot_diffs: Dict[str, Any] = field(default_factory=no_screenshot_differences)


class BaselineComparison:
    """Compares one site's run with a baseline run of the same site."""

    def __init__(self, screenshots_dir: str, site_name: str) -> None:
        self._screenshots_dir = screenshots_dir
        self._site_name = site_name

    def compare(self, baseline: Optional[Dict[str, Any]], browser_res: Dict[str, Any], check_id: str) -> BaselineResult:
        if not baseline:
            return BaselineResult()
        before = baseline.get("checks", {}).get("http", {})
        active = lambda errors: [e for e in errors if e.get("severity") != "ignored"]  # noqa: E731
        console_matched = no_new_items(active(before.get("console_errors", [])),
                                       active(browser_res.get("console_errors", [])), key="text")
        assets_matched = (
            no_new_items(before.get("broken_images", []), browser_res.get("broken_images", []), key="src")
            and no_new_items(before.get("failed_asset_requests", []),
                             browser_res.get("failed_asset_requests", []), key="url"))
        diffs = no_screenshot_differences()
        if before.get("screenshots") and browser_res.get("screenshots"):
            diffs = self.diff_screenshots(before["screenshots"], browser_res["screenshots"], check_id)
        return BaselineResult(console_matched, assets_matched, diffs)

    def diff_screenshots(self, before: Dict[str, Any], after: Dict[str, Any], check_id: str) -> Dict[str, Any]:
        """Compare the screenshots pixel by pixel; save a highlighted diff image for each that differs."""
        from PIL import Image, ImageChops

        result = no_screenshot_differences()
        for device in DEVICES:
            if not before.get(device) or not after.get(device):
                continue
            before_path = os.path.join(self._screenshots_dir, self._site_name, before.get("year_month"), before[device])
            after_dir = os.path.join(self._screenshots_dir, self._site_name, after.get("year_month"))
            after_path = os.path.join(after_dir, after[device])
            if not os.path.exists(before_path) or not os.path.exists(after_path):
                result["matched"] = False
                continue
            try:
                img_before = Image.open(before_path).convert("RGB")
                img_after = Image.open(after_path).convert("RGB")
                if img_before.size != img_after.size:
                    img_after = img_after.resize(img_before.size)
                diff = ImageChops.difference(img_before, img_after)
                if diff.getbbox() is None:
                    continue
                result["matched"] = False
                filename = f"{check_id}_{device}_diff.png"
                self._highlight(img_before, diff).save(os.path.join(after_dir, filename))
                result[f"{device}_diff"] = filename
            except Exception as e:  # a bad image means "not shown to match", never a crash of the run
                logger.warning(f"Error during screenshot diffing for '{self._site_name}': {e}")
                result["matched"] = False
        return result

    @staticmethod
    def _highlight(img_before: Any, diff: Any) -> Any:
        """The before-image dimmed, with every changed pixel in magenta."""
        from PIL import Image

        width, height = img_before.size
        highlighted = Image.new("RGB", (width, height))
        out, changed, base = highlighted.load(), diff.load(), img_before.load()
        for y in range(height):
            for x in range(width):
                if max(changed[x, y]) > PIXEL_TOLERANCE:
                    out[x, y] = (255, 0, 128)
                else:
                    r, g, b = base[x, y]
                    out[x, y] = (int(r * 0.7), int(g * 0.7), int(b * 0.7))
        return highlighted

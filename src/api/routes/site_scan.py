"""POST /api/sites/scan: find the WordPress installs on a site's server and say which are already in the list.

WordPress-era (no registered site runs WordPress since 2026-09-06), kept whole
behind the same route; moved out of sites.py so that file holds the site list's
own endpoints. Mounted on the sites blueprint by sites.py.
"""
import os
import time

from flask import jsonify

from src.api.auth import require_api_key
from src.api.request_body import json_body
from src.api.response import err, server_error
from src.api.tasks import site_operation, operation_in_progress_response
from src.config import loader
from src.config.loader import load_credentials
from src.logging.logger import logger
from src.site_data.backend import active_backend
from src.site_data.discovery import DiscoveryCache
from src.site_data.transactions import SiteDataUnavailable


class SiteScanController:
    @staticmethod
    @require_api_key
    def scan_sites():
        try:
            from src.execution import get_executor
            from src.wp.cli import WPCLI
            req_data = json_body(silent=True)
            site_name = req_data.get("site_name")
            search_root = req_data.get("search_root")
            force_rescan = bool(req_data.get("force_rescan", False))
            target_ssh_user = req_data.get("ssh_user")

            discovery_store = active_backend().discovery()

            sites = loader.load_sites_config()
            credentials = load_credentials()

            from urllib.parse import urlparse

            existing_sites_info = []
            for s_key, s_val in sites.items():
                wpath = s_val.get("wp_path", "")
                norm_p = os.path.normpath(wpath).lower().rstrip("\\/") if wpath else ""

                h_url = s_val.get("health_check_url", "")
                host = urlparse(h_url).netloc.lower().split(":")[0] if h_url else ""

                existing_sites_info.append({
                    "site_name": s_key,
                    "display_name": s_val.get("display_name", s_key),
                    "norm_path": norm_p,
                    "host": host
                })

            # Helper to enrich item with import status
            def enrich_item(item):
                scan_wpath = item.get("wp_path", "")
                norm_scan = os.path.normpath(scan_wpath).lower().rstrip("\\/") if scan_wpath else ""

                scan_url = item.get("url", "")
                scan_host = urlparse(scan_url).netloc.lower().split(":")[0] if scan_url else ""

                matched_site = None
                for site_info in existing_sites_info:
                    cfg_path = site_info["norm_path"]
                    cfg_host = site_info["host"]

                    # 1. Exact path match
                    if norm_scan and cfg_path and norm_scan == cfg_path:
                        matched_site = site_info
                        break

                    # 2. Subdirectory / parent path match
                    if norm_scan and cfg_path and (norm_scan.startswith(cfg_path) or cfg_path.startswith(norm_scan)):
                        matched_site = site_info
                        break

                    # 3. Domain / Hostname match
                    if scan_host and cfg_host and scan_host == cfg_host:
                        matched_site = site_info
                        break

                if matched_site:
                    item["already_imported"] = True
                    item["existing_site_name"] = matched_site["site_name"]
                    item["existing_display_name"] = matched_site["display_name"]
                else:
                    item["already_imported"] = False
                    item["existing_site_name"] = None
                    item["existing_display_name"] = None
                return item

            # Collect SSH targets from configured sites
            ssh_targets = []
            seen_targets = set()
            for key, s in sites.items():
                u = s.get("ssh_user") or s.get("credential_profile") or "default"
                h = s.get("ssh_host") or "localhost"
                t_key = f"{u}@{h}"
                if t_key not in seen_targets:
                    seen_targets.add(t_key)
                    ssh_targets.append({
                        "site_name": key,
                        "ssh_user": s.get("ssh_user"),
                        "ssh_host": s.get("ssh_host"),
                        "credential_profile": s.get("credential_profile"),
                        "label": f"{u} ({h})"
                    })

            cache = discovery_store.load()
            cached_scans = cache.scans
            global_last_scanned = cache.last_scanned

            # Without force_rescan this only ever reads the cache -- including
            # when there is no cache, which answers "nothing scanned yet". It
            # used to fall through to a live SSH discovery scan in that case,
            # and the Manage Sites page asks for exactly this on every open of
            # its Discovered tab, so merely viewing the page could start an SSH
            # session against the first registered site's host.
            if not force_rescan:
                # Enrich cached items with latest sites.yaml matching
                all_discovered = []
                for scan_info in cached_scans.values():
                    scan_info["discovered"] = [enrich_item(item) for item in scan_info.get("discovered", [])]
                    all_discovered.extend(scan_info["discovered"])

                return jsonify({
                    "success": True,
                    "data": all_discovered,
                    "scans": cached_scans,
                    "ssh_targets": ssh_targets,
                    "last_scanned": global_last_scanned,
                    "cached": True,
                    "error": None,
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                })

            # Perform fresh scan
            # Select baseline site
            if not site_name:
                if target_ssh_user:
                    for k, s in sites.items():
                        if s.get("ssh_user") == target_ssh_user or s.get("credential_profile") == target_ssh_user:
                            site_name = k
                            break
                if not site_name and sites:
                    site_name = list(sites.keys())[0]

            if not site_name:
                return err("No baseline site available for SSH execution.", 400)

            site_config = sites.get(site_name)
            with site_operation(site_name) as acquired:
                if not acquired:
                    return operation_in_progress_response(site_name)
                executor = get_executor(site_config, credentials)
                try:
                    wp_path = site_config.get("wp_path", "/")
                    cli = WPCLI(executor, wp_path=wp_path)
                    discovered_raw = cli.scan_server_sites(search_root=search_root)
                finally:
                    executor.disconnect()
            user_key = site_config.get("ssh_user") or site_config.get("credential_profile") or "default"
            scan_timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

            discovered_enriched = []
            for item in discovered_raw:
                item["baseline_site_name"] = site_name
                item["ssh_host"] = site_config.get("ssh_host")
                item["ssh_user"] = site_config.get("ssh_user")
                item["ssh_port"] = site_config.get("ssh_port", 22)
                item["credential_profile"] = site_config.get("credential_profile")
                if not item.get("db_name"):
                    item["db_name"] = site_config.get("db_name")
                if not item.get("db_user"):
                    item["db_user"] = site_config.get("db_user")

                enrich_item(item)
                discovered_enriched.append(item)

            cached_scans[user_key] = {
                "ssh_user": site_config.get("ssh_user"),
                "ssh_host": site_config.get("ssh_host"),
                "credential_profile": site_config.get("credential_profile"),
                "baseline_site_name": site_name,
                "last_scanned": scan_timestamp,
                "discovered": discovered_enriched
            }

            cache = DiscoveryCache(cached_scans, scan_timestamp)
            all_discovered = cache.discovered

            try:
                discovery_store.save(cache)
            except SiteDataUnavailable as cache_err:
                logger.warning(f"Failed to cache discovered sites: {cache_err}")

            return jsonify({
                "success": True,
                "data": all_discovered,
                "scans": cached_scans,
                "ssh_targets": ssh_targets,
                "last_scanned": scan_timestamp,
                "cached": False,
                "error": None,
                "timestamp": scan_timestamp
            })


        except Exception as e:
            return server_error(e)

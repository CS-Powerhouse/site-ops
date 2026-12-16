import os
import json
import time
import threading
from flask import Blueprint


from src.config import loader
from src.config.loader import (
    load_credentials,
    update_credentials,
    load_raw_credentials,
    mask_credential_keys,
    PROJECT_ROOT,
)
from src.api.auth import require_api_key
from src.config.edition import Edition
from src.api.request_body import json_body
from src.api.response import ok, err, server_error
from src.health.summary import build_health_summary
from src.logging.logger import logger
from src.config.runtime_paths import health_log_dir
from src.config.credential_masks import MASKED_PRIVATE_KEY
from src.config.site_list_updates import SiteAlreadyInList, SiteNotInList, add_site, remove_site, replace_site
from src.config.site_kind import is_static
from src.api.routes.site_scan import SiteScanController

sites_bp = Blueprint("sites", __name__)

# GET /api/sites attaches each site's latest health snapshot (read from
# logs/health/last_snapshot_{name}.json) so SiteCard can render health status
# without an extra per-card request -- see the comment in
# frontend/src/components/SiteCard.jsx for why that request was removed.
# That makes this file re-opened and re-parsed by every poll (on load, after
# every completed task, on manual refresh) even though a health check only
# updates it once per check run. Cache the parsed JSON per file, invalidated
# by (mtime, size), the same pattern src/config/loader.py uses for
# credentials.enc.
_health_snapshot_cache_lock = threading.Lock()
_health_snapshot_cache: dict = {}


def _read_json_cached(path: str):
    """Read and parse a small JSON file, cached until its (mtime, size) changes."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)

    with _health_snapshot_cache_lock:
        cached = _health_snapshot_cache.get(path)
        if cached is not None and cached[0] == stamp:
            return cached[1]

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    with _health_snapshot_cache_lock:
        _health_snapshot_cache[path] = (stamp, data)
    return data


class SitesController:
    @staticmethod
    @require_api_key
    def get_sites():
        try:
            sites = loader.load_sites_config()
            credentials = load_credentials()
            for name, config in sites.items():
                site_creds = credentials.get(name, {})
                masked_creds = mask_credential_keys(site_creds)
                config["ssh_private_key"] = masked_creds.get("ssh_private_key", "")

                # Attach cached update summary if available.
                #
                # Static sites are skipped outright. Core/plugin/theme caches
                # written while a site was still WordPress survive the switch to
                # `kind: static`, and the dashboard was rendering that fossil as
                # live fact -- one site, static since August, still
                # advertised four pending plugin updates for an install that no
                # longer exists. There is nothing to check, so there is nothing
                # to report.
                static_site = is_static(config)
                cache_file = os.path.join(PROJECT_ROOT, "logs", "updates", f"last_check_{name}.json")
                if static_site:
                    pass
                elif os.path.exists(cache_file):
                    try:
                        with open(cache_file, "r", encoding="utf-8") as cf:
                            config["update_summary"] = json.load(cf)
                    except Exception:
                        # Cache miss or corruption is fine; site listing continues without summary
                        pass
                else:
                    history_file = os.path.join(PROJECT_ROOT, "logs", "updates", f"{name}.jsonl")
                    if os.path.exists(history_file):
                        try:
                            with open(history_file, "r", encoding="utf-8") as hf:
                                lines = [line.strip() for line in hf if line.strip()]
                                if lines:
                                    last_entry = json.loads(lines[-1])
                                    if last_entry.get("timestamp"):
                                        config["update_summary"] = {
                                            "site_name": name,
                                            "timestamp": last_entry["timestamp"],
                                            "core": {"update_available": False, "details": None},
                                            "plugins": {"updates_available": False, "plugins": []},
                                            "themes": {"updates_available": False, "themes": []}
                                        }
                        except Exception:
                            # History log corrupted or missing; best-effort summary is fine
                            pass

                # Attach cached health-check summary if available (console errors,
                # last-checked timestamp/id, overall status) -- SiteCard renders
                # from this on every dashboard poll, so the read is cached (see
                # _read_json_cached) rather than re-parsed every time.
                health_snapshot_file = os.path.join(health_log_dir(), f"last_snapshot_{name}.json")
                try:
                    snapshot = _read_json_cached(health_snapshot_file)
                    if snapshot:
                        config["health_summary"] = build_health_summary(snapshot)
                except Exception:
                    # Health snapshot cache miss/corruption is fine; site lists without it
                    pass

            return ok(list(sites.values()))
        except Exception as e:
            return server_error(e, "Failed to retrieve sites")

    @staticmethod
    @require_api_key
    def get_site(site_name: str):
        try:
            sites = loader.load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            site_config = dict(sites[site_name])

            # Merge credentials safely
            credentials = load_credentials()
            site_creds = credentials.get(site_name, {})
            ssh_key = site_creds.get("ssh_private_key")
            if ssh_key:
                ssh_key = ssh_key.strip()
                if not ssh_key.startswith("-----BEGIN") and "\n" not in ssh_key:
                    site_config["ssh_private_key"] = ssh_key
                else:
                    site_config["ssh_private_key"] = MASKED_PRIVATE_KEY
            else:
                site_config["ssh_private_key"] = ""

            return ok(site_config)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def add_site():
        try:
            body = json_body()
            site_name = body.get("site_name")
            if not site_name:
                return err("Missing 'site_name'.", 400)
            # Checked before anything is saved: the loader refuses the whole list over one bad name, so a
            # name it would refuse, once stored, broke every view and could not be deleted from the dashboard.
            if not isinstance(site_name, str) or not loader.validate_site_name(site_name):
                return err(f"Invalid site name '{site_name}': use lowercase letters, numbers and hyphens, "
                           "such as my-site.", 400)

            sites = loader.load_sites_config()
            if site_name in sites:
                return err(f"Site '{site_name}' already exists.", 409)

            # Parse fields
            display_name = body.get("display_name") or site_name
            kinds = Edition.from_environment().site_kinds
            kind = body.get("kind") or kinds[0]
            if kind not in kinds:
                return err(f"This edition offers only these kinds of site: {', '.join(kinds)}.", 400)
            ownership = body.get("ownership", "internal")
            status = body.get("status", "Ready")
            credential_profile = body.get("credential_profile") or None
            ssh_host = body.get("ssh_host")
            ssh_port = body["ssh_port"] if body.get("ssh_port") is not None else 22  # the model refuses a non-number (400)
            ssh_user = body.get("ssh_user")
            wp_path = body.get("wp_path")
            static_root = body.get("static_root")
            static_checks = body.get("static_checks")
            db_host = body.get("db_host") or "localhost"
            db_name = body.get("db_name")
            db_user = body.get("db_user")
            wp_cli_path = body.get("wp_cli_path")
            health_check_url = body.get("health_check_url")
            include_media = bool(body.get("include_media", False))
            source = body.get("source", "local")
            domain = body.get("domain") or None

            # Build config object
            site_config = {
                "display_name": display_name,
                "kind": kind,
                "ownership": ownership,
                "status": status,
                "credential_profile": credential_profile,
                "ssh_host": ssh_host,
                "ssh_port": ssh_port,
                "ssh_user": ssh_user,
                "wp_path": wp_path,
                "static_root": static_root,
                "static_checks": static_checks,
                "db_host": db_host,
                "db_name": db_name,
                "db_user": db_user,
                "wp_cli_path": wp_cli_path,
                "health_check_url": health_check_url,
                "include_media": include_media,
                "source": source,
                "domain": domain,
                "creation_source": body.get("creation_source", "manual"),
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "created_by": body.get("created_by", "Admin User")
            }


            # Sensitive credentials
            ssh_password = body.get("ssh_password")
            ssh_private_key = body.get("ssh_private_key")
            db_password = body.get("db_password")

            # Copy credentials from source site if requested
            clone_from = body.get("clone_credentials_from")
            if clone_from:
                raw_creds = load_raw_credentials()
                if clone_from in raw_creds:
                    source_creds = raw_creds[clone_from]
                    if not ssh_password:
                        ssh_password = source_creds.get("ssh_password")
                    if not ssh_private_key:
                        ssh_private_key = source_creds.get("ssh_private_key")
                    if not db_password:
                        db_password = source_creds.get("db_password")

            # Validate with SiteConfigModel
            from src.config.loader import SiteConfigModel
            try:
                validation_config = dict(site_config)
                validation_config["site_name"] = site_name
                validation_config["ssh_password"] = ssh_password
                validation_config["ssh_private_key"] = ssh_private_key

                validated = SiteConfigModel(**validation_config)
                site_config = validated.model_dump()
            except Exception as e:
                return err(f"Validation failed: {e}", 400)

            # Save sensitive credentials
            def store_new_site(credentials: dict) -> None:
                credentials[site_name] = {
                    "ssh_password": ssh_password,
                    "ssh_private_key": ssh_private_key,
                    "db_password": db_password
                }

            # Credentials first: a store that refuses the write then leaves no
            # site behind without them.
            update_credentials(store_new_site)
            try:
                add_site(site_name, site_config)
            except SiteAlreadyInList as e:
                return err(str(e), 409)
            logger.info(f"Site '{site_name}' successfully added (display name: '{display_name}', status: '{status}').")

            response_data = dict(site_config)
            response_data["site_name"] = site_name

            return ok(response_data, 201)

        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def update_site(site_name: str):
        try:
            sites = loader.load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            body = json_body()

            # Clean current config from disk for validation
            site_config = dict(sites[site_name])
            site_config.pop("site_name", None)

            kinds = Edition.from_environment().site_kinds
            if body.get("kind") and body["kind"] != site_config.get("kind") and body["kind"] not in kinds:
                return err(f"This edition offers only these kinds of site: {', '.join(kinds)}.", 400)

            # Update config fields if present in body
            for field in ["display_name", "kind", "ownership", "status", "credential_profile", "ssh_host", "ssh_port", "ssh_user", "wp_path", "static_root", "static_checks", "db_host", "db_name", "db_user", "wp_cli_path", "health_check_url", "include_media", "source", "domain"]:
                if field in body:
                    if field == "ssh_port":
                        site_config[field] = body[field] if body[field] is not None else 22
                    elif field == "include_media":
                        site_config[field] = bool(body[field])
                    else:
                        # Treat empty strings as None for connection fields
                        val = body[field]
                        if field in ["credential_profile", "ssh_host", "ssh_user", "wp_path", "static_root", "db_name", "db_user", "wp_cli_path", "health_check_url", "domain"] and val == "":
                            val = None
                        site_config[field] = val

            # Validate with SiteConfigModel
            from src.config.loader import SiteConfigModel
            try:
                validation_config = dict(site_config)
                validation_config["site_name"] = site_name
                validation_config["ssh_password"] = body.get("ssh_password")
                validation_config["ssh_private_key"] = body.get("ssh_private_key")

                validated = SiteConfigModel(**validation_config)
                site_config = validated.model_dump()
            except Exception as e:
                return err(f"Validation failed: {e}", 400)

            # Update credentials if provided
            def update_site_credentials(credentials: dict) -> None:
                site_creds = credentials.get(site_name, {})
                cred_updated = False
                for cred_field in ["ssh_password", "ssh_private_key", "db_password"]:
                    if cred_field in body:
                        val = body[cred_field]
                        if cred_field == "ssh_private_key" and val == MASKED_PRIVATE_KEY:
                            continue
                        site_creds[cred_field] = val if val != "" else None
                        cred_updated = True
                if cred_updated:
                    credentials[site_name] = site_creds

            update_credentials(update_site_credentials)

            try:
                replace_site(site_name, site_config)
            except SiteNotInList:
                return err(f"Site '{site_name}' was removed while it was being edited.", 409)
            logger.info(f"Site '{site_name}' successfully updated (status: '{site_config.get('status')}').")

            response_data = dict(site_config)
            response_data["site_name"] = site_name

            return ok(response_data)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def delete_site(site_name: str):
        try:
            sites = loader.load_sites_config()
            if site_name not in sites:
                return err(f"Site '{site_name}' not found.", 404)

            try:
                remove_site(site_name)
            except SiteNotInList:
                return err(f"Site '{site_name}' not found.", 404)
            update_credentials(lambda credentials: credentials.pop(site_name, None))
            logger.info(f"Site '{site_name}' successfully deleted.")

            return ok({"message": f"Site '{site_name}' successfully removed."})
        except Exception as e:
            return server_error(e)


# Route mappings to SitesController
sites_bp.route("", methods=["GET"])(SitesController.get_sites)
sites_bp.route("/<site_name>", methods=["GET"])(SitesController.get_site)
sites_bp.route("", methods=["POST"])(SitesController.add_site)
sites_bp.route("/<site_name>", methods=["PUT"])(SitesController.update_site)
sites_bp.route("/<site_name>", methods=["DELETE"])(SitesController.delete_site)
sites_bp.route("/scan", methods=["POST"])(SiteScanController.scan_sites)
# User-management and vulnerability-scan endpoints live in users.py /
# vulnerability.py, mounted on this same /api/sites prefix -- see app.py.



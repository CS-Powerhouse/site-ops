import re
import uuid
from flask import Blueprint
from src.config.loader import (
    load_raw_credentials,
    update_credentials,
    mask_credential_keys,
)
from src.api.auth import require_api_key
from src.api.request_body import json_body
from src.api.response import ok, err, server_error
from src.logging.logger import logger
from src.config.credential_masks import MASKED_PASSWORD, MASKED_PRIVATE_KEY

profiles_bp = Blueprint("profiles", __name__)

def slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[-\s]+', '-', text)
    return text.strip("-")

def _port_or_default(value: object, default: int = 22) -> int:
    """The port a person typed, or the default when it is empty or cannot be one (any JSON type can arrive)."""
    if isinstance(value, bool) or value in (None, ""):
        return default
    try:
        port = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return default
    return port if 1 <= port <= 65535 else default


def _store_profile(raw: dict, p_id: str, title: str, body: dict) -> dict:
    """Put the profile into the raw store (under the credential lock) and return what was stored."""
    profiles_dict = raw.setdefault("_profiles", {})

    # Fetch existing profile if updating
    existing = profiles_dict.get(p_id, {})

    ssh_host = body.get("ssh_host")
    ssh_host = str(ssh_host).strip() if ssh_host is not None else ""

    ssh_port = _port_or_default(body.get("ssh_port"))

    ssh_user = body.get("ssh_user")
    ssh_user = str(ssh_user).strip() if ssh_user is not None else ""

    ssh_password = body.get("ssh_password")
    ssh_password = str(ssh_password) if ssh_password is not None else ""
    # Preserve existing password if placeholder or empty is sent in update
    if ssh_password == MASKED_PASSWORD or not ssh_password:
        ssh_password = existing.get("ssh_password", "")

    ssh_private_key = body.get("ssh_private_key")
    ssh_private_key = str(ssh_private_key) if ssh_private_key is not None else ""
    # Preserve existing private key if placeholder or empty is sent in update
    if ssh_private_key == MASKED_PRIVATE_KEY or not ssh_private_key:
        ssh_private_key = existing.get("ssh_private_key", "")

    # Save updated profile data
    profiles_dict[p_id] = {
        "title": title,
        "ssh_host": ssh_host,
        "ssh_port": ssh_port,
        "ssh_user": ssh_user,
        "ssh_password": ssh_password,
        "ssh_private_key": ssh_private_key
    }
    return profiles_dict[p_id]

class ProfilesController:
    @staticmethod
    @require_api_key
    def get_profiles():
        try:
            raw = load_raw_credentials()
            profiles_dict = raw.get("_profiles", {})

            # Format profiles for safe list display
            safe_profiles = []
            for p_id, p_data in profiles_dict.items():
                profile = {
                    "id": p_id,
                    "title": p_data.get("title", p_id),
                    "ssh_host": p_data.get("ssh_host", ""),
                    "ssh_port": p_data.get("ssh_port", 22),
                    "ssh_user": p_data.get("ssh_user", ""),
                    "has_password": bool(p_data.get("ssh_password")),
                    "has_private_key": bool(p_data.get("ssh_private_key"))
                }

                # Add safe placeholders for UI
                if p_data.get("ssh_password"):
                    profile["ssh_password"] = MASKED_PASSWORD
                else:
                    profile["ssh_password"] = ""

                masked_data = mask_credential_keys(p_data)
                profile["ssh_private_key"] = masked_data.get("ssh_private_key", "")

                safe_profiles.append(profile)

            return ok(safe_profiles)
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def save_profile():
        try:
            body = json_body()
            title = body.get("title")
            title = str(title).strip() if title is not None else ""
            if not title:
                return err("Profile title is required.", 400)

            p_id = body.get("id")
            if p_id is not None:
                p_id = str(p_id).strip()
            if not p_id:
                p_id = slugify(title)
                if not p_id:
                    p_id = str(uuid.uuid4().hex[:8])

            saved = update_credentials(lambda raw: _store_profile(raw, p_id, title, body))

            title, ssh_host, ssh_port, ssh_user = saved["title"], saved["ssh_host"], saved["ssh_port"], saved["ssh_user"]
            ssh_password, ssh_private_key = saved["ssh_password"], saved["ssh_private_key"]
            logger.info(f"Credential profile '{title}' (ID: '{p_id}') successfully saved.")

            return ok({
                    "id": p_id,
                    "title": title,
                    "ssh_host": ssh_host,
                    "ssh_port": ssh_port,
                    "ssh_user": ssh_user,
                    "has_password": bool(ssh_password),
                    "has_private_key": bool(ssh_private_key)
                })
        except Exception as e:
            return server_error(e)

    @staticmethod
    @require_api_key
    def delete_profile(profile_id):
        try:
            def drop_profile(raw: dict) -> bool:
                profiles_dict = raw.get("_profiles", {})
                if profile_id not in profiles_dict:
                    return False
                del profiles_dict[profile_id]
                return True

            if update_credentials(drop_profile):
                logger.info(f"Credential profile '{profile_id}' successfully deleted.")

            return ok(None)
        except Exception as e:
            return server_error(e)

# Route mappings
profiles_bp.route("", methods=["GET"])(ProfilesController.get_profiles)
profiles_bp.route("", methods=["POST"])(ProfilesController.save_profile)
profiles_bp.route("/<profile_id>", methods=["DELETE"])(ProfilesController.delete_profile)

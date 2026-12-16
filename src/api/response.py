import time
from flask import Response, jsonify
from werkzeug.exceptions import HTTPException

from src.config.site_settings_file import SiteListUnreadable
from src.config.credential_store import CredentialStoreUnreadable
from src.logging.logger import logger

SERVER_ERROR_MESSAGE = "Internal server error."


def _timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def ok(data=None, status: int = 200):
    """Standard success envelope: {success, data, error: None, timestamp}."""
    return jsonify({
        "success": True,
        "data": data,
        "error": None,
        "timestamp": _timestamp()
    }), status


def err(message: str, status: int = 400, data=None):
    """Standard error envelope: {success: False, data, error, timestamp}."""
    return jsonify({
        "success": False,
        "data": data,
        "error": message,
        "timestamp": _timestamp()
    }), status


SITE_LIST_UNREADABLE_MESSAGE = (
    "The site list (config/sites.yaml) could not be read: it is not valid YAML. Fix the file or restore a "
    "backup, then reload. The line is in the log."
)
CREDENTIALS_UNREADABLE_MESSAGE = (
    "The stored credentials could not be read with this installation's key (ENCRYPTION_KEY in config/.env). "
    "Nothing was changed. Restore the matching key or credentials file; see the log."
)


def _public_message(exc: BaseException, default: str) -> str:
    """The fixed, safe sentence for a failure a person can fix themselves; `default` for everything else."""
    if isinstance(exc, SiteListUnreadable):
        return SITE_LIST_UNREADABLE_MESSAGE
    if isinstance(exc, CredentialStoreUnreadable):
        return CREDENTIALS_UNREADABLE_MESSAGE
    return default


def server_error(exc: BaseException, context: str = "Request failed",
                 public: str = SERVER_ERROR_MESSAGE) -> tuple[Response, int]:
    """A 500 that logs the failure and tells the client nothing about it.

    The exception's text can hold paths, hosts and driver messages; it goes to
    the log with its traceback, and the client gets the same fixed message the
    app-wide 500 handler gives, or `public` where a fixed pointer to the log helps more.
    """
    if isinstance(exc, HTTPException):
        # A refusal Flask raised on the request itself (a bad body, a missing file), not a fault here.
        return err(exc.description or exc.name, exc.code or 400)
    logger.error(f"{context}: {type(exc).__name__}: {exc}", exc_info=exc)
    return err(_public_message(exc, public), 500)

from __future__ import annotations

import os
import sys
import time
import threading
from typing import TYPE_CHECKING

from flask import Flask, jsonify, request

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.api.routes.sites import sites_bp
from src.api.routes.backups import backups_bp
from src.api.routes.health import health_bp
from src.api.routes.updates import updates_bp
from src.api.routes.users import users_bp
from src.api.routes.vulnerability import vulnerability_bp
from src.api.routes.system import system_bp
from src.api.routes.system_backups import system_backups_bp
from src.api.routes.connections import connections_bp
from src.api.routes.profiles import profiles_bp
from src.api.service_identity import SERVICE_NAME
from src.config.edition import Edition
from src.config.estate_hook import EstateHook
from src.config.design_system_switch import EXTENSION_KEY as DESIGN_SYSTEM_SWITCH, DesignSystemSwitch

if TYPE_CHECKING:  # waitress is imported only when a server is built
    from waitress.server import BaseWSGIServer, MultiSocketServer

_CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60  # daily


def _run_cleanup_loop():
    from src.logging.cleanup import CleanupManager
    from src.logging.logger import logger

    cleanup_mgr = CleanupManager()
    while True:
        try:
            cleanup_mgr.run_scheduled_cleanup()
        except Exception as e:
            # exc_info: this is the only handler between a cleanup failure and
            # silence. `str(e)` on the AttributeError that stopped retention for
            # weeks (#8) read "'NoneType' object has no attribute 'strip'" and
            # named neither the file nor the call, so the frame had to be found
            # by reading the code.
            logger.error(f"Scheduled cleanup thread encountered an error: {e}", exc_info=True)
        time.sleep(_CLEANUP_INTERVAL_SECONDS)


def start_cleanup_scheduler(debug: bool = False) -> None:
    """
    Starts a daemon thread that runs backup/log retention cleanup once a day.
    When Flask's debug reloader is active it runs the app in two processes
    (a monitor and a worker); only the worker sets WERKZEUG_RUN_MAIN=true, so
    we skip starting a duplicate thread in the monitor process.
    """
    if debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    thread = threading.Thread(target=_run_cleanup_loop, name="cleanup-scheduler", daemon=True)
    thread.start()


def start_health_scheduler(debug: bool = False) -> bool:
    """Start the standing health sweep. Re-exported here so a caller starting
    this app's background work has one place to look, alongside the cleanup
    scheduler above; the sweep itself lives in src/health/scheduler.py."""
    from src.health.scheduler import start_health_scheduler as _start
    return _start(debug=debug)


class AppFactory:
    @classmethod
    def create_app(cls) -> Flask:
        # Configure project-root static folder
        api_dir = os.path.dirname(os.path.abspath(__file__))
        src_dir = os.path.dirname(api_dir)
        project_root = os.path.dirname(src_dir)
        static_dir = os.path.join(project_root, "static")

        app = Flask(__name__, static_folder=static_dir, static_url_path="")
        # Read now, so a DESIGN_SYSTEM_PAGE that is neither on nor off stops
        # the backend at startup (src/config/design_system_switch.py).
        design_system = DesignSystemSwitch.from_environment()
        app.extensions[DESIGN_SYSTEM_SWITCH] = design_system
        # Record the commit this process starts on now, not on the first
        # status request -- see src/api/running_code.py.
        from src.api.running_code import running_code_watch
        running_code_watch()
        app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("MAX_UPLOAD_MB", "25")) * 1024 * 1024
        from src.api.dashboard_writes import guard_dashboard_writes
        guard_dashboard_writes(app)


        @app.route("/health")
        def health():
            """This application's own liveness, distinct from /api/sites health.

            The blueprint under /api/sites reports on the WordPress sites this
            tool manages; this reports on the tool. A monitor asking "is the
            site manager up" must not be answered with a remote site's status.

            Kept cheap deliberately: it is polled on a timer, and reaching out
            over SSH to prove liveness would make the check heavier than the
            thing it checks.
            """
            return {"status": "ok", "service": SERVICE_NAME}

        @app.route("/")
        def index(**kwargs):
            return app.send_static_file("index.html")

        # 1. Register Blueprints
        # sites, backups, health, updates, users, and vulnerability are all
        # nested under the /api/sites prefix
        app.register_blueprint(sites_bp, url_prefix="/api/sites")
        app.register_blueprint(backups_bp, url_prefix="/api/sites")
        app.register_blueprint(health_bp, url_prefix="/api/sites")
        app.register_blueprint(updates_bp, url_prefix="/api/sites")
        app.register_blueprint(users_bp, url_prefix="/api/sites")
        app.register_blueprint(vulnerability_bp, url_prefix="/api/sites")

        # Routes only the estate edition serves, loaded by name (src/api/estate_routes.py).
        if Edition.from_environment() is Edition.ESTATE:
            EstateHook("src.api.estate_routes", "register_estate_routes")(app)

        # profiles endpoints under /api/profiles
        app.register_blueprint(profiles_bp, url_prefix="/api/profiles")

        # system endpoints under /api/system
        app.register_blueprint(system_bp, url_prefix="/api/system")
        app.register_blueprint(system_backups_bp, url_prefix="/api/system")
        app.register_blueprint(connections_bp, url_prefix="/api/system")

        # Also register /api/tasks/<task_id> directly on app for convenience and fallback
        from src.api.routes.system import get_task_status
        app.route("/api/tasks/<task_id>", methods=["GET"])(get_task_status)

        # 1b. Requests that die without producing a response.
        #
        # A health check through the API intermittently drops the
        # connection at about ten seconds. The server stays alive and serves the
        # next request normally, and *nothing at all* is logged -- so from the
        # log's point of view the request never happened, which is what made it
        # hard to place. Same shape as #12: an error reporting neither its
        # existence nor a cause.
        #
        # teardown_request runs even when the response is never delivered, and
        # receives the exception when there was one. Only failures and unusually
        # slow requests are logged; logging every request would bury them.
        SLOW_REQUEST_SECONDS = 20

        @app.before_request
        def _mark_request_start():
            request.environ["_started_at"] = time.perf_counter()

        @app.teardown_request
        def _log_unfinished_request(exc):
            started = request.environ.get("_started_at")
            elapsed = time.perf_counter() - started if started else None
            if exc is None and (elapsed is None or elapsed < SLOW_REQUEST_SECONDS):
                return
            from src.logging.logger import logger as app_logger
            duration = f"{elapsed:.1f}s" if elapsed is not None else "unknown duration"
            if exc is not None:
                app_logger.error(
                    f"{request.method} {request.path} failed after {duration}: "
                    f"{type(exc).__name__}: {exc}",
                    exc_info=exc,
                )
            else:
                app_logger.warning(f"{request.method} {request.path} took {duration}.")

        # 2. No CORS headers (10/11/2026). Every caller is
        # same-origin -- this app serves its own SPA, the health dashboard is
        # this app on another port, and the Vite dev server proxies /api -- so
        # a wildcard origin only let any page in a local browser read the
        # API's unguarded answers. Without the headers the browser refuses
        # other origins itself.

        # 3. Global Error Handlers
        def _not_found_response():
            return jsonify({
                "success": False,
                "data": None,
                "error": "Resource not found.",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            }), 404

        @app.errorhandler(404)
        def not_found(error):
            """
            Unmatched paths fall through to the single-page app so that deep
            links and refreshes work on client-side routes.

            This replaced a hand-maintained list of @app.route entries that had
            drifted from the frontend router: /manage-sites and its sub-routes
            were never added, so refreshing there returned this JSON 404 in
            production (dev worked only because Vite serves the SPA itself).
            Routing through the 404 handler means new client routes need no
            server change.

            API paths and asset-looking paths still 404 properly -- returning
            index.html for a missing bundle would turn a build error into a
            blank page.
            """
            path = request.path
            if design_system.withholds(path):
                # DESIGN_SYSTEM_PAGE is off: the page is not served at all.
                return _not_found_response()
            is_api = path.startswith("/api/")
            looks_like_file = "." in os.path.basename(path)
            wants_html = "text/html" in (request.headers.get("Accept") or "")

            if request.method == "GET" and not is_api and not looks_like_file and wants_html:
                try:
                    return app.send_static_file("index.html")
                except Exception:
                    # Static bundle not built or unreadable; fall through to JSON 404 response. Best-effort SPA routing.
                    pass

            return _not_found_response()

        @app.errorhandler(400)
        def bad_request(error):
            return jsonify({
                "success": False,
                "data": None,
                "error": "Bad request.",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            }), 400

        @app.errorhandler(413)
        def payload_too_large(error):
            return jsonify({
                "success": False,
                "data": None,
                "error": "The uploaded file is too large.",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            }), 413

        @app.errorhandler(500)
        def internal_server_error(error):
            import traceback
            from src.logging.logger import logger as app_logger
            app_debug = os.environ.get("APP_DEBUG", "false").lower() in ["true", "1"]
            app_logger.error(f"Unhandled exception: {error}", exc_info=True)
            resp = {
                "success": False,
                "data": None,
                # Detail is logged server-side above; never echo exception text to
                # the client regardless of APP_DEBUG (which only gates the traceback).
                "error": "Internal server error.",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            }
            if app_debug:
                resp["traceback"] = traceback.format_exc()
            return jsonify(resp), 500

        return app

# Backward-compatible alias
create_app = AppFactory.create_app


def serve_app(app: Flask, host: str, port: int, debug: bool, threads: int = 8) -> None:
    """
    Serve the app appropriately for the requested mode.

    debug=True uses Flask's own dev server, since only it supports the
    auto-reloader development relies on. debug=False uses waitress -- the
    Werkzeug dev server is single-threaded by default and was serializing
    every request behind whichever one is slowest, which is what turned
    the pre-remediation perf issues into outright timeouts under load.
    """
    if debug:
        app.run(host=host, port=port, debug=True)
        return

    print(f"Serving via waitress (production WSGI server, {threads} threads) on {host}:{port}...")
    build_waitress_server(app, host, port, threads).run()


def build_waitress_server(app: Flask, host: str, port: int, threads: int = 8) -> BaseWSGIServer | MultiSocketServer:
    """Waitress on a socket only this process can hold (`listen_socket.py` says why)."""
    from waitress import create_server
    from src.api.listen_socket import exclusive_listener
    # waitress buffers a whole body before the app sees it and caps it at 1 GiB; hold it to the app's own limit
    # (plus headroom for the multipart framing) so Flask's 413 is not the only thing standing in the way.
    limit = app.config.get("MAX_CONTENT_LENGTH")
    extra = {"max_request_body_size": limit + 1024 * 1024} if limit else {}
    return create_server(app, sockets=[exclusive_listener(host, port)], threads=threads, **extra)


if __name__ == "__main__":
    start_cleanup_scheduler(debug=True)
    app = create_app()
    from src.config.service_ports import SiteOpsServer, port_for
    app.run(host="127.0.0.1", port=port_for(SiteOpsServer.BACKEND), debug=True)

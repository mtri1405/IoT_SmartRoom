"""Flask app factory and a stoppable background server."""
import logging
import threading

from flask import Flask
from werkzeug.serving import make_server

from .routes import register_routes


def create_app(manager, db, mqtt, config):
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config["JSON_AS_ASCII"] = False
    app.extensions["smartroom"] = {"manager": manager, "db": db, "mqtt": mqtt, "config": config}
    register_routes(app)
    return app


class DashboardServer:
    def __init__(self, config, manager, db, mqtt, logger):
        self.cfg = config
        self.logger = logger
        self.app = create_app(manager, db, mqtt, config)
        self._server = None
        self._thread = None

    def start(self):
        logging.getLogger("werkzeug").setLevel(logging.WARNING)
        self._server = make_server(self.cfg.FLASK_HOST, self.cfg.FLASK_PORT, self.app, threaded=True)
        self._thread = threading.Thread(target=self._server.serve_forever, name="flask", daemon=True)
        self._thread.start()
        self.logger.log("SYSTEM", f"Dashboard at http://localhost:{self.cfg.FLASK_PORT}/")

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._thread.join(timeout=3)

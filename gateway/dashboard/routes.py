"""REST API and UI routes."""
from flask import Blueprint, current_app, jsonify, render_template, request

from database.event_log import CATEGORIES

bp = Blueprint("dashboard", __name__)
WAIT_SEC = 3.2


def _ctx():
    return current_app.extensions["smartroom"]


def _limit(default=50, maximum=1000):
    try:
        value = int(request.args.get("limit", default))
    except ValueError:
        value = default
    return max(1, min(value, maximum))


@bp.get("/")
def index():
    return render_template("index.html")


@bp.get("/api/status")
def status():
    ctx = _ctx()
    snap = ctx["manager"].snapshot(ctx["config"].DEFAULT_DEVICE_ID)
    mqtt = ctx["mqtt"]
    snap["mqtt_enabled"] = bool(mqtt and mqtt.enabled)
    snap["mqtt_connected"] = bool(mqtt and mqtt.connected)
    return jsonify(snap)


@bp.post("/api/control")
def control():
    ctx = _ctx()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(status="error", error="body must be a JSON object"), 400
    wait = body.get("wait", True) is not False
    try:
        cmd = ctx["manager"].send_command(ctx["config"].DEFAULT_DEVICE_ID, body.get("target"),
                                          body.get("value"), source="dashboard")
    except ValueError as error:
        return jsonify(status="error", error=str(error)), 400
    except ConnectionError as error:
        return jsonify(status="error", error=str(error)), 503
    if not wait:
        return jsonify(status="pending", request_id=cmd.request_id), 202
    finished = ctx["manager"].wait(cmd, WAIT_SEC)
    if not finished:
        return jsonify(status="pending", request_id=cmd.request_id), 202
    if cmd.status == "ok":
        return jsonify(status="ok", request_id=cmd.request_id, state=cmd.state), 200
    if cmd.status == "timeout":
        return jsonify(status="timeout", request_id=cmd.request_id,
                       error="no ACK from edge node"), 504
    return jsonify(status="error", request_id=cmd.request_id, error=cmd.error), 502


@bp.get("/api/telemetry")
def telemetry():
    ctx = _ctx()
    rows = ctx["db"].get_telemetry(ctx["config"].DEFAULT_DEVICE_ID, _limit())
    return jsonify(rows)


@bp.get("/api/events")
def events():
    ctx = _ctx()
    category = (request.args.get("category") or "").upper() or None
    if category and category not in CATEGORIES:
        return jsonify(status="error", error=f"category must be one of {', '.join(CATEGORIES)}"), 400
    return jsonify(ctx["db"].get_events(_limit(), category))


def register_routes(app):
    app.register_blueprint(bp)

"""Structured event / audit logger: SQLite + console."""
import logging
from datetime import datetime, timezone

CATEGORIES = ("SERIAL", "RPC", "ACTUATOR", "MQTT", "SYSTEM")
LEVELS = {"INFO": logging.INFO, "WARN": logging.WARNING, "ERROR": logging.ERROR}

_console = logging.getLogger("smartroom")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class EventLogger:
    def __init__(self, db, default_device_id="room-01"):
        self.db = db
        self.default_device_id = default_device_id

    def log(self, category, message, level="INFO", device_id=None, metadata=None):
        category = category.upper() if category.upper() in CATEGORIES else "SYSTEM"
        level = level.upper() if level.upper() in LEVELS else "INFO"
        device_id = device_id or self.default_device_id
        _console.log(LEVELS[level], "[%s] %s", category, message)
        try:
            self.db.insert_event(utc_now(), device_id, level, category, message, metadata)
        except Exception as error:  # logging must never crash a worker thread
            _console.error("event log write failed: %s", error)


_default = None


def init_logger(db, default_device_id="room-01"):
    global _default
    _default = EventLogger(db, default_device_id)
    return _default


def log_event(category, message, level="INFO", device_id="room-01", metadata=None):
    """Module-level helper: write to SQLite event_logs and to the console."""
    if _default is None:
        _console.log(LEVELS.get(level, logging.INFO), "[%s] %s", category, message)
        return
    _default.log(category, message, level, device_id, metadata)

"""Centralized gateway configuration.

Values come from environment variables (or a .env file) with sane defaults.
CLI flags in main.py override them afterwards.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:  # python-dotenv is optional
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

TARGETS = ("fan", "pump", "lamp")


def _str(name, default):
    return os.getenv(name, default)


def _int(name, default):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _float(name, default):
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _bool(name, default):
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Config:
    # --- UART ---
    SERIAL_PORT: str = field(default_factory=lambda: _str("SERIAL_PORT", ""))
    BAUD_RATE: int = field(default_factory=lambda: _int("BAUD_RATE", 115200))
    MAX_LINE_BYTES: int = 240
    RPC_TIMEOUT_SEC: float = field(default_factory=lambda: _float("RPC_TIMEOUT_SEC", 3.0))
    RPC_MAX_RETRIES: int = field(default_factory=lambda: _int("RPC_MAX_RETRIES", 3))
    RETRY_INTERVAL_SEC: float = field(default_factory=lambda: _float("RETRY_INTERVAL_SEC", 1.0))
    SERIAL_RECONNECT: bool = field(default_factory=lambda: _bool("SERIAL_RECONNECT", True))
    SERIAL_RECONNECT_SEC: float = field(default_factory=lambda: _float("SERIAL_RECONNECT_SEC", 3.0))

    # --- Device ---
    DEFAULT_DEVICE_ID: str = field(default_factory=lambda: _str("DEFAULT_DEVICE_ID", "room-01"))
    OFFLINE_TIMEOUT_SEC: float = field(default_factory=lambda: _float("OFFLINE_TIMEOUT_SEC", 15.0))

    # --- CoreIoT MQTT (ThingsBoard compatible) ---
    MQTT_ENABLED: bool = field(default_factory=lambda: _bool("MQTT_ENABLED", True))
    MQTT_BROKER: str = field(default_factory=lambda: _str("MQTT_BROKER", "app.coreiot.io"))
    MQTT_PORT: int = field(default_factory=lambda: _int("MQTT_PORT", 1883))
    MQTT_ACCESS_TOKEN: str = field(default_factory=lambda: _str("MQTT_ACCESS_TOKEN", ""))
    MQTT_KEEPALIVE: int = field(default_factory=lambda: _int("MQTT_KEEPALIVE", 60))
    MQTT_TLS: bool = field(default_factory=lambda: _bool("MQTT_TLS", False))
    MQTT_CLIENT_ID: str = field(default_factory=lambda: _str("MQTT_CLIENT_ID", "smartroom-gateway"))

    # --- Database ---
    DB_PATH: str = field(default_factory=lambda: _str("DB_PATH", "data/smartroom.db"))
    TELEMETRY_MAX_ROWS: int = field(default_factory=lambda: _int("TELEMETRY_MAX_ROWS", 100000))

    # --- Flask ---
    FLASK_HOST: str = field(default_factory=lambda: _str("FLASK_HOST", "0.0.0.0"))
    FLASK_PORT: int = field(default_factory=lambda: _int("FLASK_PORT", 5000))

    def resolved_db_path(self):
        path = Path(self.DB_PATH)
        return path if path.is_absolute() else BASE_DIR / path


def load_config():
    return Config()

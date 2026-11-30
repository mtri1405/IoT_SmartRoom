"""Smart Room gateway entry point.

Examples:
    python main.py --list
    python main.py --port COM7
    python main.py --port COM7 --no-mqtt --flask-port 8080
"""
import argparse
import logging
import signal
import sys
import threading

from config import load_config
from dashboard.app import DashboardServer
from database.db import Database
from database.event_log import init_logger
from device_manager import DeviceManager
from mqtt_manager import MqttManager
from smartroom_uart import UartWorker, list_serial_ports


def parse_args():
    parser = argparse.ArgumentParser(description="Smart Room UART <-> CoreIoT gateway")
    parser.add_argument("--list", action="store_true", help="list serial ports and exit")
    parser.add_argument("--port", help="serial port of the ESP bridge, e.g. COM7")
    parser.add_argument("--flask-port", type=int, help="local dashboard port")
    parser.add_argument("--no-mqtt", action="store_true", help="disable CoreIoT MQTT")
    parser.add_argument("--db-path", help="SQLite database file")
    return parser.parse_args()


def main():
    args = parse_args()
    if args.list:
        list_serial_ports()
        return 0

    cfg = load_config()
    if args.port:
        cfg.SERIAL_PORT = args.port
    if args.flask_port:
        cfg.FLASK_PORT = args.flask_port
    if args.no_mqtt:
        cfg.MQTT_ENABLED = False
    if args.db_path:
        cfg.DB_PATH = args.db_path
    if not cfg.SERIAL_PORT:
        print("Serial port required: use --port COM7 or set SERIAL_PORT (see --list).", file=sys.stderr)
        return 2

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-5s %(message)s",
                        datefmt="%H:%M:%S")

    shutdown = threading.Event()
    db = Database(cfg.resolved_db_path(), cfg.TELEMETRY_MAX_ROWS)
    logger = init_logger(db, cfg.DEFAULT_DEVICE_ID)
    manager = DeviceManager(cfg, db, logger)
    uart = UartWorker(cfg, manager, logger, on_fatal=shutdown.set)
    manager.attach_uart(uart.submit)
    mqtt = MqttManager(cfg, manager, logger)
    dashboard = DashboardServer(cfg, manager, db, mqtt, logger)

    def handle_signal(signum, frame):
        shutdown.set()

    signal.signal(signal.SIGINT, handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_signal)

    logger.log("SYSTEM", f"Gateway starting (port {cfg.SERIAL_PORT}, db {cfg.resolved_db_path()})")
    try:
        manager.start()
        uart.start()
        mqtt.start()
        dashboard.start()
        while not shutdown.wait(0.5):
            pass
    finally:
        logger.log("SYSTEM", "Gateway shutting down")
        dashboard.stop()
        mqtt.stop()
        uart.stop()
        uart.join(timeout=3)
        manager.stop()
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

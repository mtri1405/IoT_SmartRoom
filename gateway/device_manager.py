"""Single source of truth for device state, pending commands and online watchdog."""
import threading
import time
import uuid

from database.event_log import utc_now
from smartroom_uart import encode_frame

TARGETS = ("fan", "pump", "lamp")
SOURCES = ("dashboard", "mqtt", "cli")
FINISHED_KEEP_SEC = 120


class Command:
    """One actuator command tracked from creation to ACK / error / timeout."""

    def __init__(self, device_id, target, value, source, context=None):
        self.request_id = uuid.uuid4().hex
        self.device_id = device_id
        self.target = target
        self.value = value
        self.source = source
        self.context = context or {}
        self.created_at = utc_now()
        self.created_mono = time.monotonic()
        self.finished_mono = None
        self.status = "pending"  # pending | ok | error | timeout
        self.error = None
        self.state = None
        self.done = threading.Event()

    def to_dict(self):
        return {"request_id": self.request_id, "device_id": self.device_id,
                "target": self.target, "value": self.value, "source": self.source,
                "created_at": self.created_at, "status": self.status,
                "error": self.error, "state": self.state}

    def rpc(self):
        return {"v": 1, "type": "rpc", "device_id": self.device_id,
                "request_id": self.request_id, "method": "setActuator",
                "params": {"target": self.target, "value": self.value}}


class DeviceManager:
    def __init__(self, config, db, logger):
        self.cfg = config
        self.db = db
        self.logger = logger
        self._lock = threading.RLock()
        self._devices = {}
        self._commands = {}
        self._listeners = []
        self._submit = None
        self._bridge_connected = False
        self._bridge_mac = None
        self._halt = threading.Event()
        self._watchdog = threading.Thread(target=self._watchdog_loop, name="watchdog", daemon=True)

    # ------------------------------------------------------------- wiring
    def attach_uart(self, submit):
        self._submit = submit

    def add_listener(self, callback):
        """callback(event_name, payload). Events: telemetry, online, bridge, command_done."""
        self._listeners.append(callback)

    def _emit(self, event, payload):
        for callback in list(self._listeners):
            try:
                callback(event, payload)
            except Exception as error:
                self.logger.log("SYSTEM", f"Listener error on {event}: {error}", "ERROR")

    def start(self):
        self._watchdog.start()

    def stop(self):
        self._halt.set()

    # ------------------------------------------------------------ internals
    def _device(self, device_id):
        dev = self._devices.get(device_id)
        if dev is None:
            dev = {"device_id": device_id, "online": False, "temperature": None,
                   "humidity": None, "sensor_error": None, "boot_id": None, "seq": None,
                   "uptime_ms": None, "last_seen": None, "last_seen_ts": None,
                   "actuators": {t: None for t in TARGETS}, "_key": None}
            self._devices[device_id] = dev
        return dev

    def _mark_seen(self, dev, now):
        """Returns True when the device just came back online."""
        came_online = not dev["online"]
        dev["last_seen"] = now
        dev["last_seen_ts"] = utc_now()
        dev["online"] = True
        return came_online

    def _source_for(self, device_id, target, value):
        for cmd in self._commands.values():
            if (cmd.status == "pending" and cmd.device_id == device_id
                    and cmd.target == target and cmd.value == value):
                return cmd.source
        return "physical_or_esp_web"

    def _snapshot_locked(self, dev, now):
        age = None if dev["last_seen"] is None else round(now - dev["last_seen"], 1)
        pending = [c.to_dict() for c in self._commands.values()
                   if c.status == "pending" and c.device_id == dev["device_id"]]
        return {"device_id": dev["device_id"], "online": dev["online"],
                "bridge_connected": self._bridge_connected, "bridge_mac": self._bridge_mac,
                "temperature": dev["temperature"], "humidity": dev["humidity"],
                "sensor_error": dev["sensor_error"], "boot_id": dev["boot_id"],
                "seq": dev["seq"], "uptime_ms": dev["uptime_ms"],
                "last_seen": dev["last_seen_ts"], "last_seen_age_sec": age,
                "actuators": dict(dev["actuators"]), "pending_commands": pending}

    def _persist(self, snap):
        self.db.upsert_device_state(snap["device_id"], snap["online"], snap["actuators"],
                                    snap["temperature"], snap["humidity"], snap["last_seen"])

    def _log_changes(self, device_id, changes, default_source=None):
        for target, value, source in changes:
            source = default_source or source
            self.logger.log("ACTUATOR", f"{target} -> {'ON' if value else 'OFF'} (source: {source})",
                            device_id=device_id,
                            metadata={"target": target, "value": value, "source": source})

    # ----------------------------------------------------------- public reads
    def snapshot(self, device_id=None):
        device_id = device_id or self.cfg.DEFAULT_DEVICE_ID
        with self._lock:
            return self._snapshot_locked(self._device(device_id), time.monotonic())

    def bridge_info(self):
        with self._lock:
            return {"connected": self._bridge_connected, "mac": self._bridge_mac}

    # ---------------------------------------------------------------- commands
    def send_command(self, device_id, target, value, source="dashboard", context=None):
        """Validate, register and enqueue an actuator command. Never blocks on I/O."""
        if target not in TARGETS:
            raise ValueError(f"invalid target: {target!r}")
        if type(value) is not bool:
            raise ValueError("value must be a boolean")
        if source not in SOURCES:
            raise ValueError(f"invalid source: {source!r}")
        if self._submit is None:
            raise ConnectionError("bridge_disconnected")
        with self._lock:
            if not self._bridge_connected:
                raise ConnectionError("bridge_disconnected")
            cmd = Command(device_id, target, value, source, context)
            encode_frame(cmd.rpc(), self.cfg.MAX_LINE_BYTES)  # size guard, raises ValueError
            self._commands[cmd.request_id] = cmd
        self.logger.log("RPC", f"RPC_SENT {target}={'ON' if value else 'OFF'} (source: {source})",
                        device_id=device_id, metadata=cmd.to_dict())
        self._submit(cmd.rpc())
        return cmd

    def wait(self, cmd, timeout):
        return cmd.done.wait(timeout)

    def _finish(self, cmd, status, error=None, state=None):
        cmd.status = status
        cmd.error = error
        cmd.state = state
        cmd.finished_mono = time.monotonic()
        cmd.done.set()

    # ----------------------------------------------------------------- UART callbacks
    def set_bridge_connected(self, connected, port_name=None):
        with self._lock:
            changed = self._bridge_connected != connected
            self._bridge_connected = connected
        if changed:
            if connected:
                self.logger.log("SERIAL", f"Bridge connected on {port_name}")
            else:
                self.logger.log("SERIAL", "Bridge disconnected", "WARN")
            self._emit("bridge", self.bridge_info())

    def on_event(self, msg):
        code = msg.get("event")
        mac = msg.get("mac")
        with self._lock:
            if mac:
                self._bridge_mac = mac
        level = "WARN" if code in ("peer_setup_failed", "line_too_long", "line_timeout",
                                   "invalid_rpc", "send_failed") else "INFO"
        self.logger.log("SERIAL", f"Bridge event: {code}", level,
                        device_id=msg.get("device_id"), metadata={"event": code, "mac": mac})
        self._emit("bridge", self.bridge_info())

    def on_telemetry(self, msg):
        device_id = msg["device_id"]
        now = time.monotonic()
        changes = []
        with self._lock:
            dev = self._device(device_id)
            key = (msg.get("boot_id"), msg.get("seq"))
            duplicate = key != (None, None) and key == dev["_key"]
            came_online = self._mark_seen(dev, now)
            if not duplicate:
                dev["_key"] = key
                dev["temperature"] = msg.get("temperature")
                dev["humidity"] = msg.get("humidity")
                dev["sensor_error"] = msg.get("sensor_error")
                dev["boot_id"] = msg.get("boot_id")
                dev["seq"] = msg.get("seq")
                dev["uptime_ms"] = msg.get("uptime_ms")
                for target in TARGETS:
                    new, old = msg[target], dev["actuators"][target]
                    if old is not None and old != new:
                        changes.append((target, new, self._source_for(device_id, target, new)))
                    dev["actuators"][target] = new
            snap = self._snapshot_locked(dev, now)
        if duplicate:
            return
        self.db.insert_telemetry(device_id, utc_now(), snap["temperature"], snap["humidity"],
                                 snap["actuators"]["fan"], snap["actuators"]["pump"],
                                 snap["actuators"]["lamp"], snap["sensor_error"])
        self._persist(snap)
        if came_online:
            self.logger.log("SYSTEM", "Device online", device_id=device_id)
        if snap["sensor_error"]:
            self.logger.log("SYSTEM", f"Sensor error: {snap['sensor_error']}", "WARN", device_id)
        self._log_changes(device_id, changes)
        if came_online:
            self._emit("online", snap)
        self._emit("telemetry", snap)

    def on_ack(self, msg, request):
        request_id = msg.get("request_id")
        now = time.monotonic()
        changes, came_online, cmd = [], False, None
        with self._lock:
            cmd = self._commands.get(request_id)
            if cmd is None or cmd.status != "pending":
                return
            dev = self._device(cmd.device_id)
            came_online = self._mark_seen(dev, now)
            if msg.get("status") == "error":
                self._finish(cmd, "error", error=str(msg.get("error", "unknown")))
            else:
                state = msg["state"]
                for target in TARGETS:
                    if dev["actuators"][target] is not None and dev["actuators"][target] != state[target]:
                        changes.append((target, state[target], cmd.source))
                    dev["actuators"][target] = state[target]
                self._finish(cmd, "ok", state=dict(state))
            snap = self._snapshot_locked(dev, now)
        self._persist(snap)
        if cmd.status == "ok":
            self.logger.log("RPC", f"RPC_ACK_OK {cmd.target}={'ON' if cmd.value else 'OFF'}",
                            device_id=cmd.device_id, metadata=cmd.to_dict())
        else:
            self.logger.log("RPC", f"RPC_ACK_ERROR {cmd.target}: {cmd.error}", "ERROR",
                            device_id=cmd.device_id, metadata=cmd.to_dict())
        self._log_changes(cmd.device_id, changes)
        if came_online:
            self._emit("online", snap)
        self._emit("command_done", dict(cmd.to_dict(), context=cmd.context))

    def on_timeout(self, request_id):
        self._fail(request_id, "timeout", "RPC_TIMEOUT", "no ACK from edge node")

    def on_send_failed(self, request_id, reason):
        self._fail(request_id, "error", "RPC_FAILED", reason)

    def _fail(self, request_id, status, tag, reason):
        with self._lock:
            cmd = self._commands.get(request_id)
            if cmd is None or cmd.status != "pending":
                return
            self._finish(cmd, status, error=reason)
        self.logger.log("RPC", f"{tag} {cmd.target}={'ON' if cmd.value else 'OFF'}: {reason}", "WARN",
                        device_id=cmd.device_id, metadata=cmd.to_dict())
        self._emit("command_done", dict(cmd.to_dict(), context=cmd.context))

    # ----------------------------------------------------------------- watchdog
    def _watchdog_loop(self):
        while not self._halt.wait(1.0):
            now = time.monotonic()
            went_offline = []
            with self._lock:
                for dev in self._devices.values():
                    if dev["online"] and now - dev["last_seen"] > self.cfg.OFFLINE_TIMEOUT_SEC:
                        dev["online"] = False
                        went_offline.append(self._snapshot_locked(dev, now))
                stale = [rid for rid, c in self._commands.items()
                         if c.finished_mono and now - c.finished_mono > FINISHED_KEEP_SEC]
                for rid in stale:
                    del self._commands[rid]
            for snap in went_offline:
                self._persist(snap)
                self.logger.log("SYSTEM",
                                f"Device offline (no telemetry for {self.cfg.OFFLINE_TIMEOUT_SEC:.0f}s)",
                                "WARN", snap["device_id"])
                self._emit("online", snap)

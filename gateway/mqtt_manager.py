"""CoreIoT / ThingsBoard MQTT bridge (paho-mqtt 1.x and 2.x)."""
import json

import paho.mqtt.client as mqtt

TOPIC_TELEMETRY = "v1/devices/me/telemetry"
TOPIC_ATTRIBUTES = "v1/devices/me/attributes"
TOPIC_RPC_REQUEST = "v1/devices/me/rpc/request/+"
TOPIC_RPC_RESPONSE = "v1/devices/me/rpc/response/"
RPC_PREFIX = "v1/devices/me/rpc/request/"
SHORTHAND = {"setFan": "fan", "setPump": "pump", "setLamp": "lamp"}
TARGETS = ("fan", "pump", "lamp")


def _failed(rc):
    flag = getattr(rc, "is_failure", None)
    return bool(flag) if flag is not None else rc != 0


def _to_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "on"):
            return True
        if text in ("false", "0", "off"):
            return False
    raise ValueError("value must be a boolean")


class MqttManager:
    def __init__(self, config, manager, logger):
        self.cfg = config
        self.manager = manager
        self.logger = logger
        self._client = None
        self._connected = False
        self._last_attrs = None
        manager.add_listener(self._on_manager_event)

    @property
    def enabled(self):
        return self._client is not None

    @property
    def connected(self):
        return self._connected

    # ---------------------------------------------------------------- lifecycle
    def start(self):
        if not self.cfg.MQTT_ENABLED:
            self.logger.log("MQTT", "MQTT disabled; running with UART + local dashboard only", "WARN")
            return
        if not self.cfg.MQTT_ACCESS_TOKEN:
            self.logger.log("MQTT", "MQTT_ACCESS_TOKEN is empty; CoreIoT sync disabled", "WARN")
            return
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.cfg.MQTT_CLIENT_ID)
        except (AttributeError, TypeError):  # paho-mqtt 1.x
            client = mqtt.Client(client_id=self.cfg.MQTT_CLIENT_ID)
        client.username_pw_set(self.cfg.MQTT_ACCESS_TOKEN)
        if self.cfg.MQTT_TLS:
            client.tls_set()
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        self._client = client
        try:
            client.connect_async(self.cfg.MQTT_BROKER, self.cfg.MQTT_PORT, self.cfg.MQTT_KEEPALIVE)
            client.loop_start()
            self.logger.log("MQTT", f"Connecting to {self.cfg.MQTT_BROKER}:{self.cfg.MQTT_PORT}")
        except Exception as error:
            self.logger.log("MQTT", f"MQTT start failed: {error}", "ERROR")
            self._client = None

    def stop(self):
        if self._client is None:
            return
        try:
            self._client.loop_stop()
            self._client.disconnect()
        except Exception:
            pass
        self._connected = False

    # ---------------------------------------------------------------- callbacks
    def _on_connect(self, client, userdata, flags, rc, *extra):
        if _failed(rc):
            self.logger.log("MQTT", f"CoreIoT connection refused: {rc}", "ERROR")
            return
        self._connected = True
        self.logger.log("MQTT", "Connected to CoreIoT")
        client.subscribe(TOPIC_RPC_REQUEST, qos=1)
        self._last_attrs = None
        snap = self.manager.snapshot()
        self._publish_attributes(snap)
        if snap["last_seen"]:
            self._publish_telemetry(snap)

    def _on_disconnect(self, client, userdata, *args):
        was = self._connected
        self._connected = False
        if was:
            self.logger.log("MQTT", "Disconnected from CoreIoT (auto-reconnect active)", "WARN")

    def _on_message(self, client, userdata, message):
        if not message.topic.startswith(RPC_PREFIX):
            return
        req_id = message.topic[len(RPC_PREFIX):]
        try:
            body = json.loads(message.payload.decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("RPC body must be an object")
        except (UnicodeError, ValueError) as error:
            self._respond(req_id, {"status": "error", "error": f"bad_request: {error}"})
            return
        self._handle_rpc(req_id, body)

    # --------------------------------------------------------------- RPC handling
    def _handle_rpc(self, req_id, body):
        method, params = body.get("method"), body.get("params")
        device_id = self.cfg.DEFAULT_DEVICE_ID
        self.logger.log("MQTT", f"RPC request {req_id}: {method}", metadata=body)
        try:
            if method == "getState":
                snap = self.manager.snapshot(device_id)
                self._respond(req_id, {"status": "ok", "online": snap["online"],
                                       "temperature": snap["temperature"],
                                       "humidity": snap["humidity"], **snap["actuators"]})
                return
            if method == "setActuator":
                if not isinstance(params, dict):
                    raise ValueError("params must be an object")
                target, value = params.get("target"), _to_bool(params.get("value"))
            elif method in SHORTHAND:
                target = SHORTHAND[method]
                value = _to_bool(params.get("value") if isinstance(params, dict) else params)
            else:
                self._respond(req_id, {"status": "error", "error": "unsupported_method"})
                return
            self.manager.send_command(device_id, target, value, source="mqtt",
                                      context={"cloud_req_id": req_id})
        except ConnectionError as error:
            self._respond(req_id, {"status": "error", "error": str(error)})
        except ValueError as error:
            self._respond(req_id, {"status": "error", "error": f"invalid_params: {error}"})

    def _respond(self, req_id, payload):
        self._publish(TOPIC_RPC_RESPONSE + req_id, payload)

    # --------------------------------------------------------------- publishing
    def _publish(self, topic, payload):
        if self._client is None or not self._connected:
            return False
        try:
            self._client.publish(topic, json.dumps(payload, separators=(",", ":")), qos=1)
            return True
        except Exception as error:
            self.logger.log("MQTT", f"Publish to {topic} failed: {error}", "ERROR")
            return False

    def _publish_telemetry(self, snap):
        data = dict(snap["actuators"])
        if snap["temperature"] is not None:
            data["temperature"] = snap["temperature"]
        if snap["humidity"] is not None:
            data["humidity"] = snap["humidity"]
        data["sensor_ok"] = not snap["sensor_error"]
        self._publish(TOPIC_TELEMETRY, {k: v for k, v in data.items() if v is not None})

    def _publish_attributes(self, snap):
        attrs = {"boot_id": snap["boot_id"], "bridge_mac": snap["bridge_mac"],
                 "online": snap["online"], "bridge_connected": snap["bridge_connected"],
                 **snap["actuators"]}
        attrs = {k: v for k, v in attrs.items() if v is not None}
        if attrs != self._last_attrs and self._publish(TOPIC_ATTRIBUTES, attrs):
            self._last_attrs = attrs

    def _on_manager_event(self, event, payload):
        if event == "telemetry":
            self._publish_telemetry(payload)
            self._publish_attributes(payload)
        elif event == "online":
            self._publish_attributes(payload)
        elif event == "bridge":
            self._publish_attributes(self.manager.snapshot())
        elif event == "command_done":
            context = payload.get("context") or {}
            if payload.get("source") == "mqtt" and context.get("cloud_req_id"):
                if payload["status"] == "ok":
                    reply = {"status": "ok", **(payload.get("state") or {})}
                else:
                    reply = {"status": payload["status"], "error": payload.get("error")}
                self._respond(context["cloud_req_id"], reply)
            if payload.get("status") == "ok":
                self._publish_attributes(self.manager.snapshot(payload["device_id"]))

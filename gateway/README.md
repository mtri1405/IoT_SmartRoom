# Smart Room Gateway

Multi-threaded PC gateway: **ESP32-S3 bridge (UART)** <-> **CoreIoT (MQTT)**, with SQLite history and a local web dashboard.

```
ESP biên --ESP-NOW--> ESP bridge --UART--> UartWorker --> DeviceManager --> MqttManager --> CoreIoT
                                                 |              |  \--> SQLite (async writer)
                                                 |              \-----> Flask dashboard (REST + UI)
```

| Thread | Job |
|---|---|
| `uart-worker` | framing, retries (1 s, max 3 attempts), 3 s timeout, ACK matching, auto-reconnect |
| `db-writer` | all SQLite writes (UART never waits on disk) |
| `watchdog` | marks the node offline after 15 s without telemetry |
| paho network thread | MQTT publish / RPC subscribe, auto-reconnect |
| `flask` | dashboard and REST API |

## Setup

```powershell
cd gateway
py -m pip install -r requirements.txt
py main.py --list
py main.py --port COM7
```

Open http://localhost:5000. Close any Serial Monitor on the bridge first (the COM port must be free).

Flags: `--port`, `--list`, `--flask-port`, `--no-mqtt`, `--db-path`. Every setting can also be an environment variable or a `.env` file (see `.env.example` and `config.py`).
Key defaults: baud 115200, `RPC_TIMEOUT_SEC=3`, `RPC_MAX_RETRIES=3`, `OFFLINE_TIMEOUT_SEC=15`, `SERIAL_RECONNECT=true`, DB `data/smartroom.db`.

The firmware is untouched. The UART contract (v=1, one JSON line <= 240 bytes) is unchanged.

## CoreIoT setup

1. Create a device on CoreIoT and copy its **access token**.
2. Put it in `.env`: `MQTT_ACCESS_TOKEN=...` (broker defaults to `app.coreiot.io:1883`; use `MQTT_TLS=true` and port 8883 for TLS).
3. Run `py main.py --port COM7`. Without a token the gateway logs a warning and keeps running UART + dashboard.

| Direction | Topic | Payload |
|---|---|---|
| publish | `v1/devices/me/telemetry` | `{"temperature":28.5,"humidity":65,"fan":false,"pump":true,"lamp":false,"sensor_ok":true}` (null sensor values are omitted) |
| publish | `v1/devices/me/attributes` | `boot_id`, `bridge_mac`, `online`, `bridge_connected`, `fan`, `pump`, `lamp` |
| subscribe | `v1/devices/me/rpc/request/+` | see below |
| publish | `v1/devices/me/rpc/response/<id>` | `{"status":"ok","fan":..,"pump":..,"lamp":..}` after the ACK, or `{"status":"error|timeout","error":"..."}` |

Supported RPC bodies:

```json
{"method":"setActuator","params":{"target":"fan","value":true}}
{"method":"setFan","params":true}
{"method":"setPump","params":false}
{"method":"setLamp","params":true}
{"method":"getState","params":{}}
```

On a CoreIoT dashboard, use a switch/knob widget with RPC method `setFan` / `setPump` / `setLamp`, and read state from the `fan` / `pump` / `lamp` attributes or telemetry keys.

## REST API

| Endpoint | Description |
|---|---|
| `GET /api/status` | `online`, `bridge_connected`, `bridge_mac`, `temperature`, `humidity`, `sensor_error`, `actuators`, `last_seen`, `mqtt_enabled`, `mqtt_connected`, `pending_commands` |
| `POST /api/control` | Body `{"target":"fan\|pump\|lamp","value":true}`. Waits up to 3.2 s for the ACK: `200` ok, `504` timeout, `502` device error, `503` bridge disconnected, `400` invalid, `202` still pending. Add `"wait":false` to return `202` immediately. |
| `GET /api/telemetry?limit=50` | Recent rows, oldest first |
| `GET /api/events?limit=50&category=RPC` | Recent events (`SERIAL`, `RPC`, `ACTUATOR`, `MQTT`, `SYSTEM`), newest first |

```powershell
curl -X POST http://localhost:5000/api/control -H "Content-Type: application/json" -d "{\"target\":\"pump\",\"value\":true}"
```

## Database (`data/smartroom.db`)

`telemetry_history`, `device_states`, `event_logs` (WAL mode). Telemetry is pruned to `TELEMETRY_MAX_ROWS` (default 100000). Actuator changes are logged with their source: `dashboard`, `mqtt`, `cli` or `physical_or_esp_web` (button or the ESP's own web page).

## Troubleshooting

- `Cannot open COMx`: close Serial Monitor or pick another port with `--list`. The gateway retries every 3 s.
- Bridge connected but node offline: check ESP biên power, STA MACs and channel (see firmware READMEs).
- `504` / `RPC_TIMEOUT`: no ACK within 3 s; the next telemetry shows the real state.
- Opening the port can reset some ESP32-S3 boards; wait about 5 s for telemetry.
- The old CLI files `requirements-uart.txt` and `README_UART.md` are obsolete and can be deleted.

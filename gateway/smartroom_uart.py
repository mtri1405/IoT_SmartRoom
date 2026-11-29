"""Local Smart Room gateway. Run with --list or --port COM7."""
import argparse
import json
import queue
import threading
import time
import uuid

import serial
from serial.tools import list_ports

TARGETS = ("fan", "pump", "lamp")
DEVICE = "room-01"


def send(port, request):
    data = json.dumps(request, separators=(",", ":")).encode("ascii") + b"\n"
    if port.write(data) != len(data):
        raise serial.SerialException("Ghi UART chưa đủ một dòng")


def state_text(state):
    return ", ".join(f"{key}={'ON' if state[key] else 'OFF'}" for key in TARGETS)


def valid_state(state):
    return isinstance(state, dict) and all(type(state.get(k)) is bool for k in TARGETS)


class Gateway:
    def __init__(self, port):
        self.port = port
        self.pending = None
        self.started = 0
        self.attempt = 0

    def command(self, line, now):
        words = line.lower().split()
        if words == ["quit"]:
            return False
        if len(words) != 2 or words[0] not in TARGETS or words[1] not in ("on", "off"):
            print("Lệnh: fan|pump|lamp on|off ; quit")
        elif self.pending:
            print("Đang chờ ACK, hãy gửi lệnh sau.")
        else:
            self.pending = dict(v=1, type="rpc", device_id=DEVICE,
                                request_id=uuid.uuid4().hex, method="setActuator",
                                params=dict(target=words[0], value=words[1] == "on"))
            self.started = now
            self.attempt = 1
            send(self.port, self.pending)
            print("Đã gửi, chờ ESP biên xác nhận.")
        return True

    def tick(self, now):
        if not self.pending:
            return
        elapsed = now - self.started
        if elapsed >= 3:
            print("TIMEOUT: chưa xác định được trạng thái đầu ra.")
            self.pending = None
        elif self.attempt < 3 and elapsed >= self.attempt:
            self.attempt += 1
            send(self.port, self.pending)

    def receive(self, raw):
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError):
            return
        if not isinstance(msg, dict) or msg.get("v") != 1 or msg.get("device_id") != DEVICE:
            return
        kind = msg.get("type")
        if kind == "telemetry" and valid_state(msg):
            temp, rh = msg.get("temperature"), msg.get("humidity")
            print(f"T={temp if temp is not None else '--'} °C | RH={rh if rh is not None else '--'} % | "
                  f"{state_text(msg)}", msg.get("sensor_error", ""))
        elif kind == "event":
            print("Bridge:", msg.get("event"), msg.get("mac", ""))
        elif kind == "ack" and self.pending and msg.get("request_id") == self.pending["request_id"]:
            params = self.pending["params"]
            state = msg.get("state")
            if msg.get("status") == "error":
                print("ESP biên từ chối:", msg.get("error"))
            elif msg.get("status") == "ok" and valid_state(state) and state[params["target"]] == params["value"]:
                print("ACK:", state_text(state))
            else:
                return
            self.pending = None


def read_commands(commands):
    try:
        while True:
            line = input()
            commands.put(line)
            if line.strip().lower() == "quit":
                return
    except EOFError:
        commands.put("quit")


def run(port):
    commands = queue.Queue()
    threading.Thread(target=read_commands, args=(commands,), daemon=True).start()
    gateway = Gateway(port)
    print("Đang nghe bridge. Nhập fan on, pump off, lamp on hoặc quit.", flush=True)
    port.write(b"\n")
    line = bytearray()
    discard = False
    while True:
        data = port.read(min(512, port.in_waiting or 1))
        gateway.tick(time.monotonic())
        for byte in data:
            if byte == 10:
                if not discard and len(line.rstrip(b"\r")) <= 240:
                    gateway.receive(line)
                line.clear()
                discard = False
            elif len(line) >= 241:
                discard = True
            elif not discard:
                line.append(byte)
        try:
            command = commands.get_nowait()
        except queue.Empty:
            continue
        if not gateway.command(command, time.monotonic()):
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="Liệt kê cổng Serial")
    group.add_argument("--port", help="Cổng COM của ESP bridge")
    args = parser.parse_args()
    if args.list:
        for port in list_ports.comports():
            print(port.device, port.description)
        return
    try:
        with serial.Serial(args.port, 115200, timeout=0.05, write_timeout=1) as port:
            run(port)
    except serial.SerialException as error:
        parser.exit(1, f"Lỗi Serial: {error}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
